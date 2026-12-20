"""Debounce, hysteresis and latching. Everything here works on numbers, not on sensors."""

from dataclasses import dataclass, field

from factory.domain.events import AlertKind, Basis, Severity


class Hold:
    """True once a condition has held without interruption for `seconds`.

    An unknown condition (None) interrupts the hold: missing data never proves anything.
    """

    def __init__(self, seconds: float) -> None:
        self.seconds = seconds
        self.since: float | None = None

    def update(self, condition: bool | None, now: float) -> bool:
        if not condition:
            self.since = None
            return False
        if self.since is None:
            self.since = now
        return now - self.since >= self.seconds


@dataclass(frozen=True, slots=True)
class RuleSpec:
    rule_id: str
    kind: AlertKind
    severity: Severity
    basis: Basis
    message: str
    sensor_ids: tuple[str, ...]
    threshold: float
    unit: str
    hold_s: float
    clear_below: float
    clear_hold_s: float
    latched: bool = False


@dataclass(slots=True)
class Rule:
    """Raised at or above the threshold for `hold_s`; clears below `clear_below` for its hold."""

    spec: RuleSpec
    active: bool = False
    value: float | None = None
    _raise: Hold = field(init=False)
    _clear: Hold = field(init=False)

    def __post_init__(self) -> None:
        self._raise = Hold(self.spec.hold_s)
        self._clear = Hold(self.spec.clear_hold_s)

    def update(self, value: float | None, now: float) -> bool | None:
        """True when the rule was just raised, False when it just cleared, otherwise None."""
        self.value = value
        if not self.active:
            if self._raise.update(None if value is None else value >= self.spec.threshold, now):
                self.active = True
                self._clear.since = None
                return True
        elif not self.spec.latched and self._clear.update(
            None if value is None else value < self.spec.clear_below, now
        ):
            self.reset()
            return False
        return None

    def reset(self) -> None:
        self.active = False
        self._raise.since = None
        self._clear.since = None
