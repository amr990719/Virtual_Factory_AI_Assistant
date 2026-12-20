"""Headless runs from the command line: `factory-sim list` and `factory-sim run <scenario>`."""

import argparse
import asyncio
import io
import json
import sys
import time
from dataclasses import asdict
from pathlib import Path

from factory.domain.config import load_config
from factory.domain.events import (
    AlertCleared,
    AlertRaised,
    ControlDecision,
    EpisodeClosed,
    FactoryEvent,
    RestartEvaluated,
    WorkOrderChanged,
)
from factory.plant.truth import JsonlTruthLog
from factory.runtime.pacing import PACES, PacedRunner
from factory.runtime.session import OutcomeDigest, SimulationSession, StepRecord


def describe(event: FactoryEvent) -> str | None:
    """One line for the events that tell the story of a run, None for the rest."""
    match event.payload:
        case AlertRaised(alert):
            expected = "" if alert.expected is None else f", expected {alert.expected:.1f}"
            suspected = f", suspected {alert.suspected}" if alert.suspected else ""
            text = (
                f"{alert.severity} ({alert.basis.lower()}): {alert.message}: "
                f"{alert.value:.1f} {alert.unit}, limit {alert.threshold:g}{expected}{suspected}"
            )
        case AlertCleared(rule_id=rule_id, reason=reason):
            text = f"cleared {rule_id.split(':', 1)[1]}: {reason}"
        case ControlDecision(action=action, value=value, reason=reason):
            text = f"{action}{'' if value is None else f' {value:g}'}: {reason}"
        case WorkOrderChanged(order, note):
            who = f" {order.engineer_id}" if order.engineer_id else ""
            text = f"{order.work_order_id} {order.status} ({order.priority}){who}: {note}"
        case RestartEvaluated(allowed, checks):
            failed = ", ".join(name for name, ok in checks.items() if not ok)
            text = "restart allowed" if allowed else f"restart blocked: {failed}"
        case EpisodeClosed(outcome=outcome):
            text = f"episode closed: {outcome}"
        case _:
            return None
    return f"{event.simulated_time:7.0f} s  {event.asset_id:9} {text}"


def main(argv: list[str] | None = None) -> int:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles may default to cp1252
    parser = argparse.ArgumentParser(prog="factory-sim", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="list the scenarios")
    run = commands.add_parser("run", help="run one scenario and print what the twin did")
    run.add_argument("scenario")
    run.add_argument("--open-loop", action="store_true", help="run the plant without the twin")
    run.add_argument("--seed", type=int, help="override the scenario's fixed seed")
    run.add_argument("--duration", type=float, help="simulated seconds")
    run.add_argument("--pace", type=float, choices=PACES, help="default: unpaced")
    run.add_argument("--out", type=Path, help="write run.json, steps.jsonl and truth.jsonl here")
    args = parser.parse_args(argv)

    config = load_config()
    if args.command == "list":
        for scenario_id, scenario in config.scenarios.items():
            print(f"{scenario_id:28} seed={scenario.seed}  {scenario.description}")
        return 0
    if args.scenario not in config.scenarios:
        parser.error(f"unknown scenario {args.scenario!r}; try `factory-sim list`")

    truth = None
    steps = None
    if args.out is not None:
        args.out.mkdir(parents=True, exist_ok=True)
        truth = JsonlTruthLog(args.out / "truth.jsonl")
        steps = (args.out / "steps.jsonl").open("w", encoding="utf-8", newline="\n")
    session = SimulationSession(
        config, args.scenario, seed=args.seed, truth=truth, closed_loop=not args.open_loop
    )
    duration = args.duration or config.scenarios[args.scenario].duration_s
    digest = OutcomeDigest()
    last: list[StepRecord] = []

    async def on_step(record: StepRecord) -> None:
        digest.add(record)
        last[:] = [record]
        for event in record.events:
            if line := describe(event):
                print(line)
        if steps is not None:
            steps.write(json.dumps(asdict(record)) + "\n")

    started = time.perf_counter()
    asyncio.run(PacedRunner(session, args.pace, on_step).run(until_s=duration))
    wall_s = time.perf_counter() - started
    summary = {
        "run": asdict(session.run),
        "closed_loop": not args.open_loop,
        "simulated_s": session.simulated_time,
        "wall_s": round(wall_s, 2),
        "outcome_digest": digest.hexdigest(),
        "production": asdict(last[0].frame.production) if last else None,
    }
    if args.out is not None and truth is not None and steps is not None:
        truth.close()
        steps.close()
        (args.out / "run.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
