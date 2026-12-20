# Delivery plan

The full requirements are in [Spec.md](../Spec.md). Work stops after each milestone until the owner replies `continue`.

| # | Milestone | Status |
|---|---|---|
| 1 | Headless plant: configuration, SimPy flow, equations, sensors, faults, truth log | Done, see [test-results.md](test-results.md) |
| 2 | Twin: expected model, monitoring, control, maintenance planning, restart interlocks | Next |
| 3 | PostgreSQL, outbox, Neo4j projection, API, WebSocket, JSON contract | |
| 4 | Unity application | |
| 5 | AI assistant and evaluation set | |
| 6 | Full-stack verification, Windows build, documentation | |

## Milestone 2 approach

- `factory.twin` implements the `Controller` protocol in `factory.runtime.session`: one `ObservationFrame` in, commands for the next step out.
- The expected-behaviour model reuses the thermal equations in `factory.domain.equations` with nominal parameters, driven by the observed tags.
- Twin policy (thresholds, hold times, derating, early inspection) goes into `backend/config/twin.yaml`.
- The §5 calibration targets are repeated with the real twin. Until then they rest on a scripted controller in `backend/tests/support/policy.py`.
- `early_inspection` is already a scenario setting, but nothing reads it yet.
- The restart interlock is the twin's job. The plant accepts a start on any stopped machine that isn't locked out, even with an unrepaired fault.
- A dispatched engineer can't be recalled before the inspection ends. Decide whether the twin needs that.
- No shipped scenario enables the autonomous failure schedule yet. It is tested, but only through a test configuration.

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
