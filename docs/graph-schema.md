# Knowledge graph

Neo4j holds a **projection** of what PostgreSQL stores: the factory's fixed topology, and for each run the states, alerts, actions and work orders that explain what happened. It can be emptied and rebuilt at any time, and nothing in the control loop reads it.

Individual readings and steps are not in the graph. They stay in PostgreSQL.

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
```

`MachineState`, `Alert`, `ControlAction` and `WorkOrder` also have `IN_RUN` to their `SimulationRun`.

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
| `SimulationRun` | `run_id` | `scenario_id`, `seed`, `status`, `started_at_utc` |
| `MachineState` | `run_id`, `asset_id` | `operating_state`, `health`, `derated`. One per machine and run: the latest |
| `Alert` | `run_id`, `alert_id` | `severity`, `basis` (`OBSERVED` or `INFERRED`), `message`, `value`, `threshold`, `unit`, `active`, `cleared_at`, `clear_reason`, `episode_id` |
| `ControlAction` | `run_id`, `command_id` | `origin` (`TWIN` or `OPERATOR`), `action`, `value`, `reason`, `episode_id`, `rejected` (a twin action that the plant refused), `rejection` (why) |
| `WorkOrder` | `run_id`, `work_order_id` | `status`, `priority`, `reason`, `note`, `confirmed_causes`, `repaired_causes`, `episode_id` |
| `ProjectionMarker` | `id` | Which database the graph was filled from, and how far. Internal |

- Every key has a uniqueness constraint. `Alert` and `WorkOrder` also have an index on `run_id` and `episode_id`.
- `simulated_time` is in seconds since the start of the run, `sequence` is the step.
- `version` is the number of the outbox entry that last changed the node.
- **Every query about run data must filter on `run_id`.** Alert and work order IDs repeat from run to run.
- A failure mode that a demo user injects is never projected. Only what the twin suspects or an inspection confirms is.
- The robots have no component that can fail: the configured failure modes don't cover them, except for a lost sensor signal, which belongs to no component.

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

## How it stays consistent

1. Each step writes what the graph needs to know into `graph_outbox`, in the same transaction as the step itself. Most steps change nothing, so they have no entry.
2. The projector applies the entries in order, up to 200 in one Neo4j transaction, and then marks them in PostgreSQL.
3. If it crashes between the two, the same entries are applied again. All writes are idempotent, so that changes nothing.
4. A node ignores entries older than its `version`. Runs have separate nodes, so a late entry of an old run can't touch the active one.
5. The marker in the graph is written in the same transaction as the data. The projector compares it with PostgreSQL at a start, with every batch, and once a second when there is nothing to do. If the graph is empty, comes from another database or an older backup, or was seeded from another configuration, it is rebuilt automatically.

**Lag.** `GET /api/graph/status`, every live message and every graph answer contain:

- `projected_sequence`: the graph is complete up to this step
- `lag_steps`: how many steps the committed state is ahead of it
- `lag_wall_s`: the age of the oldest change that isn't in the graph yet
- `available` and `error`

During normal operation `lag_steps` is 1 in most live messages, because a step is sent to clients as soon as it is committed, and the projector starts on it at the same moment.

**Rebuild.** Either of these empties the graph and fills it again from PostgreSQL. The simulation continues meanwhile. Until the graph has its topology again, graph requests answer 503 and `error` says that the graph is being rebuilt. After that, `projected_sequence` and `pending_changes` show how far the refill has come.

```
docker compose exec backend rebuild-graph      # in deployment/
POST /api/graph/rebuild                        # needs the admin token
```
