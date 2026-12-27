# Virtual factory

A **simulation-backed digital twin prototype**: a small factory with 5 CNC machines, 3 robots, 2 conveyors, 20 sensors and 3 maintenance engineers.

Its physics and thresholds are illustrative. They are not calibrated for real industrial equipment. The twin uses the same equations as the simulated plant, which makes its job easier than it would be in a real factory.

**Status: Milestone 5 of 6.** The plant and the twin run in a backend with databases, a knowledge graph and a live API. A Unity application shows and controls them, and an assistant answers questions with evidence. It works with a deterministic router and has also been evaluated with Qwen3 32B on Amazon Bedrock. See the [plan](docs/plan.md).

## Quickstart

With Docker, in PowerShell or Bash:

```
cd deployment
cp .env.example .env
docker compose up --build
```

This starts the factory, PostgreSQL and Neo4j. Open `http://127.0.0.1:8000/docs` to try the API, or follow [operations.md](docs/operations.md), which also explains the settings and what happens when something fails.

Then open `unity-client/` in Unity 6000.7.1f1, open the scene `Assets/Factory/Scenes/Factory.unity` and press Play. The [guide](docs/unity-client.md) explains how to use the controls.

![The Unity application during a cooling failure](docs/images/advisory.png)

### Without Docker

The simulation also runs alone. You need [uv](https://docs.astral.sh/uv/). It installs Python 3.12 if necessary. The commands are the same in PowerShell and Bash.

```
cd backend
uv sync
uv run pytest -n auto -m "not integration"
uv run factory-sim list
uv run factory-sim run cooling_failure --out runs/demo
```

The last command simulates 600 seconds in a second or two. CNC-01 loses its cooling, and the printed timeline shows what the twin does about it: advisory, warning, derating, trip, repair and restart. It also writes to `runs/demo`:

| File | Content |
|---|---|
| `run.json` | Run ID, seed, configuration version, production totals, outcome digest |
| `steps.jsonl` | What the twin saw, concluded and decided, one line per simulated second |
| `truth.jsonl` | The simulator's hidden state and faults, for evaluation only |

Two runs with the same scenario, seed and configuration have the same outcome digest.
- `--pace 10` runs at 10× real time instead of as fast as possible.
- `--open-loop` switches the twin off: CNC-01 then keeps heating up and nobody repairs it.

To measure how well the twin detects faults, run `uv run python ../eval/twin_evaluation.py`. It takes about 10 minutes (less with `--seeds 20`) and writes the [report](eval/reports/twin.md).

## Architecture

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
    API --> AI[Assistant: read-only]
    AI --> KG
    AI --> DB
    AI -.->|optional, only plans| LLM[Language model]
```

## Documentation

- [Plan, status and tools](docs/plan.md)
- [Running the backend](docs/operations.md): settings, failures, retention, development
- [The Unity application](docs/unity-client.md): start, use, structure, tests
- [JSON contract](docs/contract/README.md): REST, live updates, schemas and examples
- [Knowledge graph](docs/graph-schema.md)
- [Plant equations, units and calibration](docs/plant-model.md)
- [What the twin detects and how it reacts](docs/twin-policy.md)
- [The assistant](docs/assistant.md): modes, questions, using a model
- [Twin evaluation](eval/reports/twin.md)
- [Assistant evaluation](eval/reports/ai.md)
- The assistant on new questions: [latest, with the versions that were tried](eval/reports/ai_unseen_2.md) and [before](eval/reports/ai_unseen.md)
- [Cypher-only execution accuracy](eval/reports/ai_cypher_only.md) and [coverage and generalization](eval/reports/ai_cypher_only_coverage.md)
- [Expanded knowledge graph data coverage](eval/reports/ai_graph_expanded_references.md), [live execution accuracy](eval/reports/ai_graph_expanded.md) and [conversation and generalization](eval/reports/ai_graph_expanded_coverage.md)
- [Test results](docs/test-results.md)
- [Decisions](docs/adr/)
- [Specification](Spec.md)
