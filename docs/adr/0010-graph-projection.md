# 0010: The graph is filled from an outbox and repairs itself

**Status:** accepted, 2026-12-20

**Context.** Neo4j explains what happened, but nothing in the control loop may depend on it. PostgreSQL and Neo4j can't share a transaction.

**Decision.** A step that changes something the graph shows adds one row to `graph_outbox`, in its own transaction. A projector in the backend process applies the rows in order. [graph-schema.md](../graph-schema.md#how-it-stays-consistent) explains how it handles repeated, late and missing entries.

- The order of changes is the outbox number, not the simulated time. It grows across runs, which lets one number protect every node.
- A marker node records the database and the last entry the graph has seen. It makes a lost, replaced or half-rebuilt graph visible, and the projector then rebuilds it without being asked. The projector checks it with every batch, because a new marker on an incomplete graph would hide the gap for good.
- Every answer from the graph is checked against the marker after the query. During a rebuild the answer is 503, since an empty result would pass for a fact.
- A PostgreSQL advisory lock keeps a rebuild from the command line and the running projector apart.
- The outbox is never pruned, because a rebuild needs all of it. It only grows when a state changes, not with every step.

**Alternatives.** A message broker would add a service without solving the problem of the two databases. Writing to Neo4j from the step itself would make the simulation wait for it.

**Consequences.** The graph is behind by a moment. So every answer from it carries the step it is complete up to, and the client shows the lag.

**Extension, 2026-12-23.** The graph additionally represents retained readings and machine history, full recorded events, latest metrics and production totals, and the latest retained full snapshot's engineers, buffers and workpieces. The existing durable outbox retains its change-only format. The projector reads bounded committed step ranges directly from PostgreSQL, applies the corresponding outbox prefix and extended data together, and advances a cursor on each SimulationRun. The graph mirrors raw telemetry retention, while final downtime and production survive in the run summaries. A versioned marker triggers a rebuild when upgrading from the compact graph. See [ADR 0019](0019-graph-coverage.md).
