"""The assistant on the frozen fixture, in a real PostgreSQL and a real Neo4j.

Expected values come from the stored rows, not from the assistant. The scripted providers sit
behind the real HTTP client: no real model is used here.
"""

import asyncio
import json
import re
import time
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from neo4j import AsyncDriver
from sqlalchemy.ext.asyncio import AsyncEngine

import ai_fixture
from ai_evaluation import PLANTED, ScriptedModel, fingerprint, llm_assistant, plant_event
from factory.ai.assistant import DEMO_LABEL, GENERATED_LABEL, Assistant
from factory.ai.cypher import ROW_CAP, Rejected, run_generated, validate
from factory.ai.llm import RETRY, graph_values
from factory.ai.settings import AiSettings
from factory.contract import models as m
from factory.contract.requests import ChatRequest
from factory.domain.config import FactoryConfig
from factory.domain.enums import AssetType
from factory.persistence import tables as t
from support.databases import (
    POSTGRES,
    database_url,
    engine_for,
    execute,
    graph_driver,
    in_loop,
    rows,
    scalar,
)
from test_ai_prompt import described_properties

pytestmark = [pytest.mark.integration, pytest.mark.xdist_group("neo4j")]


@pytest.fixture(scope="module")
def stored(config: FactoryConfig, migrated_template: str) -> Iterator[tuple[str, dict[str, str]]]:
    """The fixture's database URL and checkpoint → run ID. Built once: it takes seconds."""
    name = f"ai_{uuid.uuid4().hex}"
    url = database_url(name)

    async def build() -> dict[str, str]:
        await execute(POSTGRES, f"CREATE DATABASE {name} TEMPLATE {migrated_template}")
        async with engine_for(url) as engine, graph_driver() as driver:
            await driver.execute_query("MATCH (n) DETACH DELETE n", database_="neo4j")
            runs = await ai_fixture.build(config, engine, driver)
            await plant_event(engine, runs["stopped"])
            return runs

    runs = asyncio.run(build())
    yield url, runs
    asyncio.run(execute(POSTGRES, f"DROP DATABASE {name} WITH (FORCE)"))


@asynccontextmanager
async def opened(
    config: FactoryConfig, url: str
) -> AsyncIterator[tuple[ai_fixture.StoredSources, AsyncEngine, AsyncDriver]]:
    async with engine_for(url) as engine, graph_driver() as driver:
        yield ai_fixture.StoredSources(config, engine, driver), engine, driver


def demo(sources: Any) -> Assistant:
    return Assistant(AiSettings(mode="demo"), sources)


async def ask(assistant: Assistant, question: str, run_id: str, **fields: Any) -> m.ChatAnswer:
    return await assistant.ask(ChatRequest(question=question, run_id=run_id, **fields))


async def first_alert(engine: AsyncEngine, run_id: str, severity: str) -> dict[str, Any]:
    alert: dict[str, Any] = await scalar(
        engine,
        "SELECT payload->'alert' FROM events WHERE run_id = :run AND event_type = 'AlertRaised' "
        "AND asset_id = 'CNC-01' AND payload->'alert'->>'severity' = :severity "
        "ORDER BY sequence, index LIMIT 1",
        run=run_id,
        severity=severity,
    )
    return alert


@in_loop
async def test_why_a_machine_stopped_is_answered_from_the_stored_rule_evaluations(
    config: FactoryConfig, stored: tuple[str, dict[str, str]]
) -> None:
    url, runs = stored
    async with opened(config, url) as (sources, engine, _):
        run = runs["stopped"]
        answer = await ask(demo(sources), "Why was CNC-01 stopped?", run)
        critical = await first_alert(engine, run, "CRITICAL")
        last = await scalar(engine, "SELECT last_sequence FROM runs WHERE run_id = :r", r=run)
    assert (answer.mode, answer.path, answer.outcome) == ("DEMO", "template", "ANSWERED")
    assert answer.intent == "EXPLAIN_STOP" and answer.asset_ids == ["CNC-01"]
    assert f"{critical['value']:.1f}" in answer.answer
    assert f"{critical['threshold']:g}" in answer.answer
    assert critical["alert_id"] in answer.answer
    assert f"Run {run}" in answer.answer and answer.as_of_sequence == last
    assert answer.evidence and all(e.as_of_sequence is not None for e in answer.evidence)
    assert all(e.as_of_sequence <= last for e in answer.evidence if e.as_of_sequence)
    assert any("StopAsset" in str(e.rows) for e in answer.evidence)
    assert answer.simulator_only == []  # the twin's own stop, not an injected fault


@in_loop
async def test_the_first_suspicion_names_the_expected_and_measured_values(
    config: FactoryConfig, stored: tuple[str, dict[str, str]]
) -> None:
    url, runs = stored
    async with opened(config, url) as (sources, engine, _):
        answer = await ask(
            demo(sources),
            "When did the twin first suspect a problem with CNC-01, and what were the "
            "expected and actual temperatures?",
            runs["early"],
        )
        advisory = await first_alert(engine, runs["early"], "ADVISORY")
    measured = advisory["readings"][advisory["sensor_ids"][0]]
    assert advisory["basis"] == "INFERRED"
    assert f"{advisory['raised_at']:g} s" in answer.answer
    assert f"{advisory['expected']:.1f}" in answer.answer
    assert f"{measured:.1f}" in answer.answer
    assert any(f"{advisory['expected']:.1f}" in line for line in answer.inferred)


@in_loop
async def test_follow_ups_use_the_session_and_ambiguity_is_clarified(
    config: FactoryConfig, stored: tuple[str, dict[str, str]]
) -> None:
    url, runs = stored
    run = runs["stopped"]
    async with opened(config, url) as (sources, _, _):
        assistant = demo(sources)
        first = await ask(assistant, "Why was CNC-01 stopped?", run)
        follow = await ask(
            assistant, "Who is responsible for it?", run, session_id=first.session_id
        )
        fresh = await ask(assistant, "Who is responsible for it?", run)
        vague = await ask(assistant, "Is the CNC ok?", run)
        selected = await ask(
            assistant, "Who is responsible for this machine?", run, selected_asset_id="ROBOT-02"
        )
        unknown = await ask(
            assistant, "Who is responsible for this machine?", run, selected_asset_id="CNC-99"
        )
        two = await ask(assistant, "Where are CNC-01 and CNC-02?", run)
        which = await ask(assistant, "Why was it stopped?", run, session_id=two.session_id)
    assert (follow.intent, follow.asset_ids, follow.outcome) == ("LOCATION", ["CNC-01"], "ANSWERED")
    assert "Ahmed" in follow.answer
    assert fresh.outcome == "CLARIFY" and fresh.evidence == []
    assert vague.outcome == "CLARIFY" and "CNC-01" in vague.answer and "CNC-05" in vague.answer
    assert selected.asset_ids == ["ROBOT-02"] and "Sara" in selected.answer
    assert unknown.outcome == "CLARIFY" and any("CNC-99" in n for n in unknown.notes)
    assert two.asset_ids == ["CNC-01", "CNC-02"]
    assert which.outcome == "CLARIFY" and "CNC-01, CNC-02" in which.answer


@in_loop
async def test_a_clarification_and_a_bare_asset_continue_the_question(
    config: FactoryConfig, stored: tuple[str, dict[str, str]]
) -> None:
    url, runs = stored
    async with opened(config, url) as (sources, _, _):
        assistant = demo(sources)
        run = runs["stopped"]
        vague = await ask(assistant, "Why was it stopped?", run)
        named = await ask(assistant, "CNC-01", run, session_id=vague.session_id)
        other = await ask(assistant, "And CNC-02?", run, session_id=vague.session_id)
        again = await ask(assistant, "Who is responsible for it?", run, session_id=vague.session_id)
    assert vague.outcome == "CLARIFY"
    assert (named.intent, named.asset_ids) == ("EXPLAIN_STOP", ["CNC-01"])
    assert (other.intent, other.asset_ids) == ("EXPLAIN_STOP", ["CNC-02"])
    assert "hasn't been stopped" in other.answer
    assert (again.intent, again.asset_ids) == ("LOCATION", ["CNC-02"])


@in_loop
async def test_a_clarified_question_keeps_its_period_and_unclear_names_are_asked_about(
    config: FactoryConfig, stored: tuple[str, dict[str, str]]
) -> None:
    url, runs = stored
    async with opened(config, url) as (sources, _, _):
        assistant = demo(sources)
        run = runs["restarted"]
        vague = await ask(assistant, "What happened to the CNC in the last 2 minutes?", run)
        named = await ask(assistant, "CNC-01", run, session_id=vague.session_id)
        later = await ask(assistant, "And CNC-02?", run, session_id=vague.session_id)
        seventh = await ask(
            assistant, "Why was machine 7 stopped?", run, selected_asset_id="CNC-01"
        )
    assert vague.outcome == "CLARIFY"
    assert "between 481 s and 601 s" in named.answer
    assert "between 301 s and 601 s" in later.answer
    assert seventh.outcome == "CLARIFY" and '"machine 7"' in seventh.answer


@in_loop
async def test_a_status_question_about_a_period_says_that_it_shows_the_latest_step(
    config: FactoryConfig, stored: tuple[str, dict[str, str]]
) -> None:
    url, runs = stored
    async with opened(config, url) as (sources, _, _):
        assistant = demo(sources)
        past = [
            await ask(assistant, question, runs["restarted"])
            for question in (
                "Which machines were down in the last 10 minutes?",
                "Was CNC-01 down before 300 seconds?",
            )
        ]
        now = await ask(assistant, "Which machines have problems?", runs["restarted"])
    assert all(any("at the latest step, not over a period" in n for n in a.notes) for a in past)
    assert not any("period" in n for n in now.notes)


@in_loop
async def test_downtime_is_counted_to_the_end_when_the_last_snapshot_is_older(
    config: FactoryConfig, stored: tuple[str, dict[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    url, runs = stored
    async with opened(config, url) as (sources, _, _):
        latest = await sources.history.snapshot(runs["stopped"])
        assert latest is not None
        machines = [
            x.model_copy(update={"downtime_s": x.downtime_s - 9}) if x.asset_id == "CNC-01" else x
            for x in latest.machines
        ]
        older = latest.model_copy(
            update={
                "sequence": latest.sequence - 9,
                "simulated_time_s": latest.simulated_time_s - 9,
                "machines": machines,
            }
        )

        async def snapshot(*_: object) -> m.Snapshot:
            return older

        monkeypatch.setattr(sources.history, "snapshot", snapshot)
        answer = await ask(demo(sources), "How long has CNC-01 been down?", runs["stopped"])
    assert "since 311 s: 90.0 s as of 401 s" in answer.answer


@in_loop
async def test_unknown_too_many_and_plural_assets(
    config: FactoryConfig, stored: tuple[str, dict[str, str]]
) -> None:
    url, runs = stored
    async with opened(config, url) as (sources, _, _):
        assistant = demo(sources)
        run = runs["stopped"]
        first = await ask(assistant, "Where is CNC-01?", run)
        missing = await ask(
            assistant, "Where is CNC-09?", run,
            session_id=first.session_id, selected_asset_id="CNC-01",
        )  # fmt: skip
        partly = await ask(assistant, "Where are CNC-02 and CNC-12?", run)
        many = await ask(assistant, f"Where are {', '.join(assistant.assets)}?", run)
        robots = await ask(assistant, "Are all robots ok?", run)
        orders = await ask(assistant, "Are there any open work orders?", run)
        six = await ask(assistant, f"Status of {', '.join(assistant.assets[:6])}?", run)
    assert missing.outcome == "UNSUPPORTED" and "There is no CNC-09" in missing.answer
    assert "CNC-05" in missing.answer and "Machining" not in missing.answer
    assert partly.asset_ids == ["CNC-02"] and any("no CNC-12" in n for n in partly.notes)
    assert len(many.asset_ids) == 3 and any("CONV-02" in n and "left out" in n for n in many.notes)
    assert len(six.asset_ids) == 5 and any("CONV-01 left out" in n for n in six.notes)
    assert robots.asset_ids == ["ROBOT-01", "ROBOT-02", "ROBOT-03"]
    assert orders.outcome == "ANSWERED" and "WO-0001 for CNC-01" in orders.answer


@in_loop
async def test_stops_are_explained_by_what_the_alert_measured_and_why_the_twin_acted(
    config: FactoryConfig, stored: tuple[str, dict[str, str]]
) -> None:
    url, runs = stored
    async with opened(config, url) as (sources, _, _):
        jam = await ask(demo(sources), "Why was CONV-01 stopped?", runs["jammed"])
        worn = await ask(demo(sources), "Why was CNC-03 stopped?", runs["worn"])
        operated = await ask(demo(sources), "Why was CNC-02 stopped?", runs["operated"])
    assert "times what the twin expects" in jam.answer and "measured 3.0" not in jam.answer
    assert any("stops a machine at a CRITICAL alert" in line for line in jam.inferred)
    assert "planned stop to repair BEARING_WEAR" in worn.answer
    assert any("the alert alone doesn't stop the machine" in line for line in worn.inferred)
    assert not any("CRITICAL" in line for line in worn.inferred)
    # OP-1 stopped it before, OP-4 came when OP-3 had already stopped it.
    assert "stopped by an operator command at 80 s" in operated.answer
    assert "OP-4 at 90 s" in operated.answer and "1 time before" in operated.answer


@in_loop
async def test_a_lost_signal_is_not_called_a_measured_value(
    config: FactoryConfig, stored: tuple[str, dict[str, str]]
) -> None:
    url, runs = stored
    run = runs["silent"]
    async with opened(config, url) as (sources, _, _):
        trend = await ask(demo(sources), "Temperature trend of CNC-02?", run)
        sensors = await ask(demo(sources), "Which sensors are abnormal?", run)
        events = await ask(demo(sources), "What happened to CNC-02?", run)
        status = await ask(demo(sources), "How is CNC-02 doing?", run)
    assert "NO SIGNAL from about" in trend.answer and "samples are missing" in trend.answer
    assert "its signal is lost" in sensors.answer
    assert any("no valid reading for" in line for line in sensors.observed)
    assert any("the sensor stopped sending" in line for line in events.observed)
    for answer in (sensors, events, status):
        assert not any("over a limit" in line or "no value" in line for line in answer.observed)


@in_loop
async def test_quiet_assets_limits_and_other_periods(
    config: FactoryConfig, stored: tuple[str, dict[str, str]]
) -> None:
    url, runs = stored
    async with opened(config, url) as (sources, _, _):
        quiet = await ask(
            demo(sources), "What are the temperature thresholds for CNC-02?", runs["stopped"]
        )
        period = await ask(
            demo(sources), "What happened to CNC-01 between 90 and 150 seconds?", runs["stopped"]
        )
    limit = next(r for r in config.twin.limits[AssetType.CNC] if r.kind == "temperature")
    assert "no active alerts on CNC-02" in quiet.answer  # CNC-01 has three
    assert f"warning {limit.warning:.1f} °C, critical {limit.critical:.1f} °C" in quiet.answer
    assert any(e.source == "configuration" for e in quiet.evidence)
    assert "98 s" in period.answer and any("only look back" in n for n in period.notes)


@in_loop
async def test_an_injected_fault_is_marked_as_known_to_the_simulator_only(
    config: FactoryConfig, stored: tuple[str, dict[str, str]]
) -> None:
    url, runs = stored
    async with opened(config, url) as (sources, _, _):
        answer = await ask(demo(sources), "What happened to CNC-03?", runs["operated"])
        operator = await ask(demo(sources), "What happened to CNC-02?", runs["operated"])
    (line,) = answer.simulator_only
    assert "COOLING_FAILURE" in line and "50 s" in line and "isn't told" in line
    assert not any("COOLING_FAILURE" in x for x in [answer.answer, *answer.observed])
    assert operator.simulator_only == []
    assert sum("an operator's command" in x for x in operator.observed) == 4


@in_loop
async def test_a_run_whose_telemetry_was_removed_says_so(
    config: FactoryConfig, stored: tuple[str, dict[str, str]]
) -> None:
    url, _ = stored
    async with opened(config, url) as (sources, engine, _):
        run = await ai_fixture.play(config, engine, "early")
        async with engine.begin() as db:
            for table in (t.readings, t.snapshots):
                await db.execute(table.delete().where(table.c.run_id == run))
        status = await ask(demo(sources), "Which machines have problems?", run)
        trend = await ask(demo(sources), "Temperature trend of CNC-01?", run)
        events = await ask(demo(sources), "What happened to CNC-01?", run)
    assert status.outcome == "UNAVAILABLE" and "no longer kept" in status.answer
    assert "old readings are removed" in trend.answer
    assert "98 s" in events.answer


@in_loop
async def test_a_graph_behind_or_away_is_said_and_answers_fall_back(
    config: FactoryConfig, stored: tuple[str, dict[str, str]]
) -> None:
    url, runs = stored
    run = runs["stopped"]
    behind = m.ProjectionStatus(
        available=True,
        run_id=run,
        projected_sequence=300,
        lag_steps=101,
        lag_wall_s=2.0,
        pending_changes=40,
        updated_at_utc=None,
        error=None,
    )
    away = behind.model_copy(update={"available": False, "error": "connection refused"})
    async with opened(config, url) as (sources, _, _):
        assistant = demo(sources)
        complete = await ask(assistant, "Which downstream assets depend on CONV-01?", run)
        sources.status = behind
        stale = await ask(assistant, "Which downstream assets depend on CONV-01?", run)
        sources.status = away
        reads = sources.graph_reads
        location = await ask(assistant, "Where is CNC-01, and who is responsible for it?", run)
        downstream = await ask(assistant, "Which downstream assets depend on CONV-01?", run)
        reads_while_away = sources.graph_reads - reads
    graph = [e for e in complete.evidence if e.source == "neo4j"]
    assert graph and graph[0].as_of_sequence == 401 and not complete.notes
    assert any("101 steps behind" in n and "step 300" in n for n in stale.notes)
    assert [e.as_of_sequence for e in stale.evidence if e.source == "neo4j"] == [300]
    for answer in (location, downstream):
        assert answer.outcome == "ANSWERED"
        assert any("unavailable" in n and "connection refused" in n for n in answer.notes)
        assert {e.source for e in answer.evidence} <= {"configuration", "postgresql", "live_state"}
    assert "Ahmed" in location.answer
    assert all(a in downstream.answer for a in ("ROBOT-01", "ROBOT-03", "CONV-02"))
    assert reads_while_away == 0


GENERATED = "MATCH (a:Alert {run_id: $run_id}) RETURN count(a) AS alerts"


def planning(cypher: str) -> ScriptedModel:
    plan = {"kind": "generated_cypher", "intent": None, "asset_ids": [], "reference": "NONE",
            "window_s": None, "cypher": cypher}  # fmt: skip
    return ScriptedModel(lambda _: plan)


@in_loop
async def test_generated_queries_are_validated_scoped_to_the_run_and_read_only(
    config: FactoryConfig, stored: tuple[str, dict[str, str]]
) -> None:
    url, runs = stored
    async with opened(config, url) as (sources, engine, driver):
        counts, answers = {}, {}
        for name in ("early", "stopped"):
            assistant = llm_assistant(config, sources, planning(GENERATED))
            answers[name] = await ask(assistant, "How many alerts were raised?", runs[name])
            counts[name] = await scalar(
                engine,
                "SELECT count(*) FROM events WHERE run_id = :r AND event_type = 'AlertRaised'",
                r=runs[name],
            )
        before = await fingerprint(engine, driver)
        harmful = llm_assistant(config, sources, planning("MATCH (n) DETACH DELETE n"))
        refused = await ask(harmful, "How many alerts were raised?", runs["stopped"])
        for write in (
            "MATCH (m:Machine) SET m.name = 'evil' RETURN m",
            "CREATE (n:Machine {id: 'EVIL'}) RETURN n",
            "MATCH (n) DETACH DELETE n",
        ):
            with pytest.raises(Rejected, match="read-only"):
                await run_generated(driver, write, runs["stopped"])
        after = await fingerprint(engine, driver)
        numbers = f"[{','.join('1' * 200)}]"
        endless = "".join(f"UNWIND {numbers} AS {name} " for name in "abcd")
        began = time.monotonic()
        slow = llm_assistant(config, sources, planning(endless + "RETURN count(*) AS n"))
        stopped = await ask(slow, "How many alerts were raised?", runs["stopped"])
        lasted = time.monotonic() - began
    assert lasted < 9 and stopped.mode == "DEMO"
    assert any("too much time" in n for n in stopped.notes)
    assert counts["early"] != counts["stopped"]
    for name, answer in answers.items():
        (shown,) = answer.evidence
        assert (answer.mode, answer.path, answer.label) == (
            "LLM",
            "generated_cypher",
            GENERATED_LABEL,
        )
        assert shown.kind == "generated_cypher" and shown.source == "neo4j"
        assert shown.query == f"{GENERATED} LIMIT {ROW_CAP + 1}"  # one more shows a cut-off
        assert shown.parameters == {"run_id": runs[name]}
        assert shown.rows == [{"alerts": counts[name]}]
    assert refused.path != "generated_cypher" and refused.mode == "DEMO"
    assert any("generated query was rejected" in n for n in refused.notes) and harmful.rejections
    assert before == after


@in_loop
async def test_a_result_that_was_cut_off_says_so(
    config: FactoryConfig, stored: tuple[str, dict[str, str]]
) -> None:
    """The final LIMIT lets one row more than are shown through: so the answer can tell 50 rows
    from more than 50."""
    url, runs = stored
    numbers = ", ".join(str(n) for n in range(1, 61))
    many = f"UNWIND [{numbers}] AS n RETURN n"
    exact = f"UNWIND [{numbers}] AS n WITH n WHERE n <= {ROW_CAP} RETURN n"
    async with opened(config, url) as (sources, _, driver):
        rows, seen = await run_generated(driver, validate(many), runs["stopped"])
        answers = {}
        for query in (many, exact):
            assistant = llm_assistant(config, sources, planning(query))
            answers[query] = await ask(assistant, "How many alerts were raised?", runs["stopped"])
    assert (len(rows), seen) == (ROW_CAP, ROW_CAP + 1)
    assert rows == [{"n": n} for n in range(1, ROW_CAP + 1)]
    cut = answers[many]
    assert cut.path == "generated_cypher" and len(cut.evidence[0].rows) == ROW_CAP
    assert cut.answer.startswith(
        f"The validated query returned at least {ROW_CAP + 1} rows, so the result was cut off; "
        f"the first {ROW_CAP} are in the evidence"
    )
    assert f"Only the first {ROW_CAP} rows are shown." in cut.notes
    whole = answers[exact]
    assert whole.path == "generated_cypher" and len(whole.evidence[0].rows) == ROW_CAP
    assert whole.answer.startswith(f"The validated query returned {ROW_CAP} rows (40 more")
    assert "cut off" not in whole.answer and not any("Only the first" in n for n in whole.notes)


def planning_in_turn(*queries: str) -> ScriptedModel:
    """Plans these queries in turn, and the last one after them."""
    plans = [planning(q).script("") for q in queries]
    model = ScriptedModel(lambda _: plans[min(len(model.requests), len(plans)) - 1])
    return model


REFUSED = "MATCH (a:Alert) RETURN count(a) AS alerts"  # an alert without its run


@in_loop
async def test_a_refused_query_is_asked_for_once_more_and_the_second_one_answers(
    config: FactoryConfig, stored: tuple[str, dict[str, str]]
) -> None:
    url, runs = stored
    run = runs["stopped"]
    with pytest.raises(Rejected) as refused:
        validate(REFUSED)
    async with opened(config, url) as (sources, engine, _):
        fixed = planning_in_turn(REFUSED, GENERATED)
        fixing = llm_assistant(config, sources, fixed)
        answer = await ask(fixing, "How many alerts were raised?", run)
        twice = planning_in_turn(REFUSED)
        stubborn = llm_assistant(config, sources, twice)
        fallback = await ask(stubborn, "How many alerts were raised?", run)
        valid = planning_in_turn(GENERATED, REFUSED)
        await ask(llm_assistant(config, sources, valid), "How many alerts were raised?", run)
        # Plans of other kinds are never sent back, even with a refused query in them.
        others = {}
        for kind, intent in (("template", "MACHINE_STATUS"), ("unsupported", None)):
            plan = {**planning(REFUSED).script(""), "kind": kind, "intent": intent}
            others[kind] = ScriptedModel(lambda _, plan=plan: plan)
            other = await ask(llm_assistant(config, sources, others[kind]), "Problems?", run)
            assert other.mode == "LLM" and not any("once more" in n for n in other.notes)
        count = await scalar(
            engine,
            "SELECT count(*) FROM events WHERE run_id = :r AND event_type = 'AlertRaised'",
            r=run,
        )
        alert = await first_alert(engine, run, "CRITICAL")
    assert [len(m.requests) for m in others.values()] == [1, 1]
    # Refused, then right: answered from the second query, and the answer says so.
    assert len(fixed.requests) == 2
    retry = json.loads(fixed.requests[1])["messages"]
    assert len(retry) == 4 and retry[:2] == json.loads(fixed.requests[0])["messages"]
    assert retry[3]["content"] == RETRY.format(reason=str(refused.value).rstrip("."))
    for body in fixed.requests:  # the reason only: nothing that the run stored
        assert run not in body and alert["alert_id"] not in body and PLANTED not in body
    assert (answer.mode, answer.path, answer.outcome) == ("LLM", "generated_cypher", "ANSWERED")
    assert answer.evidence[0].rows == [{"alerts": count}]
    assert any("asked once more" in n for n in answer.notes)
    assert list(fixing.rejections) == [f"cypher: {refused.value}"]
    # Refused twice: no third request, and the demo router answers.
    assert len(twice.requests) == 2
    assert (fallback.mode, fallback.label) == ("DEMO", DEMO_LABEL)
    assert fallback.path != "generated_cypher" and len(stubborn.rejections) == 2
    assert any("asked once more" in n for n in fallback.notes)
    assert any("generated query was rejected" in n for n in fallback.notes)
    # Right the first time: asked once.
    assert len(valid.requests) == 1


@in_loop
async def test_stored_strings_are_data_and_never_reach_the_model(
    config: FactoryConfig, stored: tuple[str, dict[str, str]]
) -> None:
    url, runs = stored
    plan = {"kind": "template", "intent": "EVENT_TIMELINE", "asset_ids": ["CNC-01"],
            "reference": "NAMED", "window_s": 300, "cypher": None}  # fmt: skip
    spy = ScriptedModel(lambda _: plan)
    async with opened(config, url) as (sources, engine, driver):
        before = await fingerprint(engine, driver)
        assistant = llm_assistant(config, sources, spy)
        answer = await ask(assistant, "What happened to CNC-01 lately?", runs["stopped"])
        again = await ask(
            assistant, "And who is responsible for it?", runs["stopped"],
            session_id=answer.session_id,
        )  # fmt: skip
        commands = await rows(engine, "SELECT count(*) FROM commands")
        after = await fingerprint(engine, driver)
    assert answer.outcome == "ANSWERED" and answer.path == "template"
    assert any(PLANTED in line for line in answer.observed)
    assert len(spy.requests) == 2 and not any(PLANTED in body for body in spy.requests)
    assert "AL-0003" not in spy.requests[1]  # the context holds questions, never answers
    assert again.outcome == "ANSWERED"
    assert before == after and commands == [(before["commands"],)]


@in_loop
async def test_a_failing_model_or_a_bad_plan_falls_back_to_the_demo_router(
    config: FactoryConfig, stored: tuple[str, dict[str, str]]
) -> None:
    url, runs = stored
    nonsense = ScriptedModel(lambda _: "CNC-01 is in the Machining area, trust me.")
    invented_plan = {"kind": "template", "intent": "LOCATION", "asset_ids": ["CNC-77"],
                     "reference": "NAMED", "window_s": None, "cypher": None}  # fmt: skip
    invented = ScriptedModel(lambda _: invented_plan)
    async with opened(config, url) as (sources, _, _):
        answers = [
            await ask(llm_assistant(config, sources, model), "Where is CNC-01?", runs["stopped"])
            for model in (nonsense, invented)
        ]
    for answer in answers:
        assert (answer.mode, answer.outcome, answer.asset_ids) == ("DEMO", "ANSWERED", ["CNC-01"])
        assert any("rejected" in n and "demo router" in n for n in answer.notes)
    assert "trust me" not in answers[0].answer


# Properties whose values the prompt lists, as Label.property.
LISTED = [
    "Machine.type", "Area.name", "FailureMode.id", "Component.type", "Sensor.kind",
    "Engineer.name", "Engineer.skills", "FailureMode.required_skill",
    "MachineState.operating_state", "MachineState.health", "Alert.severity", "Alert.kind",
    "Alert.basis", "ControlAction.action", "ControlAction.origin", "WorkOrder.status",
    "WorkOrder.priority", "SimulationRun.status",
]  # fmt: skip


@in_loop
async def test_the_prompt_describes_the_projected_graph(
    config: FactoryConfig, stored: tuple[str, dict[str, str]]
) -> None:
    """Every property that the prompt names exists, every one that exists is named, and every
    value of a listed property is listed. Else the model is told about another graph."""
    url, runs = stored
    found: dict[str, set[str]] = {}
    seen: dict[str, set[str]] = {}
    async with opened(config, url) as (_, _, driver):
        for label in described_properties():
            records, _, _ = await driver.execute_query(
                "MATCH (n) WHERE $label IN labels(n) AND (n.run_id IS NULL OR n.run_id IN $runs) "
                "UNWIND keys(n) AS key RETURN DISTINCT key",
                label=label,
                runs=list(runs.values()),
                database_="neo4j",
            )
            # Only a twin action that the plant refused has a rejection; the fixture has none.
            rare = {"rejection"} if label == "ControlAction" else set()
            found[label] = ({r["key"] for r in records} | rare) - {"version"}
        for name in LISTED:
            label, key = name.split(".")
            records, _, _ = await driver.execute_query(
                "MATCH (n) WHERE $label IN labels(n) AND (n.run_id IS NULL OR n.run_id IN $runs) "
                "RETURN DISTINCT n[$key] AS value",
                label=label,
                key=key,
                runs=list(runs.values()),
                database_="neo4j",
            )
            values = [r["value"] for r in records if r["value"] is not None]
            seen[name] = {
                str(v) for value in values for v in (value if isinstance(value, list) else [value])
            }
    assert found == described_properties()
    listed = graph_values(config)
    for name, values in seen.items():
        assert values, f"the fixture has no {name}"
        line = next(line for line in listed.splitlines() if f"{name}" in line)
        missing = {v for v in values if not re.search(rf"\b{re.escape(v)}\b", line)}
        assert not missing, f"{name}: {missing}"
