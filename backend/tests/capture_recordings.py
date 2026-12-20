"""Records whole runs as live messages, for the tests of the Unity client. Needs no database.

From backend/:  uv run python tests/capture_recordings.py

Each file has one `StateMessage` per line: first a snapshot, then an update per step. Run IDs and
wall-clock times are fixed, so an unchanged simulation gives an unchanged file.
"""

import gzip
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from factory.contract import models as m
from factory.contract.build import SnapshotBuilder, build_events
from factory.domain.config import load_config
from factory.runtime.session import SimulationSession

FIXTURES = Path(__file__).resolve().parents[2] / "unity-client" / "TestData"
RECORDINGS = {"cooling_failure": 600, "conveyor_jam": 400, "sensor_dropout": 120}
START = datetime(2026, 1, 1, tzinfo=UTC)


def status(run_id: str, sequence: int) -> m.RuntimeStatus:
    return m.RuntimeStatus(
        state="RUNNING",
        paused=False,
        pace=1.0,
        problem=None,
        dropped_wall_s=0.0,
        projection=m.ProjectionStatus(
            available=True,
            run_id=run_id,
            projected_sequence=sequence,
            lag_steps=0,
            lag_wall_s=0.0,
            pending_changes=0,
            updated_at_utc=START.isoformat(),
            error=None,
        ),
        ai_mode="UNAVAILABLE",
    )


def record(scenario_id: str, steps: int) -> list[str]:
    config = load_config()
    session = SimulationSession(config, scenario_id)
    builder = SnapshotBuilder(config)
    run = replace(session.run, run_id=f"recorded-{scenario_id}", started_at_utc=START.isoformat())
    lines = []
    for sequence in range(1, steps + 1):
        at = (START + timedelta(seconds=sequence)).isoformat()
        step = replace(session.step(), run_id=run.run_id, recorded_at_utc=at)
        message = m.StateMessage(
            type="snapshot" if sequence == 1 else "update",
            status=status(run.run_id, sequence),
            snapshot=builder.snapshot(run, step, session.floor()),
            events=build_events(step),
        )
        lines.append(message.model_dump_json())
    return lines


def main() -> None:
    FIXTURES.mkdir(parents=True, exist_ok=True)
    for scenario_id, steps in RECORDINGS.items():
        text = "\n".join(record(scenario_id, steps)) + "\n"
        path = FIXTURES / f"{scenario_id}.jsonl.gz"
        path.write_bytes(gzip.compress(text.encode(), mtime=0))
        print(f"{path.name}: {steps} steps, {len(text) / 1e6:.1f} MB, {path.stat().st_size} bytes")


if __name__ == "__main__":
    main()
