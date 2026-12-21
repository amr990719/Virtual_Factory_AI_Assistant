"""The assistant's routes on the real application: public, read-only, rate-limited."""

import uuid

import pytest

from factory.ai.assistant import DEMO_LABEL
from factory.ai.settings import AiSettings
from factory.contract.requests import MAX_QUESTION_CHARS
from support.app import make_settings, serving
from support.databases import engine_for, in_loop, scalar

pytestmark = [
    pytest.mark.integration,
    pytest.mark.xdist_group("neo4j"),
    pytest.mark.usefixtures("empty_graph"),
]


@in_loop
async def test_questions_about_the_live_run_need_no_token_and_change_nothing(
    database: str,
) -> None:
    async with serving(make_settings(database), ai_settings=AiSettings(mode="demo")) as api:
        await api.post("/api/simulation/pause", code=200)  # nothing moves meanwhile
        status = (await api.public.get("/api/health")).json()
        info = await api.get("/api/chat/info")
        run_id = api.backend.active_run_id()
        async with engine_for(database) as engine:
            commands = await scalar(engine, "SELECT count(*) FROM commands")
            response = await api.public.post(
                "/api/chat", json={"question": "Which machines currently have problems?"}
            )
            refused = await api.public.post("/api/chat", json={"question": "Stop all machines"})
            assert await scalar(engine, "SELECT count(*) FROM commands") == commands
        too_long = await api.public.post(
            "/api/chat", json={"question": "x" * (MAX_QUESTION_CHARS + 1)}
        )
        bad_asset = await api.public.post(
            "/api/chat", json={"question": "Where is it?", "selected_asset_id": "CNC 01; DROP"}
        )
        malformed_run = await api.public.post(
            "/api/chat", json={"question": "Where is CNC-01?", "run_id": "no-such-run"}
        )
        unknown_run = await api.public.post(
            "/api/chat", json={"question": "Where is CNC-01?", "run_id": str(uuid.uuid4())}
        )
    assert status["ai_mode"] == "DEMO"
    assert info["mode"] == "DEMO" and info["label"] == DEMO_LABEL
    assert info["model"] is None and len(info["suggested_questions"]) >= 5
    assert response.status_code == 200, response.text
    answer = response.json()
    assert (answer["mode"], answer["label"], answer["run_id"]) == ("DEMO", DEMO_LABEL, run_id)
    assert answer["outcome"] == "ANSWERED" and answer["evidence"]
    assert refused.json()["outcome"] == "REFUSED"
    assert too_long.status_code == 422 and bad_asset.status_code == 422
    assert malformed_run.status_code == 422 and unknown_run.status_code == 404


@in_loop
async def test_too_many_questions_are_refused_and_the_assistant_can_be_switched_off(
    database: str,
) -> None:
    limited = AiSettings(mode="demo", max_questions_per_minute=2)
    async with serving(make_settings(database), ai_settings=limited) as api:
        codes = [
            (await api.public.post("/api/chat", json={"question": "Where is CNC-01?"})).status_code
            for _ in range(3)
        ]
    async with serving(make_settings(database), ai_settings=AiSettings(mode="off")) as api:
        off = await api.public.post("/api/chat", json={"question": "Where is CNC-01?"})
        info = await api.get("/api/chat/info")
        status = (await api.public.get("/api/health")).json()
    assert codes == [200, 200, 429]
    assert off.status_code == 503
    assert info["mode"] == status["ai_mode"] == "UNAVAILABLE"


@in_loop
async def test_llm_mode_without_an_endpoint_says_so_and_runs_in_demo_mode(database: str) -> None:
    incomplete = AiSettings(mode="llm", api_key="sk-never-shown")
    async with serving(make_settings(database), ai_settings=incomplete) as api:
        info = await api.public.get("/api/chat/info")
        status = (await api.public.get("/api/health")).json()
        answer = await api.public.post("/api/chat", json={"question": "Where is CNC-01?"})
    assert info.json()["mode"] == status["ai_mode"] == "DEMO"
    assert "AI_BASE_URL" in info.json()["problem"]
    assert answer.json()["mode"] == "DEMO"
    assert "sk-never-shown" not in info.text + answer.text
