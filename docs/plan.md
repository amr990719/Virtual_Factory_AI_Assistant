# Delivery plan

The full requirements are in [Spec.md](../Spec.md). Work stops after each milestone until the owner replies `continue`.

| # | Milestone | Status |
|---|---|---|
| 1 | Headless plant: configuration, SimPy flow, equations, sensors, faults, truth log | Done, see [test-results.md](test-results.md) |
| 2 | Twin: expected model, monitoring, control, maintenance planning, restart interlocks | Done, see [test-results.md](test-results.md) |
| 3 | PostgreSQL, outbox, Neo4j projection, API, WebSocket, JSON contract | Next |
| 4 | Unity application | |
| 5 | AI assistant and evaluation set | |
| 6 | Full-stack verification, Windows build, documentation | |

## Milestone 3 approach

- PostgreSQL is written once per step, in one transaction: the frame, the twin's events and work orders, and the graph outbox. A failed write pauses the simulation.
- `StepRecord` in `factory.runtime.session` is what gets stored and streamed. It already separates observations, the twin's conclusions and the operator's commands, with the reason for any rejection.
- Neo4j is filled from the outbox, so a graph failure never stops the control loop.
- The API submits operator commands through `SimulationSession.submit()`, which applies the twin's interlocks.
- Unpaced runs must not be slowed by a transaction per step: measure, and batch if needed.

## Open points from the first two milestones

- No shipped scenario enables the autonomous failure schedule yet. It is tested, but only through test configurations.
- A dispatched engineer can't be recalled before the inspection ends, even when the fault clears by itself.

## Tools found on the development machine (2026-12-20)

| Tool | State | Used for |
|---|---|---|
| uv 0.13.6, Python 3.12.15 | Installed | Backend |
| Docker 29.7.2, Compose 5.3.1 | Installed, engine not running | Milestone 3 onwards: start Docker Desktop first |
| Unity 6000.7.1f1 (6.7), Windows and Web build support | Installed, Editor not running | Milestone 4 onwards |
| Unity CLI 1.4.0 | Installed | Preferred way to drive the Editor |
| MCP for Unity (CoplayDev) 10.3.0 | Configured, no Editor connected | Alternative to the CLI |
| Context7 MCP | Working | Library documentation |
| Neo4j data-modelling MCP, Neo4j skills | Configured, not used yet | Milestone 3 |
| Official Neo4j MCP | Not configured | Optional |

Not checked yet: the Unity license, and whether this host can run the containers.

## Known risks

- **Graph and database tests need Docker.** Milestone 3 can't be called done without them.
- **One engineer has the `cooling` skill.** Two cooling faults at once queue behind Ahmed. This is intended, because it exercises the queue, but it lengthens downtime.
