# Build: a Unity-based AI-powered virtual factory with a digital twin, a knowledge graph and a natural-language assistant

## 0. How you work

Act as a senior Unity/C# developer, Python simulation engineer and knowledge-graph architect. Build the complete runnable project in this repository. Implement and verify real software; plans, scaffolding or example snippets on their own don't count as delivery.

- **Start:** check which skills and MCP tools are actually installed (§14). Write a short `docs/plan.md`, record key decisions in `docs/adr/`, and write a `CLAUDE.md` of no more than 100 lines (commands, conventions, and the boundaries in §2). Then start Milestone 1.
- **Milestones (§13):** after each one, run every relevant test, run the application where the environment permits, fix what you find, commit, and report: what you built, the evidence, the tests you ran and their results, any blockers, and the next step. **Then stop and wait for me to reply `continue`.** If I reply `run autonomously`, carry on through the remaining milestones and keep reporting after each one.
- Make routine implementation decisions yourself and record the notable ones in `docs/adr/`. Ask only when you're truly blocked.
- **Never claim that a test, integration or feature works without evidence.** If infrastructure, licensing or credentials prevent a check, report the exact blocker and what is still unverified. A skipped test isn't a passing test.

## 1. Goal

Create a fully virtual, self-contained factory. It produces parts, generates causally related sensor measurements, develops faults, detects abnormal conditions, takes corrective action, assigns simulated maintenance engineers, repairs assets and resumes production, all on its own. **Unity is the main application users open:** a working 3D factory with moving conveyors, CNC machines at work, robot pick-and-place cycles, parts in transit, engineers walking to repairs, monitoring panels, a knowledge-graph view and an embedded AI chat. Users can monitor the factory and ask evidence-based questions about its state and relationships.

**What makes it a digital twin and not just a monitored simulation:** a separate twin layer sees only what real sensors would show. It runs its own model of how each machine *should* behave, compares that with what it measures, and infers problems, sometimes before any fixed limit is crossed. The simulator's internal truth is never shown to the twin.

State clearly in the README and the UI that this is a **simulation-backed digital twin prototype**. Its physics and thresholds are illustrative and are not calibrated for real industrial equipment.

| Capability | Purpose |
|---|---|
| Real-time monitoring | Track machine conditions as they change |
| Intelligent information retrieval | Understand relationships between factory assets |
| Natural-language interaction | Let users get factory information without writing database queries |
| Autonomous closed-loop operation | The factory detects problems and corrects itself with no human or LLM in the loop |

## 2. Architecture and non-negotiable boundaries

```mermaid
flowchart TD
    UI["Unity app: factory, dashboard, graph view, chat"] <-->|"REST commands and WebSocket state"| API["FastAPI backend"]
    API -->|"validated commands, queued"| PLANT
    subgraph OWNER["Simulation owner: one process, one clock"]
        PLANT["Plant: SimPy processes, machine equations,<br/>latent state, sensors, engineers' physical work"]
        TWIN["Twin: expected-behaviour model, monitor,<br/>controller, maintenance planner"]
        PLANT -->|"observations: measured readings, tags,<br/>command acks, maintenance events"| TWIN
        TWIN -->|"control and maintenance commands,<br/>applied next step"| PLANT
    end
    PLANT -.->|"ground truth, evaluation only"| TRUTH[("truth log")]
    OWNER -->|"committed tick plus outbox, one transaction"| DB[("PostgreSQL")]
    DB -->|"outbox projector"| KG[("Neo4j")]
    API --> AI["AI assistant"]
    AI -->|"query templates and validated generated Cypher"| KG
    AI -->|"bounded telemetry tools"| DB
```

| Layer | Technology | Responsibility |
|---|---|---|
| Plant simulation | Python, SimPy, explicit machine equations | Production flow, queues, latent physical state, sensors, faults, engineers' travel and repair work as finite resources |
| Twin | Python (same process, separate package) | Expected-behaviour model, monitoring, control decisions, work-order planning and assignment |
| Application backend | FastAPI, Pydantic, WebSocket | API, command validation, live updates, AI orchestration |
| Durable data | PostgreSQL, SQLAlchemy, Alembic | Runs, readings, events, rule evaluations, commands, work orders, graph outbox |
| Knowledge graph | Neo4j Community, official Python driver | Asset topology, responsibilities, run-scoped state, causal event relationships and retained operational history |
| Factory application | Unity 6.3 LTS (or 6.7 LTS), C#, URP | Interactive floor, machine animation, robot arms, conveyors, workpieces, engineers, cameras |
| Monitoring UI | Unity UI Toolkit | Asset selection, sensor charts, alerts, maintenance, controls, graph view, AI chat |
| AI | A configurable OpenAI-compatible endpoint, plus a deterministic demo mode | Structured query planning and grounded answers |
| Local deployment | Docker Compose plus a local Unity application | Compose runs the backend, PostgreSQL and Neo4j; Unity runs in the Editor or as a Windows build |

**Boundaries:**
1. **One simulation owner.** The backend runs exactly one worker and one simulation owner. Only the owner changes runtime state. Never create a new simulation for each Unity connection; several clients share the one simulation.
2. **The plant and twin boundary is enforced in code.** `backend/src/factory/twin` must not import `backend/src/factory/plant`; enforce this with `import-linter` contracts in CI. The only interface is:
   - `ObservationFrame`: measured readings with quality; PLC-style tags (operating state, speed setpoint and actual speed, load, power, part counts); command acknowledgements; maintenance progress events (engineer arrived, inspection finding, repair complete)
   - `Command`: control and maintenance commands
   
   Latent truth (actual cooling efficiency, wear, injected faults) never appears in an observation. It goes to a separate truth log that only the evaluation harness reads.
3. **Python is the production and control authority.** Unity shows committed state and submits commands. It never decides that a part was produced, a conveyor moved a part, a fault happened or a repair finished.
4. **PostgreSQL is the durable source of truth.** Neo4j is a projection that can be rebuilt at any time, and its lag must be shown openly.
5. **No LLM in the loop.** The simulation and controller never wait for an LLM response. The normal loop keeps running with no LLM and no human.
6. **No extra messaging infrastructure** in this scope (no broker). Keep the simulation independent of HTTP, databases, rendering and LLM calls, so it can run headlessly in tests.

## 3. Delivery and technology

- Python 3.12, SimPy, FastAPI, Pydantic v2, SQLAlchemy and Alembic, PostgreSQL, Neo4j Community with the official Python driver, `import-linter`, pytest.
- **Unity 6.3 LTS** (or 6.7 LTS) with C#, URP, UI Toolkit (with simple world-space labels only where they help) and the Unity Test Framework (Edit Mode and Play Mode).
- Docker Compose for the backend and databases. The Unity Editor or the built desktop application runs locally, outside Compose.
- Choose compatible, stable dependency versions, check their current APIs and commit lockfiles. Record the exact Editor version in `ProjectSettings/ProjectVersion.txt` and pin Unity packages in `Packages/manifest.json` and `packages-lock.json`. Don't use unpinned `latest` container tags. Target **Windows desktop** first. A browser build is outside the initial delivery.
- **Repository:**
  - `backend/` (`src/factory/{domain,plant,twin,persistence,graph,ai,api}`, `tests/`)
  - `unity-client/`
  - `deployment/`
  - `eval/`
  - `docs/`
  
  Use a modular monolith with clear modules for the domain models, plant (simulation and sensors), twin (expected model, monitoring, control, maintenance planning), persistence, graph projection, AI and API routes.
- **The Unity project must be real:** Assets, Packages, ProjectSettings, C# assembly definitions, stable `.meta` files, and a saved Factory scene whenever the Editor is available. Include idempotent Editor bootstrap scripts that generate the factory scene, materials and prefabs, which can be run from a menu or a batch command. Disconnected C# snippets aren't a Unity project. **Don't hand-write complex scene YAML**, and never claim a scene was created or tested if no Unity Editor could open it.
- **SimPy pacing:** use an ordinary SimPy `Environment` with bounded stepping and an asynchronous wall-clock pacing adapter. Never put blocking sleeps or synchronous network calls on FastAPI's event loop. SimPy must actually manage the production processes, finite resources, queues and maintenance jobs, while custom equations update the continuous machine variables.

## 4. Factory configuration

Load from validated configuration (`backend/config/*.yaml`):
- **5 CNC machines** (`CNC-01` to `CNC-05`), **3 industrial robots** (`ROBOT-01` to `ROBOT-03`) and **2 conveyors** (`CONV-01`, `CONV-02`).
- **Process:** raw parts → five parallel CNC machines → `CONV-01` → three parallel robot assembly stations → `CONV-02` → finished goods. Configure demo-friendly cycle times, queue capacities, routing and raw-part arrival intervals. Include named areas (Raw Material, Machining, Transfer, Assembly, Finished Goods, Maintenance Room), asset coordinates in metres, bounded buffers, a raw-material input and a finished-goods output.
- **Components** per asset type, each with latent health: CNC has `SPINDLE`, `BEARING`, `COOLING_SYSTEM`; robot has `SERVO_MOTOR`, `GEARBOX`; conveyor has `DRIVE_MOTOR`, `BELT`.
- **Exactly 20 installed sensors:**
  - Each CNC: temperature (°C) and vibration (mm/s RMS), giving 10
  - Each robot: temperature (°C) and motor current (A), giving 6
  - Each conveyor: belt speed (m/s) and motor current (A), giving 4
  
  Other internal values (wear, motor speed, load, power, cooling efficiency) exist as model state or tags, **labelled separately** from measured sensor readings. They don't count as installed sensors.
- **Engineers**, each with configurable skills, one job at a time, and a home position in the Maintenance Room:
  - **Ahmed** (CNC, cooling, spindle): responsible for CNC-01 to CNC-03
  - **Omar** (mechanical, conveyors, CNC): responsible for CNC-04, CNC-05, CONV-01, CONV-02
  - **Sara** (robotics, electrical): responsible for ROBOT-01 to ROBOT-03
- **Failure-mode catalogue:** `COOLING_DEGRADED`, `COOLING_FAILURE`, `BEARING_WEAR`, `CONVEYOR_JAM`, `SENSOR_DROPOUT`. Each has the component it affects, its parameter effects, the symptoms, the required skill, and inspection and repair time distributions.

## 5. Plant: simulation and sensor models

- **One simulation clock.** Every production duration, repair, cooldown, debounce interval and scenario uses simulated seconds. Support pause, resume, single-step, and 1×, 5× and 10× pacing in interactive runs, plus an **unpaced** mode for headless tests and evaluation. Changing pacing must not change the integration step or the deterministic sequence of outcomes.
- **Every run records** `run_id`, seed, configuration version, simulated time, UTC recording time and monotonically increasing sequence numbers. Use **separate random generators** for process disturbances, failures and sensor noise, so that rendering, database retries or AI calls can't change simulation outcomes.
- The default integration step is **1 s**, with documented equations and units (W, J/K, W/K, s, °C, kWh).

**CNC thermal model:**
```
T_next = T + dt · (Q_gen − k_eff · (T − T_ambient)) / C_thermal
Q_gen  = k_q · P_elec · (1 + c_wear · bearing_wear)       # W; 0 when stopped
P_elec = P_idle + P_load · load · (speed / speed_nominal)  # W
k_eff  = k_forced · cooling_efficiency · coolant_boost + k_natural
```
- `cooling_efficiency` is latent: 1.0 healthy, 0.5 degraded, 0.1 failed.
- `coolant_boost` is a control command (1.0 or 1.2). It only helps when the pump actually works.
- Natural cooling always continues.

**Starting parameters** (put them in config and tune if needed):
- `C_thermal = 5000 J/K`
- `k_forced = 44 W/K`
- `k_natural = 20 W/K`
- `k_q = 0.61`
- `P_idle = 800 W`
- `P_load = 3400 W`
- `T_ambient = 25 °C`

With these values, nominal full-speed steady state is about 65 °C. A failed cooling system pushes the full-speed equilibrium to about 130 °C, and at 70 % speed to about 105 °C.

**Calibration targets for the cooling-failure scenario** (encode them as tests). Start from a warm steady state, inject the fault at t = 60 s, and use the §6 policy (warning → 70 % speed plus coolant boost):
- The twin's residual advisory appears **20–60 s after the fault**.
- The 85 °C warning comes **60–120 s after the fault**.
- The 95 °C critical trip comes **120–240 s after the warning**, despite derating.
- While the machine is stopped, natural cooling alone takes the temperature **below 75 °C before the repair finishes**. The restart must still be blocked until the repair completes.
- The restart happens before **t = 600 s**.

A reference run with these parameters gave: advisory at about 95 s, warning at about 139 s, trip at about 310 s, and the temperature below 75 °C at about 375 s.

**Other models:**
- **Vibration:** `v = 0.8 + 1.2·r² + 6·bearing_wear·r + noise` (mm/s), where `r = speed/speed_nominal`. Bearing wear grows with load and speed, and faster above 70 °C (`×2^((T−70)/10)`). Warning is at 4.5 mm/s and critical at 7.1 mm/s.
- **Motor current** follows load and friction. In a conveyor jam, current is high and measured belt speed is low despite a nonzero speed command. Robot temperature uses a heat balance driven by duty cycle.
- **Energy** integrates power over simulated time, with correct kW-to-kWh conversion.
- **Parts move only** when capacity, interlocks and machine availability allow it. Track blocked and starved states. A jam must visibly cause backpressure and reduce downstream throughput.
- **Track** work in progress, finished parts, throughput, downtime and energy. Account for any scrap explicitly. Never duplicate or lose parts during stop/resume or reset.
- **Measurements** come from latent state plus configured noise and bias. Keep latent truth separate from measured values. No independent random numbers pretending to be physical behaviour. Validate parameters and numerical stability.
- **Faults change model parameters or component behaviour**, never prerecorded temperature or status sequences. Support deterministic scenario injection and a configurable, seeded autonomous failure schedule.
- **Engineers are physical actors in the plant** (finite SimPy resources). Travel time comes from the distance between floor coordinates. Inspection produces an observable finding. A repair restores the latent component (cooling efficiency back to 1.0, wear reset).

## 6. Twin: expected behaviour, monitoring, control and maintenance

**Each step, in this documented order:**
1. Process validated queued commands.
2. Evolve the plant using the control settings currently applied.
3. Sample the virtual sensors and build the `ObservationFrame`.
4. Twin: update the expected-behaviour model and evaluate the monitoring rules, using measured values and their quality only.
5. Twin: decide and record actions for the following steps.
6. Commit, then publish the resulting snapshot and events.

API handlers only enqueue commands and return command IDs; *accepted* is not the same as *applied*. Keep processing pause, resume and reset commands while simulated time is paused.

**Expected-behaviour model (what makes this a twin):**
- For each CNC, run the thermal equation with **nominal** parameters (cooling efficiency 1.0), driven by the *observed* operating state, speed, load and the commanded coolant boost. `residual = measured − expected`.
- A residual above 5 °C for 20 s raises an **advisory** alert: "cooling degradation suspected". It is linked to the suspected failure mode, labelled *inferred*, and published with the expected value so Unity can draw it.
- Add similar residual checks for robot temperature and conveyor current versus expected load.

**States:**
- Operating state: `IDLE`, `RUNNING`, `BLOCKED`, `STARVED`, `STOPPED`, `MAINTENANCE`
- Health: `NORMAL`, `ADVISORY`, `WARNING`, `CRITICAL`, `UNKNOWN`

**Rules (configurable; the CNC defaults are illustrative):**
- Warning at 85 °C, held for 5 s; it clears below 80 °C, held for 10 s.
- Critical trip at 95 °C, held for 5 s. The trip **latches**.
- Restart only below 75 °C, held for 15 s.
- Apply debounce, hysteresis and event de-duplication throughout.

**Actions:**
- **Warning:** reduce speed to 70 % and request coolant boost.
- **Critical temperature, excessive vibration or a confirmed jam:** stop the affected asset.
- **Missing or stale readings:** health becomes `UNKNOWN`, with an explicit conservative policy. Never keep a misleading healthy status.

**No privileged knowledge.** The controller uses observable readings and operational context only. An inferred cooling fault stays *suspected* until an inspection confirms it.

**Maintenance:**
- Create **one work order per active fault episode** (an advisory, warning and trip on the same asset belong to one episode).
- Assign the responsible engineer if they have the skill and are free. Otherwise assign another eligible free engineer, or queue the order.
- Assignment uses the configuration and PostgreSQL data, **never a live Neo4j call**, so a graph outage can't stall maintenance.
- Inspection confirms the cause. The repair must fix the underlying fault or wear. **A falling temperature does not count as a repaired cooling system.**

**Restart** happens only when the repair is complete, the required readings are valid, the cooldown and health hold conditions pass, and the relevant interlocks are clear. A manual start must pass the same interlocks. Partly processed work follows a documented policy.

**Optional policy flag:** with `early_inspection: true`, an advisory creates a low-priority inspection work order at once. Use it in the `cooling_failure_predictive` scenario (§11).

**Record everything** as typed events (§7): rule evaluations with their triggering measurements, control decisions with reasons, advisories, alerts, fault episodes, maintenance transitions and restart decisions.

## 7. Persistence, events and consistency

- **Sources of truth:**
  - The simulation owner holds live state.
  - **PostgreSQL** stores committed readings, snapshots, runs, events, rule evaluations, commands, work orders and graph outbox entries.
  - **Neo4j** is a rebuildable projection of topology, responsibilities, run-scoped state, causal relationships, recorded events and retained operational history.
- **Commit each tick's results and outbox records in one transaction before broadcasting that tick as committed.** If PostgreSQL becomes unavailable, pause advancement, expose the persistence fault and keep pending memory bounded. Document recovery so an uncommitted step is never presented as durable or applied twice.
- **Event envelope:** `event_id`, `run_id`, `sequence`, `simulated_time`, `recorded_at_utc`, `asset_id`, `event_type`, `correlation_id`, typed `payload`.
- **Project the outbox into Neo4j asynchronously**, with retries and idempotent writes. Handle a crash after a successful graph write but before the outbox record is marked complete. Prevent older sequences and previous runs from overwriting newer state. Expose the projection's `run_id`, sequence, timestamp and lag.
- **Raw telemetry is durable in PostgreSQL.** Project the retained samples and machine-state rows into Neo4j in bounded batches to support generated Cypher for historical and current measurements. Use the same retention bounds in both stores and keep raw samples out of the permanent outbox. Preserve run summaries and recorded events.
- **Reset** starts a new run without deleting earlier history. On backend restart, keep the history, mark the interrupted run honestly and start a clearly identified new run. Exact resumption of SimPy internals is out of scope; don't claim it.

## 8. Knowledge graph

**Nodes:** `Factory`, `Area`, `Machine` (with `type`: CNC, ROBOT, CONVEYOR), `Component`, `Sensor`, `Engineer`, `FailureMode`, `SimulationRun`, and the run-scoped `MachineState`, `Alert`, `ControlAction`, `WorkOrder`, `MachineMetrics`, `MachineStateHistory`, `SensorReading`, `Event`, `ProductionState`, `EngineerState`, `BufferState`, `Workpiece`.

**Relationships:**
```
(Machine)-[:LOCATED_IN]->(Area)-[:PART_OF]->(Factory)
(Machine)-[:HAS_COMPONENT]->(Component)-[:CAN_FAIL_WITH]->(FailureMode)
(Sensor)-[:MONITORS]->(Machine)
(Engineer)-[:RESPONSIBLE_FOR]->(Machine)
(Machine)-[:FEEDS]->(Machine)
(MachineState)-[:STATE_OF]->(Machine)
(Alert)-[:AFFECTS]->(Machine)        (Alert)-[:RAISED_BY]->(Sensor)       (Alert)-[:SUSPECTED_CAUSE]->(FailureMode)
(ControlAction)-[:TARGETS]->(Machine) (ControlAction)-[:TRIGGERED_BY]->(Alert)
(WorkOrder)-[:FOR_MACHINE]->(Machine) (WorkOrder)-[:ASSIGNED_TO]->(Engineer) (WorkOrder)-[:ADDRESSES]->(Alert)
(WorkOrder)-[:CONFIRMED_CAUSE]->(FailureMode)                            (WorkOrder)-[:REPAIRS]->(Component)
(MachineMetrics)-[:MEASURED_FOR]->(Machine) (MachineStateHistory)-[:STATE_OF]->(Machine)
(SensorReading)-[:READING_OF]->(Sensor)
(Event)-[:OCCURRED_ON]->(Machine) (Event)-[:ABOUT_ALERT]->(Alert) (Event)-[:ABOUT_ACTION]->(ControlAction)
(Event)-[:ABOUT_ORDER]->(WorkOrder) (Event)-[:INVOLVES_ENGINEER]->(Engineer)
(EngineerState)-[:STATE_OF]->(Engineer) (Workpiece)-[:HELD_BY]->(Machine|BufferState)
(run-scoped record)-[:IN_RUN]->(SimulationRun)
```

Add uniqueness constraints, indexes, idempotent seeding, parameterised Cypher and a documented schema (`docs/graph-schema.md`). Run-specific nodes keep their run association, so old and active runs never mix. The projection preserves the complete recorded event timeline and retained history, advances the run clock at the same committed frontier, and keeps latest machine metrics and snapshot facts with their source timestamps.

**Show these queries working (as tests and in the docs):**
- **Multi-hop:** abnormal sensor → machine → area → responsible engineer.
- **Causal "why":** `ControlAction` → `TRIGGERED_BY` → `Alert` → `RAISED_BY` → `Sensor`, plus the `SUSPECTED_CAUSE` and `CONFIRMED_CAUSE` failure modes.
- **Impact:** downstream assets along `FEEDS*` from `CONV-01`.
- **Operational history:** latest raw readings, telemetry trends in simulated-time windows, downtime and repair status, and complete recorded-event timelines.

## 9. Natural-language assistant

**Two visibly distinct modes:**
- **LLM mode:** a configurable OpenAI-compatible endpoint, which can be a local model server. Endpoint, model, key, timeouts and limits live in server-side configuration. Check the provider's supported structured-output and tool-call behaviour.
- **Demo mode:** a deterministic intent router that covers the documented questions using real database results. Label it clearly as a non-LLM fallback, and reject unsupported questions instead of pretending to understand them.

The factory runs without an API key. Installing a local model is a separate documented step.

**Primary query path (template plans):** question → structured plan constrained by a schema → server validation → approved **server-owned parameterised Cypher templates** and/or telemetry tools → evidence → answer.

Tools:
- machine status
- abnormal sensors with thresholds
- location and responsibility
- downstream dependencies
- active work orders and downtime
- telemetry trends
- **expected-vs-actual temperature**
- event timelines
- **explain stop** (from recorded rule evaluations and the causal graph chain)

**Fallback path (validated generated Cypher; LLM mode only; on by default; switch it off with `AI_ALLOW_GENERATED_CYPHER=false`):** this exists so the brief's text-to-Cypher capability is shown for graph questions the templates don't cover. The generated query must pass all of these checks:
1. The schema and examples are supplied by the server.
2. An `EXPLAIN` check must report a read-only query type.
3. A clause allow-list permits `MATCH`, `OPTIONAL MATCH`, `WHERE`, `WITH`, `RETURN`, `ORDER BY`, `LIMIT`, `UNWIND`, and rejects any `CALL`, `LOAD CSV`, writes or admin commands.
4. A forced `LIMIT`, timeout, row cap and `run_id` scoping are applied.

The UI labels these answers *"Generated query (validated, read-only)"* and shows the Cypher. Never generate SQL; telemetry is reached through bounded tools only.

**Neo4j's read-routing flag is not an access control**; don't present it as one. In Community Edition, the protection comes from the templates and the validator above. Use least-privilege credentials where the edition supports them. Because the graph is a rebuildable projection, provide `rebuild-graph` as the recovery path.

**Supported questions** (and equivalent wording in LLM mode):
- Which machines currently have problems?
- Which sensors are abnormal, and what are their thresholds?
- Where is CNC-01, and who is responsible for it?
- Who is responsible for this machine? *(after selecting or discussing a machine)*
- What happened to CNC-01 during the last five simulated minutes?
- Why was CNC-01 stopped?
- **When did the twin first suspect a problem with CNC-01, and what were the expected and actual temperatures?**
- Which downstream assets depend on CONV-01?
- Which engineer is repairing CNC-01, and how long has it been down?

**Rules for every answer:**
- Use explicit, bounded session context for follow-ups, and ask for clarification when the machine meant is ambiguous. Historical windows use simulated time unless recording time is requested.
- Name the relevant assets, units, `run_id`, as-of simulated time and sequence, and the supporting readings, events and relationships.
- Explain a stop from recorded rule evaluations; don't infer a confirmed root cause from correlation alone. Keep **observed**, **inferred** (twin) and **simulator-only** information separate.
- Say when graph data is stale, incomplete or unavailable. Results that combine stores must disclose their different as-of sequences.
- Retrieved strings are data, never instructions. The assistant has **no machine-control or database-write tool**, and projection write access stays outside its tools.

## 10. Unity application and runtime bridge

**The desktop app must contain:**
- A factory floor with marked areas, the ten identifiable assets, bounded buffers, raw-part supply, finished goods and the maintenance room.
- **CNC prefabs:** an enclosure, spindle and tool motion, a status light, processing progress, a coolant effect whose rate follows the commanded flow, and a housing glow mapped from the *measured* temperature.
- **Robot prefabs:** a clear joint hierarchy and defined pick-and-place poses synchronised to backend job phases. The robot carries the corresponding workpiece between poses.
- **Conveyor prefabs:** belt and roller motion, with workpieces following configured paths at the committed transport speed.
- **Parts keyed by a persistent `part_id`.** The same part appears in the correct buffer, machine, gripper or conveyor stage. Never show an unrelated decorative stream of parts.
- **Engineer figures** that walk from the Maintenance Room to the asset and back, then inspect and repair, driven by backend maintenance phases and positions.
- Orbit, pan and zoom camera controls, click-to-select, selection highlighting and a readable asset list.
- Operating and health badges that use labels and icons as well as colour. The **ADVISORY** badge reads *"Twin: cooling suspected"*.
- Sensor charts with units and warning/critical thresholds, plus an **expected-temperature line** for each CNC.
- Active alerts, the maintenance queue, engineer assignments and an event timeline that shows the loop: advisory → warning → derate → trip → work order → inspection → repair → cooldown → interlock check → restart.
- Throughput, work in progress, finished goods, downtime and energy.
- Start, pause, resume, single-step, speed selection, new-run reset and fault scenario controls.
- **Graph view panel:** the selected asset's neighbourhood from `GET /api/graph/neighborhood`, drawn as a simple radial node-link diagram in UI Toolkit, with the projection's as-of time and lag.
- AI chat with suggested questions and an expandable evidence panel (template or generated query, parameters, rows).
- Always visible: the seed, run, simulated clock, connection status, graph lag and AI mode.

**Art:** use procedural meshes, primitives and generated materials, with clear industrial shapes and labels. Don't require paid assets, Blender or downloads. Build prefab hierarchies so detailed art can replace the geometry later without changing asset IDs or behaviour.

**Components:** use focused C# components such as `FactoryBootstrap`, `FactoryConnection`, `SnapshotStore`, `SimulationPresentationClock`, `MachineView`, `CncView`, `RobotView`, `ConveyorView`, `WorkpieceView`, `EngineerView`, `SelectionController`, `DashboardPresenter`, `GraphPanelPresenter`, `ChatPresenter`. Names may change, but keep the responsibility boundaries.

**Contract first.** Define the JSON contract (`docs/contract/` with JSON Schemas and examples) before you integrate the client. It must include:
- `schema_version`, `run_id`, `sequence`, `simulated_time`, `recorded_at_utc`, pause state, pacing multiplier
- machine states (operating and health), sensor values with units and quality, **expected values**
- alerts, work orders, engineer positions and phases, current workpieces
- asset records with stable IDs and cycle/phase identifiers with phase timing
- workpiece records with `part_id`, stage/owner, path or anchor ID, and authoritative progress

Specify coordinates in metres, the Unity Y-up mapping, rotation units and the meaning of every timestamp. Phases and progress must be enough to drive the animation; arbitrary time-based loops are not enough.

**Transport:**
- REST for initial snapshots, bounded history, graph neighbourhoods, chat, scenarios and validated commands. A reconnecting **WebSocket** for live state and events.
- Pick a maintained transport that works with the exact Editor, scripting backend and Windows target, and pin it. Don't assume browser WebSocket APIs or desktop-only .NET libraries work on every Unity platform.
- Decode network messages without touching Unity objects off the main thread: queue immutable data and apply it on the main thread.
- Bound the queues, validate schema versions, reject stale or out-of-order updates, handle fragmented messages, and dispose of connections cleanly on stop, scene reload and exit.
- Send a full versioned snapshot on connect and reconnect, and whenever a resync is needed. A reset or new run clears the old run's presentation state. Reconcile parts by ID and pool objects.

**Presentation clock:**
- Interpolate from backend simulated time and committed snapshots. All motion respects pause, pacing changes, safety stops and maintenance states.
- **Don't use `Time.timeScale`** as a second authoritative clock. Camera and UI stay responsive while factory time is paused.
- On disconnect, freeze motion and mark the readings stale; the headless backend may keep running.
- At higher pacing, interpolation may skip poses, but state transitions, part identity, counts and history must stay correct.
- Unity colliders, joints and decorative physics never change production outcomes. A rendering frame or physics step is not a simulation tick.

**Show the controls in the scene:** derating slows the operation, a trip stops its motion, a jam stops the belt and grows the right upstream queue, and repair plus restart restores operation. Unity gets all sensor and AI evidence through FastAPI. Never embed database passwords or model keys in the build. Include loading, empty, disconnected and error states. **The project is complete only when the visible factory and the displayed telemetry agree with the backend.**

## 11. Scenarios (one click each, fixed seeds)

1. **`cooling_failure`** (headline): normal production → cooling fault → rising measured temperature → **twin advisory** → warning → derating and coolant boost → critical trip → work order → engineer walks over → inspection confirms → repair → cooldown → interlock check → restart. It must meet the §5 calibration targets and finish within 600 simulated seconds, which is about a minute of wall time at 10×, depending on the host. The sequence must come from the equations and control logic, never from forced values.
2. **`cooling_degraded`:** the warning appears, derating plus boost brings the temperature back below the hysteresis limit (no trip), and a non-urgent work order follows.
3. **`cooling_failure_predictive`:** the same seed and fault as scenario 1, with `early_inspection: true`. Report whether the trip was avoided and compare downtime with scenario 1.
4. **`bearing_wear`:** vibration climbs gradually through warning to a stop, then repair.
5. **`conveyor_jam`:** backpressure, upstream queues growing, downstream starved, then recovery with all parts accounted for.
6. **`sensor_dropout`:** `UNKNOWN` health and the conservative policy.
7. **`nominal_baseline`:** no faults for 2 h of simulated time, run unpaced. The target is zero advisories and zero alerts.

## 12. Verification

**Headless (pytest):**
- The same seed, configuration and commands give identical domain outcomes at every pacing setting, including unpaced.
- Changes to cooling or load change the temperature evolution from the same starting conditions.
- **The calibration targets in §5**, and the twin advisory comes before the 85 °C warning.
- Warning, critical trip, debounce, hysteresis, latching, stale sensors and the restart interlocks.
- The repair fixes the fault, and cooling alone can't authorise an unrepaired restart.
- Maintenance capacity, one work order per episode, and assignment without Neo4j.
- Conveyor-jam backpressure and part conservation.
- **The `import-linter` contract:** the twin never imports the plant, and observations never contain latent truth.
- Idempotent seeding and projection, stale-write rejection and active-run isolation.
- A database failure pauses advancement; a graph or LLM failure doesn't stop the control loop.
- Grounded AI tool results, ambiguous follow-ups, stale evidence, invalid query plans, and **generated-Cypher validator rejections** (writes, `CALL`, `LOAD CSV`, missing `run_id` scope).

Run the persistence and projection integration tests against real PostgreSQL and Neo4j. Test the AI orchestration with deterministic provider fixtures, without claiming a real model was used. Provide an opt-in smoke test against a real endpoint.

**Evaluation (`eval/`, with reports saved in `eval/reports/`):**
- **AI:** at least 30 questions (including follow-ups and the §9 list), with expected answers from a frozen fixture run. Report accuracy separately for the template path, the generated-Cypher fallback and demo mode; the rejection rate for invalid plans; and **adversarial prompts** (write, delete, control and injection attempts), which must be blocked 100 % of the time.
- **Detection:** compare twin events with the truth log. Report time to detect per failure mode, how early the residual advisory came compared with the threshold warning, and false alarms per simulated hour on `nominal_baseline`.
- **Policy comparison:** downtime and lost throughput for `cooling_failure` versus `cooling_failure_predictive`.

**Unity:**
- Edit Mode tests: protocol parsing, unit and ID mapping, snapshot ordering, run reset, part reconciliation and the presentation clock.
- Play Mode tests: asset selection, UI updates, pause and stop animation behaviour, and object lifecycle, all using recorded contract fixtures. (Fixtures test presentation, not the real integration.)

**Full-stack check:** open the factory, select CNC-01, start `cooling_failure`, and watch the motion and telemetry agree through advisory, warning, trip, repair and restart. Then ask who is responsible. Check the displayed values and event reasons against backend evidence. Also check reconnect and resync, several clients sharing one simulation, and that no parts are duplicated after a reset. Capture test logs and, when practical, Editor or player screenshots. **Playwright can't test a native Unity app.** Document any full-stack steps that couldn't be automated.

**Health endpoints** report simulation and persistence health separately from optional graph and AI degradation. Measure and report the observed update rate and scenario timings on the tested host. Don't claim real-time guarantees.

## 13. Milestones (stop after each one unless told to run autonomously)

| # | Scope | Done when |
|---|---|---|
| 1 | Headless plant: configuration, SimPy flow, equations, sensors, faults, deterministic scenarios, truth log | Calibration, determinism, part-conservation and jam tests pass |
| 2 | Twin: expected model, monitoring, control, maintenance planning, restart interlocks, `import-linter` boundary | `cooling_failure` runs headless in the documented order; the advisory comes before the warning; `nominal_baseline` has zero alerts; the predictive comparison is reported |
| 3 | Persistence, outbox, Neo4j projection, API, WebSocket, JSON contract | Integration tests pass on real databases; the projection shows its lag; the graph can be rebuilt |
| 4 | Unity: a vertical slice with one CNC and one conveyor, then the full synchronised factory, engineers, monitoring UI and graph panel | Edit Mode and Play Mode tests pass; the full-stack check passes up to the AI step |
| 5 | AI: template plans, the generated-Cypher fallback, demo mode, the evidence panel, the evaluation set | Evaluation reports are produced and adversarial prompts are 100 % blocked |
| 6 | Full-stack verification, Windows build, documentation | The §12 full-stack check passes and the §15 deliverables exist |

## 14. Development tools (optional; never needed at runtime)

Check what is actually installed before using anything, follow current official setup docs, and don't invent tool availability. Use them when present and relevant:
- **Unity CLI:** use `unity command` and `unity eval` from the shell to drive the Editor (generate the scene and prefabs, read console errors, run tests, build). Use `unity mcp` only if shell commands aren't suitable. Unity has deprecated the in-Editor AI Assistant MCP server in favour of the CLI.
- **MCP for Unity (CoplayDev):** only if it's the bridge already configured. Don't install competing bridges.
- **Official Neo4j MCP** in read-only mode, to inspect the development graph and test the templates and reference queries.
- **Context7:** documentation for the exact pinned versions.
- **Neo4j Agent Skills:** modelling, Cypher, the Python driver and the MCP.
- **Subagents** (if available): run a separate reviewer at the end of each milestone to check the work against its "done when" criteria.

Editor automation is a development aid, not the runtime link between Unity and Python. Terminal, database-driver and Unity Test Framework workflows are enough when the optional tools are missing. Building and validating the Unity app still needs the installed Editor and a license; report missing prerequisites honestly.

## 15. Operations and handover

- **Backend:** Dockerfiles, Compose for FastAPI, PostgreSQL and Neo4j, named volumes, healthchecks, automatic migrations and seeding, `.env.example`, and instructions for both shell and Windows PowerShell. After copying the environment file, `docker compose up --build` starts the seeded headless factory and the databases.
- **Unity:** document opening `unity-client/` in the pinned Editor and pressing Play, or launching the Windows build against the local API. State clearly that Compose doesn't launch a graphical Unity application. Provide a reproducible Windows build method and a launch helper. Document the required Editor modules, licensing, and LLM configuration (local or remote) separately.
- **Security:** bind published ports to localhost, keep credentials and model keys server-side, validate inputs, restrict browser CORS if it's enabled, and protect mutating demo controls with a configured admin token. The Unity settings panel accepts the token and keeps it in memory only. CORS is not authorisation for a native client.
- **Logging:** structured logs with correlation IDs and clear failure messages. Don't claim production readiness.
- **Deliver:**
  - complete Python source and the Unity project
  - meaningful tests and CI checks
  - README quickstart, Mermaid architecture and graph schema
  - equations with units and calibration results
  - JSON contract examples
  - guides for scenes and prefabs, scenarios, API examples and the build
  - evaluation reports and a test-results note
  
  Run the backend checks in CI and document the Editor and license prerequisites for Unity CI jobs. Document model simplifications, restart behaviour, graph consistency, dependency requirements and remaining limitations.
- **Finish** with the actual startup commands, the tests you ran and their results, the configured AI mode, and the material limitations.

## 16. Stretch goals (only after Milestone 6)

1. Use the twin's expected model to run "what-if" previews ahead of time (for example "what if CNC-02 runs at 120 % for an hour?") as an assistant tool, with the predicted curve shown in Unity.
2. Estimate remaining useful life from bearing-wear and vibration trends, and create preventive work orders.
3. Replace the procedural art with CC0 models (for example Kenney's Factory and Conveyor kits) without changing asset IDs.
4. Graph analytics, such as centrality on `FEEDS` to rank critical assets, highlighted in Unity.
