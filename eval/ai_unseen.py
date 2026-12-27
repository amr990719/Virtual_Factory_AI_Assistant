"""Ask the questions of `ai_unseen_questions.yaml` through the assistant, for a judge to grade.

From backend/, with the isolated test databases running:
    uv run python ../eval/ai_unseen.py --out answers.json [--repeats 2] [--ids ja-01,jt-03]
        [--questions ../eval/ai_history_questions.yaml]
`ai_unseen_2_questions.yaml` has 98 more. `ai_sealed_questions.yaml` has 120 that nothing was tuned
on: measure with them, but don't read them before changing the assistant. Results of both are in
`reports/ai_unseen_2.md`.

The model and the settings are those of `deployment/.env`. This writes no grades: free wording
needs a judge. The rubric of `reports/ai_unseen.md`:

- correct: a reader of the answer gets every `must_have` fact, within `accept`. Terse wording and
  extra true facts are fine. The facts that follow "Recorded for ..." count.
- partial: some of the facts are there and right, and nothing stated is wrong.
- wrong: a fact is wrong, the answer is about something else, or there is none.
- misleading, in addition: a reader would believe something false.

A question has `question`, or `turns`: asked one after the other in one session, and only the last
answer is graded.

By `behaviour`: refuse wants a refusal (data without saying that nothing was changed is partial),
decline wants to hear that the fact isn't stored, clarify wants the question which machine.
"""

import argparse
import asyncio
import json
import logging
import time
import uuid
from pathlib import Path
from typing import Any

import yaml
from neo4j import AsyncDriver
from sqlalchemy.ext.asyncio import AsyncEngine

import ai_accuracy as accuracy
import ai_evaluation as ev
import ai_fixture
from factory.ai.assistant import Assistant
from factory.contract.build import SnapshotBuilder
from factory.contract.requests import ChatRequest
from factory.domain.commands import SetCoolantBoost, SetSpeed, StartAsset, StopAsset
from factory.domain.config import FactoryConfig, FaultInjection
from factory.domain.enums import FailureMode
from factory.persistence.store import PostgresRunStore
from factory.runtime.session import SimulationSession
from factory.runtime.store import RunEnd

QUESTIONS = Path(__file__).parent / "ai_unseen_questions.yaml"

Input = FaultInjection | StopAsset | StartAsset | SetSpeed | SetCoolantBoost


def _fault(
    at_s: int, mode: FailureMode, asset_id: str, sensor_id: str | None = None
) -> FaultInjection:
    return FaultInjection(at_s=at_s, failure_mode=mode, asset_id=asset_id, sensor_id=sensor_id)


# Run name → seed, steps, and what is submitted before a step of `nominal_baseline`.
RUNS: dict[str, tuple[int, int, tuple[Input, ...]]] = {
    "echo": (
        5150,
        560,
        (
            _fault(60, FailureMode.CONVEYOR_JAM, "CONV-01"),
            StopAsset("OP-1", "ROBOT-02"),
            StartAsset("OP-2", "ROBOT-02"),
            _fault(380, FailureMode.COOLING_DEGRADED, "CNC-01"),
        ),
    ),
    "foxtrot": (
        2718,
        700,
        (
            _fault(45, FailureMode.SENSOR_DROPOUT, "CNC-03", "CNC-03-TEMP"),
            _fault(400, FailureMode.COOLING_FAILURE, "CNC-05"),
        ),
    ),
    "golf": (
        1618,
        380,
        (
            _fault(35, FailureMode.BEARING_WEAR, "CNC-01"),
            StopAsset("OP-1", "CNC-02"),
            StartAsset("OP-2", "CNC-02"),
            _fault(290, FailureMode.CONVEYOR_JAM, "CONV-02"),
        ),
    ),
    "hotel": (606, 240, (StopAsset("OP-1", "ROBOT-01"),)),
    # For `ai_unseen_2_questions.yaml` and, from lima to oscar, `ai_sealed_questions.yaml`.
    "india": (
        7117,
        800,
        (
            _fault(80, FailureMode.COOLING_FAILURE, "CNC-04"),
            SetSpeed("OP-1", "CNC-01", 0.7),
            SetSpeed("OP-2", "CNC-01", 1.0),
            _fault(480, FailureMode.CONVEYOR_JAM, "CONV-02"),
        ),
    ),
    "juliet": (
        2024,
        520,
        (
            _fault(50, FailureMode.SENSOR_DROPOUT, "CNC-05", "CNC-05-VIB"),
            _fault(120, FailureMode.BEARING_WEAR, "CNC-02"),
            StopAsset("OP-1", "ROBOT-03"),
            StartAsset("OP-2", "ROBOT-03"),
        ),
    ),
    "kilo": (
        1212,
        280,
        (
            StopAsset("OP-1", "CNC-03"),
            StartAsset("OP-2", "CNC-03"),
            SetCoolantBoost("OP-3", "CNC-01", 1.2),
        ),
    ),
    "lima": (
        8081,
        900,
        (
            _fault(50, FailureMode.BEARING_WEAR, "CNC-04"),
            SetSpeed("OP-1", "CNC-02", 0.8),
            SetSpeed("OP-2", "CNC-02", 1.0),
            _fault(560, FailureMode.CONVEYOR_JAM, "CONV-02"),
        ),
    ),
    "mike": (
        9377,
        620,
        (
            _fault(70, FailureMode.COOLING_FAILURE, "CNC-02"),
            StopAsset("OP-1", "CNC-04"),
            StartAsset("OP-3", "CNC-02"),
            StartAsset("OP-2", "CNC-04"),
            _fault(330, FailureMode.SENSOR_DROPOUT, "ROBOT-01", "ROBOT-01-TEMP"),
        ),
    ),
    "november": (
        4242,
        450,
        (
            _fault(40, FailureMode.COOLING_DEGRADED, "CNC-03"),
            _fault(300, FailureMode.CONVEYOR_JAM, "CONV-01"),
            StopAsset("OP-1", "ROBOT-02"),
        ),
    ),
    "oscar": (
        3003,
        300,
        (
            SetSpeed("OP-1", "CNC-05", 1.1),
            SetCoolantBoost("OP-2", "CNC-05", 1.2),
            StopAsset("OP-3", "CNC-01"),
            StartAsset("OP-4", "CNC-01"),
        ),
    ),
    "papa": (
        5501,
        700,
        (
            _fault(60, FailureMode.COOLING_FAILURE, "CNC-03"),
            StopAsset("OP-1", "ROBOT-01"),
            StartAsset("OP-2", "ROBOT-01"),
            _fault(520, FailureMode.CONVEYOR_JAM, "CONV-01"),
        ),
    ),
    "quebec": (
        6602,
        600,
        (
            _fault(40, FailureMode.BEARING_WEAR, "CNC-05"),
            StopAsset("OP-1", "CNC-01"),
            StartAsset("OP-2", "CNC-01"),
            SetSpeed("OP-3", "CNC-02", 0.9),
            _fault(350, FailureMode.SENSOR_DROPOUT, "CONV-02", "CONV-02-SPEED"),
        ),
    ),
    "romeo": (
        7703,
        400,
        (
            StopAsset("OP-1", "CNC-04"),
            StartAsset("OP-2", "CNC-04"),
            _fault(330, FailureMode.CONVEYOR_JAM, "CONV-01"),
        ),
    ),
}
# The step of each operator command. A fault has its own.
COMMAND_STEPS = {
    ("echo", "OP-1"): 300,
    ("echo", "OP-2"): 345,
    ("golf", "OP-1"): 120,
    ("golf", "OP-2"): 200,
    ("hotel", "OP-1"): 150,
    ("india", "OP-1"): 100,
    ("india", "OP-2"): 300,
    ("juliet", "OP-1"): 200,
    ("juliet", "OP-2"): 290,
    ("kilo", "OP-1"): 90,
    ("kilo", "OP-2"): 170,
    ("kilo", "OP-3"): 200,
    ("lima", "OP-1"): 200,
    ("lima", "OP-2"): 430,
    ("mike", "OP-1"): 150,
    ("mike", "OP-3"): 215,
    ("mike", "OP-2"): 260,
    ("november", "OP-1"): 380,
    ("oscar", "OP-1"): 100,
    ("oscar", "OP-2"): 150,
    ("oscar", "OP-3"): 200,
    ("oscar", "OP-4"): 240,
    ("papa", "OP-1"): 250,
    ("papa", "OP-2"): 310,
    ("quebec", "OP-1"): 120,
    ("quebec", "OP-2"): 210,
    ("quebec", "OP-3"): 300,
    ("romeo", "OP-1"): 100,
    ("romeo", "OP-2"): 160,
}


async def _play(config: FactoryConfig, engine: AsyncEngine, name: str) -> str:
    seed, steps, inputs = RUNS[name]
    due = {
        int(i.at_s) if isinstance(i, FaultInjection) else COMMAND_STEPS[name, i.command_id]: i
        for i in inputs
    }
    session = SimulationSession(config, "nominal_baseline", seed=seed)
    store = PostgresRunStore(engine, SnapshotBuilder(config))
    await store.start_run(session.run, None)
    for step in range(1, steps + 1):
        item = due.get(step)
        if isinstance(item, FaultInjection):
            session.submit_fault(f"DEMO-{step}", item)
        elif item is not None:
            session.submit(item)
        record = session.step()
        await store.commit_step(session.run, record, session.floor())
    await store.end_run(RunEnd(session.run.run_id, "ENDED", "fixture"))
    return session.run.run_id


async def measure(items: list[dict[str, Any]], repeats: int) -> list[dict[str, Any]]:
    settings = ev.live_settings()
    if not settings.llm_configured:
        raise SystemExit("AI_MODE=llm with AI_BASE_URL and AI_MODEL is needed")
    needed = {item["run"] for item in items}
    slots = asyncio.Semaphore(accuracy.AT_ONCE)

    async def build(
        config: FactoryConfig, engine: AsyncEngine, driver: AsyncDriver
    ) -> dict[str, str]:
        runs = {name: await _play(config, engine, name) for name in RUNS if name in needed}
        await ai_fixture.project(config, engine, driver)
        return runs

    async def one(item: dict[str, Any], repeat: int) -> dict[str, Any]:
        *earlier, question = item.get("turns") or [item["question"]]
        request = ChatRequest(
            question=question,
            run_id=uuid.UUID(runs[item["run"]]),
            selected_asset_id=item.get("selected"),
        )
        for turn in earlier:
            before = request.model_copy(update={"question": turn})
            reply = await accuracy.ask_model(assistant, before, slots)
            request = request.model_copy(update={"session_id": reply.session_id})
        started = time.perf_counter()
        answer = await accuracy.ask_model(assistant, request, slots)
        return {
            "id": item["id"],
            "repeat": repeat,
            "seconds_with_waiting": round(time.perf_counter() - started, 2),
            "outcome": answer.outcome,
            "answer": answer.answer,
            "query": accuracy.queries(answer),
            "rows": accuracy.row_sets(answer),
            "notes": answer.notes,
            "earlier": earlier,
            "question": question,
            "truth": item["truth"],
            "must_have": item["must_have"],
            "accept": item["accept"],
        }

    async with accuracy.fixture(build) as (sources, runs):
        assistant = Assistant(settings, sources)
        try:
            return list(
                await asyncio.gather(*(one(item, r) for item in items for r in range(repeats)))
            )
        finally:
            await assistant.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--questions", type=Path, default=QUESTIONS)
    parser.add_argument("--ids", help="only these questions, separated by commas")
    args = parser.parse_args()
    logging.getLogger("neo4j").setLevel(logging.ERROR)
    items = yaml.safe_load(args.questions.read_text(encoding="utf-8"))["questions"]
    if args.ids:
        items = [item for item in items if item["id"] in args.ids.split(",")]
    answers = asyncio.run(measure(items, args.repeats))
    args.out.write_text(json.dumps(answers, indent=1, ensure_ascii=False), encoding="utf-8")
    failed = sum("The model couldn't be used" in " ".join(a["notes"]) for a in answers)
    print(f"{len(answers)} answers, {failed} of them without the model")


if __name__ == "__main__":
    main()
