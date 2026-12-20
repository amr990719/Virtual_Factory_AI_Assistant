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
from factory.domain.observation import ObservationFrame
from factory.plant.truth import JsonlTruthLog
from factory.runtime.pacing import PACES, PacedRunner
from factory.runtime.session import OutcomeDigest, SimulationSession, StepRecord


def main(argv: list[str] | None = None) -> int:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles may default to cp1252
    parser = argparse.ArgumentParser(prog="factory-sim", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="list the scenarios")
    run = commands.add_parser("run", help="run one scenario without the twin (open loop)")
    run.add_argument("scenario")
    run.add_argument("--seed", type=int, help="override the scenario's fixed seed")
    run.add_argument("--duration", type=float, help="simulated seconds")
    run.add_argument("--pace", type=float, choices=PACES, help="default: unpaced")
    run.add_argument("--out", type=Path, help="write run.json, frames.jsonl and truth.jsonl here")
    args = parser.parse_args(argv)

    config = load_config()
    if args.command == "list":
        for scenario_id, scenario in config.scenarios.items():
            print(f"{scenario_id:28} seed={scenario.seed}  {scenario.description}")
        return 0
    if args.scenario not in config.scenarios:
        parser.error(f"unknown scenario {args.scenario!r}; try `factory-sim list`")

    truth = None
    frames = None
    if args.out is not None:
        args.out.mkdir(parents=True, exist_ok=True)
        truth = JsonlTruthLog(args.out / "truth.jsonl")
        frames = (args.out / "frames.jsonl").open("w", encoding="utf-8", newline="\n")
    session = SimulationSession(config, args.scenario, seed=args.seed, truth=truth)
    duration = args.duration or config.scenarios[args.scenario].duration_s
    digest = OutcomeDigest()
    last: list[ObservationFrame] = []

    async def on_step(record: StepRecord) -> None:
        digest.add(record.frame)
        last[:] = [record.frame]
        if frames is not None:
            frames.write(json.dumps(asdict(record)) + "\n")

    started = time.perf_counter()
    asyncio.run(PacedRunner(session, args.pace, on_step).run(until_s=duration))
    wall_s = time.perf_counter() - started
    summary = {
        "run": asdict(session.run),
        "simulated_s": session.simulated_time,
        "wall_s": round(wall_s, 2),
        "outcome_digest": digest.hexdigest(),
        "production": asdict(last[0].production) if last else None,
    }
    if args.out is not None and truth is not None and frames is not None:
        truth.close()
        frames.close()
        (args.out / "run.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
