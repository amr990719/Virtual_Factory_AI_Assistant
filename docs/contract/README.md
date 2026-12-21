# JSON contract, version 1.1

What the backend and its clients exchange. The models in `backend/src/factory/contract/` are the source: `uv run factory-contract` writes the [schemas](schemas/), and a test fails if they are out of date. The [examples](examples/) were recorded from the running application, mostly 360 s into `cooling_failure`, during the repair.

**Versions.** Every live message has a `schema_version`. A client must refuse another major version, and must ignore fields it doesn't know: a minor version only adds some. 1.1 added the assistant.

## Live updates

Connect to `ws://127.0.0.1:8000/api/live`. No token is needed to watch.

| Message | When | What to do |
|---|---|---|
| `snapshot` | First after connecting, at the start of a new run, after `resync`, and after the client fell behind | **Replace everything.** `events` has up to 100 recent events of the run |
| `update` | After each committed step | Same run, next `sequence`. `events` has the events of this step |
| `status` | When the state changes, and at least every 2 s if nothing else was sent | Only the status has changed |

- Every `snapshot` and `update` contains the whole state, so a client never has to merge anything. A snapshot with the same `sequence` as the last message is normal after a resync.
- If an `update` isn't exactly one step after the previous message, something was missed. Send the text `resync` to get a new snapshot.
- No message for 5 s means that the connection is dead: freeze motion, mark the readings as stale and reconnect.
- The message may arrive in fragments, and has about 11 to 17 KB.
- Before the first step is stored, for example while PostgreSQL is down, only `status` messages arrive.
- The server closes with code 1013 when 20 clients are connected, and refuses foreign browser origins. If a client stops reading for about 10 s, its connection is dropped without a close code.
- `resync` is answered at most twice per second. Further requests wait.

## Time

| Field | Meaning |
|---|---|
| `sequence` | The number of the step, from 1. Unique within a run, and without gaps |
| `simulated_time_s`, and all fields ending in `_at_s` | Simulated seconds since the start of the run. **Use only these for animation** |
| `recorded_at_utc` | Wall-clock time at which the step was computed |
| `started_at_utc`, `ended_at_utc` | Wall-clock start and end of the run |
| `sampled_at_s` | When the sensor took the sample. Older than the snapshot if the signal is `STALE` |
| `updated_at_utc` in `projection` | When the graph's progress was last checked |

One step is 1 simulated second (`step_s` in the layout). `pace` says how many of them pass per wall-clock second: 1, 5 or 10. Time advances only while `state` is `RUNNING`.

| `state` | Meaning |
|---|---|
| `STARTING` | Waiting for the first step |
| `RUNNING`, `PAUSED` | Normal |
| `WAITING_FOR_STORAGE` | PostgreSQL can't be written. Time stands still and nothing is lost. `problem` says why |
| `HALTED` | Final: another backend took over or the simulation failed. The backend must be restarted |
| `STOPPED` | The backend is shutting down |

## Space

- Positions are in metres on the floor: `x_m` to the east, `y_m` to the north.
- **Unity:** `new Vector3(x_m, height, y_m)`. Unity's Y is up, and the floor's north is Unity's Z.
- `heading_deg` is in degrees, clockwise seen from above, with 0 facing north. That is Unity's rotation around Y.
- Heights aren't part of the contract. They are the client's choice.

## Animation

Everything needed to place a part or pose a machine is in the snapshot. Interpolate between two snapshots, and never invent a state.

| What | Use |
|---|---|
| Part on a conveyor | `owner_id` is the conveyor, `position_m` the distance from its start towards its end, `progress` the same as 0 to 1 |
| Part in a buffer | `owner_id` is the buffer, `slot` its place (0 leaves first). The buffer's anchor is in the layout |
| Part in a machine | `owner_id` is the CNC or robot, which names the same `part_id` |
| Machine cycle | `phase`, `phase_progress` (0 to 1, stands still when the machine does), `cycle_id`. The phases are in the layout, with their duration at nominal speed. A `cycle_id` without a `phase` means that the work is done and the part waits for space, so show the end of the cycle |
| Belt | The `belt_speed` sensor |
| Coolant | `coolant_boost` |
| Housing glow | The measured `temperature`, never `expected` |
| Engineer | `x_m`, `y_m` and `phase` |

`part_id` identifies a part from the raw buffer until it is finished. Finished and scrapped parts leave `workpieces`, and are counted in `production`.

## Measured, inferred, unknown

- `sensors[].value` is what the sensor reported. `quality` is `GOOD`, `STALE` (the last sample again) or `MISSING` (the value is null).
- `sensors[].expected` is the twin's calculation for a healthy machine. Only CNC temperatures have one for now.
- `alerts[].basis` says whether an alert was `OBSERVED` by a sensor or `INFERRED` by the twin. `suspected_cause` is a suspicion. Only `confirmed_causes` of a work order was found by an inspection.
- The simulator's hidden state is never sent.

## REST

The interactive documentation is at `http://127.0.0.1:8000/docs`. Every answer has an `X-Request-ID`, which also appears in the log.

| Request | Answer |
|---|---|
| `GET /api/health` | [health](examples/health.json). 503 if the simulation or PostgreSQL doesn't work. `degraded` if only the graph is missing |
| `GET /api/layout` | [layout](examples/layout.json): areas, machines, conveyors, buffers, sensors with limits, engineers |
| `GET /api/scenarios` | [scenarios](examples/scenarios.json) |
| `GET /api/snapshot` | [The current `snapshot` message](examples/state-message.snapshot.json) |
| `GET /api/runs`, `/api/runs/{run_id}` | [run summaries](examples/run-summaries.json), newest first |
| `GET /api/history/readings?sensor_id=` | [readings](examples/reading-history.json), at most `max_points` (10 to 2000), averaged if there are more |
| `GET /api/history/events` | [events](examples/event-history.json), newest first, in pages |
| `GET /api/work-orders` | [work orders](examples/work-orders.json), open ones first |
| `GET /api/commands/{command_id}` | [What became of a command](examples/command-state.json) |
| `GET /api/graph/neighborhood?asset_id=` | [nodes and edges](examples/graph-neighborhood.json) |
| `GET /api/graph/why`, `/impact`, `/abnormal-sensors` | [rows](examples/graph-rows.json), see [graph-schema.md](../graph-schema.md) |
| `GET /api/graph/status` | The projection's progress and lag |

History and graph requests take an optional `run_id`. Without it they use the active run.

### The assistant

No token is needed: the assistant only reads. See [assistant.md](../assistant.md).

| Request | Answer |
|---|---|
| `GET /api/chat/info` | [mode and suggested questions](examples/assistant-info.json). A client must always show `mode` and `label` |
| `POST /api/chat` with [a question](examples/chat-request.json) | [an answer](examples/chat-answer.json) with its evidence |

An answer's `outcome` is `ANSWERED`, `CLARIFY` (which asset?), `REFUSED` (a command, a write, a secret or an instruction), `UNSUPPORTED` or `UNAVAILABLE`. `path` says how it was found: `template` (a server-owned query), `generated_cypher` (a query a model wrote, validated and run read-only; show its `label` and the query) or `none`. Each `evidence` item has its query or tool, the parameters, up to 50 rows and the step it is complete to. `observed`, `inferred` and `simulator_only` keep measured facts, the twin's conclusions and things only the simulator knows apart. Send the answer's `session_id` back for follow-up questions such as "who is responsible for it?".

### Controls

All of these need the header `X-Admin-Token`.

| Request | Body | Effect |
|---|---|---|
| `POST /api/runs` | [start-run](examples/start-run-request.json) | Ends the active run and starts a new one. Answers once its first step is stored |
| `POST /api/simulation/pause`, `/resume`, `/step` | none | `step` needs a paused simulation |
| `PUT /api/simulation/pace` | [pace](examples/pace-request.json) | 1, 5 or 10 |
| `POST /api/commands` | [command](examples/command-request.json) | An operator's command: `StopAsset`, `StartAsset`, `SetSpeed`, `SetCoolantBoost` |
| `POST /api/faults` | [fault](examples/fault-request.json) | Breaks something in the simulated factory. The twin isn't told |
| `POST /api/graph/rebuild` | none | Rebuilds the knowledge graph |

**Accepted is not applied.** `POST /api/commands` and `/api/faults` answer 202 with a `command_id`. The next step decides, also if that is a single step while paused. Then `GET /api/commands/{command_id}` says `APPLIED`, or `REJECTED` with the reason, such as an interlock.

| Code | Meaning |
|---|---|
| 401, 403 | Wrong token, or no token configured on the server |
| 404 | Unknown run, asset, sensor, scenario or command |
| 409 | Not possible now: a run is being started, the run isn't active any more, or `step` without a pause |
| 422 | The request is malformed, or the fault makes no sense for that asset |
| 429 | 50 commands already wait for the next step, or too many questions in a minute |
| 503 | PostgreSQL, the graph or the simulation isn't available, or `AI_MODE=off` for `/api/chat` |
