# Virtual factory

A **simulation-backed digital twin prototype**: a small factory with 5 CNC machines, 3 robots, 2 conveyors, 20 sensors and 3 maintenance engineers.

Its physics and thresholds are illustrative. They are not calibrated for real industrial equipment. The twin uses the same equations as the simulated plant, which makes its job easier than it would be in a real factory.

**Status: Milestone 1 of 6.** The headless plant works. The twin, databases, API, Unity application and AI assistant don't exist yet. See the [plan](docs/plan.md).

## Quickstart

You need [uv](https://docs.astral.sh/uv/). It installs Python 3.12 if necessary. The commands are the same in PowerShell and Bash.

```
cd backend
uv sync
uv run pytest
uv run factory-sim list
uv run factory-sim run cooling_failure --out runs/demo
```

The last command simulates 600 seconds in under a second, and writes to `runs/demo`:

| File | Content |
|---|---|
| `run.json` | Run ID, seed, configuration version, production totals, outcome digest |
| `frames.jsonl` | Everything the twin will be allowed to see, one line per simulated second |
| `truth.jsonl` | The simulator's hidden state and faults, for evaluation only |

Two runs with the same scenario, seed and configuration have the same outcome digest. Add `--pace 10` to run at 10× real time instead of as fast as possible.

There is no controller yet, so faults run their course: in `cooling_failure`, CNC-01 keeps heating up and nobody repairs it.

## Architecture (target)

```mermaid
flowchart LR
    UI[Unity app] <--> API[FastAPI]
    API --> PLANT
    subgraph Owner[Simulation owner: one process, one clock]
        PLANT[Plant: SimPy and machine equations] -->|observations| TWIN[Twin]
        TWIN -->|commands| PLANT
    end
    PLANT -.->|evaluation only| TRUTH[(truth log)]
    Owner --> DB[(PostgreSQL)] --> KG[(Neo4j)]
    API --> AI[AI assistant]
    AI --> KG
    AI --> DB
```

## Documentation

- [Plan, status and tools](docs/plan.md)
- [Plant equations, units and calibration](docs/plant-model.md)
- [Test results](docs/test-results.md)
- [Decisions](docs/adr/)
- [Specification](Spec.md)
