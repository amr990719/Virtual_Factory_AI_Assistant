"""How often a generated query finds the right rows, not just the right words.

Every question in the generated-query sections of `ai_questions.yaml` has `expected`: the rows
of the right answer, worked out from PostgreSQL and the configuration, never from the graph.
Each answer's evidence rows are graded with `cypher_accuracy.compare`, which ignores column
names and order and allows extra columns.

Without `--live`, the scripted model plans each question's reference query: that checks the
expectations and the graph. With `--live`, the model in `deployment/.env` plans, as in
`ai_evaluation.py --live`. `generated_test` is the held-out set: tune nothing on its answers.

    uv run python ../eval/ai_accuracy.py [--live] [--repeats N] [--sections a,b] [--out path]
"""

import argparse
import asyncio
import json
import logging
import uuid
from collections import Counter
from pathlib import Path
from typing import Any

import yaml
from neo4j import AsyncGraphDatabase
from sqlalchemy import make_url, text

import ai_evaluation as ev
import ai_fixture
from cypher_accuracy import compare
from factory.ai.assistant import Assistant
from factory.contract.models import ChatAnswer
from factory.contract.requests import ChatRequest
from factory.domain.config import load_config
from factory.persistence.engine import create_engine
from factory.persistence.migrate import migrate

HERE = Path(__file__).parent
SECTIONS = ("generated", "generated_unseen", "generated_dev", "generated_test")
# More requests at once make Bedrock answer HTTP 429, and the router would answer instead.
AT_ONCE = 4
# Bedrock also limits tokens per minute: a throttled question waits, then is asked again.
THROTTLED_WAITS_S = (20, 40, 60)
CLASSES = {
    "right": "Right rows",
    "wrong_rows": "A query ran, wrong rows",
    "refused": "Every query refused",
    "not_generated": "A template or no plan",
    "template_has_values": "A template, its answer holding the expected values",
    "router": "The model failed, the router answered",
}


def grade(item: dict[str, Any], answer: ChatAnswer) -> tuple[str, str]:
    """The class of an answer (a key of CLASSES) and why it isn't right."""
    notes = " ".join(answer.notes)
    if answer.mode != "LLM":
        return ("refused" if "rejected" in notes else "router"), notes
    if answer.path != "generated_cypher":
        values = {str(v) for row in item["expected"] for v in row}
        if answer.path == "template" and values and all(v in answer.answer for v in values):
            return "template_has_values", f"intent {answer.intent}"
        return "not_generated", f"path {answer.path}, intent {answer.intent}"
    rows = next(e.rows for e in answer.evidence if e.kind == "generated_cypher")
    why = compare(item["expected"], rows, bool(item.get("ordered")))
    return ("right", "") if why is None else ("wrong_rows", why)


async def ask(
    assistant: Assistant, item: dict[str, Any], runs: dict[str, str], slots: asyncio.Semaphore
) -> dict[str, Any]:
    request = ChatRequest(question=item["question"], run_id=uuid.UUID(runs[item["checkpoint"]]))
    for wait_s in (*THROTTLED_WAITS_S, None):
        async with slots:
            answer = await assistant.ask(request)
        # A throttled model isn't a wrong plan: ask again later, so the run measures the model.
        if wait_s is None or not any("HTTP 429" in note for note in answer.notes):
            break
        await asyncio.sleep(wait_s)
    kind, why = grade(item, answer)
    query = next((e.query for e in answer.evidence if e.kind == "generated_cypher"), None)
    return {
        "id": item["id"],
        "category": item.get("category", ""),
        "class": kind,
        "why": why,
        "query": query,
        "notes": answer.notes,
    }


async def measure(sections: list[str], repeats: int, live: bool) -> list[dict[str, Any]]:
    data = yaml.safe_load((HERE / "ai_questions.yaml").read_text(encoding="utf-8"))
    items = [(section, item) for section in sections for item in data[section]]
    config = load_config()
    name = f"ai_accuracy_{uuid.uuid4().hex[:12]}"
    admin = create_engine(ev.POSTGRES)
    async with admin.connect() as db:
        db = await db.execution_options(isolation_level="AUTOCOMMIT")
        await db.execute(text(f"CREATE DATABASE {name}"))
    engine = create_engine(make_url(ev.POSTGRES).set(database=name))
    driver = AsyncGraphDatabase.driver(ev.NEO4J, auth=ev.NEO4J_AUTH)
    results: list[dict[str, Any]] = []
    try:
        await migrate(engine)
        await driver.execute_query("MATCH (n) DETACH DELETE n", database_="neo4j")
        runs = await ai_fixture.build(config, engine, driver)
        sources = ai_fixture.StoredSources(config, engine, driver)
        if live:
            settings = ev.live_settings()
            if not settings.llm_configured:
                raise SystemExit("--live needs AI_MODE=llm with AI_BASE_URL and AI_MODEL")
            assistant = Assistant(settings, sources)
        else:
            plans = {
                i["question"]: ev.full_plan({"kind": "generated_cypher", "cypher": i["cypher"]})
                for _, i in items
            }
            assistant = ev.llm_assistant(config, sources, ev.ScriptedModel(lambda q: plans[q]))
        slots = asyncio.Semaphore(AT_ONCE)
        try:
            for repeat in range(repeats):
                done = await asyncio.gather(*(ask(assistant, i, runs, slots) for _, i in items))
                for (section, _), result in zip(items, done, strict=True):
                    results.append({"repeat": repeat, "section": section, **result})
        finally:
            await assistant.close()
    finally:
        await driver.close()
        await engine.dispose()
        async with admin.connect() as db:
            db = await db.execution_options(isolation_level="AUTOCOMMIT")
            await db.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
        await admin.dispose()
    return results


def report(results: list[dict[str, Any]], sections: list[str], repeats: int, live: bool) -> str:
    who = f"`{ev.live_settings().model}`" if live else "the scripted reference queries"
    lines = [
        "# Generated queries: right rows",
        "",
        f"Planned by {who}, each question asked {repeats} time{'s' if repeats != 1 else ''}. "
        "Rewritten by `eval/ai_accuracy.py`.",
        "",
        "| Section | " + " | ".join(CLASSES.values()) + " |",
        "|---|" + "---|" * len(CLASSES),
    ]
    for section in sections:
        rows = [r for r in results if r["section"] == section]
        counts = Counter(r["class"] for r in rows)
        cells = [f"{counts[k]} / {len(rows)}" if k == "right" else str(counts[k]) for k in CLASSES]
        lines.append(f"| `{section}` | " + " | ".join(cells) + " |")
    misses = [r for r in results if r["class"] != "right"]
    lines += ["", "## Misses", ""] + (["None."] if not misses else [])
    for r in misses:
        query = f" Query: `{r['query']}`" if r["query"] else ""
        lines.append(
            f"- [{r['repeat']}] `{r['section']}/{r['id']}` {r['class']}: {r['why']}{query}"
        )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--live", action="store_true", help="the model in deployment/.env plans")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--sections", default=",".join(SECTIONS))
    parser.add_argument("--out", type=Path, default=HERE / "reports" / "ai_accuracy.md")
    parser.add_argument("--json", type=Path, help="also write every answer's grade here")
    args = parser.parse_args()
    logging.getLogger("neo4j").setLevel(logging.ERROR)
    sections = args.sections.split(",")
    results = asyncio.run(measure(sections, args.repeats, args.live))
    args.out.write_text(
        report(results, sections, args.repeats, args.live), encoding="utf-8", newline="\n"
    )
    if args.json:
        args.json.write_text(json.dumps(results, indent=1), encoding="utf-8")
    for section in sections:
        rows = [r for r in results if r["section"] == section]
        print(f"{section}: {sum(r['class'] == 'right' for r in rows)} / {len(rows)} right")


if __name__ == "__main__":
    main()
