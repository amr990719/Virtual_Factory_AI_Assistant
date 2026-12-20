"""The part ledger. Every part is in exactly one place from creation to finish or scrap."""

from collections import deque
from dataclasses import dataclass

from factory.domain.enums import PartStage


@dataclass(slots=True)
class Part:
    part_id: str
    created_at: float
    stage: PartStage
    owner_id: str


class PartLedger:
    """Parts in progress, plus counters for those that left.

    Finished and scrapped parts are dropped from `active`, so memory doesn't grow with run length.
    """

    THROUGHPUT_WINDOW_S = 600.0

    def __init__(self) -> None:
        self.active: dict[str, Part] = {}
        self.created = 0
        self.finished = 0
        self.scrapped = 0
        self._finish_times: deque[float] = deque()

    def create(self, now: float, stage: PartStage, owner_id: str) -> Part:
        self.created += 1
        part = Part(f"P-{self.created:06d}", now, stage, owner_id)
        self.active[part.part_id] = part
        return part

    def move(self, part: Part, stage: PartStage, owner_id: str) -> None:
        if part.part_id not in self.active:
            raise RuntimeError(f"{part.part_id} already left the factory")
        part.stage = stage
        part.owner_id = owner_id

    def finish(self, part: Part, owner_id: str, now: float) -> None:
        self.move(part, PartStage.FINISHED, owner_id)
        del self.active[part.part_id]
        self.finished += 1
        self._finish_times.append(now)

    def scrap(self, part: Part) -> None:
        self.move(part, PartStage.SCRAPPED, "SCRAP")
        del self.active[part.part_id]
        self.scrapped += 1

    def throughput_per_hour(self, now: float) -> float:
        """Finished parts per hour over the last 10 minutes, or over the run if it is shorter."""
        while self._finish_times and self._finish_times[0] <= now - self.THROUGHPUT_WINDOW_S:
            self._finish_times.popleft()
        window = min(now, self.THROUGHPUT_WINDOW_S)
        return len(self._finish_times) * 3600.0 / window if window > 0 else 0.0
