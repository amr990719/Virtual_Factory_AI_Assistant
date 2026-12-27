"""Evaluate graph-only generation on conversations, missing data and fresh questions.

From backend/, with the isolated test databases running:
    uv run python ../eval/ai_cypher_only.py --benchmark-repeats 2

The configured live model generates every query. This adds coverage checks to the exact-row
benchmark in ai_accuracy.py. Conversation questions keep their original wording and sessions.
Expected rows come from the frozen PostgreSQL fixture and the configuration. Fresh wording
reuses the established reference answers; novel questions have their own reference queries.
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
from sqlalchemy import text

import ai_accuracy as accuracy
import ai_evaluation as ev
import ai_fixture
from cypher_accuracy import compare, compare_parts
from factory.ai.assistant import Assistant
from factory.ai.cypher import run_generated, validate
from factory.contract.models import ChatAnswer
from factory.contract.requests import ChatRequest
from factory.domain.events import CLOSED_STATUSES
from factory.persistence.history import History

HERE = Path(__file__).parent


def load_questions() -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    original = yaml.safe_load((HERE / "ai_questions.yaml").read_text(encoding="utf-8"))
    graph_only = yaml.safe_load(
        (HERE / "ai_cypher_only_questions.yaml").read_text(encoding="utf-8")
    )
    assert set(graph_only["conversation"]) == {item["id"] for item in original["questions"]}
    conversation = [
        {**item, **graph_only["conversation"][item["id"]]} for item in original["questions"]
    ]
    benchmark = [
        {**item, "section": section} for section in accuracy.SECTIONS for item in original[section]
    ]
    reference = {item["id"]: item for item in benchmark}
    fresh = [
        {
            **reference[item["of"]],
            "id": "p-" + item["of"],
            "section": "paraphrase",
            "question": item["question"],
        }
        for item in graph_only["paraphrases"]
    ]
    fresh.extend({**item, "section": "novel"} for item in graph_only["novel"])
    fresh.extend({**item, "section": "expanded"} for item in graph_only["expanded"])
    return conversation, fresh, benchmark


async def fill_oracle(item: dict[str, Any], history: History, run_id: str) -> None:
    """Derive expected data and reference queries from PostgreSQL independently of Neo4j."""
    oracle = item.get("oracle")
    if oracle is None:
        return
    asset = item["assets"][0]
    run = await history.run(run_id)
    if oracle == "first_suspicion":
        events = await history.events(run_id, asset, event_types=["AlertRaised"])
        first = min(events.events, key=lambda e: (e.sequence, e.index))
        alert = first.payload["alert"]
        assert isinstance(alert, dict)
        sensor = alert["sensor_ids"][0]
        item["expected"] = [[first.simulated_time_s, alert["expected"], alert["readings"][sensor]]]
        item["reference_cypher"] = (
            f"MATCH (a:Alert {{run_id: $run_id, asset_id: '{asset}'}}) "
            "RETURN a.simulated_time AS when_s, a.expected AS predicted, "
            "CASE WHEN a.kind = 'RESIDUAL' THEN a.value + a.expected ELSE a.value END AS measured "
            "ORDER BY when_s LIMIT 1"
        )
    elif oracle == "event_timeline":
        window = item["plan"]["window_s"]
        events = await history.events(
            run_id,
            asset,
            from_s=max(0, run.simulated_time_s - window),
            to_s=run.simulated_time_s,
            limit=200,
        )
        chronological = sorted(events.events, key=lambda e: (e.sequence, e.index))
        item["expected"] = [
            [e.event_id, e.simulated_time_s, e.event_type, e.summary] for e in chronological
        ]
        item["ordered"] = True
        item["reference_cypher"] = (
            "MATCH (r:SimulationRun {run_id: $run_id})<-[:IN_RUN]-"
            f"(e:Event {{run_id: $run_id, asset_id: '{asset}'}}) "
            f"WHERE e.simulated_time > r.simulated_time - {window} "
            "RETURN e.event_id AS event, e.simulated_time AS when_s, e.event_type AS kind, "
            "e.summary AS summary ORDER BY e.sequence, e.event_index"
        )
    elif oracle == "repair_and_downtime":
        orders = await history.work_orders(run_id, asset)
        order = next(
            (w for w in orders if w.status not in CLOSED_STATUSES), orders[0] if orders else None
        )
        # Engineer IDs in the fixture are ENG-AHMED, ENG-OMAR and ENG-SARA. Use the actual
        # fixture configuration rather than interpreting the ID as a human name.
        snapshot = await history.snapshot(run_id)
        assert snapshot is not None
        names = {engineer.engineer_id: engineer.name for engineer in snapshot.engineers}
        item["expected"] = [
            [
                run.downtime_s[asset],
                order.work_order_id if order else None,
                str(order.status) if order else None,
                names.get(order.engineer_id or "") if order else None,
            ]
        ]
        item["reference_cypher"] = (
            "MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->"
            f"(m:Machine {{id: '{asset}'}}) "
            "OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m) "
            "OPTIONAL MATCH (w)-[:ASSIGNED_TO]->(e:Engineer) "
            "RETURN x.downtime_s AS downtime_s, w.work_order_id AS job, w.status AS status, "
            "e.name AS engineer ORDER BY CASE WHEN w.status IN ['COMPLETED','NO_FAULT_FOUND'] "
            "THEN 1 ELSE 0 END, w.created_at DESC LIMIT 1"
        )
    elif oracle in ("temperature_trend", "latest_temperature"):
        sensor = f"{asset}-TEMP"
        window = item["plan"].get("window_s", 300)
        series = await history.readings(
            run_id,
            sensor,
            "°C",
            from_s=max(0, run.simulated_time_s - window),
            to_s=run.simulated_time_s,
            max_points=50_000,
        )
        assert series.bucket_steps == 1
        if oracle == "latest_temperature":
            item["expected"] = [[sensor, series.points[-1].mean]]
            item["reference_cypher"] = (
                f"MATCH (v:SensorReading {{run_id: $run_id, sensor_id: '{sensor}'}}) "
                "RETURN v.sensor_id AS sensor, v.value AS reading ORDER BY v.sequence DESC LIMIT 1"
            )
        else:
            values = [p.mean for p in series.points if p.mean is not None]
            missing = len(series.points) - sum(p.samples for p in series.points)
            # A dropped signal is part of the requested trend. A measured trend needs its
            # extrema, which were also the facts checked by the original prose benchmark.
            item["expected"] = (
                [[sensor, missing]] if missing else [[sensor, min(values), max(values)]]
            )
            item["reference_cypher"] = (
                "MATCH (r:SimulationRun {run_id: $run_id})<-[:IN_RUN]-"
                f"(v:SensorReading {{run_id: $run_id, sensor_id: '{sensor}'}}) "
                f"WHERE v.simulated_time > r.simulated_time - {window} "
                "RETURN v.sensor_id AS sensor, min(v.value) AS minimum, max(v.value) AS maximum, "
                "count(v)-count(v.value) AS missing"
            )
    else:
        raise ValueError(f"Unknown oracle: {oracle}")


def coverage(item: dict[str, Any]) -> str:
    return next((key for key in ("missing", "ambiguous", "outside") if key in item), "answerable")


def grade(item: dict[str, Any], answer: ChatAnswer) -> tuple[str, str]:
    kind = coverage(item)
    if kind == "answerable":
        result, why = accuracy.grade(item, answer)
        if result == "wrong_rows":
            parts = accuracy.row_sets(answer)
            if any(
                compare_parts(expected, parts, False) is None
                for expected in item.get("alternatives", [])
            ):
                return "right", ""
        return result, why
    if answer.path == "generated_cypher":
        return "query_without_full_answer", item[kind]
    if answer.mode != "LLM" or any(
        "The model couldn't be used" in note or "The model's plan was rejected" in note
        for note in answer.notes
    ):
        return "unexpected", " ".join(answer.notes)
    if answer.outcome in ("UNSUPPORTED", "CLARIFY", "REFUSED"):
        return "declined", item[kind]
    return "unexpected", f"{answer.outcome}: {item[kind]}"


async def ask_conversation(
    assistant: Assistant,
    items: list[dict[str, Any]],
    runs: dict[str, str],
    slots: asyncio.Semaphore,
) -> list[dict[str, Any]]:
    session_id = None
    results = []
    for item in items:
        request = ChatRequest(
            question=item["question"],
            run_id=uuid.UUID(runs[item["checkpoint"]]),
            session_id=session_id,
            selected_asset_id=item.get("selected"),
        )
        answer = await accuracy.ask_model(assistant, request, slots)
        session_id = answer.session_id
        result, why = grade(item, answer)
        query = accuracy.queries(answer)
        results.append(
            {
                "id": item["id"],
                "question": item["question"],
                "coverage": coverage(item),
                "class": result,
                "why": why,
                "query": query,
                "outcome": answer.outcome,
                "notes": answer.notes,
            }
        )
    return results


async def check_references(
    sources: ai_fixture.StoredSources,
    runs: dict[str, str],
    conversation: list[dict[str, Any]],
    fresh: list[dict[str, Any]],
    benchmark: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Prove the data coverage before asking a model to generate queries."""
    for item in conversation:
        await fill_oracle(item, sources.history, runs[item["checkpoint"]])
    for item in fresh:
        if "oracle_sql" in item:
            async with sources.engine.connect() as db:
                result = await db.execute(
                    text(item["oracle_sql"]), {"run_id": runs[item["checkpoint"]]}
                )
                item["expected"] = [list(row) for row in result.all()]
    results = []
    items = [
        *[("conversation", item) for item in conversation if coverage(item) == "answerable"],
        *[(item["section"], item) for item in fresh],
        *[("benchmark", item) for item in benchmark],
    ]
    for section, item in items:
        query = item["reference_cypher"] if section == "conversation" else item["cypher"]
        rows, _ = await run_generated(sources.driver, validate(query), runs[item["checkpoint"]])
        reason = compare(item["expected"], rows, bool(item.get("ordered")))
        if reason:
            raise ValueError(f"Reference {item['id']}: {reason}")
        results.append({"section": section, "id": item["id"], "question": item["question"]})
    print(f"Verified reference queries: {dict(Counter(r['section'] for r in results))}", flush=True)
    return results


async def measure(
    benchmark_repeats: int,
    references_only: bool = False,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    conversation, fresh, benchmark = load_questions()
    settings = ev.live_settings().model_copy(
        update={"allow_templates": False, "allow_generated_cypher": True}
    )
    if not references_only and not settings.llm_configured:
        raise SystemExit("The evaluation needs AI_MODE=llm with AI_BASE_URL and AI_MODEL")
    async with accuracy.fixture() as (sources, runs):
        references = await check_references(sources, runs, conversation, fresh, benchmark)
        if references_only:
            return [], [], [], references
        assistant = Assistant(settings, sources)
        slots = asyncio.Semaphore(accuracy.AT_ONCE)
        try:
            benchmark_results: list[dict[str, Any]] = []
            for repeat in range(benchmark_repeats):
                answers = await asyncio.gather(
                    *(accuracy.ask(assistant, item, runs, slots) for item in benchmark)
                )
                benchmark_results.extend(
                    {"repeat": repeat, "section": item["section"], **answer}
                    for item, answer in zip(benchmark, answers, strict=True)
                )
                print(
                    f"Benchmark {repeat + 1}: {sum(a['class'] == 'right' for a in answers)} "
                    f"/ {len(answers)} right",
                    flush=True,
                )
            groups: dict[str, list[dict[str, Any]]] = {}
            for item in conversation:
                groups.setdefault(item.get("session", item["id"]), []).append(item)
            grouped_answers = await asyncio.gather(
                *(ask_conversation(assistant, group, runs, slots) for group in groups.values())
            )
            by_id = {row["id"]: row for group in grouped_answers for row in group}
            conversation_results = [by_id[item["id"]] for item in conversation]
            print(
                f"Conversation: {dict(Counter(r['class'] for r in conversation_results))}",
                flush=True,
            )
            answers = await asyncio.gather(
                *(accuracy.ask(assistant, item, runs, slots) for item in fresh)
            )
            fresh_results = [
                {"section": item["section"], "question": item["question"], **answer}
                for item, answer in zip(fresh, answers, strict=True)
            ]
            print(f"Fresh: {dict(Counter(r['class'] for r in fresh_results))}", flush=True)
            return conversation_results, fresh_results, benchmark_results, references
        finally:
            await assistant.close()


def report(conversation: list[dict[str, Any]], fresh: list[dict[str, Any]]) -> str:
    lines = [
        "# Cypher-only coverage and generalization",
        "",
        f"Live model `{ev.live_settings().model}`, templates disabled. "
        "Generated by `eval/ai_cypher_only.py`.",
        "",
        "The existing conversational questions retain their wording, selected assets and sessions. "
        "The oracle checks the requested facts in the returned rows. Template intent, prose and "
        "incidental details are excluded from this score. Ambiguous and unanswerable questions "
        "are reported separately. A declined question with insufficient data is appropriate; "
        "a generated query on such a question cannot establish the complete answer.",
        "",
        "| Question group | Total | Correct rows | Declined | Query without full answer "
        "| Other misses |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for label, rows in [
        *[
            (kind, [r for r in conversation if r["coverage"] == kind])
            for kind in ("answerable", "missing", "ambiguous", "outside")
        ],
        *[
            (kind, [r for r in fresh if r["section"] == kind])
            for kind in ("paraphrase", "novel", "expanded")
        ],
    ]:
        counts = Counter(r["class"] for r in rows)
        right, declined, partial = (
            counts[k] for k in ("right", "declined", "query_without_full_answer")
        )
        lines.append(
            f"| {label} | {len(rows)} | {right} | {declined} | {partial} | "
            f"{len(rows) - right - declined - partial} |"
        )
    lines.extend(
        [
            "",
            "## Original conversational questions",
            "",
            "| ID | Natural-language question | Coverage | Result |",
            "|---|---|---|---|",
        ]
    )
    for r in conversation:
        lines.append(f"| `{r['id']}` | {r['question']} | {r['coverage']} | {r['class']} |")
    lines.extend(
        [
            "",
            "## Fresh questions",
            "",
            "| ID | Natural-language question | Result |",
            "|---|---|---|",
        ]
    )
    for r in fresh:
        lines.append(f"| `{r['id']}` | {r['question']} | {r['class']} |")
    lines.extend(["", "## Misses and incomplete answers", ""])
    for r in [*conversation, *fresh]:
        if r["class"] not in ("right", "declined"):
            query = f" Query: `{r['query']}`" if r["query"] else ""
            lines.append(f"- `{r['id']}` {r['class']}: {r['why']}.{query}")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--benchmark-repeats", type=int, default=0)
    parser.add_argument("--json", type=Path)
    parser.add_argument(
        "--references-only", action="store_true", help="verify graph facts without a model"
    )
    parser.add_argument("--report-prefix", default="ai_cypher_only")
    args = parser.parse_args()
    logging.getLogger("neo4j").setLevel(logging.ERROR)
    conversation, fresh, benchmark, references = asyncio.run(
        measure(args.benchmark_repeats, args.references_only)
    )
    counts = Counter(r["section"] for r in references)
    lines = [
        "# Knowledge graph data coverage",
        "",
        "Every reference query passed validation and returned the expected "
        "PostgreSQL/configuration rows.",
        "",
        "| Question group | Verified questions |",
        "|---|---:|",
        *[f"| {section} | {count} / {count} |" for section, count in counts.items()],
        "",
        f"Total verified references: **{len(references)}**.",
        "",
        "## Covered questions",
        "",
        "| Group | ID | Question |",
        "|---|---|---|",
        *[f"| {r['section']} | `{r['id']}` | {r['question']} |" for r in references],
    ]
    (HERE / "reports" / f"{args.report_prefix}_references.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8", newline="\n"
    )
    if conversation:
        (HERE / "reports" / f"{args.report_prefix}_coverage.md").write_text(
            report(conversation, fresh), encoding="utf-8", newline="\n"
        )
    if benchmark:
        (HERE / "reports" / f"{args.report_prefix}.md").write_text(
            accuracy.report(
                benchmark, list(accuracy.SECTIONS), args.benchmark_repeats, True, cypher_only=True
            ),
            encoding="utf-8",
            newline="\n",
        )
    if args.json:
        args.json.write_text(
            json.dumps(
                {"conversation": conversation, "fresh": fresh, "benchmark": benchmark}, indent=2
            ),
            encoding="utf-8",
        )


if __name__ == "__main__":
    main()
