"""REST. Handlers read committed state or queue requests for the simulation owner."""

import asyncio
import hmac
import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import StringConstraints

from factory.ai.assistant import AssistantOff, Busy
from factory.contract import models as m
from factory.contract import requests as r
from factory.contract.build import build_layout, build_scenarios
from factory.domain.commands import AssetCommand, SetCoolantBoost, SetSpeed, StartAsset, StopAsset
from factory.domain.config import FaultInjection
from factory.persistence.history import MAX_EVENTS, MAX_POINTS

from .backend import Backend

log = logging.getLogger(__name__)

START_RUN_TIMEOUT_S = 15.0


def get_backend(request: Request) -> Backend:
    backend: Backend = request.app.state.backend
    return backend


BackendDep = Annotated[Backend, Depends(get_backend)]


def require_admin(
    backend: BackendDep, x_admin_token: Annotated[str | None, Header()] = None
) -> None:
    expected = backend.settings.admin_token
    if expected is None:
        raise HTTPException(403, "controls are disabled: FACTORY_ADMIN_TOKEN isn't configured")
    given = (x_admin_token or "").encode()
    if not hmac.compare_digest(given, expected.get_secret_value().encode()):
        raise HTTPException(401, "missing or wrong X-Admin-Token")


RunIdQuery = Annotated[uuid.UUID | None, Query(description="Default: the active run")]
AssetQuery = Annotated[str, Query(max_length=64, pattern=r.NAME, examples=["CNC-01"])]
NameFilter = Annotated[str | None, Query(max_length=64, pattern=r.NAME)]
EventType = Annotated[str, StringConstraints(max_length=64, pattern=r.NAME)]
TimeQuery = Annotated[float | None, Query(allow_inf_nan=False)]

public = APIRouter(prefix="/api")
controls = APIRouter(prefix="/api", dependencies=[Depends(require_admin)], tags=["controls"])


def the_run(backend: Backend, run_id: uuid.UUID | None) -> str:
    if run_id is not None:
        return str(run_id)
    if backend.owner.latest is None:
        raise HTTPException(503, "no run has started yet")
    return backend.owner.latest.run.run_id


def check_asset(backend: Backend, asset_id: str) -> None:
    if all(a.id != asset_id for a in backend.config.layout.assets):
        raise HTTPException(404, f"unknown asset {asset_id}")


# --- State and history -------------------------------------------------------------------------


@public.get("/health", response_model=m.HealthReport, responses={503: {"model": m.HealthReport}})
async def health(backend: BackendDep) -> JSONResponse:
    """503 when the simulation or PostgreSQL doesn't work. The graph is optional."""
    report = await backend.health()
    code = 503 if report.status == "unavailable" else 200
    return JSONResponse(report.model_dump(mode="json"), code)


@public.get("/layout")
async def layout(backend: BackendDep) -> m.Layout:
    return build_layout(backend.config)


@public.get("/scenarios")
async def scenarios(backend: BackendDep) -> list[m.ScenarioInfo]:
    return build_scenarios(backend.config)


@public.get("/snapshot")
async def snapshot(backend: BackendDep) -> m.StateMessage:
    """The same message that a WebSocket client gets first."""
    message = backend.hub.snapshot()
    if message is None:
        raise HTTPException(503, "no step has been committed yet")
    return message


@public.get("/runs")
async def runs(
    backend: BackendDep, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> list[m.RunSummary]:
    """Newest first."""
    return await backend.history.runs(limit)


@public.get("/runs/{run_id}")
async def run(backend: BackendDep, run_id: uuid.UUID) -> m.RunSummary:
    return await backend.history.run(str(run_id))


@public.get("/history/readings")
async def readings(
    backend: BackendDep,
    sensor_id: Annotated[str, Query(max_length=64, pattern=r.NAME, examples=["CNC-01-TEMP"])],
    run_id: RunIdQuery = None,
    from_s: TimeQuery = None,
    to_s: TimeQuery = None,
    max_points: Annotated[int, Query(ge=10, le=MAX_POINTS)] = 500,
) -> m.ReadingHistory:
    """Samples in (from_s, to_s], averaged over equal buckets if there are too many."""
    sensor = next((s for s in backend.config.sensors() if s.id == sensor_id), None)
    if sensor is None:
        raise HTTPException(404, f"unknown sensor {sensor_id}")
    return await backend.history.readings(
        the_run(backend, run_id), sensor_id, sensor.spec.unit, from_s, to_s, max_points
    )


@public.get("/history/events")
async def events(
    backend: BackendDep,
    run_id: RunIdQuery = None,
    asset_id: NameFilter = None,
    event_type: Annotated[list[EventType] | None, Query(max_length=20)] = None,
    correlation_id: NameFilter = None,
    from_s: TimeQuery = None,
    to_s: TimeQuery = None,
    before_sequence: Annotated[int | None, Query(ge=0, lt=2**53)] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_EVENTS)] = 100,
) -> m.EventHistory:
    """Newest first. For the next page, pass the last event's sequence as `before_sequence`."""
    return await backend.history.events(
        the_run(backend, run_id),
        asset_id=asset_id,
        event_types=event_type or (),
        correlation_id=correlation_id,
        from_s=from_s,
        to_s=to_s,
        before_sequence=before_sequence,
        limit=limit,
    )


@public.get("/work-orders")
async def work_orders(
    backend: BackendDep,
    run_id: RunIdQuery = None,
    asset_id: NameFilter = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[m.WorkOrder]:
    """Open ones first, then the newest."""
    return await backend.history.work_orders(the_run(backend, run_id), asset_id, limit)


@public.get("/commands/{command_id}")
async def command(backend: BackendDep, command_id: uuid.UUID) -> m.CommandState:
    """What became of a command: QUEUED, APPLIED, or REJECTED with the reason."""
    state = await backend.command(str(command_id))
    if state is None:
        raise HTTPException(404, f"unknown command {command_id}")
    return state


# --- Knowledge graph ---------------------------------------------------------------------------


@public.get("/graph/status", tags=["graph"])
async def graph_status(backend: BackendDep) -> m.ProjectionStatus:
    return backend.projection()


@public.get("/graph/neighborhood", tags=["graph"])
async def neighbourhood(
    backend: BackendDep, asset_id: AssetQuery, run_id: RunIdQuery = None
) -> m.GraphNeighbourhood:
    """The asset's fixed surroundings, and what is going on there in the run."""
    check_asset(backend, asset_id)
    the_id = the_run(backend, run_id)
    query = backend.graph.neighbourhood(asset_id, the_id)
    (nodes, edges), status = await backend.ask_graph(query)
    return m.GraphNeighbourhood(
        asset_id=asset_id, run_id=the_id, projection=status, nodes=nodes, edges=edges
    )


@public.get("/graph/abnormal-sensors", tags=["graph"])
async def abnormal_sensors(backend: BackendDep, run_id: RunIdQuery = None) -> m.GraphRows:
    """Sensors behind the active alerts, with machine, area and responsible engineer."""
    the_id = the_run(backend, run_id)
    rows, status = await backend.ask_graph(backend.graph.abnormal_sensors(the_id))
    return m.GraphRows(query="abnormal-sensors", run_id=the_id, projection=status, rows=rows)


@public.get("/graph/why", tags=["graph"])
async def why(
    backend: BackendDep,
    asset_id: AssetQuery,
    action: Annotated[
        str | None, Query(max_length=64, pattern=r.NAME, examples=["StopAsset"])
    ] = None,
    run_id: RunIdQuery = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> m.GraphRows:
    """Control actions on the asset, newest first, each with the chain of reasons behind it."""
    check_asset(backend, asset_id)
    the_id = the_run(backend, run_id)
    rows, status = await backend.ask_graph(backend.graph.why(the_id, asset_id, action, limit))
    return m.GraphRows(query="why", run_id=the_id, projection=status, rows=rows)


@public.get("/graph/impact", tags=["graph"])
async def impact(backend: BackendDep, asset_id: AssetQuery) -> m.GraphRows:
    """Assets downstream of this one, along the material flow."""
    check_asset(backend, asset_id)
    rows, status = await backend.ask_graph(backend.graph.downstream(asset_id))
    return m.GraphRows(query="impact", run_id=None, projection=status, rows=rows)


# --- Assistant ---------------------------------------------------------------------------------


@public.get("/chat/info", tags=["assistant"])
async def chat_info(backend: BackendDep) -> m.AssistantInfo:
    """The mode, which every client must show, and questions to suggest."""
    return backend.assistant.info()


@public.post("/chat", tags=["assistant"])
async def chat(backend: BackendDep, body: r.ChatRequest) -> m.ChatAnswer:
    """Read-only: the assistant has no tool that controls the factory or writes data.

    429 after too many questions in a minute, 503 when AI_MODE=off.
    """
    try:
        return await backend.assistant.ask(body)
    except Busy as error:
        raise HTTPException(429, str(error)) from error
    except AssistantOff as error:
        raise HTTPException(503, str(error)) from error


# --- Controls ----------------------------------------------------------------------------------


def accepted(command_id: str, run_id: str, action: str, asset_id: str) -> m.CommandAccepted:
    ids = {"command_id": command_id, "run_id": run_id, "action": action, "asset_id": asset_id}
    log.info("command accepted", extra=ids)
    return m.CommandAccepted(command_id=command_id, run_id=run_id)


@controls.post("/commands", status_code=202)
async def submit_command(backend: BackendDep, body: r.CommandRequest) -> m.CommandAccepted:
    """Accepted only means queued for the next step. Ask `/api/commands/{id}` for the outcome."""
    check_asset(backend, body.asset_id)
    command_id = str(uuid.uuid4())
    order: AssetCommand
    match body:
        case r.StopAssetRequest():
            order = StopAsset(command_id, body.asset_id)
        case r.StartAssetRequest():
            order = StartAsset(command_id, body.asset_id)
        case r.SetSpeedRequest():
            order = SetSpeed(command_id, body.asset_id, body.speed_ratio)
        case r.SetCoolantBoostRequest():
            order = SetCoolantBoost(command_id, body.asset_id, body.boost)
    run_id = backend.owner.submit(order, body.run_id)
    return accepted(command_id, run_id, body.action, body.asset_id)


@controls.post("/faults", status_code=202)
async def inject_fault(backend: BackendDep, body: r.FaultRequest) -> m.CommandAccepted:
    check_asset(backend, body.asset_id)
    command_id = str(uuid.uuid4())
    fault = FaultInjection(
        at_s=0, failure_mode=body.failure_mode, asset_id=body.asset_id, sensor_id=body.sensor_id
    )
    try:
        run_id = backend.owner.submit_fault(command_id, fault, body.run_id)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return accepted(command_id, run_id, "InjectFault", body.asset_id)


@controls.post("/runs", status_code=201)
async def start_run(backend: BackendDep, body: r.StartRunRequest) -> m.RunInfoModel:
    """Answers when the new run's first step is stored."""
    if body.scenario_id not in backend.config.scenarios:
        raise HTTPException(404, f"unknown scenario {body.scenario_id}")
    started = backend.owner.request_run(body.scenario_id, body.seed, body.paused)
    done, _ = await asyncio.wait({started}, timeout=START_RUN_TIMEOUT_S)
    if not done or started.cancelled():
        raise HTTPException(503, "the run was requested, but hasn't started yet")
    run = started.result()
    log.info("run started", extra={"run_id": run.run_id, "scenario_id": run.scenario_id})
    return m.RunInfoModel(
        run_id=run.run_id,
        scenario_id=run.scenario_id,
        scenario_title=backend.config.scenarios[run.scenario_id].title,
        seed=run.seed,
        config_version=run.config_version,
        started_at_utc=run.started_at_utc,
    )


@controls.post("/simulation/pause")
async def pause(backend: BackendDep) -> m.RuntimeStatus:
    backend.owner.pause()
    return backend.status()


@controls.post("/simulation/resume")
async def resume(backend: BackendDep) -> m.RuntimeStatus:
    backend.owner.resume()
    return backend.status()


@controls.post("/simulation/step", status_code=202)
async def single_step(backend: BackendDep) -> m.RuntimeStatus:
    """One step, while paused."""
    backend.owner.single_step()
    return backend.status()


@controls.put("/simulation/pace")
async def set_pace(backend: BackendDep, body: r.PaceRequest) -> m.RuntimeStatus:
    try:
        backend.owner.set_pace(body.pace)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return backend.status()


@controls.post("/graph/rebuild", status_code=202)
async def rebuild_graph(backend: BackendDep) -> dict[str, int]:
    """Empty the graph and fill it again in the background. `/api/graph/status` shows progress."""
    return {"queued_changes": await backend.projector.rebuild()}
