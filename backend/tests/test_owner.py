"""The simulation owner with a store in memory that can fail on demand."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest

from factory.domain.commands import StopAsset
from factory.domain.config import FactoryConfig, FaultInjection
from factory.domain.enums import FailureMode, OperatingState
from factory.domain.observation import FloorSnapshot
from factory.runtime.owner import (
    MAX_QUEUED_COMMANDS,
    CommittedStep,
    OwnerState,
    OwnerUnavailable,
    SimulationOwner,
    TooManyCommands,
    WrongRun,
)
from factory.runtime.session import RunInfo, StepRecord
from factory.runtime.store import RunEnd, RunTakenOver, StoreUnavailable
from support.databases import in_loop, until


class FakeStore:
    def __init__(self) -> None:
        self.log: list[str] = []
        self.runs: list[RunInfo] = []
        self.steps: list[StepRecord] = []
        self.ends: list[RunEnd] = []
        self.attempts: list[int] = []
        self.down = False
        self.taken_over = False
        self.error: Exception | None = None
        self.gate = asyncio.Event()  # commits wait here while it is clear
        self.gate.set()

    def _check(self) -> None:
        if self.error is not None:
            raise self.error
        if self.down:
            raise StoreUnavailable("down")

    async def prepare(self) -> None:
        self._check()
        self.log.append("prepare")

    async def start_run(self, run: RunInfo, previous: RunEnd | None) -> None:
        self._check()
        if previous is not None:
            self.ends.append(previous)
        self.runs.append(run)
        self.log.append("start")

    async def commit_step(self, run: RunInfo, record: StepRecord, floor: FloorSnapshot) -> None:
        self.attempts.append(record.frame.sequence)
        await self.gate.wait()
        self._check()
        if self.taken_over:
            raise RunTakenOver("another backend has started a run")
        self.steps.append(record)
        self.log.append(f"commit {record.frame.sequence}")

    async def end_run(self, end: RunEnd) -> None:
        self._check()
        self.ends.append(end)


class Bench:
    def __init__(self, config: FactoryConfig) -> None:
        self.store = FakeStore()
        self.published: list[CommittedStep] = []
        self.states: list[OwnerState] = []
        self.owner = SimulationOwner(
            config, self.store, self._commit, self._status, sleep=self._sleep
        )

    async def _sleep(self, seconds: float) -> None:
        await asyncio.sleep(min(seconds, 0.001))

    def _commit(self, step: CommittedStep) -> None:
        self.published.append(step)
        self.store.log.append(f"publish {step.record.frame.sequence}")

    def _status(self) -> None:
        self.states.append(self.owner.state)

    @property
    def sequence(self) -> int:
        return self.published[-1].record.frame.sequence if self.published else 0


@asynccontextmanager
async def running(config: FactoryConfig, paused: bool = False) -> AsyncIterator[Bench]:
    bench = Bench(config)
    task = asyncio.create_task(bench.owner.run("nominal_baseline", paused=paused))
    await until(lambda: bench.published)
    if not paused:
        bench.owner.set_pace(10.0)
    try:
        yield bench
    finally:
        bench.owner.stop()
        await asyncio.wait_for(task, 5)


@in_loop
async def test_every_step_is_stored_before_it_is_published(config: FactoryConfig) -> None:
    async with running(config) as bench:
        await until(lambda: bench.sequence >= 4)
    expected = ["prepare", "start"]
    for i in range(1, bench.sequence + 1):
        expected += [f"commit {i}", f"publish {i}"]
    assert bench.store.log == expected
    assert [(e.status, e.run_id) for e in bench.store.ends] == [
        ("ENDED", bench.store.runs[0].run_id)
    ]
    assert bench.owner.state is OwnerState.STOPPED


@in_loop
async def test_an_outage_pauses_the_simulation_with_one_step_pending(config: FactoryConfig) -> None:
    async with running(config) as bench:
        await until(lambda: bench.sequence >= 2)
        bench.store.down = True
        await until(lambda: bench.owner.state is OwnerState.WAITING_FOR_STORAGE)
        stuck, simulated = bench.store.attempts[-1], bench.owner.latest
        await until(lambda: bench.store.attempts.count(stuck) >= 5)
        assert bench.store.attempts[-1] == stuck  # the same step again and again, and no other
        assert bench.sequence == stuck - 1
        assert bench.owner.latest is simulated
        assert bench.owner.storage_error == "down"
        with pytest.raises(OwnerUnavailable):
            bench.owner.request_run("nominal_baseline")
        bench.store.down = False
        await until(lambda: bench.sequence >= stuck + 2)
        assert bench.owner.state is OwnerState.RUNNING
        assert bench.owner.storage_error is None
    sequences = [r.frame.sequence for r in bench.store.steps]
    assert sequences == list(range(1, len(sequences) + 1))
    assert sequences == [s.record.frame.sequence for s in bench.published]


@in_loop
async def test_storage_may_be_missing_at_the_start(config: FactoryConfig) -> None:
    bench = Bench(config)
    bench.store.down = True
    task = asyncio.create_task(bench.owner.run("nominal_baseline"))
    await until(lambda: bench.owner.state is OwnerState.WAITING_FOR_STORAGE)
    with pytest.raises(OwnerUnavailable):
        bench.owner.pause()
    bench.store.down = False
    await until(lambda: bench.published)
    assert bench.owner.state is OwnerState.RUNNING
    bench.owner.stop()
    await task


@in_loop
async def test_stopping_during_an_outage_gives_the_step_up(config: FactoryConfig) -> None:
    async with running(config) as bench:
        bench.store.down = True
        await until(lambda: bench.owner.state is OwnerState.WAITING_FOR_STORAGE)
    assert len(bench.published) == len(bench.store.steps)
    assert not bench.store.ends  # the next start will mark this run as interrupted


@in_loop
async def test_a_second_backend_takes_over(config: FactoryConfig) -> None:
    async with running(config) as bench:
        bench.store.error = RunTakenOver("another backend has started a run")
        await until(lambda: bench.owner.state is OwnerState.HALTED)
        count = len(bench.store.attempts)
        with pytest.raises(OwnerUnavailable, match="another backend"):
            bench.owner.submit(StopAsset("c", "CNC-01"))
        await asyncio.sleep(0.15)
        assert len(bench.store.attempts) == count
    assert not bench.store.ends  # it isn't this backend's run any more
    assert bench.owner.state is OwnerState.HALTED


@in_loop
async def test_a_bug_halts_the_simulation(config: FactoryConfig) -> None:
    async with running(config) as bench:
        bench.store.error = KeyError("oops")
        await until(lambda: bench.owner.state is OwnerState.HALTED)
        assert "oops" in (bench.owner.halt_reason or "")
    assert OwnerState.HALTED in bench.states


@in_loop
async def test_a_failed_run_is_recorded(
    config: FactoryConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running(config) as bench:

        def broken(*_: object) -> None:
            raise ZeroDivisionError

        monkeypatch.setattr("factory.runtime.session.SimulationSession.step", broken)
        await until(lambda: bench.owner.state is OwnerState.HALTED)
        await until(lambda: bench.store.ends)
    assert [e.status for e in bench.store.ends] == ["FAILED"]
    assert "ZeroDivisionError" in bench.store.ends[0].reason


@in_loop
async def test_pause_single_step_and_resume(config: FactoryConfig) -> None:
    async with running(config, paused=True) as bench:
        await until(lambda: bench.owner.state is OwnerState.PAUSED)
        assert bench.sequence == 1  # something to show
        bench.owner.single_step()
        bench.owner.single_step()
        await until(lambda: bench.sequence == 3)
        await asyncio.sleep(0.05)
        assert bench.sequence == 3
        bench.owner.set_pace(10.0)
        assert bench.owner.state is OwnerState.PAUSED
        bench.owner.resume()
        with pytest.raises(OwnerUnavailable, match="paused"):
            bench.owner.single_step()
        await until(lambda: bench.sequence >= 5)
        bench.owner.pause()
        await asyncio.sleep(0.05)
        sequence = bench.sequence
        await asyncio.sleep(0.25)
        assert bench.sequence == sequence


@in_loop
async def test_commands_are_accepted_while_paused_and_applied_by_the_next_step(
    config: FactoryConfig,
) -> None:
    async with running(config, paused=True) as bench:
        await until(lambda: bench.owner.state is OwnerState.PAUSED)
        run_id = bench.owner.submit(StopAsset("stop-1", "CNC-02"), run_id=bench.owner.run_id)
        bench.owner.submit_fault(
            "fault-1",
            FaultInjection(at_s=0, failure_mode=FailureMode.COOLING_FAILURE, asset_id="CNC-01"),
        )
        assert run_id == bench.store.runs[0].run_id
        assert {c.command_id for c in bench.owner.undecided_commands} == {"stop-1", "fault-1"}
        assert not bench.published[0].record.commands
        # Decided, but not stored yet: that still counts as undecided.
        bench.store.gate.clear()
        bench.owner.single_step()
        await until(lambda: bench.store.attempts[-1] == 2)
        assert {c.command_id for c in bench.owner.undecided_commands} == {"stop-1", "fault-1"}
        bench.store.gate.set()
        await until(lambda: bench.sequence == 2)
        assert bench.owner.undecided_commands == ()
        step = bench.published[-1].record
        assert {(c.command_id, str(c.status)) for c in step.commands} == {
            ("stop-1", "APPLIED"),
            ("fault-1", "APPLIED"),
        }
        assert step.frame.tags["CNC-02"].operating_state is OperatingState.STOPPED


@in_loop
async def test_unusable_commands_are_refused(config: FactoryConfig) -> None:
    async with running(config, paused=True) as bench:
        with pytest.raises(WrongRun):
            bench.owner.submit(StopAsset("c", "CNC-01"), run_id="another run")
        with pytest.raises(ValueError, match="does not apply"):
            bench.owner.submit_fault(
                "f",
                FaultInjection(at_s=0, failure_mode=FailureMode.CONVEYOR_JAM, asset_id="CNC-01"),
            )
        for i in range(MAX_QUEUED_COMMANDS):
            bench.owner.submit(StopAsset(f"c{i}", "CNC-01"))
        with pytest.raises(TooManyCommands):
            bench.owner.submit(StopAsset("c", "CNC-01"))
        with pytest.raises(ValueError, match="unknown scenario"):
            bench.owner.request_run("no such scenario")
        with pytest.raises(ValueError, match="pace"):
            bench.owner.set_pace(3.0)
        assert bench.owner.pace == 1.0


@in_loop
async def test_a_new_run_replaces_the_old_one(config: FactoryConfig) -> None:
    async with running(config, paused=True) as bench:
        await until(lambda: bench.owner.state is OwnerState.PAUSED)
        bench.owner.set_pace(5.0)
        old = bench.store.runs[0].run_id
        bench.owner.submit(StopAsset("late", "CNC-02"))
        started = bench.owner.request_run("cooling_failure", seed=7, paused=True)
        with pytest.raises(OwnerUnavailable, match="being started"):
            bench.owner.submit(StopAsset("c", "CNC-01"))
        with pytest.raises(OwnerUnavailable, match="being started"):
            bench.owner.request_run("cooling_failure")
        run = await started
        assert (run.scenario_id, run.seed) == ("cooling_failure", 7)
        assert run.run_id != old
        assert bench.published[-1].run == run
        assert bench.sequence == 1
        assert bench.owner.state is OwnerState.PAUSED
        assert bench.owner.pace == 5.0
        (end,) = bench.store.ends
        assert (end.run_id, end.status) == (old, "ENDED")
        (dropped,) = end.dropped_commands
        assert (dropped.command_id, str(dropped.status)) == ("late", "REJECTED")
        assert bench.owner.undecided_commands == ()
        bench.owner.resume()
        await until(lambda: bench.sequence >= 2)


@in_loop
async def test_a_run_can_be_replaced_while_it_is_running(config: FactoryConfig) -> None:
    async with running(config) as bench:
        for _ in range(3):
            await bench.owner.request_run("nominal_baseline")
        # Still at 10×: at 1× this would take 4 s.
        await until(lambda: bench.sequence >= 5, timeout=2)
    by_run: dict[str, list[int]] = {}
    for step in bench.published:
        by_run.setdefault(step.run.run_id, []).append(step.record.frame.sequence)
    assert list(by_run) == [r.run_id for r in bench.store.runs]
    assert len(by_run) == 4
    assert all(s == list(range(1, len(s) + 1)) for s in by_run.values())


@in_loop
async def test_nothing_is_accepted_before_the_first_step_is_stored(config: FactoryConfig) -> None:
    bench = Bench(config)
    bench.store.gate.clear()
    task = asyncio.create_task(bench.owner.run("nominal_baseline"))
    await until(lambda: bench.store.attempts)
    with pytest.raises(OwnerUnavailable, match="being started"):
        bench.owner.request_run("cooling_failure")
    with pytest.raises(OwnerUnavailable, match="being started"):
        bench.owner.submit(StopAsset("c", "CNC-01"))
    bench.store.gate.set()
    await until(lambda: bench.published)
    bench.owner.set_pace(10.0)
    await bench.owner.request_run("cooling_failure")
    await until(lambda: bench.sequence >= 3)
    assert [r.scenario_id for r in bench.store.runs] == ["nominal_baseline", "cooling_failure"]
    bench.owner.stop()
    await task


@in_loop
async def test_the_state_is_never_running_when_nothing_runs(config: FactoryConfig) -> None:
    async with running(config) as bench:
        assert bench.owner._runner is not None
        bench.owner._runner.stop()  # by nobody who should
        await until(lambda: bench.owner.state is OwnerState.HALTED)
        await until(lambda: bench.store.ends)
        assert bench.store.ends[0].status == "FAILED"


@in_loop
@pytest.mark.parametrize("cause", ["bug", "takeover", "takeover before the commit"])
async def test_commands_are_not_forgotten_when_the_simulation_halts(
    config: FactoryConfig, monkeypatch: pytest.MonkeyPatch, cause: str
) -> None:
    def broken(*_: object) -> None:
        raise ZeroDivisionError

    async with running(config, paused=True) as bench:
        await until(lambda: bench.owner.state is OwnerState.PAUSED)
        if cause == "takeover before the commit":
            bench.owner.submit(StopAsset("order", "CNC-01"))
        elif cause == "takeover":
            bench.store.gate.clear()
            bench.owner.single_step()
            await until(lambda: len(bench.store.attempts) == 2)
            bench.owner.submit(StopAsset("order", "CNC-01"))  # while a step is being stored
        if cause == "bug":
            bench.owner.submit(StopAsset("order", "CNC-01"))
            monkeypatch.setattr("factory.plant.plant.Plant.step", broken)
        else:
            bench.store.taken_over = True
        bench.store.gate.set()
        bench.owner.single_step()
        await until(lambda: bench.store.ends)
        assert bench.owner.state is OwnerState.HALTED
    (end,) = bench.store.ends
    assert end.status == ("FAILED" if cause == "bug" else "INTERRUPTED")
    assert [(c.command_id, str(c.status)) for c in end.dropped_commands] == [("order", "REJECTED")]


@in_loop
async def test_a_cancelled_owner_counts_as_stopped(config: FactoryConfig) -> None:
    bench = Bench(config)
    task = asyncio.create_task(bench.owner.run("nominal_baseline"))
    await until(lambda: bench.published)
    task.cancel()
    await asyncio.wait({task})
    assert bench.owner.state is OwnerState.STOPPED
    with pytest.raises(OwnerUnavailable):
        bench.owner.pause()
