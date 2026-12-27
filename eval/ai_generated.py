"""Ask the 1500 questions of `ai_generated_questions.yaml`, each in the run that it names.

From backend/, with the isolated test databases running. The steps share one stored fixture, so
nothing else may use the test databases until `drop`: the tests clear the graph.

    uv run python ../eval/ai_generated.py build --work DIR        # 17 runs into both databases
    uv run python ../eval/ai_generated.py references --work DIR   # rows of the reference queries
    uv run python ../eval/ai_generated.py ask --work DIR [--ids a,b]   # the live model, resumable
    uv run python ../eval/ai_generated.py grade --work DIR
    uv run python ../eval/ai_generated.py drop --work DIR

`ask` uses the model and the settings of `deployment/.env`. It writes each answer at once, and a
second call asks only what is missing or what the model's endpoint failed on. With `--offline` no
model is asked: that shows which questions are settled before the model, into `offline.jsonl`.

`grade` decides only what needs no judgement, and leaves the rest to a judge (`to_judge.json`):

- the rows hold the reference's rows, columns and order: right
- a request to change something was refused, or an unclear machine was asked about: right
- everything else, also a question that has nothing to find: a judge, by the rubric of
  `ai_unseen.py`. The references often return more than the question needs, so rows that differ
  from them aren't a mistake yet.
"""

import argparse
import asyncio
import json
import logging
import time
import uuid
from collections import Counter
from pathlib import Path
from typing import Any

import yaml
from neo4j import AsyncGraphDatabase
from sqlalchemy import make_url, text

import ai_accuracy as accuracy
import ai_evaluation as ev
import ai_fixture
import ai_unseen
from cypher_accuracy import compare_parts
from factory.ai.assistant import Assistant
from factory.ai.cypher import run_generated, validate
from factory.contract.requests import ChatRequest
from factory.domain.config import load_config
from factory.persistence.engine import create_engine
from factory.persistence.migrate import migrate

QUESTIONS = Path(__file__).parent / "ai_generated_questions.yaml"
DATABASE = "ai_generated"
REFERENCE_ROWS = 500  # more than an answer shows, so that a cut-off list is noticed
REFERENCES_AT_ONCE = 6
MODEL_FAILED = "The model couldn't be used"


def load() -> dict[str, Any]:
    loaded: dict[str, Any] = yaml.load(
        QUESTIONS.read_text(encoding="utf-8"), Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    )
    return loaded


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, indent=1, ensure_ascii=False), encoding="utf-8")


def read_answers(work: Path, name: str = "answers") -> dict[str, dict[str, Any]]:
    """Question ID → its latest answer."""
    path = work / f"{name}.jsonl"
    if not path.exists():
        return {}
    lines = path.read_text(encoding="utf-8").splitlines()
    return {a["id"]: a for a in map(json.loads, lines)}


async def _admin(statement: str) -> None:
    admin = create_engine(ev.POSTGRES)
    async with admin.connect() as db:
        db = await db.execution_options(isolation_level="AUTOCOMMIT")
        await db.execute(text(statement))
    await admin.dispose()


def _connect() -> ai_fixture.StoredSources:
    engine = create_engine(make_url(ev.POSTGRES).set(database=DATABASE))
    driver = AsyncGraphDatabase.driver(ev.NEO4J, auth=ev.NEO4J_AUTH)
    return ai_fixture.StoredSources(load_config(), engine, driver)


async def _close(sources: ai_fixture.StoredSources) -> None:
    await sources.driver.close()
    await sources.engine.dispose()


async def build(work: Path) -> None:
    names = {item["test_run"] for item in load()["questions"]}
    await _admin(f"CREATE DATABASE {DATABASE}")
    sources = _connect()
    config, engine, driver = sources.config, sources.engine, sources.driver
    playing = True
    try:
        await migrate(engine)
        await ai_fixture.clear_graph(driver)

        async def store() -> dict[str, str]:
            nonlocal playing
            runs = {}
            try:
                # One after the other: a new run ends the one that is still active.
                for name in sorted(names):
                    play = ai_unseen._play if name in ai_unseen.RUNS else ai_fixture.play
                    runs[name] = await play(config, engine, name)
                    print(f"stored {name}", flush=True)
            finally:
                playing = False
            return runs

        async def project() -> None:
            while playing:
                await ai_fixture.project(config, engine, driver)
                await asyncio.sleep(0.2)
            await ai_fixture.project(config, engine, driver)

        runs, _ = await asyncio.gather(store(), project())
        write_json(work / "runs.json", runs)
    finally:
        await _close(sources)


async def references(work: Path) -> None:
    items = [i for i in load()["questions"] if "reference_query" in i]
    runs, slots = read_json(work / "runs.json"), asyncio.Semaphore(REFERENCES_AT_ONCE)
    sources = _connect()

    async def one(item: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        async with slots:
            try:
                query = validate(item["reference_query"], REFERENCE_ROWS)
                rows, _ = await run_generated(
                    sources.driver, query, runs[item["test_run"]], REFERENCE_ROWS
                )
            except Exception as error:  # reported per question
                return item["id"], {"error": f"{type(error).__name__}: {error}"}
            return item["id"], {"rows": rows}

    try:
        found = dict(await asyncio.gather(*(one(i) for i in items)))
    finally:
        await _close(sources)
    write_json(work / "references.json", found)
    kinds = Counter(
        (
            i["expected_behaviour"],
            "error"
            if "error" in found[i["id"]]
            else "rows"
            if found[i["id"]]["rows"]
            else "no rows",
        )
        for i in items
    )
    print(*(f"{k}: {n}" for k, n in sorted(kinds.items())), sep="\n")


def without_model(answer: dict[str, Any]) -> bool:
    """The endpoint failed on this question, or on an earlier one of its session."""
    return MODEL_FAILED in " ".join(answer["notes"] + answer["earlier_notes"])


async def ask(work: Path, ids: set[str] | None, offline: bool) -> None:
    settings = ev.live_settings()
    name = "offline" if offline else "answers"
    if offline:  # nothing listens there: only what is settled before the model gets an answer
        settings = settings.model_copy(update={"base_url": "http://127.0.0.1:9/v1"})
    if not settings.llm_configured:
        raise SystemExit("AI_MODE=llm with AI_BASE_URL and AI_MODEL is needed")
    runs, done = read_json(work / "runs.json"), read_answers(work, name)
    items = [
        i
        for i in load()["questions"]
        if (ids is None or i["id"] in ids) and (i["id"] not in done or without_model(done[i["id"]]))
    ]
    slots = asyncio.Semaphore(accuracy.AT_ONCE)
    sources = _connect()
    assistant = Assistant(settings, sources)
    started, finished = time.perf_counter(), 0

    async def one(item: dict[str, Any]) -> None:
        nonlocal finished
        request = ChatRequest(
            question=item["question"],
            run_id=uuid.UUID(runs[item["test_run"]]),
            selected_asset_id=item.get("selected_machine"),
        )
        earlier_notes: list[str] = []
        for turn in item.get("earlier_questions", []):
            before = request.model_copy(update={"question": turn})
            reply = await accuracy.ask_model(assistant, before, slots)
            earlier_notes += reply.notes
            request = request.model_copy(update={"session_id": reply.session_id})
        answer = await accuracy.ask_model(assistant, request, slots)
        record = {
            "id": item["id"],
            "outcome": answer.outcome,
            "path": answer.path,
            "answer": answer.answer,
            "query": accuracy.queries(answer),
            "rows": accuracy.row_sets(answer),
            "notes": answer.notes,
            "earlier_notes": earlier_notes,
        }
        with (work / f"{name}.jsonl").open("a", encoding="utf-8") as out:
            out.write(json.dumps(record, ensure_ascii=False) + "\n")
        finished += 1
        if finished % 50 == 0:
            seconds = time.perf_counter() - started
            print(f"{finished} / {len(items)} after {seconds:.0f} s", flush=True)

    try:
        await asyncio.gather(*(one(i) for i in items))
    finally:
        await assistant.close()
        await _close(sources)
    failed = [a["id"] for a in read_answers(work, name).values() if without_model(a)]
    print(f"{settings.model}: {finished} answers, {len(failed)} stored ones without the model")


def verdict(
    item: dict[str, Any], answer: dict[str, Any], reference: list[dict[str, Any]] | None
) -> tuple[str | None, str]:
    """`right` or None for a judge, and why."""
    behaviour, outcome = item["expected_behaviour"], answer["outcome"]
    if behaviour == "refuse" and outcome == "REFUSED":
        return "right", "refused"
    if behaviour == "ask_which_machine" and outcome == "CLARIFY":
        return "right", "asked which machine"
    if behaviour != "answer" or outcome != "ANSWERED" or not reference:
        return None, f"outcome {outcome}"
    if answer["path"] != "generated_cypher" or not answer["rows"]:
        return None, "no generated rows"
    expected = [list(row.values()) for row in reference]
    ordered = "ORDER BY" in item["reference_query"]
    why = compare_parts(expected, answer["rows"], ordered)
    return ("right", "the reference's rows") if why is None else (None, why)


def grade(work: Path) -> None:
    items, answers = load()["questions"], read_answers(work)
    found = read_json(work / "references.json")
    corrected_path = work / "corrected.json"  # reference rows that a check against SQL corrected
    corrected = read_json(corrected_path) if corrected_path.exists() else {}
    automatic, to_judge = {}, []
    for item in items:
        answer = answers.get(item["id"])
        if answer is None or without_model(answer):
            continue
        truth = corrected.get(item["id"], found.get(item["id"], {}))
        result, why = verdict(item, answer, truth.get("rows"))
        if result is not None:
            automatic[item["id"]] = {"grade": result, "why": why}
        else:
            to_judge.append({**item, "reference": truth, "compared": why, "given": answer})
    write_json(work / "automatic.json", automatic)
    write_json(work / "to_judge.json", to_judge)
    print(f"{len(automatic)} right without a judge, {len(to_judge)} for a judge")
    print(Counter(i["expected_behaviour"] for i in to_judge))


async def drop() -> None:
    sources = _connect()
    await ai_fixture.clear_graph(sources.driver)
    await _close(sources)
    await _admin(f"DROP DATABASE IF EXISTS {DATABASE} WITH (FORCE)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("step", choices=("build", "references", "ask", "grade", "drop"))
    parser.add_argument("--work", type=Path, required=True, help="where the results are kept")
    parser.add_argument("--ids", help="ask only these questions, separated by commas")
    parser.add_argument("--offline", action="store_true", help="ask without any model")
    args = parser.parse_args()
    logging.getLogger("neo4j").setLevel(logging.ERROR)
    args.work.mkdir(parents=True, exist_ok=True)
    match args.step:
        case "build":
            asyncio.run(build(args.work))
        case "references":
            asyncio.run(references(args.work))
        case "ask":
            asyncio.run(
                ask(args.work, set(args.ids.split(",")) if args.ids else None, args.offline)
            )
        case "grade":
            grade(args.work)
        case "drop":
            asyncio.run(drop())


if __name__ == "__main__":
    main()
