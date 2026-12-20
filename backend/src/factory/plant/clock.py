"""SimPy environment with fixed integration steps."""

from collections.abc import Callable

import simpy


class PlantClock:
    """Advances SimPy one integration step at a time.

    Processes that wait on `tick` wake at the end of a step, after the continuous equations have
    been integrated over it. Timeouts (walking, repairs, arrivals) may fall anywhere inside a step.
    """

    def __init__(self, dt_s: float) -> None:
        self.env = simpy.Environment()
        self.dt = dt_s
        self.sequence = 0
        self._tick = self.env.event()

    @property
    def now(self) -> float:
        return float(self.env.now)

    @property
    def tick(self) -> simpy.Event:
        return self._tick

    def settle(self) -> None:
        """Process everything that is due at the current time."""
        while self.env.peek() <= self.env.now:
            self.env.step()

    def advance(self, integrate: Callable[[float], None]) -> None:
        integrate(self.dt)
        self.sequence += 1
        self.env.run(until=self.sequence * self.dt)
        fired, self._tick = self._tick, self.env.event()
        fired.succeed()
        self.settle()
