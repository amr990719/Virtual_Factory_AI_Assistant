"""Records docs/contract/examples/ from the real application, at the repair in `cooling_failure`.

Needs the test databases. From backend/:  uv run python tests/capture_examples.py
"""

import asyncio
import sys
import uuid
from pathlib import Path
from typing import Any

from factory.ai.settings import AiSettings
from factory.contract.publish import as_text
from factory.persistence.migrate import migrate
from support.app import make_settings, next_state, receive, serving
from support.databases import POSTGRES, database_url, engine_for, execute, graph_driver, until

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "eval"))
from ai_fixture import clear_graph

EXAMPLES = Path(__file__).resolve().parents[2] / "docs" / "contract" / "examples"
REPAIR_AT_S = 360


async def capture(database: str) -> dict[str, Any]:
    found: dict[str, Any] = {}
    async with serving(make_settings(database), ai_settings=AiSettings(mode="demo")) as api:
        await api.pace(10)
        run = {"scenario_id": "cooling_failure"}
        found["start-run-request"] = run
        found["run-info"] = await api.post("/api/runs", run, code=201)
        async with api.live() as socket:
            while (await next_state(socket))["snapshot"]["simulated_time_s"] < 144:
                pass
            # 144 s: the warning, the derating and the work order.
            found["state-message.update"] = await next_state(socket)
            while not found["state-message.update"]["events"]:
                found["state-message.update"] = await next_state(socket)
            while (await next_state(socket))["snapshot"]["simulated_time_s"] < REPAIR_AT_S:
                pass
            found["runtime-status"] = await api.post("/api/simulation/pause", code=200)
            while (message := await receive(socket))["type"] != "status":
                pass
            found["status-message"] = message
        await until(lambda: api.backend.projector.status.lag_steps == 0)
        found["state-message.snapshot"] = await api.get("/api/snapshot")
        order = {"action": "SetSpeed", "asset_id": "CNC-02", "speed_ratio": 0.8}
        found["command-request"] = order
        found["command-accepted"] = await api.post("/api/commands", order)
        await api.post("/api/simulation/step")
        await until(lambda: not api.backend.owner.undecided_commands)
        command_id = found["command-accepted"]["command_id"]
        found["command-state"] = await api.get(f"/api/commands/{command_id}")
        found["fault-request"] = {
            "failure_mode": "SENSOR_DROPOUT",
            "asset_id": "CNC-04",
            "sensor_id": "CNC-04-TEMP",
        }
        found["pace-request"] = {"pace": 5}
        for name, path, params in (
            ("layout", "/api/layout", {}),
            ("scenarios", "/api/scenarios", {}),
            ("run-summaries", "/api/runs", {}),
            (
                "reading-history",
                "/api/history/readings",
                {"sensor_id": "CNC-01-TEMP", "max_points": 20},
            ),
            ("event-history", "/api/history/events", {"asset_id": "CNC-01", "limit": 5}),
            ("work-orders", "/api/work-orders", {}),
            ("graph-neighborhood", "/api/graph/neighborhood", {"asset_id": "CNC-01"}),
            ("graph-rows", "/api/graph/why", {"asset_id": "CNC-01", "action": "StopAsset"}),
            ("health", "/api/health", {}),
        ):
            found[name] = await api.get(path, **params)
        found["assistant-info"] = await api.get("/api/chat/info")
        question = {"question": "Why was CNC-01 stopped?", "selected_asset_id": "CNC-01"}
        found["chat-request"] = question
        response = await api.public.post("/api/chat", json=question)
        assert response.status_code == 200, response.text
        found["chat-answer"] = response.json()
    return found


async def main() -> None:
    name = f"examples_{uuid.uuid4().hex}"
    await execute(POSTGRES, f"CREATE DATABASE {name}")
    try:
        async with engine_for(database_url(name)) as engine:
            await migrate(engine)
        async with graph_driver() as driver:
            await clear_graph(driver)
        found = await capture(database_url(name))
    finally:
        await execute(POSTGRES, f"DROP DATABASE {name} WITH (FORCE)")
    EXAMPLES.mkdir(parents=True, exist_ok=True)
    for example, data in found.items():
        path = EXAMPLES / f"{example}.json"
        path.write_text(as_text(data), encoding="utf-8", newline="\n")
    print(f"wrote {len(found)} examples to {EXAMPLES}")


if __name__ == "__main__":
    asyncio.run(main())
