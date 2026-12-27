"""How often a generated query finds the right rows, not just the right words.

Every question in the generated-query sections of `ai_questions.yaml` has `expected`: the rows
of the right answer, worked out from PostgreSQL and the configuration, never from the graph.
Each answer's evidence rows are graded with `cypher_accuracy.compare_parts`, which ignores
column names and order and allows extra columns.

Without `--live`, the scripted model plans each question's reference query: that checks the
expectations and the graph. With `--live`, the model in `deployment/.env` plans, as in
`ai_evaluation.py --live`. `generated_test` is the held-out set: tune nothing on its answers.

    uv run python ../eval/ai_accuracy.py [--live] [--cypher-only] [--repeats N] [--sections a,b]
        [--out path]
"""

import argparse
import asyncio
import json
import logging
import uuid
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import yaml
from neo4j import AsyncDriver, AsyncGraphDatabase
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import AsyncEngine

import ai_evaluation as ev
import ai_fixture
from cypher_accuracy import compare_parts
from factory.ai.assistant import Assistant
from factory.contract.models import ChatAnswer
from factory.contract.requests import ChatRequest
from factory.domain.config import FactoryConfig, load_config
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

# Stores the runs and projects them: name → run ID.
type Build = Callable[[FactoryConfig, AsyncEngine, AsyncDriver], Awaitable[dict[str, str]]]


def row_sets(answer: ChatAnswer) -> list[list[dict[str, Any]]]:
    """The rows of each generated query: several if the manager divided the question."""
    return [e.rows for e in answer.evidence if e.kind == "generated_cypher"]


def queries(answer: ChatAnswer) -> str | None:
    found = [e.query for e in answer.evidence if e.kind == "generated_cypher" and e.query]
    return " ; ".join(found) or None


def grade(item: dict[str, Any], answer: ChatAnswer) -> tuple[str, str]:
    """The class of an answer (a key of CLASSES) and why it isn't right."""
    notes = " ".join(answer.notes)
    if answer.mode != "LLM" or (
        answer.path != "generated_cypher" and "The model couldn't be used" in notes
    ):
        return ("refused" if "rejected" in notes else "router"), notes
    if answer.path != "generated_cypher":
        if "The model's plan was rejected" in notes or "The generated query was rejected" in notes:
            return "refused", notes
        values = {str(v) for row in item["expected"] for v in row}
        if answer.path == "template" and values and all(v in answer.answer for v in values):
            return "template_has_values", f"intent {answer.intent}"
        return "not_generated", f"path {answer.path}, intent {answer.intent}"
    why = compare_parts(item["expected"], row_sets(answer), bool(item.get("ordered")))
    return ("right", "") if why is None else ("wrong_rows", why)


async def ask_model(
    assistant: Assistant, request: ChatRequest, slots: asyncio.Semaphore
) -> ChatAnswer:
    for wait_s in (*THROTTLED_WAITS_S, None):
        async with slots:
            answer = await assistant.ask(request)
        # A throttled model isn't a wrong plan: ask again later, so the run measures the model.
        if wait_s is None or not any("HTTP 429" in note for note in answer.notes):
            break
        await asyncio.sleep(wait_s)
    return answer


async def ask(
    assistant: Assistant, item: dict[str, Any], runs: dict[str, str], slots: asyncio.Semaphore
) -> dict[str, Any]:
    request = ChatRequest(question=item["question"], run_id=uuid.UUID(runs[item["checkpoint"]]))
    answer = await ask_model(assistant, request, slots)
    kind, why = grade(item, answer)
    query = queries(answer)
    return {
        "id": item["id"],
        "category": item.get("category", ""),
        "class": kind,
        "why": why,
        "query": query,
        "notes": answer.notes,
    }


@asynccontextmanager
async def fixture(
    build: Build = ai_fixture.build,
) -> AsyncIterator[tuple[ai_fixture.StoredSources, dict[str, str]]]:
    """Build the independent evaluation data in the isolated test databases."""
    config = load_config()
    name = f"ai_accuracy_{uuid.uuid4().hex[:12]}"
    admin = create_engine(ev.POSTGRES)
    async with admin.connect() as db:
        db = await db.execution_options(isolation_level="AUTOCOMMIT")
        await db.execute(text(f"CREATE DATABASE {name}"))
    engine = create_engine(make_url(ev.POSTGRES).set(database=name))
    driver = AsyncGraphDatabase.driver(ev.NEO4J, auth=ev.NEO4J_AUTH)
    try:
        await migrate(engine)
        await ai_fixture.clear_graph(driver)
        runs = await build(config, engine, driver)
        sources = ai_fixture.StoredSources(config, engine, driver)
        yield sources, runs
    finally:
        await driver.close()
        await engine.dispose()
        async with admin.connect() as db:
            db = await db.execution_options(isolation_level="AUTOCOMMIT")
            await db.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
        await admin.dispose()


async def measure(
    sections: list[str], repeats: int, live: bool, *, cypher_only: bool = False
) -> list[dict[str, Any]]:
    data = yaml.safe_load((HERE / "ai_questions.yaml").read_text(encoding="utf-8"))
    items = [(section, item) for section in sections for item in data[section]]
    results: list[dict[str, Any]] = []
    async with fixture() as (sources, runs):
        if live:
            settings = ev.live_settings()
            if cypher_only:
                settings = settings.model_copy(
                    update={"allow_templates": False, "allow_generated_cypher": True}
                )
            if not settings.llm_configured:
                raise SystemExit("--live needs AI_MODE=llm with AI_BASE_URL and AI_MODEL")
            assistant = Assistant(settings, sources)
        else:
            plans = {
                i["question"]: (
                    {"query_spec": "Reference query", "cypher": i["cypher"]}
                    if cypher_only
                    else ev.full_plan({"kind": "generated_cypher", "cypher": i["cypher"]})
                )
                for _, i in items
            }
            assistant = ev.llm_assistant(
                sources.config,
                sources,
                ev.ScriptedModel(lambda q: plans[q]),
                allow_templates=not cypher_only,
            )
        slots = asyncio.Semaphore(AT_ONCE)
        try:
            for repeat in range(repeats):
                done = await asyncio.gather(*(ask(assistant, i, runs, slots) for _, i in items))
                for (section, _), result in zip(items, done, strict=True):
                    results.append({"repeat": repeat, "section": section, **result})
        finally:
            await assistant.close()
    return results


def report(
    results: list[dict[str, Any]],
    sections: list[str],
    repeats: int,
    live: bool,
    *,
    cypher_only: bool = False,
) -> str:
    who = f"`{ev.live_settings().model}`" if live else "the scripted reference queries"
    classes = (
        CLASSES
        if not cypher_only
        else {
            **CLASSES,
            "not_generated": "No query",
            "router": "Model unavailable",
        }
    )
    lines = [
        "# Generated queries: right rows",
        "",
        f"Planned by {who}, each question asked {repeats} time{'s' if repeats != 1 else ''}. "
        "Rewritten by `eval/ai_accuracy.py`.",
        *(["Templates and template fallback are disabled for this run."] if cypher_only else []),
        "",
        "| Section | " + " | ".join(classes.values()) + " |",
        "|---|" + "---|" * len(classes),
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
    parser.add_argument("--cypher-only", action="store_true", help="disable all templates")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--sections", default=",".join(SECTIONS))
    parser.add_argument("--out", type=Path)
    parser.add_argument("--json", type=Path, help="also write every answer's grade here")
    args = parser.parse_args()
    logging.getLogger("neo4j").setLevel(logging.ERROR)
    sections = args.sections.split(",")
    results = asyncio.run(measure(sections, args.repeats, args.live, cypher_only=args.cypher_only))
    default_report = "ai_cypher_only.md" if args.cypher_only else "ai_accuracy.md"
    out = args.out or HERE / "reports" / default_report
    out.write_text(
        report(results, sections, args.repeats, args.live, cypher_only=args.cypher_only),
        encoding="utf-8",
        newline="\n",
    )
    if args.json:
        args.json.write_text(json.dumps(results, indent=1), encoding="utf-8")
    for section in sections:
        rows = [r for r in results if r["section"] == section]
        print(f"{section}: {sum(r['class'] == 'right' for r in rows)} / {len(rows)} right")


if __name__ == "__main__":
    main()
