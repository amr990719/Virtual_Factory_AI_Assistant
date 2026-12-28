# Virtual factory

**Ask a factory why a machine stopped, and get an answer with the evidence behind it.**

This project is an AI assistant for a live digital twin. A simulated factory runs in real time. Its digital twin sees only the sensor readings, as it would in a real plant: it notices when a machine behaves abnormally, slows or stops it, sends an engineer, and restarts it when it is safe. The assistant lets you question all of this in plain English:

> *"Why was CNC-01 stopped?"* · *"Which engineer is repairing it, and how long has it been down?"* · *"Which machines depend on CONV-01?"*

**Why Neo4j?** The answer to "why" is rarely in one reading. It is in the connections: a sensor crossed a limit, which raised an alert, which made the twin stop the machine, which opened a work order for an engineer. Neo4j stores the factory as a knowledge graph of these connections, so the assistant can follow the chain from effect to cause, and from one stopped machine to everything that depends on it.

- **A closed loop:** the twin detects a fault, protects the machine, calls a simulated engineer and restarts production without an operator. It is evaluated against faults it was never told about.
- **A team of AI agents:** a LangGraph manager directs ten specialists, which turn a question into a checked, read-only Cypher query.
- **Answers you can check:** each answer comes from stored data and shows the queries and rows it rests on. The language model never sees the stored data, and the assistant can't control a machine.
- **A factory you can watch:** a 3D Unity application shows every machine, repair and alert live, and lets you cause a fault yourself.

Built with Python, FastAPI, SimPy, PostgreSQL, Neo4j, LangGraph and Unity.

---

A **simulation-backed digital twin prototype**: a small factory with 5 CNC machines, 3 robots, 2 conveyors, 20 sensors and 3 maintenance engineers.

Its physics and thresholds are illustrative. They are not calibrated for real industrial equipment. The twin uses the same equations as the simulated plant, which makes its job easier than it would be in a real factory.

**Status: Milestone 5 of 6.** The plant and the twin run in a backend with databases, a knowledge graph and a live API. A Unity application shows and controls them, and an assistant answers questions with evidence. It works with a deterministic router and has also been evaluated with Qwen3 32B on Amazon Bedrock. See the [plan](docs/plan.md).

![CNC-01 loses its cooling: it heats up, the twin slows it, stops it, has it repaired and restarts it](docs/images/closed-loop.gif)

*Seven simulated minutes, recorded from a live run at 10×: CNC-01 loses its cooling pump, and the twin notices, reacts and brings it back.*

## Quickstart

With Docker, in PowerShell or Bash:

```
cd deployment
cp .env.example .env
docker compose up --build
```

This starts the factory, PostgreSQL and Neo4j. Open `http://127.0.0.1:8000/docs` to try the API, or follow [operations.md](docs/operations.md), which also explains the settings and what happens when something fails.

Then open `unity-client/` in Unity 6000.7.1f1, open the scene `Assets/Factory/Scenes/Factory.unity` and press Play. The [guide](docs/unity-client.md) explains how to use the controls.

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

## What it looks like

| | |
|---|---|
| ![The whole factory during normal production](docs/images/factory.png) | ![CNC-01 glows red and has been stopped](docs/images/trip.png) |
| **Normal production.** Parts go from raw material through 5 CNC machines and 3 robots to finished goods. | **Trip.** CNC-01 passed 95 °C, so the twin stopped it. The green line is the temperature that the twin expected. |
| ![Ahmed repairs CNC-01](docs/images/repair.png) | ![Omar repairs the jammed conveyor](docs/images/conveyor-jam.png) |
| **Repair.** Ahmed works on CNC-01. It can't restart before every interlock is clear. | **Another fault.** CONV-01 has jammed: the belt stops, the motor current jumps, and the robots run out of parts. |
| ![The knowledge graph around CNC-01](docs/images/graph.png) | ![The assistant explains why CNC-01 was stopped](docs/images/assistant.png) |
| **Knowledge graph.** What CNC-01 is connected to, and what happened to it in this run. | **Assistant.** It explains why CNC-01 was stopped, with the evidence below the answer. |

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

## The assistant's workflow

The assistant is a [LangGraph](https://docs.langchain.com/oss/python/langgraph/overview) workflow: a manager directs ten specialist agents. Each specialist does one job and reports back, and the manager decides who works next.

```mermaid
flowchart TB
    Q([Question]) --> M{{"<b>manager</b><br/>divides the question<br/>and picks who works next"}}
    M --> A([Answer with evidence])

    M <--> U
    M <-->|"up to 3 tasks at once"| K
    M <-->|"demo mode or templates"| T
    M <--> E

    subgraph U["1 · Understand"]
        safety["<b>safety</b><br/>refuses commands<br/>and writes"]
        situation["<b>situation</b><br/>finds the run<br/>and the machines"]
        reference["<b>reference</b><br/>asks which machine<br/>is meant"]
    end
    subgraph K["2 · Query the graph"]
        writer["<b>query_writer</b><br/>writes and<br/>corrects Cypher"]
        checker["<b>query_checker</b><br/>lets only valid<br/>read-only queries through"]
        reader["<b>graph_reader</b><br/>runs the query"]
    end
    subgraph T["2 · Or answer without a model"]
        router["<b>router</b><br/>plans with<br/>fixed rules"]
        standard["<b>standard_answers</b><br/>runs the server's<br/>own queries"]
    end
    subgraph E["3 · Answer"]
        records["<b>records</b><br/>adds stored facts when<br/>a query found too little"]
        reporter["<b>reporter</b><br/>writes the answer<br/>from the evidence"]
    end

    classDef model fill:#ede9fe,stroke:#7c3aed,color:#1e1b4b
    classDef code fill:#e0f2fe,stroke:#0284c7,color:#0c4a6e
    class M,writer model
    class safety,situation,reference,checker,reader,router,standard,records,reporter code
```

Violet agents can use a language model, blue ones are plain code. For "How hot is CNC-04, and how many parts are finished?":

1. `safety` and `situation` check the question and find the run and CNC-04.
2. The manager can divide it into two tasks, which are worked on at the same time (only in Cypher-only mode, where the model writes every query).
3. For each task, `query_writer` writes a query, `query_checker` checks it, and `graph_reader` runs it. A refused query goes back to the writer with the reason, at most twice.
4. `reporter` writes one answer with two numbered parts.

The model never sees stored data or what a query found, and the assistant can't change anything in the factory. The code is in [workflow.py](backend/src/factory/ai/workflow.py), [manager.py](backend/src/factory/ai/manager.py) and [agents.py](backend/src/factory/ai/agents.py). See [the assistant](docs/assistant.md) for its modes, and [ADR 0023](docs/adr/0023-manager-and-specialists.md) for why it is built this way.

## Evaluation

### The assistant, on 1,500 questions with Claude Haiku 5.5

We asked the assistant 1,500 questions about 17 simulated runs, such as *"For how many seconds did CNC-04 run at reduced speed?"* or *"who dealt with the conveyor jam"*. Claude Haiku 5.5 was the language model that wrote its Cypher queries. The first round showed where it failed. We fixed the six main causes, and then asked every question again.

| | First round | After the fixes |
|---|---:|---:|
| **Right** | 1,317 (87.8 %) | **1,429 (95.3 %)** |
| Partly right | 79 | 32 |
| Wrong | 104 | 39 |
| Misleading (also counted as wrong or partly right) | 75 | 37 |

```mermaid
flowchart LR
    Q["1,500 questions"] --> A["<b>Assistant</b><br/>its real code, in<br/>Cypher-only mode"]
    A <-->|"prompt in,<br/>Cypher out"| H["<b>Claude Haiku 5.5</b><br/>writes the queries"]
    A <--> N[("Neo4j")]
    A --> G["<b>Grading</b><br/>exact match and rules,<br/>then judges"]
    P["Reference answers<br/>from the stored runs"] --> G
    G --> R["Right, partly right<br/>or wrong"]
```

1. **Known answers.** Every question had a reference answer from the stored runs, and the graph was compared with PostgreSQL first.
2. **Real workflow.** The assistant's own code checked and ran each query. Only the connection to the model was replaced: Haiku ran in Claude Code agents that exchanged files with the assistant, because no API endpoint for it was available.
3. **Grading.** Code marked every answer that it could prove right, and a judge graded the rest: see [How the answers are graded](#how-the-answers-are-graded).
4. **Fixes.** They came from the failures. For example, the assistant now explains that a healthy robot waits because the next conveyor is jammed, and says when half of a question isn't stored.

**How to read these numbers.** 95.3 % is on questions that the fixes were made for. On 60 new questions of the same kinds, 55 were right (92 %). Language models wrote the questions and graded about a third of the answers, and Opus also wrote the fixes. Questions that compare what several machines did at the same time are still the weakest. The [full report](eval/reports/ai_generated.md) has every group, the method and the limits.

### How the answers are graded

The same fact can be worded in many ways, so comparing rows isn't enough. Code grades first, and only what it can't prove right goes to a **judge**: a language model that compares the assistant's answer with the known truth. The judge isn't part of the app. It only runs after a test.

```mermaid
flowchart LR
    A["Answer"] --> C{"<b>Exact check</b><br/>expected rows<br/>or behaviour?"}
    C -->|yes| OK([Right])
    C -->|not proven| R{"<b>Rules</b><br/>has every<br/>fact needed?"}
    R -->|yes| OK
    R -->|not proven| J["<b>Two judges</b><br/>grade separately"]
    J -->|agree| G([Right, partly<br/>right or wrong])
    J -->|disagree| X["<b>Adjudicator</b><br/>settles it"] --> G

    classDef model fill:#ede9fe,stroke:#7c3aed,color:#1e1b4b
    classDef code fill:#e0f2fe,stroke:#0284c7,color:#0c4a6e
    class C,R code
    class J,X model
```

| Graded by, in the second round | Answers | Right | Partly right | Wrong |
|---|---:|---:|---:|---:|
| Code: exact check and rules | 991 | 991 | – | – |
| Two Claude Haiku 5.5 judges | 471 | 419 | 17 | 35 |
| Adjudicator, Claude Opus 5.6 | 38 | 19 | 15 | 4 |

- **What the judge sees:** the question, the true rows and the expected behaviour, next to the assistant's answer and its query.
- **What it decides:** whether a reader gets every fact that was asked for, and whether the answer would make them believe something false.
- **Can it be trusted?** The two judges gave the same grade for 487 of 508 answers (96 %). That shows they are consistent, not that they are right: Haiku also wrote the queries, and no grading by a person is recorded.

[How the assistant is evaluated](docs/evaluation.md) has the full process, real decisions of the judge, all limits and the commands to repeat it.

### Other results

| What was tested | Result | Report |
|---|---|---|
| The assistant with Qwen3 235B on Amazon Bedrock, on 120 sealed questions, each asked twice | 84 % right. Don't compare it with Haiku's score, because the questions differ | [ai_unseen_2.md](eval/reports/ai_unseen_2.md) |
| The twin, on five kinds of fault, 201 runs of each | Every fault detected, and no false alarm in 402 simulated hours | [twin.md](eval/reports/twin.md) |

All of this was measured on the simulated factory, not on real equipment.

## Documentation

- [Plan, status and tools](docs/plan.md)
- [Running the backend](docs/operations.md): settings, failures, retention, development
- [The Unity application](docs/unity-client.md): start, use, structure, tests
- [JSON contract](docs/contract/README.md): REST, live updates, schemas and examples
- [Knowledge graph](docs/graph-schema.md)
- [Plant equations, units and calibration](docs/plant-model.md)
- [What the twin detects and how it reacts](docs/twin-policy.md)
- [The assistant](docs/assistant.md): modes, questions, using a model
- [How the assistant is evaluated](docs/evaluation.md): the process, the judge and its limits
- [Twin evaluation](eval/reports/twin.md)
- [Assistant evaluation](eval/reports/ai.md)
- The assistant on new questions: [latest, with the versions that were tried](eval/reports/ai_unseen_2.md) and [before](eval/reports/ai_unseen.md)
- [Cypher-only execution accuracy](eval/reports/ai_cypher_only.md) and [coverage and generalization](eval/reports/ai_cypher_only_coverage.md)
- [Expanded knowledge graph data coverage](eval/reports/ai_graph_expanded_references.md), [live execution accuracy](eval/reports/ai_graph_expanded.md) and [conversation and generalization](eval/reports/ai_graph_expanded_coverage.md)
- [Test results](docs/test-results.md)
- [Decisions](docs/adr/)
- [Specification](Spec.md)
