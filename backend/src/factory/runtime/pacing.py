"""Wall-clock pacing for a session. It decides when a step happens, never what it computes."""

import asyncio
import time
from collections.abc import Awaitable, Callable

from .session import SimulationSession, StepRecord

PACES = (1.0, 5.0, 10.0)
MAX_SLEEP_S = 0.1  # so that pause and pace changes take effect quickly


class PacedRunner:
    """Runs a session on the event loop at 1×, 5× or 10×, or as fast as possible (`pace=None`).

    If the host falls behind by more than one step, the lost time is dropped and added to
    `dropped_wall_s` instead of being caught up in a burst. Simulated time is unaffected.
    """

    def __init__(
        self,
        session: SimulationSession,
        pace: float | None = 1.0,
        on_step: Callable[[StepRecord], Awaitable[None]] | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.session = session
        self.pace: float | None = None
        self.paused = False
        self.dropped_wall_s = 0.0
        self._on_step = on_step
        self._clock = clock
        self._sleep = sleep
        self._single_steps = 0
        self._stopping = False
        self._wake = asyncio.Event()
        self._last_due = clock()
        self.set_pace(pace)

    def set_pace(self, pace: float | None) -> None:
        if pace is not None and pace not in PACES:
            raise ValueError(f"pace must be one of {PACES}, or None for unpaced")
        if pace != self.pace:
            self.pace = pace
            self._last_due = self._clock()  # the new pace counts from now

    def pause(self) -> None:
        self.paused = True

    def resume(self) -> None:
        self.paused = False
        self._single_steps = 0
        self._wake.set()

    def single_step(self) -> None:
        if not self.paused:
            raise RuntimeError("single-step needs a paused simulation")
        self._single_steps += 1
        self._wake.set()

    def stop(self) -> None:
        """Final: a stopped runner does not run again."""
        self._stopping = True
        self._wake.set()

    async def run(self, until_s: float | None = None) -> None:
        self._last_due = self._clock()
        while not self._stopping and (until_s is None or self.session.simulated_time < until_s):
            if self.paused:
                if self._single_steps == 0:
                    self._wake.clear()
                    await self._wake.wait()
                    self._last_due = self._clock()
                    continue
                self._single_steps -= 1
            elif self.pace is not None:
                interval = self.session.dt_s / self.pace
                late = self._clock() - (self._last_due + interval)
                if late < 0:
                    await self._sleep(min(-late, MAX_SLEEP_S))
                    continue
                self._last_due += interval
                if late > interval:
                    self.dropped_wall_s += late
                    self._last_due += late
            record = self.session.step()
            if self._on_step is not None:
                await self._on_step(record)
            await asyncio.sleep(0)  # let the event loop serve others, also when unpaced
