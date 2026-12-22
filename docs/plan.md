# Delivery plan

The full requirements are in [Spec.md](../Spec.md). Work stops after each milestone until the owner replies `continue`.

| # | Milestone | Status |
|---|---|---|
| 1 | Headless plant: configuration, SimPy flow, equations, sensors, faults, truth log | Done, see [test-results.md](test-results.md) |
| 2 | Twin: expected model, monitoring, control, maintenance planning, restart interlocks | Done, see [test-results.md](test-results.md) |
| 3 | PostgreSQL, outbox, Neo4j projection, API, WebSocket, JSON contract | Done, see [test-results.md](test-results.md) |
| 4 | Unity application | Done, see [test-results.md](test-results.md) |
| 5 | AI assistant and evaluation set | Done, see [test-results.md](test-results.md) |
| 6 | Full-stack verification, Windows build, documentation | Next |

## Milestone 6 approach

- Run every demo scenario and the whole Definition of Done against the Compose stack, from a clean checkout.
- Build the Windows application again and drive it, including the assistant.
- Finish the documentation for somebody who has never seen the project.

## Open points

- The assistant's LLM mode has been measured with one real model, Qwen3 32B on Amazon Bedrock: templates work. Its generated queries are mostly right since the prompt was fixed (2026-12-22), but it often picks a template instead of writing one, and the wording that decides this trades template phrasings against generated queries. A stronger model hasn't been tried.
- No shipped scenario enables the autonomous failure schedule yet. It is tested, but only through test configurations.
- A dispatched engineer can't be recalled before the inspection ends, even when the fault clears by itself.

## Tools found on the development machine (2026-12-20)

| Tool | State | Used for |
|---|---|---|
| uv 0.13.6, Python 3.12.15 | Installed | Backend |
| Docker 29.7.2, Compose 5.3.1 | Working | Databases and the backend image |
| Unity 6000.7.1f1 (6.7), Windows and Web build support | Working, license Unity Personal. Windows builds use Mono only | Unity application |
| Unity CLI 1.4.0 | Working | Drives the Editor: compiling, tests, pictures, builds |
| MCP for Unity (CoplayDev) 10.3.0 | Configured, not used | Alternative to the CLI |
| Context7 MCP | Working | Library documentation |
| Neo4j skill for the Python driver | Used in Milestone 3 | Driver rules |
| Official Neo4j MCP | Not configured | Optional |

## Known risks

- **Graph and database tests need Docker.** They fail without it.
- **One engineer has the `cooling` skill.** Two cooling faults at once queue behind Ahmed. This is intended, because it exercises the queue, but it lengthens downtime.
