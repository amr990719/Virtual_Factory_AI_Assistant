# Knowledge graph

Neo4j holds a **projection** of what PostgreSQL stores, including the factory's topology, causal relationships, latest states, alerts, control actions, work orders, events, retained sensor readings and machine history. It can be emptied and rebuilt at any time. PostgreSQL remains the source of truth.

Retained telemetry is copied in bounded step ranges. The graph exposes the projected simulation clock, latest machine metrics and production totals, and the engineers, buffers and workpieces from the latest retained full snapshot. This makes telemetry, downtime and complete recorded-event timelines available to generated Cypher.

```mermaid
flowchart LR
    Machine -->|LOCATED_IN| Area -->|PART_OF| Factory
    Machine -->|HAS_COMPONENT| Component -->|CAN_FAIL_WITH| FailureMode
    Machine -->|FEEDS| Machine
    Sensor -->|MONITORS| Machine
    Engineer -->|RESPONSIBLE_FOR| Machine
    MachineState -->|STATE_OF| Machine
    Alert -->|AFFECTS| Machine
    Alert -->|RAISED_BY| Sensor
    Alert -->|SUSPECTED_CAUSE| FailureMode
    ControlAction -->|TARGETS| Machine
    ControlAction -->|TRIGGERED_BY| Alert
    WorkOrder -->|FOR_MACHINE| Machine
    WorkOrder -->|ASSIGNED_TO| Engineer
    WorkOrder -->|ADDRESSES| Alert
    WorkOrder -->|CONFIRMED_CAUSE| FailureMode
    WorkOrder -->|REPAIRS| Component
    MachineMetrics -->|MEASURED_FOR| Machine
    MachineStateHistory -->|STATE_OF| Machine
    SensorReading -->|READING_OF| Sensor
    Event -->|OCCURRED_ON| Machine
    Event -->|ABOUT_ALERT| Alert
    Event -->|ABOUT_ACTION| ControlAction
    Event -->|ABOUT_ORDER| WorkOrder
    Event -->|INVOLVES_ENGINEER| Engineer
    EngineerState -->|STATE_OF| Engineer
    Workpiece -->|HELD_BY| Machine
    Workpiece -->|HELD_BY| BufferState
```

Each run-scoped label also has `IN_RUN` to its `SimulationRun`, including `ProductionState` and `BufferState`.

## Nodes

| Label | Key | Main properties |
|---|---|---|
| `Factory` | `id` | `name`, `config_version` |
| `Area` | `id` | `name` |
| `Machine` | `id` | `name`, `type`: `CNC`, `ROBOT` or `CONVEYOR` |
| `Component` | `id`, such as `CNC-01-BEARING` | `name`, `type` |
| `Sensor` | `id` | `kind`, `unit`, `warning_limit`, `critical_limit` |
| `Engineer` | `id` | `name`, `skills` |
| `FailureMode` | `id` | `name`, `symptoms`, `required_skill` |
| `SimulationRun` | `run_id` | `scenario_id`, `seed`, `status`, `started_at_utc`, `ended_at_utc`, `last_sequence`, `simulated_time`, retained reading and state start sequences/times, `snapshot_sequence` |
| `MachineState` | `run_id`, `asset_id` | `operating_state`, `health`, `derated`. One per machine and run: the latest |
| `Alert` | `run_id`, `alert_id` | `severity`, `basis` (`OBSERVED` or `INFERRED`), `message`, `value`, `threshold`, `unit`, `active`, `cleared_at`, `clear_reason`, `episode_id` |
| `ControlAction` | `run_id`, `command_id` | `origin` (`TWIN` or `OPERATOR`), `action`, `value`, `reason` (the twin's; for an operator a fixed text that no reason is stored), `episode_id`, `rejected` (a twin action that the plant refused), `rejection` (why) |
| `WorkOrder` | `run_id`, `work_order_id` | `status`, `priority`, `reason`, `note`, `confirmed_causes`, `repaired_causes`, `episode_id` |
| `MachineMetrics` | `run_id`, `asset_id` | Latest measured speed, load, power, coolant boost, accumulated downtime and energy, state, sequence and time |
| `MachineStateHistory` | `run_id`, `asset_id`, `sequence` | The retained `asset_states` rows, containing the machine metrics and state at each stored step |
| `SensorReading` | `run_id`, `sensor_id`, `sequence` | `simulated_time`, `sampled_at`, `value`, `quality`, `expected` |
| `Event` | `run_id`, `event_id` | `event_type`, `simulated_time`, `sequence`, `event_index`, `asset_id`, `correlation_id`, `summary` and typed fields for each event kind |
| `ProductionState` | `run_id` | Latest production counters, throughput per hour, energy, sequence and time |
| `EngineerState` | `run_id`, `engineer_id` | Phase, position, job and asset assignment, all as of the latest retained snapshot |
| `BufferState` | `run_id`, `buffer_id` | Occupancy and capacity as of the latest retained snapshot |
| `Workpiece` | `run_id`, `part_id` | Stage, owner, slot, position and progress of each workpiece present in the latest retained snapshot |
| `ProjectionMarker` | `id` | Which database the graph was filled from, and how far. Internal |

- Every key has a uniqueness constraint. Alerts and work orders have episode indexes. The historical labels have run, subject and time indexes for bounded history queries.
- `simulated_time` is in seconds since the start of the run, `sequence` is the step.
- `version` protects the causal records updated through the outbox. The extended projection uses its per-run sequence cursor and record identities.
- **Every query about run data must filter on `run_id`.** Alert and work order IDs repeat from run to run.
- A failure mode that a demo user injects is never projected. Only what the twin suspects or an inspection confirms is.
- The robots have no component that can fail: the configured failure modes don't cover them, except for a lost sensor signal, which belongs to no component.
- A `SimulationRun`'s `simulated_time` is the graph's projected clock. `MachineState.simulated_time` is still the time its discrete state last changed. `MachineMetrics.simulated_time` identifies the latest available measurements. Engineer, buffer and workpiece nodes carry their source snapshot's timestamp.
- `SensorReading` and `MachineStateHistory` follow PostgreSQL retention. Their earliest available times are `SimulationRun.readings_from_s` and `states_from_s`. Those properties are absent when the corresponding history has expired. Once an old run's raw history expires, its final downtime and production totals still come from the retained run summary. Snapshot-based nodes expire with their source snapshot.

## Reference queries

The code is in `backend/src/factory/graph/queries.py`, and `backend/tests/test_projection.py` checks the results. The examples are from `cooling_failure`.

### Who is responsible for an abnormal sensor?

`GET /api/graph/abnormal-sensors`

```cypher
MATCH (a:Alert {run_id: $run_id, active: true})-[:RAISED_BY]->(s:Sensor)-[:MONITORS]->(m:Machine)
MATCH (m)-[:LOCATED_IN]->(area:Area)
MATCH (e:Engineer)-[:RESPONSIBLE_FOR]->(m)
RETURN s.id, m.id, area.name, e.name, a.severity, a.value, a.threshold
```

| Sensor | Machine | Area | Engineer |
|---|---|---|---|
| CNC-01-TEMP | CNC-01 | Machining | Ahmed |

### Why was the machine stopped?

`GET /api/graph/why?asset_id=CNC-01&action=StopAsset`

```cypher
MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset'})-[:TARGETS]->(:Machine {id: $asset_id})
OPTIONAL MATCH (c)-[:TRIGGERED_BY]->(a:Alert)
RETURN c.reason, a.value, a.threshold,
       [(a)-[:RAISED_BY]->(s:Sensor) | s.id] AS sensors,
       [(a)-[:SUSPECTED_CAUSE]->(f:FailureMode) | f.id] AS suspected,
       [(a)<-[:ADDRESSES]-(:WorkOrder)-[:CONFIRMED_CAUSE]->(f:FailureMode) | f.id] AS confirmed
```

| Reason | Measured | Limit | Sensor | Suspected | Confirmed |
|---|---|---|---|---|---|
| Temperature above the critical limit | 96.3 °C | 95 °C | CNC-01-TEMP | COOLING_FAILURE | COOLING_FAILURE |

`confirmed` stays empty until an engineer has inspected the machine. An operator's action has no alert behind it, so its lists are empty.

### What is affected if CONV-01 stops?

`GET /api/graph/impact?asset_id=CONV-01`

```cypher
MATCH path = (:Machine {id: 'CONV-01'})-[:FEEDS*1..10]->(m:Machine)
RETURN m.id, min(length(path)) AS distance ORDER BY distance, m.id
```

| Asset | Distance |
|---|---|
| ROBOT-01, ROBOT-02, ROBOT-03 | 1 |
| CONV-02 | 2 |

### What surrounds a machine?

`GET /api/graph/neighborhood?asset_id=CNC-01` returns nodes and edges for the graph panel: the fixed surroundings, plus the state, active alerts, open work orders and last five actions of one run. See the [example](contract/examples/graph-neighborhood.json).

### Temperature history over the last ten minutes

```cypher
MATCH (r:SimulationRun {run_id: $run_id})<-[:IN_RUN]-(v:SensorReading {run_id: $run_id})
      -[:READING_OF]->(s:Sensor {id: 'CNC-01-TEMP'})
WHERE v.simulated_time > r.simulated_time - 600
RETURN s.id AS sensor, min(v.value) AS minimum, max(v.value) AS maximum,
       avg(v.value) AS mean, count(v.value) AS samples, count(v)-count(v.value) AS missing
```

### Complete recorded event timeline

```cypher
MATCH (r:SimulationRun {run_id: $run_id})<-[:IN_RUN]-(e:Event {run_id: $run_id, asset_id: 'CNC-01'})
WHERE e.simulated_time > r.simulated_time - 300
RETURN e.event_id AS event, e.simulated_time AS when_s, e.event_type AS kind, e.summary AS summary
ORDER BY e.sequence, e.event_index
```

For all independently verified graph queries, see [expanded coverage references](../eval/reports/ai_graph_expanded_references.md).

## How it stays consistent

1. Each step writes its durable causal changes into `graph_outbox` in the same PostgreSQL transaction as the step. The raw samples, states and snapshots remain in their retained tables.
2. The projector reads the committed step ranges, usually up to 200 steps, and the corresponding outbox prefix. It applies the causal changes, retained histories, events, latest metrics and run clock in one Neo4j transaction, then marks those outbox entries in PostgreSQL. Quiet steps also advance the clock and telemetry cursor.
3. If it crashes between the two, the same entries are applied again. All writes are idempotent, so that changes nothing.
4. A node ignores entries older than its `version`. Runs have separate nodes, so a late entry of an old run can't touch the active one.
5. The marker records the projection schema version as well as the database and durable outbox position. The projector checks the marker and per-run cursors against PostgreSQL. A graph with an old schema, missing run, incompatible configuration or stale marker is rebuilt automatically. Rebuilds replay the durable outbox and read the retained data and summaries from PostgreSQL.
6. Raw telemetry pruning and graph projection share the PostgreSQL advisory lock while reading or deleting their step ranges. The graph removes expired histories in bounded batches. Rebuilding removes individual history records before deleting highly connected run nodes.

**Lag.** `GET /api/graph/status`, every live message and every graph answer contain:

- `projected_sequence`: the graph is complete up to this step
- `lag_steps`: how many steps the committed state is ahead of it
- `lag_wall_s`: the age of the oldest change that isn't in the graph yet
- `pending_changes`: the larger of the pending durable-change backlog and pending step-projection work
- `available` and `error`

During normal operation `lag_steps` is 1 in most live messages, because a step is sent to clients as soon as it is committed, and the projector starts on it at the same moment.

**Rebuild.** Either of these empties the graph and fills it again from PostgreSQL. The simulation continues meanwhile. Until the graph has its topology again, graph requests answer 503 and `error` says that the graph is being rebuilt. After that, `projected_sequence` and `pending_changes` show how far the refill has come.

```
docker compose exec backend rebuild-graph      # in deployment/
POST /api/graph/rebuild                        # needs the admin token
```
