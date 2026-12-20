"""Ground-truth log, for the evaluation harness only. The twin must never read it."""

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol, TextIO


@dataclass(frozen=True, slots=True)
class TruthSample:
    sequence: int
    simulated_time: float
    assets: dict[str, dict[str, float]]


@dataclass(frozen=True, slots=True)
class TruthEvent:
    simulated_time: float
    event_type: str  # FAULT_INJECTED or FAULT_REPAIRED
    fault_id: str
    failure_mode: str
    asset_id: str
    sensor_id: str | None
    origin: str  # scenario, manual or autonomous


class TruthSink(Protocol):
    def sample(self, sample: TruthSample) -> None: ...
    def event(self, event: TruthEvent) -> None: ...


class MemoryTruthLog:
    def __init__(self) -> None:
        self.samples: list[TruthSample] = []
        self.events: list[TruthEvent] = []

    def sample(self, sample: TruthSample) -> None:
        self.samples.append(sample)

    def event(self, event: TruthEvent) -> None:
        self.events.append(event)


class JsonlTruthLog:
    def __init__(self, path: Path) -> None:
        self._file: TextIO = path.open("w", encoding="utf-8", newline="\n")

    def sample(self, sample: TruthSample) -> None:
        self._write("sample", asdict(sample))

    def event(self, event: TruthEvent) -> None:
        self._write("event", asdict(event))

    def _write(self, record: str, data: dict[str, Any]) -> None:
        self._file.write(json.dumps({"record": record, **data}) + "\n")

    def close(self) -> None:
        self._file.close()


class NullTruthLog:
    def sample(self, sample: TruthSample) -> None: ...
    def event(self, event: TruthEvent) -> None: ...
