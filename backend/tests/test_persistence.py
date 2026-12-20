"""Runs, steps and history in a real PostgreSQL."""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict, replace

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Connection, make_url, text
from sqlalchemy.exc import IntegrityError, ProgrammingError

from factory.contract.build import SnapshotBuilder
from factory.domain.commands import StopAsset
from factory.domain.config import FactoryConfig
from factory.persistence import engine as engine_module
from factory.persistence.engine import transaction
from factory.persistence.history import History, UnknownRun
from factory.persistence.migrate import migrate
from factory.persistence.projection import Outbox
from factory.persistence.retention import prune_telemetry
from factory.persistence.store import PostgresRunStore
from factory.persistence.tables import metadata
from factory.runtime.owner import CommittedStep, OwnerState, SimulationOwner
from factory.runtime.session import OutcomeDigest, SimulationSession
from factory.runtime.store import RunEnd, RunTakenOver, StoreUnavailable
from support.databases import (
    POSTGRES,
    Proxy,
    database_url,
    engine_for,
    execute,
    in_loop,
    play,
    rows,
    scalar,
    until,
)

pytestmark = pytest.mark.integration


@asynccontextmanager
async def proxied(database: str) -> AsyncIterator[tuple[Proxy, str]]:
    url = make_url(database)
    assert url.host is not None and url.port is not None
    async with Proxy(url.host, url.port) as proxy:
        yield proxy, url.set(port=proxy.port).render_as_string(hide_password=False)


# --- Migrations ---


@in_loop
async def test_the_migrations_produce_exactly_the_tables_in_the_code(database: str) -> None:
    def differences(connection: Connection) -> list[object]:
        return list(compare_metadata(MigrationContext.configure(connection), metadata))

    async with engine_for(database) as engine, engine.connect() as connection:
        assert await connection.run_sync(differences) == []


@in_loop
async def test_migrating_again_or_twice_at_once_is_harmless() -> None:
    name = f"test_{uuid.uuid4().hex}"
    await execute(POSTGRES, f"DROP DATABASE IF EXISTS {name}", f"CREATE DATABASE {name}")
    try:
        async with engine_for(database_url(name)) as engine:
            await asyncio.gather(migrate(engine), migrate(engine))
            before = await rows(engine, "SELECT store_id FROM store_identity")
            await migrate(engine)
            assert await rows(engine, "SELECT store_id FROM store_identity") == before
            assert len(before) == 1
    finally:
        await execute(POSTGRES, f"DROP DATABASE {name} WITH (FORCE)")


# --- Steps ---


@in_loop
async def test_a_whole_run_is_stored(config: FactoryConfig, database: str) -> None:
    async with engine_for(database) as engine:
        run = await play(config, engine, "cooling_failure", 600)
        assert await rows(
            engine, "SELECT count(*), count(DISTINCT sensor_id), max(sequence) FROM readings"
        ) == [(600 * 20, 20, 600)]
        assert await scalar(engine, "SELECT count(*) FROM asset_states") == 600 * 10
        stored = await rows(
            engine,
            "SELECT sequence, sensor_id, value, quality FROM readings ORDER BY sequence, sensor_id",
        )
        assert stored == sorted(
            (r.frame.sequence, x.sensor_id, x.value, str(x.quality))
            for r in run.records
            for x in r.frame.readings.values()
        )
        events = [e for r in run.records for e in r.events]
        assert await rows(
            engine, "SELECT sequence, index, event_type FROM events ORDER BY sequence, index"
        ) == [(e.sequence, e.index, e.event_type) for e in events]
        commands = [c for r in run.records for c in r.commands]
        assert len(commands) > 5
        assert await scalar(engine, "SELECT count(*) FROM commands") == len(commands)
        # The view is how to read rule evaluations.
        rules = [e for e in events if e.event_type == "RuleEvaluated"]
        assert await rows(
            engine, "SELECT rule_id, triggered FROM rule_evaluations ORDER BY sequence, index"
        ) == [(e.payload.rule_id, e.payload.triggered) for e in rules]  # type: ignore[union-attr]
        history = History(engine)
        summary = await history.run(run.run_id)
        assert (summary.status, summary.last_sequence) == ("RUNNING", 600)
        assert summary.production is not None
        assert summary.production.parts_finished == (
            run.records[-1].frame.production.parts_finished
        )
        assert summary.downtime_s["CNC-01"] == run.records[-1].frame.tags["CNC-01"].downtime_s > 0
        (order,) = await history.work_orders(run.run_id)
        assert (order.status, order.engineer_id) == ("COMPLETED", "ENG-AHMED")
        assert order.confirmed_causes == order.repaired_causes == ["COOLING_FAILURE"]


@in_loop
async def test_a_step_is_added_once_in_order_and_only_to_the_active_run(
    config: FactoryConfig, database: str
) -> None:
    async with engine_for(database) as engine:
        run = await play(config, engine, "nominal_baseline", 3)
        session, store = run.session, run.store
        await store.commit_step(session.run, run.records[-1], session.floor())  # again
        await store.start_run(session.run, None)  # again
        assert await scalar(engine, "SELECT count(*) FROM runs") == 1
        assert await scalar(engine, "SELECT count(*) FROM readings") == 3 * 20
        skipped = replace(session.step(), frame=replace(session.step().frame))
        with pytest.raises(RuntimeError, match="doesn't follow"):
            await store.commit_step(session.run, skipped, session.floor())
        await store.end_run(RunEnd(run.run_id, "ENDED", "test"))
        record = replace(
            run.records[-1], frame=replace(run.records[-1].frame, sequence=4, simulated_time=4.0)
        )
        with pytest.raises(RunTakenOver):
            await store.commit_step(session.run, record, session.floor())
        assert await scalar(engine, "SELECT max(sequence) FROM readings") == 3


@in_loop
async def test_a_restart_marks_the_old_run_and_stops_a_forgotten_backend(
    config: FactoryConfig, database: str
) -> None:
    async with engine_for(database) as engine:
        first = await play(config, engine, "nominal_baseline", 5)
        second = await play(config, engine, "nominal_baseline", 2)
        history = History(engine)
        newest, oldest = await history.runs()
        assert (newest.run_id, newest.status) == (second.run_id, "RUNNING")
        assert (oldest.run_id, oldest.status) == (first.run_id, "INTERRUPTED")
        assert oldest.ended_at_utc is not None and "backend" in (oldest.end_reason or "")
        assert oldest.last_sequence == 5  # nothing was deleted
        with pytest.raises(RunTakenOver):
            await first.store.commit_step(
                first.session.run, first.session.step(), first.session.floor()
            )
        assert (await history.run(first.run_id)).last_sequence == 5


@in_loop
async def test_backends_that_start_together_take_turns(
    config: FactoryConfig, database: str
) -> None:
    async with engine_for(database) as one, engine_for(database) as other:
        for _ in range(8):
            runs = [SimulationSession(config, "nominal_baseline").run for _ in range(2)]
            stores = [PostgresRunStore(e, SnapshotBuilder(config)) for e in (one, other)]
            await asyncio.gather(
                *(store.start_run(run, None) for store, run in zip(stores, runs, strict=True))
            )
        states = await rows(one, "SELECT status, count(*) FROM runs GROUP BY 1 ORDER BY 1")
        assert states == [("INTERRUPTED", 15), ("RUNNING", 1)]


@in_loop
async def test_a_run_that_was_taken_over_still_gets_its_dropped_commands(
    config: FactoryConfig, database: str
) -> None:
    async with engine_for(database) as engine:
        old = await play(config, engine, "nominal_baseline", 1)
        old.session.submit(StopAsset("stored", "CNC-01"))
        await old.store.commit_step(old.session.run, old.session.step(), old.session.floor())
        old.session.submit(StopAsset("stored", "CNC-01"))
        old.session.submit(StopAsset("late", "CNC-02"))
        dropped = old.session.queued_commands
        await play(config, engine, "nominal_baseline", 1)
        for _ in range(2):  # repeating it is harmless
            await old.store.end_run(RunEnd(old.run_id, "INTERRUPTED", "taken over", dropped))
        query = "SELECT command_id, status FROM commands WHERE origin = 'OPERATOR' ORDER BY 1"
        assert await rows(engine, query) == [("late", "REJECTED"), ("stored", "APPLIED")]


@in_loop
async def test_a_failure_within_the_transaction_stores_nothing(
    config: FactoryConfig, database: str
) -> None:
    async with proxied(database) as (proxy, url), engine_for(url) as engine:
        run = await play(config, engine, "cooling_failure", 90)
        session = run.session
        record = session.step()
        while "AlertRaised" not in {e.event_type for e in record.events}:
            await run.store.commit_step(session.run, record, session.floor())
            record = session.step()
        sequence = record.frame.sequence
        # Only the outbox has this key. It comes last: readings and events have been sent by then.
        proxy.cut_before = b'"alerts_raised"'
        with pytest.raises(StoreUnavailable):
            await run.store.commit_step(session.run, record, session.floor())
        assert proxy.triggered == 1
        for table in ("readings", "events", "graph_outbox"):
            query = f"SELECT count(*) FROM {table} WHERE sequence = :sequence"
            assert await scalar(engine, query, sequence=sequence) == 0
        assert (await History(engine).run(run.run_id)).last_sequence == sequence - 1
        await run.store.commit_step(session.run, record, session.floor())
        assert (await History(engine).run(run.run_id)).last_sequence == sequence
        query = "SELECT count(*) FROM graph_outbox WHERE sequence = :sequence"
        assert await scalar(engine, query, sequence=sequence) == 1


@in_loop
async def test_a_mistake_is_not_taken_for_an_outage(database: str) -> None:
    """An outage is retried for ever. A bug must halt the simulation instead."""
    async with engine_for(database) as engine:
        for mistake, error in (
            ("SELECT * FROM no_such_table", ProgrammingError),
            ("INSERT INTO store_identity DEFAULT VALUES", IntegrityError),
        ):
            with pytest.raises(error):
                async with transaction(engine) as db:
                    await db.execute(text(mistake))


@in_loop
async def test_a_database_that_hangs_counts_as_an_outage(
    database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(engine_module, "STATEMENT_TIMEOUT_S", 0.3)
    async with engine_for(database) as engine:
        with pytest.raises(StoreUnavailable):
            async with asyncio.timeout(5), transaction(engine) as db:
                await db.execute(text("SELECT pg_sleep(20)"))


@in_loop
async def test_only_one_projector_or_rebuild_works_at_a_time(database: str) -> None:
    async with engine_for(database) as one, engine_for(database) as other:
        entered = asyncio.Event()

        async def second() -> None:
            async with Outbox(other).exclusively():
                entered.set()

        async with Outbox(one).exclusively():
            waiting = asyncio.create_task(second())
            locks = "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock'"
            locks += " AND datname = current_database()"
            await until(lambda: scalar(one, locks), timeout=5)
            assert not entered.is_set()
        await waiting
        assert entered.is_set()


@in_loop
async def test_a_commit_whose_answer_got_lost_is_not_applied_twice(
    config: FactoryConfig, database: str
) -> None:
    async with proxied(database) as (proxy, url), engine_for(url) as engine:
        run = await play(config, engine, "nominal_baseline", 3)
        session = run.session
        record = session.step()
        proxy.lose_reply_to = b"COMMIT"
        with pytest.raises(StoreUnavailable):
            await run.store.commit_step(session.run, record, session.floor())
        assert proxy.triggered == 1
        count = "SELECT count(*) FROM readings WHERE sequence = 4"
        assert await scalar(engine, count) == 20  # it did work
        await run.store.commit_step(session.run, record, session.floor())
        assert await scalar(engine, count) == 20


@in_loop
async def test_a_database_outage_pauses_the_simulation_and_loses_nothing(
    config: FactoryConfig, database: str
) -> None:
    published: list[CommittedStep] = []
    async with proxied(database) as (proxy, url), engine_for(url) as engine:
        store = PostgresRunStore(engine, SnapshotBuilder(config))
        owner = SimulationOwner(config, store, published.append)
        task = asyncio.create_task(owner.run("cooling_failure"))
        await until(lambda: published)
        owner.set_pace(10.0)
        await until(lambda: len(published) >= 5)
        for _ in range(2):
            proxy.cut()
            await until(lambda: owner.state is OwnerState.WAITING_FOR_STORAGE)
            stuck = len(published)
            assert owner.storage_error
            await asyncio.sleep(0.8)
            assert len(published) == stuck
            proxy.restore()
            await until(lambda n=stuck: len(published) >= n + 5)  # type: ignore[misc]
        owner.stop()
        await task
        stored = await rows(engine, "SELECT DISTINCT sequence FROM readings ORDER BY sequence")
        sequences = [s.record.frame.sequence for s in published]
        assert sequences == list(range(1, len(sequences) + 1)) == [s for (s,) in stored]
        (run,) = await History(engine).runs()
        assert run.status == "ENDED"
    # The outages changed nothing about what was simulated.
    undisturbed, disturbed = OutcomeDigest(), OutcomeDigest()
    session = SimulationSession(config, "cooling_failure")
    for step in published:
        undisturbed.add(session.step())
        disturbed.add(step.record)
    assert undisturbed.hexdigest() == disturbed.hexdigest()


@in_loop
async def test_commands_that_never_got_a_step_are_recorded_as_rejected(
    config: FactoryConfig, database: str
) -> None:
    published: list[CommittedStep] = []
    async with engine_for(database) as engine:
        store = PostgresRunStore(engine, SnapshotBuilder(config))
        owner = SimulationOwner(config, store, published.append)
        task = asyncio.create_task(owner.run("nominal_baseline", paused=True))
        await until(lambda: owner.state is OwnerState.PAUSED)
        command_id = "00000000-0000-4000-8000-000000000001"
        old = owner.submit(StopAsset(command_id, "CNC-01"))
        await owner.request_run("nominal_baseline", paused=True)
        state = await History(engine).command(command_id)
        assert state is not None
        assert (state.run_id, state.status, state.reason) == (
            old,
            "REJECTED",
            "the run ended first",
        )
        owner.stop()
        await task


# --- History ---


@in_loop
async def test_reading_history_is_bounded_and_correct(config: FactoryConfig, database: str) -> None:
    async with engine_for(database) as engine:
        run = await play(config, engine, "sensor_dropout", 130)
        history = History(engine)
        sensor = config.scenarios["sensor_dropout"].faults[0].sensor_id
        assert sensor is not None
        values = [r.frame.readings[sensor].value for r in run.records]
        full = await history.readings(run.run_id, sensor, "°C", max_points=500)
        assert full.bucket_steps == 1
        assert [p.mean for p in full.points] == values
        assert None in values  # the dropout shows as a gap, not as an invented number
        assert [p.samples for p in full.points] == [int(v is not None) for v in values]
        assert all(p.expected_mean is not None for p in full.points)

        few = await history.readings(run.run_id, sensor, "°C", max_points=20)
        assert (few.bucket_steps, len(few.points)) == (7, 19)
        for i, point in enumerate(few.points):
            bucket = [v for v in values[7 * i : 7 * i + 7] if v is not None]
            assert point.samples == len(bucket)
            assert (point.from_s, point.to_s) == (7 * i + 1, min(7 * i + 7, 130))
            if bucket:
                assert point.mean == pytest.approx(sum(bucket) / len(bucket))
                assert (point.minimum, point.maximum) == (min(bucket), max(bucket))
            else:
                assert point.mean is point.minimum is point.maximum is None

        part = await history.readings(run.run_id, sensor, "°C", from_s=10, to_s=20)
        assert [p.from_s for p in part.points] == list(range(11, 21))
        nothing = await history.readings(run.run_id, sensor, "°C", from_s=1000)
        assert nothing.points == []
        with pytest.raises(UnknownRun):
            await history.readings("00000000-0000-4000-8000-000000000000", sensor, "°C")


@in_loop
@pytest.mark.parametrize("limit", [1, 7, 500])
async def test_paging_through_the_events_finds_each_one_once(
    config: FactoryConfig, database: str, limit: int
) -> None:
    async with engine_for(database) as engine:
        run = await play(config, engine, "cooling_failure", 480)
        history = History(engine)
        expected = [(e.sequence, e.index) for r in run.records for e in r.events]
        found: list[tuple[int, int]] = []
        before, more = None, True
        while more:
            page = await history.events(run.run_id, before_sequence=before, limit=limit)
            found += [(e.sequence, e.index) for e in page.events]
            before, more = page.events[-1].sequence, page.more
        assert found == sorted(expected, reverse=True)


@in_loop
async def test_events_can_be_filtered(config: FactoryConfig, database: str) -> None:
    async with engine_for(database) as engine:
        run = await play(config, engine, "cooling_failure", 480)
        history = History(engine)
        raised = await history.events(run.run_id, event_types=["AlertRaised"])
        assert len(raised.events) >= 3 and not raised.more
        assert {e.event_type for e in raised.events} == {"AlertRaised"}
        episode = raised.events[0].correlation_id
        own = await history.events(run.run_id, correlation_id=episode, limit=500)
        assert {e.correlation_id for e in own.events} == {episode}
        window = await history.events(run.run_id, from_s=100, to_s=200, asset_id="CNC-01")
        assert window.events
        assert all(100 < e.simulated_time_s <= 200 for e in window.events)
        assert not (await history.events(run.run_id, asset_id="CNC-02")).events
        other = await play(config, engine, "cooling_failure", 100)
        for one in (run, other):
            page = await history.events(one.run_id, limit=500)
            assert {e.run_id for e in page.events} == {one.run_id}
            assert len(page.events) == sum(len(r.events) for r in one.records)
        original = {(e.sequence, e.index): e for r in run.records for e in r.events}
        for event in raised.events:
            payload = asdict(original[event.sequence, event.index].payload)
            assert event.payload == json.loads(json.dumps(payload))


@in_loop
async def test_stored_snapshots_can_be_read_back(config: FactoryConfig, database: str) -> None:
    async with engine_for(database) as engine:
        run = await play(config, engine, "nominal_baseline", 25)
        history = History(engine)
        latest = await history.snapshot(run.run_id)
        assert latest is not None and latest.sequence == 21
        earlier = await history.snapshot(run.run_id, at_s=20)
        assert earlier is not None and earlier.sequence == 11
        assert earlier.production.parts_created == (run.records[10].frame.production.parts_created)


# --- Retention ---


@in_loop
async def test_retention_deletes_raw_telemetry_only(config: FactoryConfig, database: str) -> None:
    async with engine_for(database) as engine:
        old = await play(config, engine, "cooling_failure", 150)
        middle = await play(config, engine, "nominal_baseline", 30)
        active = await play(config, engine, "nominal_baseline", 50)
        kept = ("runs", "events", "commands", "work_orders", "graph_outbox")
        before = {t: await scalar(engine, f"SELECT count(*) FROM {t}") for t in kept}
        assert before["events"] > 5

        deleted = await prune_telemetry(engine, keep_runs=2, keep_steps=40)

        for table, per_step in (("readings", 20), ("asset_states", 10)):
            query = f"SELECT run_id::text, min(sequence), count(*) FROM {table} GROUP BY 1"
            found = {run_id: rest for run_id, *rest in await rows(engine, query)}
            assert found == {
                middle.run_id: [1, 30 * per_step],
                active.run_id: [11, 40 * per_step],
            }
        assert deleted >= (150 + 10) * 30
        assert {t: await scalar(engine, f"SELECT count(*) FROM {t}") for t in kept} == before
        assert (await History(engine).run(old.run_id)).production is not None
        assert await prune_telemetry(engine, keep_runs=2, keep_steps=40) == 0
        # The active run goes on as before.
        session = active.session
        await active.store.commit_step(session.run, session.step(), session.floor())
