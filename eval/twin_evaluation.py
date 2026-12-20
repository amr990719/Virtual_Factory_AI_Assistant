"""Twin evaluation: what the twin reported, compared with the simulator's truth log.

From `backend/`: uv run python ../eval/twin_evaluation.py

Writes `eval/reports/twin.md`. Every scenario runs with its own seed and with many others. The
results are deterministic: the same code, configuration and seeds give the same report.
"""

import argparse
import json
import os
from collections.abc import Callable, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from statistics import fmean, median

from factory.domain.config import FactoryConfig, load_config
from factory.domain.enums import MaintenanceEventType
from factory.domain.events import AlertKind, AlertRaised, ControlDecision, Severity
from factory.plant.truth import MemoryTruthLog, TruthEvent
from factory.runtime.session import SimulationSession

REPORTS = Path(__file__).parent / "reports"
FAULT_SCENARIOS = (
    "cooling_failure",
    "cooling_degraded",
    "bearing_wear",
    "conveyor_jam",
    "sensor_dropout",
)
NOMINAL = "nominal_baseline"
REACTIVE, PREDICTIVE = "cooling_failure", "cooling_failure_predictive"
# Longer than the scenarios, so that the parts held up by the stop have left the line again.
POLICY_HORIZON_S = 1800.0


@dataclass(frozen=True, slots=True)
class Alert:
    time: float
    asset_id: str
    kind: str
    severity: str
    suspected: str | None


@dataclass(frozen=True, slots=True)
class Detection:
    """One injected fault, and when the twin noticed. Times are seconds after the injection."""

    scenario: str
    seed: int
    failure_mode: str
    injected_at: float
    first_alert_s: float | None
    first_suspicion: str | None
    advisory_s: float | None
    warning_s: float | None  # 85 °C or 4.5 mm/s limit
    critical_s: float | None
    confirmed_s: float | None  # an inspection found this very cause
    repaired_s: float | None
    restarted_s: float | None
    below_restart_limit_s: float | None  # CNC: first reading below 75 °C after the trip


@dataclass(frozen=True, slots=True)
class Run:
    scenario: str
    seed: int
    simulated_s: float
    detections: tuple[Detection, ...]
    false_alarms: tuple[Alert, ...]
    tripped: bool
    downtime_s: dict[str, float]
    parts_finished: int


def execute(config: FactoryConfig, scenario: str, seed: int, duration_s: float) -> Run:
    truth = MemoryTruthLog()
    session = SimulationSession(config, scenario, seed=seed, truth=truth)
    alerts: list[Alert] = []
    confirmed: dict[tuple[str, str], float] = {}
    started: dict[str, float] = {}
    temperatures: dict[str, list[tuple[float, float]]] = {}
    frame = None
    while session.simulated_time < duration_s:
        record = session.step()
        frame = record.frame
        for event in record.events:
            match event.payload:
                case AlertRaised(a):
                    alerts.append(
                        Alert(a.raised_at, a.asset_id, a.kind, a.severity, a.suspected or None)
                    )
                case ControlDecision(action="StartAsset"):
                    started.setdefault(event.asset_id, event.simulated_time)
                case _:
                    pass
        for done in frame.maintenance_events:
            if done.event_type is MaintenanceEventType.INSPECTION_FINDING:
                for mode in done.failure_modes:
                    confirmed.setdefault((done.asset_id, mode), done.occurred_at)
        for asset_id in {a.asset_id for a in alerts}:
            reading = frame.readings.get(f"{asset_id}-TEMP")
            if reading is not None and reading.value is not None:
                temperatures.setdefault(asset_id, []).append((frame.simulated_time, reading.value))
    assert frame is not None

    injected = [e for e in truth.events if e.event_type == "FAULT_INJECTED"]
    repaired = {
        e.fault_id: e.simulated_time for e in truth.events if e.event_type != "FAULT_INJECTED"
    }
    detections = tuple(
        _detection(
            scenario,
            seed,
            fault,
            alerts,
            confirmed.get((fault.asset_id, fault.failure_mode)),
            repaired.get(fault.fault_id),
            started.get(fault.asset_id),
            temperatures.get(fault.asset_id, []),
        )
        for fault in injected
    )
    return Run(
        scenario=scenario,
        seed=seed,
        simulated_s=session.simulated_time,
        detections=detections,
        false_alarms=tuple(a for a in alerts if not _explained(a, injected, repaired)),
        tripped=any(a.severity == Severity.CRITICAL for a in alerts),
        downtime_s={asset_id: tags.downtime_s for asset_id, tags in frame.tags.items()},
        parts_finished=frame.production.parts_finished,
    )


def _explained(alert: Alert, injected: list[TruthEvent], repaired: dict[str, float]) -> bool:
    """Was there a fault on this asset at that moment, according to the truth log?"""
    return any(
        f.asset_id == alert.asset_id
        and f.simulated_time <= alert.time <= repaired.get(f.fault_id, float("inf"))
        for f in injected
    )


def _detection(
    scenario: str,
    seed: int,
    fault: TruthEvent,
    alerts: list[Alert],
    confirmed: float | None,
    repaired: float | None,
    restarted: float | None,
    temperatures: list[tuple[float, float]],
) -> Detection:
    start = fault.simulated_time
    mine = [a for a in alerts if a.asset_id == fault.asset_id and a.time >= start]

    def first(kind: AlertKind, severity: Severity) -> float | None:
        times = (a.time - start for a in mine if a.kind == kind and a.severity == severity)
        return next(times, None)

    def after(time: float | None) -> float | None:
        return None if time is None else time - start

    critical = next((a.time for a in mine if a.severity == Severity.CRITICAL), None)
    cool = None
    if critical is not None:
        cool = next((t for t, value in temperatures if t > critical and value < 75.0), None)
    return Detection(
        scenario=scenario,
        seed=seed,
        failure_mode=fault.failure_mode,
        injected_at=start,
        first_alert_s=mine[0].time - start if mine else None,
        first_suspicion=mine[0].suspected if mine else None,
        advisory_s=first(AlertKind.RESIDUAL, Severity.ADVISORY),
        warning_s=first(AlertKind.LIMIT, Severity.WARNING),
        critical_s=after(critical),
        confirmed_s=after(confirmed),
        repaired_s=after(repaired),
        restarted_s=after(restarted),
        below_restart_limit_s=after(cool),
    )


# --- Running ---


def _job(job: tuple[str, int, float]) -> Run:
    return execute(load_config(), *job)


def run_all(seed_count: int, workers: int) -> dict[str, list[Run]]:
    config = load_config()
    seeds = {
        name: [scenario.seed, *range(seed_count)] for name, scenario in config.scenarios.items()
    }
    jobs: dict[str, list[tuple[str, int, float]]] = {
        name: [(name, seed, config.scenarios[name].duration_s) for seed in seeds[name]]
        for name in (NOMINAL, *FAULT_SCENARIOS)
    }
    # The policy comparison uses the same seeds for the reactive, predictive and fault-free runs.
    for name in (REACTIVE, PREDICTIVE, NOMINAL):
        jobs[f"policy:{name}"] = [(name, seed, POLICY_HORIZON_S) for seed in seeds[REACTIVE]]
    with ProcessPoolExecutor(workers) as pool:
        flat = list(pool.map(_job, [j for group in jobs.values() for j in group], chunksize=4))
    results = iter(flat)
    return {name: [next(results) for _ in group] for name, group in jobs.items()}


# --- Reporting ---


def spread(values: Sequence[float | None], digits: int = 0) -> str:
    known = [v for v in values if v is not None]
    if not known:
        return "–"
    text = f"{median(known):.{digits}f} ({min(known):.{digits}f} to {max(known):.{digits}f})"
    missing = len(values) - len(known)
    return text + (f", absent in {missing}" if missing else "")


def share(values: Sequence[bool]) -> str:
    return f"{sum(values)} of {len(values)}"


def table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    lines = [header, ["---"] * len(header), *rows]
    return ["| " + " | ".join(line) + " |" for line in lines] + [""]


def report(results: dict[str, list[Run]], config: FactoryConfig, seed_count: int) -> str:
    lines = [
        "# Twin evaluation",
        "",
        "Generated by `eval/twin_evaluation.py`. Don't edit by hand. The factory is simulated and "
        "its parameters are illustrative, so these numbers say nothing about real equipment.",
        "",
        f"- Configuration version: `{config.version}`",
        f"- Seeds: each scenario's own, plus 0 to {seed_count - 1}",
        "- Spreads are written as median (minimum to maximum), in simulated seconds unless noted",
        "",
        *_detection_section(results),
        *_false_alarm_section(results),
        *_policy_section(results),
        *_calibration_section(results[REACTIVE]),
        "## Limits of this evaluation",
        "",
        "- The twin's model uses the plant's own equations with the nominal parameters. A real "
        "factory has model error, which would mean later detection or more false alarms.",
        "- Each failure mode is tested at one place and one severity: the shipped scenario.",
        "- Seeds change sensor noise and bias, part loads, and inspection and repair times. "
        "They don't change when or where a fault starts.",
        "",
    ]
    return "\n".join(lines)


def _detection_section(results: dict[str, list[Run]]) -> list[str]:
    rows, causes = [], []
    for name in FAULT_SCENARIOS:
        found = [d for run in results[name] for d in run.detections]
        lead = [
            None if d.advisory_s is None or d.warning_s is None else d.warning_s - d.advisory_s
            for d in found
        ]
        has_limit = any(d.warning_s is not None for d in found)
        rows.append(
            [
                f"`{found[0].failure_mode}`",
                share([d.first_alert_s is not None for d in found]),
                spread([d.first_alert_s for d in found]),
                spread([d.warning_s for d in found]) if has_limit else "–",
                spread(lead) if any(v is not None for v in lead) else "–",
            ]
        )
        guesses = sorted({d.first_suspicion or "none" for d in found})
        causes.append(
            [
                f"`{found[0].failure_mode}`",
                ", ".join(f"`{g}`" for g in guesses),
                share([d.confirmed_s is not None for d in found]),
                spread([d.repaired_s for d in found]),
            ]
        )
    return [
        "## Detection",
        "",
        "Times count from the moment the truth log says the fault began.",
        "",
        *table(
            [
                "Failure mode",
                "Detected",
                "First alert",
                "Warning limit",
                "Advisory before the warning limit",
            ],
            rows,
        ),
        *table(
            ["True cause", "Suspected at the first alert", "Confirmed by inspection", "Repaired"],
            causes,
        ),
    ]


def _false_alarm_section(results: dict[str, list[Run]]) -> list[str]:
    nominal = results[NOMINAL]
    hours = sum(r.simulated_s for r in nominal) / 3600
    alarms = sum(len(r.false_alarms) for r in nominal)
    others = [r for name in FAULT_SCENARIOS for r in results[name]]
    stray = sum(len(r.false_alarms) for r in others)
    text = f"**{alarms} false alarms in {hours:.0f} simulated hours** of `{NOMINAL}`"
    if alarms:
        text += f", or {alarms / hours:.3f} per hour."
    else:
        text += (
            f": 0 per hour. With none seen, the 95 % upper bound is about {3 / hours:.3f} per hour."
        )
    return [
        "## False alarms",
        "",
        text,
        "",
        f"In the {len(others)} fault runs, {stray} alerts were on an asset that had no fault "
        "at that moment.",
        "",
    ]


def _policy_section(results: dict[str, list[Run]]) -> list[str]:
    reactive, predictive, nominal = (
        results[f"policy:{name}"] for name in (REACTIVE, PREDICTIVE, NOMINAL)
    )

    def pairs(value: Callable[[Run, Run], float]) -> tuple[list[float], list[float]]:
        return (
            [value(run, base) for run, base in zip(reactive, nominal, strict=True)],
            [value(run, base) for run, base in zip(predictive, nominal, strict=True)],
        )

    down = pairs(lambda run, _: run.downtime_s["CNC-01"])
    lost = pairs(lambda run, base: base.parts_finished - run.parts_finished)
    better = [p < r for r, p in zip(*down, strict=True)]
    rows = [
        [
            "Runs with a critical trip",
            share([r.tripped for r in reactive]),
            share([r.tripped for r in predictive]),
        ],
        ["CNC-01 downtime, scenario seed (s)", f"{down[0][0]:.0f}", f"{down[1][0]:.0f}"],
        ["CNC-01 downtime, all seeds (s)", spread(down[0]), spread(down[1])],
        ["Lost parts, scenario seed", f"{lost[0][0]:.0f}", f"{lost[1][0]:.0f}"],
        ["Lost parts, all seeds", spread(lost[0]), spread(lost[1])],
        ["Lost parts, mean of all seeds", f"{fmean(lost[0]):.1f}", f"{fmean(lost[1]):.1f}"],
    ]
    saved = [r - p for r, p in zip(*down, strict=True)]
    return [
        "## Early inspection compared with waiting for the trip",
        "",
        f"The same fault and seeds, over {POLICY_HORIZON_S:.0f} s. Lost parts are the finished "
        "parts of a fault-free run with the same seed minus those of the run.",
        "",
        *table(["", f"`{REACTIVE}`", f"`{PREDICTIVE}`"], rows),
        f"Early inspection had less downtime in {share(better)} seed pairs, "
        f"and saved {spread(saved)} s.",
        "",
    ]


def _calibration_section(runs: list[Run]) -> list[str]:
    found = [d for run in runs for d in run.detections]
    targets: list[tuple[str, str, list[float | None], float, float]] = [
        ("Advisory after the fault", "20 to 60", [d.advisory_s for d in found], 20, 60),
        ("Warning after the fault", "60 to 120", [d.warning_s for d in found], 60, 120),
        (
            "Trip after the warning",
            "120 to 240",
            [_gap(d.critical_s, d.warning_s) for d in found],
            120,
            240,
        ),
        (
            "Repair finished after the first reading below 75 °C",
            "above 0",
            [_gap(d.repaired_s, d.below_restart_limit_s) for d in found],
            0.001,
            float("inf"),
        ),
        (
            "Restart, from the start of the run",
            "below 600",
            [None if d.restarted_s is None else d.injected_at + d.restarted_s for d in found],
            0,
            599.999,
        ),
    ]
    rows = [
        [
            name,
            target,
            f"{values[0]:.0f}" if values[0] is not None else "–",
            spread(values),
            share([v is not None and low <= v <= high for v in values]),
        ]
        for name, target, values, low, high in targets
    ]
    return [
        "## Calibration targets for `cooling_failure`",
        "",
        *table(["Target", "Wanted (s)", "Scenario seed", "All seeds", "Met"], rows),
    ]


def _gap(later: float | None, earlier: float | None) -> float | None:
    return None if later is None or earlier is None else later - earlier


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=int, default=200, help="extra seeds for each scenario")
    parser.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) // 2))
    parser.add_argument("--out", type=Path, default=REPORTS)
    parser.add_argument("--raw", type=Path, help="also write the results of every run as JSON")
    args = parser.parse_args()
    if args.seeds < 1 or args.workers < 1:
        parser.error("--seeds and --workers must be at least 1")
    results = run_all(args.seeds, args.workers)
    args.out.mkdir(parents=True, exist_ok=True)
    text = report(results, load_config(), args.seeds)
    (args.out / "twin.md").write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {args.out / 'twin.md'}")
    if args.raw is not None:
        runs = {name: [asdict(run) for run in group] for name, group in results.items()}
        args.raw.write_text(json.dumps(runs) + "\n", encoding="utf-8", newline="\n")
        print(f"wrote {args.raw}")


if __name__ == "__main__":
    main()
