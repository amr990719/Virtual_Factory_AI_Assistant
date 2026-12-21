"""The real application on real databases, through its HTTP and WebSocket interface."""

import asyncio
import contextlib
import json
import uuid
from socket import SO_RCVBUF, SOL_SOCKET
from socket import socket as Socket
from typing import Any
from urllib.parse import urlsplit

import pytest
from sqlalchemy import make_url
from websockets.exceptions import ConnectionClosed, InvalidStatus

from factory.api import app as app_module
from factory.api import backend as backend_module
from factory.api import hub as hub_module
from factory.api.rebuild import rebuild
from factory.contract.models import HealthReport, Snapshot, StateMessage
from factory.graph import projector as projector_module
from support.app import TOKEN, make_settings, next_state, receive, serving
from support.databases import NEO4J, Proxy, engine_for, in_loop, scalar, until

pytestmark = [
    pytest.mark.integration,
    pytest.mark.xdist_group("neo4j"),
    pytest.mark.usefixtures("empty_graph"),
]


# --- Reading ---


@in_loop
async def test_the_backend_comes_up_and_describes_itself(database: str) -> None:
    async with serving(make_settings(database)) as api:
        await until(lambda: api.backend.projector.status.available)
        health = await api.get("/api/health")
        HealthReport.model_validate(health)
        assert health["status"] == "ok"
        assert health["simulation"]["state"] == "RUNNING"
        assert health["persistence"] == {"ok": True, "error": None}
        assert health["ai_mode"] == "DEMO"  # no model is configured
        layout = await api.get("/api/layout")
        assert len(layout["machines"]) == 10 and len(layout["sensors"]) == 20
        scenarios = await api.get("/api/scenarios")
        assert [s["scenario_id"] for s in scenarios] == list(api.backend.config.scenarios)
        state = StateMessage.model_validate(await api.get("/api/snapshot"))
        assert state.type == "snapshot" and state.schema_version == "1.1"
        assert state.snapshot.run.scenario_id == "nominal_baseline"
        assert len(state.snapshot.machines) == 10 and len(state.snapshot.sensors) == 20
        (run,) = await api.get("/api/runs")
        assert run["status"] == "RUNNING"
        assert (await api.get(f"/api/runs/{run['run_id']}"))["run_id"] == run["run_id"]
        openapi = await api.get("/api/openapi.json")
        assert "/api/graph/neighborhood" in openapi["paths"]


@in_loop
async def test_history_answers_are_bounded_and_validated(database: str) -> None:
    async with serving(make_settings(database)) as api:
        await api.pace(10)
        await until(lambda: api.backend.owner.latest.record.frame.sequence >= 15)  # type: ignore[union-attr]
        history = await api.get("/api/history/readings", sensor_id="CNC-01-TEMP", max_points=10)
        assert 1 <= len(history["points"]) <= 10
        assert history["unit"] == "°C" and history["bucket_steps"] >= 2
        events = await api.get("/api/history/events", limit=5)
        assert len(events["events"]) <= 5
        assert await api.get("/api/work-orders") == []
        unknown = str(uuid.uuid4())
        for path, code in (
            ("/api/history/readings?sensor_id=NOPE", 404),
            ("/api/history/readings?sensor_id=CNC-01-TEMP&max_points=100000", 422),
            ("/api/history/readings?sensor_id=CNC-01-TEMP&from_s=nan", 422),
            ("/api/history/readings", 422),
            (f"/api/history/events?run_id={unknown}", 404),
            ("/api/history/events?run_id=1%20OR%201=1", 422),
            ("/api/history/events?limit=0", 422),
            (f"/api/runs/{unknown}", 404),
            (f"/api/commands/{unknown}", 404),
            (f"/api/work-orders?run_id={unknown}", 404),
            ("/api/graph/neighborhood?asset_id=NOPE", 404),
            ("/api/graph/neighborhood", 422),
        ):
            assert (await api.public.get(path)).status_code == code, path


# --- Controls ---


MUTATIONS: list[tuple[str, str, dict[str, Any] | None]] = [
    ("POST", "/api/commands", {"action": "StopAsset", "asset_id": "CNC-01"}),
    ("POST", "/api/faults", {"failure_mode": "COOLING_FAILURE", "asset_id": "CNC-01"}),
    ("POST", "/api/runs", {"scenario_id": "cooling_failure"}),
    ("POST", "/api/simulation/pause", None),
    ("POST", "/api/simulation/resume", None),
    ("POST", "/api/simulation/step", None),
    ("PUT", "/api/simulation/pace", {"pace": 10}),
    ("POST", "/api/graph/rebuild", None),
]
# Public although it is a POST: the assistant only reads, and has no tool that writes.
READ_ONLY_POSTS = {("POST", "/api/chat")}


@in_loop
async def test_every_control_needs_the_admin_token(database: str) -> None:
    async with serving(make_settings(database)) as api:
        spec = await api.get("/api/openapi.json")
        declared = {
            (method.upper(), path)
            for path, methods in spec["paths"].items()
            for method in methods
            if method != "get"
        }
        assert declared == {(method, path) for method, path, _ in MUTATIONS} | READ_ONLY_POSTS
        for method, path, body in MUTATIONS:
            for headers in ({}, {"X-Admin-Token": "wrong"}, {"X-Admin-Token": TOKEN + "x"}):
                response = await api.public.request(method, path, json=body, headers=headers)
                assert response.status_code == 401, path
        assert api.backend.owner.undecided_commands == ()
        assert not api.backend.owner.paused and api.backend.owner.pace == 1.0
        assert len(await api.get("/api/runs")) == 1


@in_loop
async def test_without_a_configured_token_controls_are_disabled(database: str) -> None:
    async with serving(make_settings(database, admin_token=None)) as api:
        for method, path, body in MUTATIONS:
            for headers in ({}, {"X-Admin-Token": ""}):
                response = await api.public.request(method, path, json=body, headers=headers)
                assert response.status_code == 403, path


@in_loop
async def test_a_command_is_accepted_first_and_applied_by_the_next_step(database: str) -> None:
    async with serving(make_settings(database)) as api:
        await api.post("/api/simulation/pause", code=200)
        stop = await api.post("/api/commands", {"action": "StopAsset", "asset_id": "CNC-02"})
        bad = await api.post(
            "/api/commands", {"action": "SetSpeed", "asset_id": "CNC-03", "speed_ratio": 1.9}
        )
        fault = await api.post(
            "/api/faults", {"failure_mode": "COOLING_FAILURE", "asset_id": "CNC-01"}
        )
        assert stop["status"] == "QUEUED"
        path = "/api/commands/"
        for one in (stop, bad, fault):
            state = await api.get(path + one["command_id"])
            assert (state["status"], state["decided_at_s"]) == ("QUEUED", None)
        before = await api.sequence()
        await api.post("/api/simulation/step")
        await until(lambda: not api.backend.owner.undecided_commands)
        assert await api.sequence() == before + 1
        done = await api.get(path + stop["command_id"])
        assert (done["status"], done["origin"], done["decided_sequence"]) == (
            "APPLIED",
            "OPERATOR",
            before + 1,
        )
        refused = await api.get(path + bad["command_id"])
        assert refused["status"] == "REJECTED" and refused["reason"]
        injected = await api.get(path + fault["command_id"])
        assert (injected["status"], injected["origin"]) == ("APPLIED", "DEMO")
        machines = (await api.get("/api/snapshot"))["snapshot"]["machines"]
        states = {one["asset_id"]: one["operating_state"] for one in machines}
        assert states["CNC-02"] == "STOPPED"


@in_loop
async def test_unusable_requests_are_refused_with_a_reason(database: str) -> None:
    async with serving(make_settings(database)) as api:
        stop = {"action": "StopAsset", "asset_id": "CNC-01"}
        for path, body, code in (
            ("/api/commands", {"action": "StopAsset", "asset_id": "CNC-99"}, 404),
            ("/api/commands", {"action": "SelfDestruct", "asset_id": "CNC-01"}, 422),
            ("/api/commands", {"action": "DispatchEngineer", "asset_id": "CNC-01"}, 422),
            ("/api/commands", {"action": "SetSpeed", "asset_id": "CNC-01"}, 422),
            ("/api/commands", {**stop, "extra": 1}, 422),
            ("/api/commands", {**stop, "run_id": str(uuid.uuid4())}, 409),
            ("/api/faults", {"failure_mode": "CONVEYOR_JAM", "asset_id": "CNC-01"}, 422),
            ("/api/faults", {"failure_mode": "SENSOR_DROPOUT", "asset_id": "CNC-01"}, 422),
            ("/api/runs", {"scenario_id": "nope"}, 404),
            ("/api/runs", {"scenario_id": "cooling_failure", "seed": -1}, 422),
            ("/api/simulation/step", None, 409),
        ):
            response = await api.admin.post(path, json=body)
            assert response.status_code == code, (path, body, response.text)
            assert response.json()["detail"]
        for pace in (0, 3, -1, "fast", 1e9):
            response = await api.admin.put("/api/simulation/pace", json={"pace": pace})
            assert response.status_code == 422
        await api.post("/api/simulation/pause", code=200)
        for _ in range(50):
            await api.post("/api/commands", stop)
        assert (await api.admin.post("/api/commands", json=stop)).status_code == 429


@in_loop
async def test_a_reset_starts_a_new_run_and_keeps_the_old_one(database: str) -> None:
    async with serving(make_settings(database)) as api, api.live() as socket:
        old = (await next_state(socket))["snapshot"]["run"]["run_id"]
        await api.pace(10)
        fault = {"failure_mode": "SENSOR_DROPOUT", "asset_id": "CNC-01"}
        await api.post("/api/faults", {**fault, "sensor_id": "CNC-01-TEMP"})
        while not (await next_state(socket))["events"]:
            pass
        assert (await api.get("/api/snapshot"))["events"]
        started = await api.post("/api/runs", {"scenario_id": "cooling_failure"}, code=201)
        assert started["run_id"] != old and started["scenario_title"]
        while (message := await next_state(socket))["snapshot"]["run"]["run_id"] == old:
            pass
        assert message["type"] == "snapshot"  # replace everything
        assert message["snapshot"]["sequence"] == 1
        assert message["events"] == []
        new, previous = await api.get("/api/runs")
        assert (new["run_id"], new["status"]) == (started["run_id"], "RUNNING")
        assert (previous["run_id"], previous["status"]) == (old, "ENDED")
        await until(lambda: api.backend.projector.status.run_id == started["run_id"])


@in_loop
async def test_old_telemetry_is_deleted_while_the_backend_runs(
    database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(backend_module, "RETENTION_EVERY_S", 0.1)
    async with serving(make_settings(database, telemetry_keep_runs=1)) as api:
        await api.post("/api/runs", {"scenario_id": "cooling_failure"}, code=201)
        async with engine_for(database) as engine:
            runs = "SELECT count(DISTINCT run_id) FROM "
            await until(lambda: scalar(engine, "SELECT count(*) = 2 FROM runs"))

            async def only_the_new_one() -> bool:
                return bool(await scalar(engine, runs + "readings") == 1)

            await until(only_the_new_one)
            assert await scalar(engine, runs + "graph_outbox") == 2


@in_loop
async def test_a_run_can_be_requested_as_soon_as_the_backend_answers(database: str) -> None:
    async with serving(make_settings(database), wait=False) as api:
        body = {"scenario_id": "cooling_failure"}
        while (answer := await api.admin.post("/api/runs", json=body)).status_code != 201:
            assert answer.status_code == 409  # still starting
        await api.pace(10)

        async def goes_on() -> bool:
            return await api.sequence() >= 4

        await until(goes_on)
        assert (await api.get("/api/health"))["simulation"]["ok"]
        assert [r["status"] for r in await api.get("/api/runs")] == ["RUNNING", "ENDED"]


@in_loop
async def test_input_that_cannot_be_stored_or_repeated_is_refused(database: str) -> None:
    async with serving(make_settings(database)) as api:
        for query in (
            "history/events?asset_id=%00",
            "history/events?correlation_id=a%00b",
            "history/events?event_type=%00",
            "history/readings?sensor_id=%00",
            "work-orders?asset_id=%00",
            "graph/why?asset_id=CNC-01&action=%00",
        ):
            assert (await api.public.get(f"/api/{query}")).status_code == 422, query
        speed = '{"action": "SetSpeed", "asset_id": "CNC-01", "speed_ratio": NaN}'
        fault = '{"failure_mode": "SENSOR_DROPOUT", "asset_id": "CNC-01", "sensor_id": "\\ud800"}'
        for path, body in (
            ("commands", speed),
            ("commands", '{"action": "StopAsset", "asset_id": "\\ud800"}'),
            ("commands", '{"action": "\\ud800", "asset_id": "CNC-01"}'),
            ("runs", '{"scenario_id": "\\ud800"}'),
            ("faults", fault),
        ):
            answer = await api.admin.post(
                f"/api/{path}", content=body, headers={"Content-Type": "application/json"}
            )
            assert answer.status_code == 422, body
            assert {"loc", "msg", "type"} == set(answer.json()["detail"][0])


@in_loop
async def test_the_lag_always_fits_the_step_that_is_shown(database: str) -> None:
    async with serving(make_settings(database)) as api, api.live() as socket:
        await api.pace(10)
        runs, checked, reset = set(), 0, False
        while checked < 25:
            message = await next_state(socket)
            snapshot, graph = message["snapshot"], message["status"]["projection"]
            assert graph["run_id"] == snapshot["run"]["run_id"]
            if graph["projected_sequence"] is not None:
                checked += 1
                runs.add(graph["run_id"])
                assert graph["lag_steps"] == snapshot["sequence"] - graph["projected_sequence"]
            if checked >= 10 and not reset:
                reset = True
                await api.post("/api/runs", {"scenario_id": "cooling_failure"}, code=201)
        assert len(runs) == 2


# --- Live updates ---


@in_loop
async def test_clients_share_one_simulation_and_get_every_step(database: str) -> None:
    async with serving(make_settings(database)) as api, api.live() as one, api.live() as two:
        await api.pace(10)
        streams = []
        for socket in (one, two):
            first = await next_state(socket)
            assert first["type"] == "snapshot"
            steps = [first]
            while len(steps) < 15:
                steps.append(await next_state(socket))
            assert {s["type"] for s in steps[1:]} == {"update"}
            numbers = [s["snapshot"]["sequence"] for s in steps]
            assert numbers == list(range(numbers[0], numbers[0] + 15))
            streams.append({s["snapshot"]["sequence"]: s["snapshot"] for s in steps})
        common = streams[0].keys() & streams[1].keys()
        assert len(common) >= 10
        assert all(streams[0][i] == streams[1][i] for i in common)
        assert (await api.get("/api/health"))["live_clients"] == 2
        assert len(await api.get("/api/runs")) == 1


@in_loop
async def test_a_client_can_reconnect_and_resync(database: str) -> None:
    async with serving(make_settings(database)) as api:
        await api.pace(10)
        async with api.live() as socket:
            before = (await next_state(socket))["snapshot"]["sequence"]
        await until(lambda: api.backend.hub.clients == 0)
        async with api.live() as socket:
            again = await next_state(socket)
            assert again["type"] == "snapshot" and again["snapshot"]["sequence"] >= before
            assert (await next_state(socket))["type"] == "update"
            await socket.send("resync")
            await socket.send("nonsense")
            messages = [await next_state(socket)]
            while messages[-1]["type"] != "snapshot":
                messages.append(await next_state(socket))
            follow_up = await next_state(socket)
            assert follow_up["type"] == "update"
            assert follow_up["snapshot"]["sequence"] == messages[-1]["snapshot"]["sequence"] + 1


@in_loop
async def test_asking_for_snapshots_all_the_time_is_slowed_down(database: str) -> None:
    async with serving(make_settings(database)) as api, api.live() as socket:
        await api.post("/api/simulation/pause", code=200)
        snapshots = 0
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(1.2):
                while True:
                    await socket.send("resync")
                    snapshots += json.loads(await socket.recv())["type"] == "snapshot"
        assert 2 <= snapshots <= 4  # the first one, and one per half second


@in_loop
async def test_a_paused_simulation_still_shows_signs_of_life(
    database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(hub_module, "HEARTBEAT_S", 0.2)
    async with serving(make_settings(database)) as api, api.live() as socket:
        await next_state(socket)
        await api.post("/api/simulation/pause", code=200)
        states = [await receive(socket) for _ in range(5)]
        assert {s["type"] for s in states[-3:]} == {"status"}
        assert states[-1]["status"]["state"] == "PAUSED" and states[-1]["status"]["paused"]


@in_loop
async def test_a_change_of_status_is_sent_at_once(
    database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(hub_module, "HEARTBEAT_S", 60)
    async with serving(make_settings(database)) as api, api.live() as socket:
        await next_state(socket)
        await api.post("/api/simulation/pause", code=200)
        while (message := await receive(socket))["type"] != "status":
            pass
        assert message["status"]["state"] == "PAUSED"


@in_loop
async def test_a_slow_client_gets_a_new_snapshot_and_delays_nobody(database: str) -> None:
    """The queue is bounded: whoever overflows it is resynchronised."""
    async with serving(make_settings(database)) as api:
        hub = api.backend.hub
        slow = hub.connect()
        messages = hub.messages(slow)
        assert json.loads(await anext(messages))["type"] == "snapshot"
        await api.pace(10)
        sequence = api.backend.owner.latest.record.frame.sequence  # type: ignore[union-attr]
        target = sequence + hub_module.MAX_QUEUED + 5
        async with api.live() as quick:
            while (await next_state(quick))["snapshot"]["sequence"] < target:
                assert len(slow.queue) <= hub_module.MAX_QUEUED
        assert api.backend.owner.dropped_wall_s < 0.5
        caught_up = json.loads(await anext(messages))
        assert caught_up["type"] == "snapshot"
        assert caught_up["snapshot"]["sequence"] >= target
        hub.disconnect(slow)


@in_loop
async def test_a_client_that_stops_reading_is_disconnected(
    database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(app_module, "SEND_TIMEOUT_S", 0.5)
    monkeypatch.setattr(app_module, "RESYNC_PAUSE_S", 0)
    async with serving(make_settings(database)) as api:
        raw = Socket()
        raw.setsockopt(SOL_SOCKET, SO_RCVBUF, 4096)
        raw.connect(("127.0.0.1", api.port))
        raw.setblocking(False)
        stuck = await api.live(sock=raw, max_queue=1, close_timeout=0.1, ping_interval=None)
        await until(lambda: api.backend.hub.clients == 1)

        async def given_up() -> bool:
            with contextlib.suppress(ConnectionClosed):
                await stuck.send("resync")  # more to send, so the buffers fill up soon
            return api.backend.hub.clients == 0

        await until(given_up, timeout=30)
        async with api.live() as other:  # nobody else is affected
            await next_state(other)
        stuck.transport.abort()


@in_loop
async def test_the_number_of_clients_is_limited(
    database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(hub_module, "MAX_CLIENTS", 1)
    async with serving(make_settings(database)) as api, api.live() as first:
        await next_state(first)
        async with api.live() as second:
            with pytest.raises(ConnectionClosed) as closed:
                await second.recv()
            assert closed.value.rcvd is not None and closed.value.rcvd.code == 1013


# --- Browsers ---


@in_loop
async def test_foreign_origins_and_hosts_are_refused(database: str) -> None:
    async with serving(make_settings(database)) as api:
        rebound = await api.public.get("/api/snapshot", headers={"Host": "evil.example"})
        assert rebound.status_code == 400
        preflight = await api.public.options(
            "/api/commands",
            headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
        )
        assert "access-control-allow-origin" not in preflight.headers
        with pytest.raises(InvalidStatus) as refused:
            async with api.live(origin="https://evil.example"):
                pass
        assert refused.value.response.status_code == 403
        async with api.live(origin=f"http://127.0.0.1:{api.port}") as same:
            await next_state(same)


@in_loop
async def test_cors_is_limited_to_the_configured_origins(database: str) -> None:
    settings = make_settings(database, cors_origins="https://ui.example, https://b.example")
    async with serving(settings) as api:
        for origin, allowed in (("https://ui.example", True), ("https://evil.example", False)):
            response = await api.public.get("/api/layout", headers={"Origin": origin})
            assert (response.headers.get("access-control-allow-origin") == origin) is allowed
        async with api.live(origin="https://ui.example") as socket:
            await next_state(socket)


@in_loop
async def test_requests_can_be_traced(database: str, caplog: pytest.LogCaptureFixture) -> None:
    async with serving(make_settings(database)) as api:
        caplog.set_level("INFO")
        answer = await api.public.get("/api/layout", headers={"X-Request-ID": "trace-1"})
        assert answer.headers["x-request-id"] == "trace-1"
        assert answer.headers["content-type"] == "application/json; charset=utf-8"
        forged = await api.public.get("/api/layout", headers={"X-Request-ID": 'x" injected'})
        assert "injected" not in forged.headers["x-request-id"]
        await api.post("/api/commands", {"action": "StopAsset", "asset_id": "CNC-01"})
        assert TOKEN not in caplog.text
        assert any(getattr(r, "command_id", None) for r in caplog.records)


# --- The graph ---


@in_loop
async def test_the_graph_is_served_with_its_lag_and_can_be_rebuilt(
    database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = make_settings(database)
    async with serving(settings) as api:
        await api.pace(10)
        fault = {"failure_mode": "SENSOR_DROPOUT", "asset_id": "CNC-01"}
        await api.post("/api/faults", {**fault, "sensor_id": "CNC-01-TEMP"})
        # The order comes 5 s after the signal was lost.
        await until(lambda: api.backend.owner.latest.record.twin.work_orders)  # type: ignore[union-attr]
        await api.pace(1)  # or the order, open for 85 s, could be closed before the rebuild ends
        orders = await api.get("/api/work-orders")
        assert [o["asset_id"] for o in orders] == ["CNC-01"]

        async def in_graph() -> bool:
            answer = await api.public.get("/api/graph/neighborhood?asset_id=CNC-01")
            nodes = answer.json()["nodes"] if answer.status_code == 200 else []
            return "WorkOrder" in {n["label"] for n in nodes}

        await until(in_graph)
        found = await api.get("/api/graph/neighborhood", asset_id="CNC-01")
        assert found["projection"]["available"] and found["projection"]["lag_steps"] is not None
        assert found["projection"]["run_id"] == found["run_id"]
        sensors = (await api.get("/api/graph/abnormal-sensors"))["rows"]
        assert sensors[0]["sensor_id"] == "CNC-01-TEMP"
        reasons = (await api.get("/api/graph/why", asset_id="CNC-01"))["rows"]
        assert reasons and reasons[0]["sensor_ids"] == ["CNC-01-TEMP"]
        impact = await api.get("/api/graph/impact", asset_id="CONV-01")
        assert len(impact["rows"]) == 4

        assert (await api.post("/api/graph/rebuild"))["queued_changes"] > 0
        await until(in_graph)
        # The command line does the same next to the running backend.
        assert await rebuild(settings) > 0
        assert await in_graph()

        # Meanwhile, an answer from a half-empty graph would pass for a fact.
        reached, go_on = asyncio.Event(), asyncio.Event()
        real = projector_module.seed

        async def slow(*arguments: Any) -> None:
            reached.set()
            await go_on.wait()
            await real(*arguments)

        monkeypatch.setattr(projector_module, "seed", slow)
        rebuilding = asyncio.create_task(api.post("/api/graph/rebuild"))
        await reached.wait()
        for path in ("why?asset_id=CNC-01", "impact?asset_id=CONV-01", "abnormal-sensors"):
            assert (await api.public.get(f"/api/graph/{path}")).status_code == 503
        assert (await api.get("/api/health"))["status"] == "degraded"
        assert (await api.get("/api/graph/status"))["error"] == projector_module.REBUILDING
        go_on.set()
        await rebuilding
        await until(in_graph)


@in_loop
async def test_without_the_graph_everything_else_works(database: str) -> None:
    target = urlsplit(NEO4J)
    assert target.hostname is not None and target.port is not None
    async with Proxy(target.hostname, target.port) as proxy:
        proxy.cut()
        settings = make_settings(database, neo4j_uri=f"bolt://127.0.0.1:{proxy.port}")
        async with serving(settings) as api:
            await api.pace(10)
            await until(lambda: "not connected" not in (api.backend.projector.status.error or ""))
            before = await api.sequence()
            health = await api.public.get("/api/health")
            assert health.status_code == 200 and health.json()["status"] == "degraded"
            assert health.json()["graph"]["available"] is False
            stop = await api.post("/api/commands", {"action": "StopAsset", "asset_id": "CNC-02"})
            await until(lambda: not api.backend.owner.undecided_commands)
            assert (await api.get(f"/api/commands/{stop['command_id']}"))["status"] == "APPLIED"
            answer = await api.public.get("/api/graph/neighborhood?asset_id=CNC-01")
            assert answer.status_code == 503 and "graph" in answer.json()["detail"]
            assert (await api.admin.post("/api/graph/rebuild")).status_code == 503
            assert await api.sequence() > before
            proxy.restore()
            await until(lambda: api.backend.projector.status.available, timeout=40)
            assert (await api.get("/api/health"))["status"] == "ok"


# --- PostgreSQL ---


@in_loop
async def test_without_postgresql_the_simulation_waits_and_says_so(database: str) -> None:
    target = make_url(database)
    assert target.host is not None and target.port is not None
    async with Proxy(target.host, target.port) as proxy:
        proxy.cut()
        async with serving(make_settings(database, postgres_port=proxy.port), wait=False) as api:
            await until(lambda: api.backend.owner.state.value == "WAITING_FOR_STORAGE")
            health = await api.public.get("/api/health")
            assert health.status_code == 503 and health.json()["status"] == "unavailable"
            assert (await api.public.get("/api/snapshot")).status_code == 503
            assert (await api.public.get("/api/history/events")).status_code == 503
            assert (await api.admin.post("/api/simulation/pause")).status_code == 409
            async with api.live() as socket:
                first = await receive(socket)
                assert first["type"] == "status"
                assert first["status"]["state"] == "WAITING_FOR_STORAGE"
                assert first["status"]["problem"]
                proxy.restore()
                state = await next_state(socket)
                assert state["type"] == "snapshot" and state["snapshot"]["sequence"] == 1

                proxy.cut()
                while (message := await receive(socket))["status"]["state"] == "RUNNING":
                    pass
                assert message["status"]["state"] == "WAITING_FOR_STORAGE"
                stuck = await api.sequence()  # the last committed step is still served
                assert (await api.public.get("/api/runs")).status_code == 503
                assert (await api.public.get("/api/health")).status_code == 503
                body = {"scenario_id": "cooling_failure"}
                assert (await api.admin.post("/api/runs", json=body)).status_code == 409
                assert await api.sequence() == stuck
                proxy.restore()
                assert (await next_state(socket))["snapshot"]["sequence"] == stuck + 1


@in_loop
async def test_a_paused_backend_notices_a_dead_database(database: str) -> None:
    target = make_url(database)
    assert target.host is not None and target.port is not None
    async with (
        Proxy(target.host, target.port) as proxy,
        serving(make_settings(database, postgres_port=proxy.port)) as api,
    ):
        await api.post("/api/simulation/pause", code=200)
        assert (await api.public.get("/api/health")).status_code == 200
        proxy.cut()
        health = await api.public.get("/api/health")
        assert health.status_code == 503 and health.json()["simulation"]["ok"]
        proxy.restore()


@in_loop
async def test_a_second_backend_takes_over_and_the_first_one_stops(database: str) -> None:
    async with serving(make_settings(database)) as first:
        old = (await first.get("/api/snapshot"))["snapshot"]["run"]["run_id"]
        async with serving(make_settings(database)) as second:
            await until(lambda: first.backend.owner.state.value == "HALTED")
            health = await first.public.get("/api/health")
            assert health.status_code == 503
            assert "another backend" in health.json()["simulation"]["problem"]
            stop = {"action": "StopAsset", "asset_id": "CNC-01"}
            assert (await first.admin.post("/api/commands", json=stop)).status_code == 503
            runs = {r["run_id"]: r["status"] for r in await second.get("/api/runs")}
            assert runs.pop(old) == "INTERRUPTED"
            assert list(runs.values()) == ["RUNNING"]


@in_loop
async def test_a_takeover_leaves_no_command_waiting_for_ever(database: str) -> None:
    async with serving(make_settings(database)) as first:
        await first.post("/api/simulation/pause", code=200)
        stop = {"action": "StopAsset", "asset_id": "CNC-01"}
        command_id = (await first.post("/api/commands", stop))["command_id"]
        assert (await first.get(f"/api/commands/{command_id}"))["status"] == "QUEUED"
        async with serving(make_settings(database)) as second:
            await first.post("/api/simulation/step")
            await until(lambda: first.backend._owner_task.done())  # type: ignore[union-attr]
            for api in (first, second):
                found = await api.get(f"/api/commands/{command_id}")
                assert found["status"] == "REJECTED" and found["reason"]


@in_loop
async def test_an_orderly_stop_ends_the_run(database: str) -> None:
    async with serving(make_settings(database)) as api:
        Snapshot.model_validate((await api.get("/api/snapshot"))["snapshot"])
    async with engine_for(database) as engine:
        assert await scalar(engine, "SELECT status FROM runs") == "ENDED"
        last = await scalar(engine, "SELECT last_sequence FROM runs")
        assert await scalar(engine, "SELECT max(sequence) FROM readings") == last
