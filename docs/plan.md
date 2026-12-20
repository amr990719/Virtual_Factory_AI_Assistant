# Delivery plan

The full requirements are in [Spec.md](../Spec.md). Work stops after each milestone until the owner replies `continue`.

| # | Milestone | Status |
|---|---|---|
| 1 | Headless plant: configuration, SimPy flow, equations, sensors, faults, truth log | Done, see [test-results.md](test-results.md) |
| 2 | Twin: expected model, monitoring, control, maintenance planning, restart interlocks | Done, see [test-results.md](test-results.md) |
| 3 | PostgreSQL, outbox, Neo4j projection, API, WebSocket, JSON contract | Done, see [test-results.md](test-results.md) |
| 4 | Unity application | Next |
| 5 | AI assistant and evaluation set | |
| 6 | Full-stack verification, Windows build, documentation | |

## Milestone 4 approach

- A new Unity project in `unity-client/`, for Editor 6000.7.1f1 with URP. The old template in `Virtual_factory/` stays untouched.
- The client builds on the [contract](contract/README.md). Its examples serve as fixtures for Edit Mode and Play Mode tests, and the Compose stack for the real integration.
- First the connection, the snapshot store and the presentation clock, with tests. Then the floor and the views, then the dashboard.
- A WebSocket transport has to be chosen that works in the Editor and in a Windows build, and pinned.

## Open points

- No shipped scenario enables the autonomous failure schedule yet. It is tested, but only through test configurations.
- A dispatched engineer can't be recalled before the inspection ends, even when the fault clears by itself.

## Tools found on the development machine (2026-12-20)

| Tool | State | Used for |
|---|---|---|
| uv 0.13.6, Python 3.12.15 | Installed | Backend |
| Docker 29.7.2, Compose 5.3.1 | Working | Databases and the backend image |
| Unity 6000.7.1f1 (6.7), Windows and Web build support | Installed, Editor not running | Milestone 4 onwards |
| Unity CLI 1.4.0 | Installed | Preferred way to drive the Editor |
| MCP for Unity (CoplayDev) 10.3.0 | Configured, no Editor connected | Alternative to the CLI |
| Context7 MCP | Working | Library documentation |
| Neo4j skill for the Python driver | Used in Milestone 3 | Driver rules |
| Official Neo4j MCP | Not configured | Optional |

Not checked yet: the Unity license.

## Known risks

- **Graph and database tests need Docker.** They fail without it.
- **One engineer has the `cooling` skill.** Two cooling faults at once queue behind Ahmed. This is intended, because it exercises the queue, but it lengthens downtime.
