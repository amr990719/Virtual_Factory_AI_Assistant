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

- The assistant's LLM mode has been measured with Qwen3 32B on Amazon Bedrock. The 2026-12-23 prompt investigation improved generated-query execution accuracy from 94/144 to 139/144 attempts. The selected single-request prompt prioritizes generated queries, and the broader live evaluation shows reduced template-routing accuracy (35/53). The [test results](test-results.md) describe the benchmark and the remaining errors.
- The optional Cypher-only LLM mode disables template selection and fallback. Its dedicated prompt reached 72/72 on one run of the existing generated-query benchmark and 143/144 across two runs. See the [execution report](../eval/reports/ai_cypher_only.md) and [coverage report](../eval/reports/ai_cypher_only_coverage.md) for graph coverage, conversational questions and fresh phrasing.
- The graph now also projects retained readings and machine history, recorded events, the simulation clock, latest metrics and production totals, and snapshot-based engineer, buffer and workpiece state. All 45 well-defined factory conversations and 113 generated-query references passed the independent [data coverage evaluation](../eval/reports/ai_graph_expanded_references.md). The [expanded live evaluation](../eval/reports/ai_graph_expanded.md) achieved 143/144 on the repeated benchmark, and the [conversation and generalization evaluation](../eval/reports/ai_graph_expanded_coverage.md) achieved 43/45 and 40/41 respectively, including 11/11 new operational questions.
- The assistant is a LangGraph workflow since 2026-12-24: a manager that directs ten specialists ([ADR 0023](adr/0023-manager-and-specialists.md)), recommended with Qwen3 235B. It answers about 84 % of [120 new questions](../eval/reports/ai_unseen_2.md) correctly. Four new versions of its prompt and workflow and another model (GLM-5) brought no measurable gain ([ADR 0024](adr/0024-prompt-model-and-graph-stay.md)). With Claude Haiku 5.5 it answered 88 % of [1,500 generated questions](../eval/reports/ai_generated.md), half of them of kinds that had failed before, and 95 % of the same questions with the six fixes from that report ([ADR 0025](adr/0025-the-server-says-what-a-query-cant.md)). The fixes were made for these questions, and they haven't been measured with the configured model on Bedrock. Weakest are now questions about what other machines did during a stop, and with several facts.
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
