# 0019: Extend the graph with retained operational history

**Status:** accepted, 2026-12-23

**Context.** The Cypher-only evaluation identified nine ordinary factory questions that needed more data in Neo4j. PostgreSQL already stores their readings, the simulation clock, downtime and event history. The existing outbox is a permanent causal-change log and raw telemetry has bounded retention.

**Decision.** Expand the graph with `MachineMetrics`, `MachineStateHistory`, `SensorReading`, `Event`, `ProductionState`, `EngineerState`, `BufferState` and `Workpiece`, all scoped to their run. `MachineState` retains the time of its latest discrete change. `SimulationRun` records the projected clock, the start of retained raw history and the latest retained snapshot sequence.

- The projector selects a bounded step range and its corresponding durable outbox prefix under the existing PostgreSQL advisory lock. In a single Neo4j transaction it applies both projections and advances the run cursor. It marks the durable outbox entries only after the graph commits.
- Raw measurements are read incrementally from the `readings` and `asset_states` tables using run/sequence indexes. The graph's raw history is pruned in bounded batches to the source tables' retention bounds. PostgreSQL's permanent outbox stays compact.
- Events are read from the durable event table, preserving their IDs, order, summary and typed diagnostic fields. Latest metrics and production records use the source step or run summary. Engineer, buffer and workpiece state use the latest retained full snapshot and retain its timestamp.
- A projection schema version on the marker forces an upgrade rebuild. Existing runs are filled from their durable events, outbox records, run summaries and the still-retained raw tables. Old raw samples that PostgreSQL has pruned remain unavailable. Deleting history nodes before their high-degree run nodes keeps rebuild transactions bounded.
- Every new relationship and property is included in the generated-query validator and model schema. Independent SQL and configuration reference queries verify the expanded graph before model evaluation.

**Consequences.** Relative time windows, raw sensor histories and cumulative downtime are available through read-only Cypher. The default retention of five runs and 14,400 steps per run can contain up to 1.44 million sensor readings and 720,000 machine-history records with the current configuration. The projector uses bounded transactions and exposes its lag. Raw history queries remain subject to the assistant's existing work, time and result-size limits.
