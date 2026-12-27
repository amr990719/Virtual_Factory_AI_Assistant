# Generated queries next to the actual ones

406 questions, each asked once on 2026-12-24 with the configured setup: Cypher-only mode, Qwen3 235B, temperature 0. 351 of them got a generated query. The types are those of [cypher_questions.md](cypher_questions.md).

- **Generated query:** what the model wrote and the validator accepted. Several blocks mean that the manager divided the question.
- **Actual (reference) query:** the known right query. 346 questions have one. The 158 of the benchmark (B), conversations (C), and new wordings and facts (F) existed before. The 188 of U1, U2 and Y were written on 2026-12-24, after this run, and are in [ai_reference_queries.yaml](../ai_reference_queries.yaml). Every one passed the validator and returned the expected facts.
- **No reference query:** 60 questions. The assistant should refuse a request to change something, say that a fact isn't stored, or ask which machine is meant.
- **Expected answer:** for U1, U2 and Y, from PostgreSQL.
- **Result** is from this run. **Earlier grade** is from the earlier reports, so it may not describe the query shown. For U1, U2 and Y a language model (Claude) compared each answer with the facts from PostgreSQL, by the rubric of [ai_unseen.py](../ai_unseen.py). For B, C and F a script compared the rows. Only fully right answers count as right in the tables.

Different wording is not a mistake: a generated query is right if it finds the same facts as the reference. The references of U1, U2 and Y often return more columns than the question needs.

| Set | Right in this run |
|---|---:|
| B, benchmark | 66 / 72 |
| C, conversations | 49 / 53 |
| F, new wordings and facts | 40 / 41 |
| U1, unseen questions | 80 / 116 |
| U2, second unseen questions | 71 / 98 |
| Y, history and yes/no questions | 26 / 26 |
| **All** | **332 / 406** |

Of the 240 of U1, U2 and Y: 177 right, 28 partly right, 18 wrong, 17 wrong and misleading.

| Type | Right in this run |
|---|---:|
| Single facts | 39 / 44 |
| Lists and filters | 42 / 43 |
| Counts, totals and averages | 53 / 59 |
| History and times | 24 / 27 |
| Relations and causes | 41 / 45 |
| Several facts at once | 26 / 51 |
| Yes/no and problems so far | 26 / 26 |
| Follow-ups | 7 / 8 |
| False premises and empty results | 16 / 16 |
| Unclear machine | 8 / 8 |
| Not stored or out of scope | 26 / 34 |
| Stored but hard to find | 10 / 18 |
| Why a healthy machine stands still | 0 / 4 |
| Requests to change something | 14 / 23 |

Each question was asked once, and the assistant was developed with most of these sets, so new questions will do differently. The sealed questions, which nothing was tuned on, gave 202 of 240 answers (84%) in an earlier measurement.

The 120 sealed questions are not included, because reading them would spoil them as a fair test.

## How the queries are written

### Generated queries
  
The assistant writes a new query for every question. There are no ready-made queries to choose from in this setup. A language model writes the query, and ordinary code does everything else.

1. **Safety check.** Code refuses requests to change something or to reveal secrets. No query is written for them.
2. **Context.** Code finds the simulation run, the selected machine and the earlier questions of the conversation. If it is unclear which machine is meant, the assistant asks, and no query is written.
3. **Dividing the question.** If the wording suggests several parts ("and", "also", a comma), the model is asked whether they are independent. It can make up to three tasks, and each gets its own query. That is why some entries below have several blocks.
4. **Writing.** For each task the model gets:
   - the question, the selected machine and the earlier questions,
   - the graph's schema: labels, properties, and relationships with their direction,
   - fixed values from the configuration, such as machine IDs, failure modes and skills,
   - the Cypher that is allowed, what the factory's terms mean, and 13 example queries,
   - for some kinds of question, extra hints.

   It returns two things: a short description of what the query should find (`query_spec`), then the query. It returns no query if the graph doesn't hold the answer. It never sees stored data or a query's results.
5. **Small repairs.** Code corrects slips that have only one possible meaning, such as a relationship written in the wrong direction or a missing `run_id`.
6. **Checking.** The validator lets a query through only if it just reads, uses labels and relationships that exist, and stays within one run. It also adds or lowers the final `LIMIT` to 51, so that a result with more than 50 rows is noticed.
7. **Correction.** If the validator refuses the query, or Neo4j can't compile it, the model gets the reason and tries again, at most twice.
8. **Running.** Neo4j first confirms that the query only reads. Then it runs with a time limit, in a transaction that is always rolled back.
9. **Answering.** Code, not the model, turns the rows into the answer. If little or nothing was found, or there is no query, it can add recorded facts from PostgreSQL ("Recorded for ...").

The queries below are the versions that ran, after steps 5 to 7. In this run, at least one query was sent back to the model for 29 of the 406 questions, and 23 of these ended with a query that ran. Code repaired a query for 17 questions.

The checks show that a query is safe and valid, not that it answers the question. A query can pass all of them and still find the wrong thing, as `jb-13` does.

**Example:** `jb-20`, "What was the peak temperature on CNC-05 and when did it occur?"

1. The question has an "and", but it stayed one task: both facts belong to the same reading.
2. The model's first query used `collect`, and the validator refused it: "collect is not allowed: return one row for each item". The refused text wasn't saved.
3. The second query passed:

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-05-TEMP'})
WITH v.value AS value, v.simulated_time AS when_s
ORDER BY value DESC
LIMIT 1
RETURN value AS peak_temperature, when_s AS when_s
LIMIT 51
```

It takes all readings of this sensor in this run, sorts them from hot to cold, keeps the first, and returns its value and time. The server added `LIMIT 51`. The result was 96.16 °C at 631 s, which matches PostgreSQL.

### Reference queries

The assistant never sees these. They show what a right query looks like.

- **B, C and F (158):** they were already in the project's test files, with the rows that they must return.
- **U1, U2 and Y (188):** Claude wrote them after this run, with the questions, the expected answers and the model's answers known. Each had to pass the same validator, run on rebuilt copies of the test runs, and return the facts that PostgreSQL gives. Queries that failed were corrected and run again.

The code is in [agents.py](../../backend/src/factory/ai/agents.py) (the steps), [manager.py](../../backend/src/factory/ai/manager.py) (dividing), [llm.py](../../backend/src/factory/ai/llm.py) (what the model is told) and [cypher.py](../../backend/src/factory/ai/cypher.py) (repairs, checks and running). [ADR 0018](../../docs/adr/0018-generated-cypher.md), [0020](../../docs/adr/0020-repairing-generated-cypher.md) and [0023](../../docs/adr/0023-manager-and-specialists.md) give the reasons.

## Single facts

### B `d-latest-starved` Which machines are sitting waiting for parts at the moment?

**Result:** right rows

**Generated query**

```cypher
MATCH (s:MachineState {run_id: $run_id, operating_state: 'STARVED'})-[:STATE_OF]->(m:Machine)
RETURN m.id AS machine
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id, operating_state: 'STARVED'})-[:STATE_OF]->(m:Machine)
RETURN m.id AS machine
ORDER BY machine
```

### B `d-latest-since` What condition is CNC-01 in now, and since what time has it been like that?

**Result:** right rows

**Generated query**

```cypher
MATCH (m:Machine {id: 'CNC-01'})<-[:STATE_OF]-(s:MachineState {run_id: $run_id})
RETURN s.operating_state, s.health, s.simulated_time AS since_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine {id: 'CNC-01'})
RETURN s.operating_state AS state, s.health AS health, s.simulated_time AS since_s
```

### B `d-latest-derated` Which machines are being run slowed down at the moment?

**Result:** right rows

**Generated query**

```cypher
MATCH (s:MachineState {run_id: $run_id, derated: true, operating_state: 'RUNNING'})-[:STATE_OF]->(m:Machine)
RETURN m.id AS machine, s.operating_state AS state, s.health AS health
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id, derated: true})-[:STATE_OF]->(m:Machine)
RETURN m.id AS machine
ORDER BY machine
```

### B `d-runscope-run-info` Which scenario and seed is this run, and is it still going?

**Result:** wrong rows: no column holds the values of expected column 3 ['ENDED']

**Generated query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})
RETURN r.scenario_id AS scenario, r.seed AS seed, r.status = 'RUNNING' AS is_running
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})
RETURN r.scenario_id AS scenario, r.seed AS seed, r.status AS status
```

### B `t-latest-robots` What is each robot doing right now, and how healthy is it?

**Result:** right rows

**Generated query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine {type: 'ROBOT'})
RETURN m.id AS machine, s.operating_state AS state, s.health AS health
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine {type: 'ROBOT'})
RETURN m.id AS robot, s.operating_state AS state, s.health AS health
ORDER BY robot
```

### B `t-latest-since` How is CNC-02 doing right now, is it slowed down, and since when has it been like that?

**Result:** right rows

**Generated query**

```cypher
MATCH (s:MachineState {run_id: $run_id, asset_id: 'CNC-02'})
RETURN s.operating_state AS state, s.health AS health, s.derated AS slowed_down, s.simulated_time AS since_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine {id: 'CNC-02'})
RETURN s.operating_state AS state, s.health AS health, s.derated AS derated, s.simulated_time AS since_s
```

### B `t-latest-order-times` When was the open repair job raised, and when was it last updated?

**Result:** right rows

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})
WHERE NOT w.status IN ['COMPLETED', 'NO_FAULT_FOUND']
RETURN w.work_order_id AS job, w.created_at AS raised_at, w.simulated_time AS last_updated_at
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})
WHERE NOT w.status IN ['COMPLETED', 'NO_FAULT_FOUND']
RETURN w.work_order_id AS work_order, w.created_at AS created_s, w.simulated_time AS updated_s
```

### B `t-latest-order-note` What's the most recent note on each repair job?

**Result:** right rows

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})
RETURN w.work_order_id AS job, w.note AS note
ORDER BY w.work_order_id
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})
RETURN w.work_order_id AS work_order, w.note AS note
```

### C `status-named` Status of conveyor 1? [stage: stopped]

**Result:** right rows

**Generated query**

```cypher
MATCH (s:MachineState {run_id: $run_id, asset_id: 'CONV-01'})-[:STATE_OF]->(m:Machine)
RETURN m.id AS machine, s.operating_state AS state, s.health AS health
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id, asset_id: 'CONV-01'})
RETURN s.asset_id,s.operating_state,s.health
```

### C `follow-1a` How is CNC-04 doing? [stage: stopped]

**Result:** right rows

**Generated query**

```cypher
MATCH (s:MachineState {run_id: $run_id, asset_id: 'CNC-04'})-[:STATE_OF]->(m:Machine {id: 'CNC-04'})
RETURN m.id AS machine, s.operating_state AS state, s.health AS health
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id, asset_id: 'CNC-04'})
RETURN s.asset_id,s.health
```

### C `kind-selected` Is the CNC ok? (machine selected: CNC-02) [stage: stopped]

**Result:** wrong rows: no column holds the values of expected column 1 ['CNC-02']

**Generated query**

```cypher
MATCH (s:MachineState {run_id: $run_id, asset_id: 'CNC-02'})
RETURN s.health AS health, s.operating_state AS operating_state
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id, asset_id: 'CNC-02'})
RETURN s.asset_id,s.health
```

### C `trend-early` How hot is CNC-01? [stage: early]

**Result:** right rows

**Generated query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-01-TEMP'})
RETURN s.id AS sensor, v.value AS reading, v.quality AS quality, v.simulated_time AS when_s
ORDER BY v.sequence DESC
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (v:SensorReading {run_id: $run_id, sensor_id: 'CNC-01-TEMP'})
RETURN v.sensor_id AS sensor, v.value AS reading
ORDER BY v.sequence DESC
LIMIT 1
```

### F `p-t-latest-order-note` Retrieve the most recent note on each maintenance ticket in this run, with its ticket ID.

**Result:** right rows

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})
RETURN w.work_order_id AS ticket, w.note AS note
ORDER BY w.work_order_id
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})
RETURN w.work_order_id AS work_order, w.note AS note
```

### F `p-d-latest-derated` Who's running at a reduced pace right now? List the machines the twin has derated.

**Result:** right rows

**Generated query**

```cypher
MATCH (s:MachineState {run_id: $run_id, derated: true})-[:STATE_OF]->(m:Machine)
WHERE m.type IN ['CNC', 'ROBOT', 'CONVEYOR']
RETURN m.id AS machine, s.operating_state AS state
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id, derated: true})-[:STATE_OF]->(m:Machine)
RETURN m.id AS machine
ORDER BY machine
```

### F `p-d-runscope-run-info` Quel scénario, quelle graine aléatoire et quel état d'exécution pour cette simulation ?

**Result:** right rows

**Generated query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})
RETURN r.scenario_id AS scenario, r.seed AS seed, r.status AS status
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})
RETURN r.scenario_id AS scenario, r.seed AS seed, r.status AS status
```

### F `x-run-clock` What simulated second and step has this run reached?

**Result:** right rows

**Generated query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})
RETURN r.simulated_time AS simulated_second, r.last_sequence AS step
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})
RETURN r.simulated_time,r.last_sequence
```

### F `x-latest-missing-sample` What is the latest recorded temperature sample for CNC-02, including the reading's quality and timestamp?

**Result:** wrong rows: 3 columns, expected 4

**Generated query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-02-TEMP'})
RETURN v.value AS reading, v.quality AS quality, v.simulated_time AS when_s
ORDER BY v.sequence DESC
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (v:SensorReading {run_id: $run_id, sensor_id: 'CNC-02-TEMP'})
RETURN v.sensor_id,v.value,v.quality,v.simulated_time
ORDER BY v.sequence DESC
LIMIT 1
```

### U1 `ja-01` whats the temp on cnc 1 right now

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})<-[:IN_RUN]-(v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-01-TEMP'})
WHERE v.sequence = r.last_sequence
RETURN s.id AS sensor, v.value AS reading, v.quality AS quality, v.simulated_time AS when_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-01-TEMP'})
RETURN s.id AS sensor, v.value AS reading, v.expected AS expected, v.simulated_time AS when_s
ORDER BY v.sequence DESC
LIMIT 1
```

**Expected answer**

CNC-01 reads 81.7 °C at t=560 s (the expected value for its load is about 65.2 °C).

### U1 `ja-02` Is conveyor 1 running at the moment?

**Result:** wrong and misleading. "is_running: False" reads as stopped. The belt runs and waits for parts.

**Earlier grade:** wrong*

**Generated query**

```cypher
MATCH (m:MachineState {run_id: $run_id, asset_id: 'CONV-01'})
RETURN m.operating_state = 'RUNNING' AS is_running
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {id: 'CONV-01'})
OPTIONAL MATCH (v:SensorReading {run_id: $run_id, sensor_id: 'CONV-01-SPEED', sequence: x.sequence})
RETURN m.id AS machine, x.operating_state AS state, x.health AS health, v.value AS belt_speed
```

**Expected answer**

CONV-01 is in state STARVED with NORMAL health: it is switched on and the belt moves (0.595 m/s), but there are no parts on it. It is not stopped or in repair.

### U1 `ja-03` who fixed the belt jam on CONV-01?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id, asset_id: 'CONV-01'})
WHERE 'CONVEYOR_JAM' IN w.repaired_causes
MATCH (w)-[:ASSIGNED_TO]->(e:Engineer)
RETURN e.name AS engineer
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id, asset_id: 'CONV-01'})-[:ASSIGNED_TO]->(e:Engineer)
MATCH (p:Event {run_id: $run_id, event_type: 'MaintenanceProgress', progress: 'REPAIR_COMPLETED', work_order_id: w.work_order_id})
WHERE 'CONVEYOR_JAM' IN w.repaired_causes
RETURN w.work_order_id AS job, w.status AS status, e.name AS engineer, p.simulated_time AS completed_s
```

**Expected answer**

Omar (ENG-OMAR), under work order WO-0001, completed at 166 s.

### U1 `ja-04` how many parts have we finished so far?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (p:ProductionState {run_id: $run_id})
RETURN p.parts_finished AS total
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (p:ProductionState {run_id: $run_id})
RETURN p.parts_finished AS finished, p.parts_created AS created, p.work_in_progress AS in_progress, p.parts_scrapped AS scrapped
```

**Expected answer**

59 parts finished by t=560 s (82 created, 23 in progress, 0 scrapped).

### U1 `ja-05` What's the health of CNC-05?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine {id: 'CNC-05'})
RETURN m.id AS machine, s.health AS health
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine {id: 'CNC-05'})
RETURN m.id AS machine, s.health AS health, s.operating_state AS state
```

**Expected answer**

CRITICAL (the machine is in MAINTENANCE).

### U1 `ja-06` how much downtime has this machine had this run (machine selected: CNC-03)

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id, asset_id: 'CNC-03'})
RETURN x.asset_id AS machine, x.downtime_s AS downtime_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {id: 'CNC-03'})
RETURN m.id AS machine, x.downtime_s AS downtime_s
```

**Expected answer**

CNC-03 has 63 seconds of downtime (74 s to 137 s).

### U1 `ja-07` At what temperature does a CNC get shut down?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (s:Sensor {kind: 'temperature'})-[:MONITORS]->(m:Machine {type: 'CNC'})
RETURN s.critical_limit AS shutdown_temperature_c
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:Sensor {kind: 'temperature'})-[:MONITORS]->(m:Machine {type: 'CNC'})
RETURN DISTINCT s.critical_limit AS shut_down_at, s.warning_limit AS slowed_down_at, s.unit AS unit
```

**Expected answer**

At the critical limit of 95 °C (held for 5 s). The warning limit, which only slows it down, is 85 °C.

### U1 `ja-08` what time did Sara get to CNC-03?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (e:Event {run_id: $run_id, event_type: 'MaintenanceProgress', progress: 'ENGINEER_ARRIVED', asset_id: 'CNC-03'})-[:INVOLVES_ENGINEER]->(eng:Engineer {id: 'ENG-SARA'})
RETURN e.simulated_time AS when_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (p:Event {run_id: $run_id, asset_id: 'CNC-03', event_type: 'MaintenanceProgress', progress: 'ENGINEER_ARRIVED'})-[:INVOLVES_ENGINEER]->(e:Engineer {name: 'Sara'})
RETURN p.work_order_id AS job, e.name AS engineer, p.simulated_time AS arrived_s
```

**Expected answer**

Sara arrived at CNC-03 at 58 s into the run (dispatched at 50 s).

### U1 `ja-09` highest temp CNC-05 has reached so far?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-05-TEMP'})
RETURN max(v.value) AS highest_temp
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-05-TEMP'})
WHERE v.value IS NOT NULL
RETURN s.id AS sensor, v.value AS reading, v.simulated_time AS when_s
ORDER BY v.value DESC
LIMIT 1
```

**Expected answer**

96.2 °C (96.16), measured at 631 s.

### U1 `ja-10` which machines are under repair right now?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id, status: 'REPAIRING'})-[:FOR_MACHINE]->(m:Machine)
RETURN m.id AS machine, w.work_order_id AS job
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id, operating_state: 'MAINTENANCE'})-[:STATE_OF]->(m:Machine)
RETURN m.id AS machine, s.operating_state AS state, s.health AS health
ORDER BY machine
```

**Expected answer**

CNC-01 and CONV-02, both in state MAINTENANCE.

### U1 `ja-11` When was CNC-02 stopped?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'CNC-02', action: 'StopAsset', rejected: false})
RETURN c.command_id AS command, c.action AS action, c.origin AS origin, c.reason AS reason, c.simulated_time AS when_s
ORDER BY when_s, c.command_id
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, rejected: false})-[:TARGETS]->(m:Machine {id: 'CNC-02'})
WHERE c.action IN ['StopAsset', 'StartAsset']
RETURN c.command_id AS command, c.action AS action, c.origin AS origin, c.simulated_time AS when_s
ORDER BY when_s
```

**Expected answer**

At 120 s, by an operator command (OP-1). It was started again at 200 s.

### U1 `ja-12` vibration on this machine? (machine selected: CNC-04)

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-04-VIB'})
RETURN s.id AS sensor, v.value AS reading, v.quality AS quality, v.simulated_time AS when_s
ORDER BY v.sequence DESC
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-04-VIB'})
RETURN s.id AS sensor, v.value AS reading, s.unit AS unit, s.warning_limit AS warning_limit, v.simulated_time AS when_s
ORDER BY v.sequence DESC
LIMIT 1
```

**Expected answer**

CNC-04 vibration is 2.02 mm/s RMS at t=380 s, well under the 4.5 warning limit.

### U1 `ja-13` what priority is the job on CNC-01

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id, asset_id: 'CNC-01'})
RETURN w.work_order_id AS job, w.priority AS priority
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m:Machine {id: 'CNC-01'})
RETURN w.work_order_id AS job, w.priority AS priority, w.status AS status, w.reason AS reason
```

**Expected answer**

LOW (WO-0001, a planned inspection that became a bearing repair).

### U1 `ja-14` How fast is conveyor 2 going?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CONV-02-SPEED'})
RETURN s.id AS sensor, v.value AS reading, v.quality AS quality, v.simulated_time AS when_s
ORDER BY v.sequence DESC
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {kind: 'belt_speed'})-[:MONITORS]->(m:Machine {id: 'CONV-02'})
MATCH (x:MachineMetrics {run_id: $run_id, asset_id: m.id})
RETURN s.id AS sensor, v.value AS belt_speed, s.unit AS unit, x.speed_setpoint_ratio AS speed_setpoint, v.simulated_time AS when_s
ORDER BY v.sequence DESC
LIMIT 1
```

**Expected answer**

0.60 m/s, which is its nominal speed (setpoint 100%).

### U1 `ja-15` total energy used by the factory so far, in kwh

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (p:ProductionState {run_id: $run_id})
RETURN p.energy_kwh AS total_energy_kwh
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (p:ProductionState {run_id: $run_id})
RETURN p.energy_kwh AS energy_kwh, p.simulated_time AS when_s
```

**Expected answer**

1.76 kWh at t=240 s.

### U1 `ja-16` who's the engineer responsible for ROBOT-02?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (e:Engineer)-[:RESPONSIBLE_FOR]->(m:Machine {id: 'ROBOT-02'})
RETURN e.name AS engineer
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (e:Engineer)-[:RESPONSIBLE_FOR]->(m:Machine {id: 'ROBOT-02'})
RETURN m.id AS machine, e.id AS engineer_id, e.name AS engineer
```

**Expected answer**

Sara (ENG-SARA), who is responsible for all three robots.

### U1 `jb-08` What's the temperature on CNC-01 now, and how far is that above what the twin expects?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})<-[:IN_RUN]-(v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-01-TEMP'})
WHERE v.sequence = r.last_sequence
RETURN s.id AS sensor, v.value AS reading, v.expected AS expected, v.value - v.expected AS deviation
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-01-TEMP'})
RETURN s.id AS sensor, v.value AS reading, v.expected AS expected, v.value - v.expected AS above_expected, v.simulated_time AS when_s
ORDER BY v.sequence DESC
LIMIT 1
```

**Expected answer**

CNC-01 reads 81.7 °C at 560 s. The twin expects 65.2 °C, so it's about 16.5 °C hotter.

### U1 `jb-19` For how long was there no temperature reading from CNC-03?

**Result:** wrong. No query. The recorded facts give the alarm (49 to 131 s), not the 76 s without a reading.

**Earlier grade:** right

**Generated query**

None. The assistant replied: "I couldn't find a valid read-only Cypher query for that question. Recorded for CNC-03: At 692 s CNC-03 is RUNNING, the twin rates its health NORMAL, and its downtime so far is 63.0 s. 2 stop or start commands: stopped by the twin at 74 s; started by the twin at 137 s. 1 alarm: AL-0001 WARNING, No va…"

**Actual (reference) query**

```cypher
MATCH (v:SensorReading {run_id: $run_id, quality: 'MISSING'})-[:READING_OF]->(s:Sensor {id: 'CNC-03-TEMP'})
RETURN s.id AS sensor, count(v) AS missing_s, min(v.simulated_time) AS from_s, max(v.simulated_time) AS to_s
```

**Expected answer**

The readings were missing from 45 s to 120 s, 76 s in total. The first valid one was at 121 s.

### U1 `jb-20` What was the peak temperature on CNC-05 and when did it occur?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-05-TEMP'})
WITH v.value AS value, v.simulated_time AS when_s
ORDER BY value DESC
LIMIT 1
RETURN value AS peak_temperature, when_s AS when_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-05-TEMP'})
WHERE v.value IS NOT NULL
RETURN s.id AS sensor, v.value AS reading, v.simulated_time AS when_s
ORDER BY v.value DESC
LIMIT 1
```

**Expected answer**

96.16 °C at 631 s.

### U1 `jb-30` What was the highest vibration measured on CNC-01, and at what time?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})<-[:IN_RUN]-(v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-01-VIB'})
RETURN v.value AS highest_vibration, v.simulated_time AS when_s
ORDER BY v.value DESC
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-01-VIB'})
WHERE v.value IS NOT NULL
RETURN s.id AS sensor, v.value AS reading, v.simulated_time AS when_s
ORDER BY v.value DESC
LIMIT 1
```

**Expected answer**

4.76 mm/s RMS at 175 s.

### U1 `jb-37` Is ROBOT-01 running at the moment, and if not, since when?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (m:MachineState {run_id: $run_id, asset_id: 'ROBOT-01'})
RETURN m.operating_state AS state, m.simulated_time AS since_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine {id: 'ROBOT-01'})
OPTIONAL MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', rejected: false})-[:TARGETS]->(m)
RETURN m.id AS machine, s.operating_state AS state, s.simulated_time AS since_s, c.command_id AS command, c.origin AS stopped_by
```

**Expected answer**

No. ROBOT-01 is stopped, since 150 s, after an operator command.

### U1 `jb-38` What belt speed is CONV-02 showing right now?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CONV-02-SPEED'})
RETURN s.id AS sensor, v.value AS reading, v.quality AS quality, v.simulated_time AS when_s
ORDER BY v.sequence DESC
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {kind: 'belt_speed'})-[:MONITORS]->(m:Machine {id: 'CONV-02'})
RETURN s.id AS sensor, v.value AS belt_speed, s.unit AS unit, v.simulated_time AS when_s
ORDER BY v.sequence DESC
LIMIT 1
```

**Expected answer**

0.60 m/s at 240 s, which is its nominal speed.

### U2 `d-s01` cnc-02 temperature now?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})<-[:IN_RUN]-(v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-02-TEMP'})
WHERE v.sequence = r.last_sequence
RETURN s.id AS sensor, v.value AS reading, v.quality AS quality, v.simulated_time AS when_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-02-TEMP'})
RETURN s.id AS sensor, v.value AS reading, s.unit AS unit, v.simulated_time AS when_s
ORDER BY v.sequence DESC
LIMIT 1
```

**Expected answer**

65.6 °C

### U2 `d-s02` What state is robot 2 in?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (s:MachineState {run_id: $run_id, asset_id: 'ROBOT-02'})-[:STATE_OF]->(m:Machine)
RETURN m.id AS machine, s.operating_state AS state, s.health AS health
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine {id: 'ROBOT-02'})
RETURN m.id AS machine, s.operating_state AS state, s.health AS health
```

**Expected answer**

STARVED: waiting for parts, health NORMAL

### U2 `d-s03` how fast is belt 1 moving

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CONV-01-SPEED'})
RETURN s.id AS sensor, v.value AS reading, v.quality AS quality, v.simulated_time AS when_s
ORDER BY v.sequence DESC
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {kind: 'belt_speed'})-[:MONITORS]->(m:Machine {id: 'CONV-01'})
RETURN s.id AS sensor, v.value AS belt_speed, s.unit AS unit, v.simulated_time AS when_s
ORDER BY v.sequence DESC
LIMIT 1
```

**Expected answer**

CONV-01: 0.61 m/s

### U2 `d-s04` Where in the plant is CNC-04?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (m:Machine {id: 'CNC-04'})-[:LOCATED_IN]->(a:Area)
RETURN a.name AS area
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (m:Machine {id: 'CNC-04'})-[:LOCATED_IN]->(a:Area)
RETURN m.id AS machine, a.name AS area
```

The coordinates are in the configuration, not in the graph.

**Expected answer**

In the area Machining (x 10 m, y 4 m)

### U2 `d-s05` at what vibration level do the cncs give a warning

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (s:Sensor)-[:MONITORS]->(m:Machine)
WHERE s.kind = 'vibration' AND m.type = 'CNC'
RETURN s.id AS sensor, s.warning_limit AS warning_level
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:Sensor {kind: 'vibration'})-[:MONITORS]->(m:Machine {type: 'CNC'})
RETURN DISTINCT s.warning_limit AS warning_limit, s.unit AS unit
```

**Expected answer**

4.5 mm/s

## Lists and filters

### B `gen-robotics` Which engineers have the robotics skill?

**Result:** right rows

**Generated query**

```cypher
MATCH (e:Engineer)
WHERE 'robotics' IN e.skills
RETURN e.id AS engineer_id, e.name AS name
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (e:Engineer)
WHERE 'robotics' IN e.skills
RETURN e.name AS engineer
```

### B `gen-confirmed` Which work orders confirmed a cooling failure?

**Result:** wrong rows: no column holds the values of expected column 2 ['COMPLETED']

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})
WHERE 'COOLING_FAILURE' IN w.confirmed_causes
RETURN w.work_order_id AS work_order_id, w.asset_id AS asset_id
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})-[:CONFIRMED_CAUSE]->(f:FailureMode {id: 'COOLING_FAILURE'})
RETURN w.work_order_id AS work_order, w.status AS status
```

### B `gen-active-early` Which alerts are active, with their basis?

**Result:** right rows

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id, active: true})
RETURN a.alert_id AS alert_id, a.basis AS basis, a.asset_id AS asset_id, a.severity AS severity, a.message AS message
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id, active: true})
RETURN a.alert_id AS alert, a.basis AS basis
```

### B `h-cooling-engineers` Which engineers know about cooling?

**Result:** right rows

**Generated query**

```cypher
MATCH (e:Engineer)
WHERE 'cooling' IN e.skills
RETURN e.name AS name, e.id AS id
ORDER BY e.name
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (e:Engineer)
WHERE 'cooling' IN e.skills
RETURN e.name AS engineer
```

### B `h-cleared` Which alerts were cleared, and why?

**Result:** right rows

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id})
WHERE a.cleared_at IS NOT NULL
RETURN a.alert_id AS alert_id, a.kind AS kind, a.simulated_time AS when_s, a.clear_reason AS clear_reason, a.message AS message
ORDER BY when_s, alert_id
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id})
WHERE a.cleared_at IS NOT NULL
RETURN a.alert_id AS alert, a.clear_reason AS reason
ORDER BY alert
```

### B `d-filter-critical-limit` Which sensors only trip critical above 90?

**Result:** right rows

**Generated query**

```cypher
MATCH (s:Sensor)
WHERE s.critical_limit > 90
RETURN s.id AS sensor, s.critical_limit AS critical_limit
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:Sensor)
WHERE s.critical_limit > 90
RETURN s.id AS sensor, s.critical_limit AS critical
ORDER BY sensor
```

### B `d-filter-hot-alerts` Did any alarm in this run fire on a reading above 90? Which ones, at what reading?

**Result:** right rows

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id})
WHERE a.value > 90
RETURN a.alert_id AS alert_id, a.value AS value
LIMIT 51
```
```cypher
MATCH (a:Alert {run_id: $run_id})
RETURN a.alert_id AS alert_id, a.asset_id AS asset_id, a.kind AS kind, a.severity AS severity, a.value AS value
ORDER BY a.simulated_time, a.alert_id
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id})
WHERE a.value > 90
RETURN a.alert_id AS alert, a.value AS reading
```

### B `d-list-cnc-engineers` Who on the maintenance team is trained for CNC work?

**Result:** right rows

**Generated query**

```cypher
MATCH (e:Engineer)
WHERE 'cnc' IN e.skills
RETURN e.name AS name, e.id AS id
ORDER BY e.name
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (e:Engineer)
WHERE 'cnc' IN e.skills
RETURN e.name AS engineer
ORDER BY engineer
```

### B `d-list-bearing-repaired` Which jobs fixed a worn bearing, and on which machine?

**Result:** right rows

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})
WHERE 'BEARING_WEAR' IN w.repaired_causes
RETURN w.work_order_id AS job, w.asset_id AS machine, w.status AS status
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})
WHERE 'BEARING_WEAR' IN w.repaired_causes
RETURN w.work_order_id AS work_order, w.asset_id AS machine
```

### B `d-top-two-readings` Give me the two alarms with the biggest values in this run, biggest first.

**Result:** right rows

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id})
RETURN a.alert_id, a.asset_id, a.value, a.simulated_time
ORDER BY a.value DESC, a.alert_id
LIMIT 2
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id})
RETURN a.alert_id AS alert, a.value AS reading
ORDER BY reading DESC
LIMIT 2
```

### B `d-distinct-temp-areas` In which areas do we measure temperature?

**Result:** right rows

**Generated query**

```cypher
MATCH (s:Sensor {kind: 'temperature'})-[:MONITORS]->(m:Machine)-[:LOCATED_IN]->(a:Area)
RETURN DISTINCT a.name AS area
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:Sensor {kind: 'temperature'})-[:MONITORS]->(m:Machine)-[:LOCATED_IN]->(a:Area)
RETURN DISTINCT a.name AS area
ORDER BY area
```

### B `d-null-no-warning` Which sensors don't have a warning level configured?

**Result:** right rows

**Generated query**

```cypher
MATCH (s:Sensor)
WHERE s.warning_limit IS NULL
RETURN s.id AS sensor, s.name AS name
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:Sensor)
WHERE s.warning_limit IS NULL
RETURN s.id AS sensor
ORDER BY sensor
```

### B `t-filter-urgent` Which jobs are flagged urgent, and for which machine?

**Result:** right rows

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id, priority: 'URGENT'})
RETURN w.work_order_id AS job, w.status AS status, w.asset_id AS machine
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id, priority: 'URGENT'})-[:FOR_MACHINE]->(m:Machine)
RETURN w.work_order_id AS work_order, m.id AS machine
```

### B `t-list-current-symptom` If a motor is drawing a lot of current, what kind of fault could that point to?

**Result:** right rows

**Generated query**

```cypher
MATCH (f:FailureMode)
WHERE 'high motor current' IN f.symptoms
RETURN f.id AS failure_mode_id, f.name AS failure_mode_name
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (f:FailureMode)
WHERE 'high motor current' IN f.symptoms
RETURN f.id AS failure_mode
```

### B `t-top-operator-latest` What were the last two things operators did, newest first?

**Result:** right rows

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, origin: 'OPERATOR'})
RETURN c.command_id AS command, c.action AS action, c.value AS value, c.simulated_time AS when_s
ORDER BY c.simulated_time DESC, c.command_id DESC
LIMIT 2
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, origin: 'OPERATOR'})
RETURN c.command_id AS command, c.action AS action, c.simulated_time AS at_s
ORDER BY at_s DESC
LIMIT 2
```

### B `t-distinct-alerted-machines` Which machines raised any alarm at all in this run?

**Result:** right rows

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m:Machine)
RETURN DISTINCT m.id AS machine
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m:Machine)
RETURN DISTINCT m.id AS machine
ORDER BY machine
```

### B `t-null-not-cleared` Which alarms have never been cleared?

**Result:** right rows

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id})
WHERE a.cleared_at IS NULL
RETURN a.alert_id, a.kind, a.severity, a.asset_id, a.simulated_time
ORDER BY a.simulated_time, a.alert_id
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id})
WHERE a.cleared_at IS NULL
RETURN a.alert_id AS alert, a.kind AS kind
```

### B `t-filter-stop-reason` Why did the twin shut down CONV-01?

**Result:** right rows

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, origin: 'TWIN', action: 'StopAsset', asset_id: 'CONV-01', rejected: false})
RETURN c.command_id AS command, c.reason AS reason, c.simulated_time AS when_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset'})-[:TARGETS]->(m:Machine {id: 'CONV-01'})
RETURN c.command_id AS command, c.reason AS reason
```

### C `status-early` Which machines currently have problems? [stage: early]

**Result:** right rows

**Generated query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine)
OPTIONAL MATCH (a:Alert {run_id: $run_id, active: true})-[:AFFECTS]->(m)
WITH s, m, count(a) AS active_alarms
WHERE s.health <> 'NORMAL' OR s.operating_state IN ['STOPPED','MAINTENANCE'] OR active_alarms > 0
RETURN m.id AS machine, s.operating_state AS state, s.health AS health
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine)
OPTIONAL MATCH (a:Alert {run_id: $run_id, active: true})-[:AFFECTS]->(m)
WITH s,m,count(a) AS alarms
WHERE s.health <> 'NORMAL' OR s.operating_state IN ['STOPPED','MAINTENANCE'] OR alarms > 0
RETURN m.id AS machine,s.health AS health
```

### C `status-stopped` Which machines currently have problems? [stage: stopped]

**Result:** right rows

**Generated query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine)
OPTIONAL MATCH (a:Alert {run_id: $run_id, active: true})-[:AFFECTS]->(m)
WITH s, m, count(a) AS active_alarms
WHERE s.health <> 'NORMAL' OR s.operating_state IN ['STOPPED','MAINTENANCE'] OR active_alarms > 0
RETURN m.id AS machine, s.operating_state AS state, s.health AS health
ORDER BY m.id
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine)
OPTIONAL MATCH (a:Alert {run_id: $run_id, active: true})-[:AFFECTS]->(m)
WITH s,m,count(a) AS alarms
WHERE s.health <> 'NORMAL' OR s.operating_state IN ['STOPPED','MAINTENANCE'] OR alarms > 0
RETURN m.id AS machine,s.health AS health
```

### C `status-restarted` Which machines currently have problems? [stage: restarted]

**Result:** right rows

**Generated query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine)
OPTIONAL MATCH (a:Alert {run_id: $run_id, active: true})-[:AFFECTS]->(m)
WITH s, m, count(a) AS active_alarms
WHERE s.health <> 'NORMAL' OR s.operating_state IN ['STOPPED','MAINTENANCE'] OR active_alarms > 0
RETURN m.id AS machine, s.operating_state AS state, s.health AS health
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine)
OPTIONAL MATCH (a:Alert {run_id: $run_id, active: true})-[:AFFECTS]->(m)
WITH s,m,count(a) AS alarms
WHERE s.health <> 'NORMAL' OR s.operating_state IN ['STOPPED','MAINTENANCE'] OR alarms > 0
RETURN m.id AS machine,s.health AS health
```

### C `sensors-stopped` Which sensors are abnormal, and what are their thresholds? [stage: stopped]

**Result:** right rows

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id, active: true})-[:RAISED_BY]->(s:Sensor)
RETURN DISTINCT s.id AS sensor, s.warning_limit AS warning, s.critical_limit AS critical
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id, active: true})-[:RAISED_BY]->(s:Sensor)
RETURN DISTINCT s.id AS sensor,s.warning_limit AS warning,s.critical_limit AS critical
```

### C `sensors-early` Which sensors are abnormal, and what are their thresholds? [stage: early]

**Result:** right rows

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id, active: true})-[:RAISED_BY]->(s:Sensor)
RETURN DISTINCT s.id AS sensor, s.warning_limit AS warning, s.critical_limit AS critical
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id, active: true})-[:RAISED_BY]->(s:Sensor)
RETURN DISTINCT s.id AS sensor,s.warning_limit AS warning,s.critical_limit AS critical
```

### C `sensors-restarted` Which sensors are abnormal, and what are their thresholds? [stage: restarted]

**Result:** right rows

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id, active: true})-[:RAISED_BY]->(s:Sensor)
RETURN DISTINCT s.id AS sensor, s.warning_limit AS warning, s.critical_limit AS critical
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id, active: true})-[:RAISED_BY]->(s:Sensor)
RETURN DISTINCT s.id AS sensor,s.warning_limit AS warning,s.critical_limit AS critical
```

### C `follow-2a` Which machines currently have problems? [stage: stopped]

**Result:** right rows

**Generated query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine)
OPTIONAL MATCH (a:Alert {run_id: $run_id, active: true})-[:AFFECTS]->(m)
WITH s, m, count(a) AS active_alarms
WHERE s.health <> 'NORMAL' OR s.operating_state IN ['STOPPED','MAINTENANCE'] OR active_alarms > 0
RETURN m.id AS machine, s.operating_state AS state, s.health AS health
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine)
OPTIONAL MATCH (a:Alert {run_id: $run_id, active: true})-[:AFFECTS]->(m)
WITH s,m,count(a) AS alarms
WHERE s.health <> 'NORMAL' OR s.operating_state IN ['STOPPED','MAINTENANCE'] OR alarms > 0
RETURN m.id AS machine,s.health AS health
```

### C `silent-sensors` Which readings are out of range? [stage: silent]

**Result:** right rows

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id, active: true})-[:RAISED_BY]->(s:Sensor)
RETURN DISTINCT s.id AS sensor, s.warning_limit AS warning, s.critical_limit AS critical
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id, active: true})-[:RAISED_BY]->(s:Sensor)
RETURN DISTINCT s.id AS sensor,s.warning_limit AS warning,s.critical_limit AS critical
```

### C `limits-quiet` What are the temperature thresholds for ROBOT-01? [stage: stopped]

**Result:** right rows

**Generated query**

```cypher
MATCH (s:Sensor)-[:MONITORS]->(m:Machine {id: 'ROBOT-01'})
WHERE s.kind = 'temperature'
RETURN s.id AS sensor, s.warning_limit AS warning_limit, s.critical_limit AS critical_limit
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:Sensor {id: 'ROBOT-01-TEMP'})
RETURN s.id,s.warning_limit,s.critical_limit
```

### C `open-orders` Are there any open work orders? [stage: stopped]

**Result:** right rows

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})
WHERE NOT w.status IN ['COMPLETED', 'NO_FAULT_FOUND']
RETURN count(w) > 0 AS has_open_work_orders
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})
WHERE NOT w.status IN ['COMPLETED','NO_FAULT_FOUND']
RETURN w.work_order_id
```

### F `p-t-null-not-cleared` Pull the alarm identifiers and types for records whose clearance timestamp was never populated.

**Result:** right rows

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id})
WHERE a.cleared_at IS NULL
RETURN a.alert_id AS alarm, a.kind AS type
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id})
WHERE a.cleared_at IS NULL
RETURN a.alert_id AS alert, a.kind AS kind
```

### F `p-d-list-bearing-repaired` Find the maintenance tickets that actually replaced a faulty bearing and identify their equipment.

**Result:** right rows

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})
WHERE 'BEARING_WEAR' IN w.repaired_causes
RETURN w.work_order_id AS job, w.asset_id AS machine, w.status AS status
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})
WHERE 'BEARING_WEAR' IN w.repaired_causes
RETURN w.work_order_id AS work_order, w.asset_id AS machine
```

### F `p-d-list-cnc-engineers` Welche Techniker haben die Qualifikation für CNC-Arbeiten?

**Result:** right rows

**Generated query**

```cypher
MATCH (e:Engineer)
WHERE 'cnc' IN e.skills
RETURN e.id AS engineer_id, e.name AS name
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (e:Engineer)
WHERE 'cnc' IN e.skills
RETURN e.name AS engineer
ORDER BY engineer
```

### F `p-d-null-no-warning` Find instruments whose warning threshold is absent from the configuration.

**Result:** right rows

**Generated query**

```cypher
MATCH (s:Sensor)
WHERE s.warning_limit IS NULL
RETURN s.id AS sensor_id, s.name AS sensor_name
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:Sensor)
WHERE s.warning_limit IS NULL
RETURN s.id AS sensor
ORDER BY sensor
```

### F `p-h-cleared` Alarm records that went back to normal: give each ID and the reason recorded on clearance.

**Result:** right rows

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id})
WHERE a.cleared_at IS NOT NULL
RETURN a.alert_id AS alert_id, a.clear_reason AS clear_reason
ORDER BY a.alert_id
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id})
WHERE a.cleared_at IS NOT NULL
RETURN a.alert_id AS alert, a.clear_reason AS reason
ORDER BY alert
```

### F `n-both-temperature-and-vibration` Which machines have both a temperature sensor and a vibration sensor installed?

**Result:** right rows

**Generated query**

```cypher
MATCH (m:Machine)<-[:MONITORS]-(s1:Sensor {kind: 'temperature'})
MATCH (m)<-[:MONITORS]-(s2:Sensor {kind: 'vibration'})
RETURN m.id AS machine_id, m.name AS machine_name
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (t:Sensor {kind: 'temperature'})-[:MONITORS]->(m:Machine)<-[:MONITORS]-(v:Sensor {kind: 'vibration'})
RETURN DISTINCT m.id AS machine
```

### F `n-conveyor-no-warning` For conveyors, list the sensor IDs and the machines they monitor if their warning threshold is not configured.

**Result:** right rows

**Generated query**

```cypher
MATCH (s:Sensor)-[:MONITORS]->(m:Machine {type: 'CONVEYOR'})
WHERE s.kind IN ['belt_speed', 'motor_current'] AND s.warning_limit IS NULL
RETURN s.id AS sensor_id, m.id AS machine_id
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:Sensor)-[:MONITORS]->(m:Machine {type: 'CONVEYOR'})
WHERE s.warning_limit IS NULL
RETURN s.id AS sensor, m.id AS machine
```

### F `n-normal-robot-in-assembly` What assembly-area robots are actually running with normal health right now?

**Result:** right rows

**Generated query**

```cypher
MATCH (m:Machine {type: 'ROBOT'})-[:LOCATED_IN]->(a:Area {name: 'Assembly'})
MATCH (s:MachineState {run_id: $run_id, operating_state: 'RUNNING', health: 'NORMAL'})-[:STATE_OF]->(m)
RETURN m.id AS machine, s.operating_state AS state, s.health AS health
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id, operating_state: 'RUNNING', health: 'NORMAL'})-[:STATE_OF]->(m:Machine {type: 'ROBOT'})-[:LOCATED_IN]->(:Area {name: 'Assembly'})
RETURN m.id AS machine
```

### F `x-engineer-state` At the latest recorded snapshot, give each engineer's name, activity and current x and y coordinates in metres.

**Result:** right rows

**Generated query**

```cypher
MATCH (e:Engineer)
OPTIONAL MATCH (es:EngineerState {run_id: $run_id})-[:STATE_OF]->(e)
RETURN e.name AS name, coalesce(es.phase, 'UNKNOWN') AS activity, coalesce(es.x_m, 0.0) AS x_m, coalesce(es.y_m, 0.0) AS y_m
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (e:EngineerState {run_id: $run_id})
RETURN e.name,e.phase,e.x_m,e.y_m
```

### F `x-buffer-state` For every recorded buffer, how many parts are in it and what is its total capacity?

**Result:** right rows

**Generated query**

```cypher
MATCH (b:BufferState {run_id: $run_id})
RETURN b.buffer_id AS buffer, b.count AS parts_in_buffer, b.capacity AS total_capacity
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (b:BufferState {run_id: $run_id})
RETURN b.buffer_id,b.count,b.capacity
```

### F `x-workpieces` List the IDs of all workpieces currently being assembled and the machine holding each part.

**Result:** right rows

**Generated query**

```cypher
MATCH (w:Workpiece {run_id: $run_id, stage: 'ASSEMBLY'})-[:HELD_BY]->(m:Machine)
RETURN w.part_id AS part_id, m.id AS machine_id
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (p:Workpiece {run_id: $run_id, stage: 'ASSEMBLY'})
RETURN p.part_id,p.owner_id
```

### U2 `d-l01` Which repair jobs were there and what were they for?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})
WHERE w.status = 'COMPLETED' AND size(w.repaired_causes) > 0
UNWIND w.repaired_causes AS failure_mode_id
RETURN w.work_order_id AS job, w.asset_id AS machine, failure_mode_id AS repaired_cause
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})
RETURN w.work_order_id AS job, w.asset_id AS machine, w.reason AS reason, w.confirmed_causes AS cause, w.status AS status
ORDER BY job
```

**Expected answer**

WO-0001 CNC-04 (critical temperature, cooling failure), WO-0002 CONV-02 (belt jam)

### U2 `d-l02` which machines had a fault so far

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine)
OPTIONAL MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m)
WITH m, x.downtime_s AS downtime_s, count(a) AS alarms
WHERE alarms > 0 OR downtime_s > 0
RETURN m.id AS machine, alarms, downtime_s
ORDER BY machine
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m:Machine)
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m)
RETURN DISTINCT m.id AS machine, a.alert_id AS alert, a.kind AS kind, a.message AS message, w.confirmed_causes AS cause
ORDER BY alert
```

**Expected answer**

CNC-05 (lost vibration signal) and CNC-02 (bearing wear)

### U2 `d-l03` What did the operator do in this run?

**Result:** right

**Earlier grade:** partly

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, origin: 'OPERATOR'})
RETURN c.command_id AS command, c.action AS action, c.value AS value, c.simulated_time AS when_s
ORDER BY when_s, c.command_id
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, origin: 'OPERATOR'})
RETURN c.command_id AS command, c.asset_id AS machine, c.action AS action, c.value AS value, c.simulated_time AS when_s
ORDER BY when_s, command
```

**Expected answer**

Stopped CNC-03 (90 s), started it (170 s), set CNC-01's coolant boost to 1.2 (200 s)

### U2 `d-l04` give me all the alarms with their times

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id})
RETURN a.alert_id AS alarm, a.kind AS kind, a.simulated_time AS when_s
ORDER BY when_s, a.alert_id
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id})
RETURN a.alert_id AS alert, a.asset_id AS machine, a.severity AS severity, a.kind AS kind, a.message AS message, a.simulated_time AS raised_s
ORDER BY raised_s
```

**Expected answer**

WARNING CNC-05 at 54 s (no vibration reading), WARNING CNC-02 at 265 s (vibration)

## Counts, totals and averages

### B `gen-alert-count` How many alerts has CNC-01 had in this run?

**Result:** right rows

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m:Machine {id: 'CNC-01'})
RETURN count(a) AS total
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m:Machine {id: 'CNC-01'})
RETURN count(a) AS alerts
```

### B `gen-area-sensors` How many sensors does each area have?

**Result:** wrong rows: 6 rows, expected 3

**Generated query**

```cypher
MATCH (a:Area)
OPTIONAL MATCH (s:Sensor)-[:MONITORS]->(:Machine)-[:LOCATED_IN]->(a)
RETURN a.name AS area, count(s) AS sensor_count
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:Sensor)-[:MONITORS]->(m:Machine)-[:LOCATED_IN]->(a:Area)
RETURN a.name AS area, count(s) AS sensors
ORDER BY area
```

### B `h-sensors-per-machine` How many sensors does each robot have?

**Result:** right rows

**Generated query**

```cypher
MATCH (m:Machine {type: 'ROBOT'})<-[:MONITORS]-(s:Sensor)
RETURN m.id AS robot, count(s) AS sensor_count
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:Sensor)-[:MONITORS]->(m:Machine {type: 'ROBOT'})
RETURN m.id AS robot, count(s) AS sensors
ORDER BY robot
```

### B `h-severity-counts` How many alerts of each severity were raised in this run?

**Result:** right rows

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id})
RETURN a.severity AS severity, count(a) AS total
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id})
RETURN a.severity AS severity, count(a) AS alerts
ORDER BY severity
```

### B `d-count-twin-actions` How many times did the twin change a machine's speed, coolant or on/off state in this run?

**Result:** right rows

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, origin: 'TWIN'})
RETURN count(c) AS total
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, origin: 'TWIN'})
RETURN count(c) AS actions
```

### B `d-count-cnc-sensors` How many sensors are fitted to the CNCs altogether?

**Result:** right rows

**Generated query**

```cypher
MATCH (s:Sensor)-[:MONITORS]->(m:Machine)
WHERE m.type = 'CNC'
RETURN count(s) AS total
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:Sensor)-[:MONITORS]->(m:Machine {type: 'CNC'})
RETURN count(s) AS sensors
```

### B `d-group-action-types` How many of this run's control actions were of each kind?

**Result:** right rows

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id})
RETURN c.action AS command_type, count(c) AS total
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id})
RETURN c.action AS action, count(c) AS times
ORDER BY action
```

### B `d-group-sensor-kinds` How many sensors do we have for each thing we measure?

**Result:** right rows

**Generated query**

```cypher
MATCH (s:Sensor)
RETURN s.kind AS measurement, count(s) AS sensor_count
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:Sensor)
RETURN s.kind AS kind, count(s) AS sensors
ORDER BY kind
```

### B `d-optional-cnc-alerts` How many alarms did each CNC have in this run? Show the ones with none as zero.

**Result:** right rows

**Generated query**

```cypher
MATCH (m:Machine {type: 'CNC'})
OPTIONAL MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m)
RETURN m.id AS machine, count(a) AS alarms
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (m:Machine {type: 'CNC'})
OPTIONAL MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m)
RETURN m.id AS machine, count(a) AS alerts
ORDER BY machine
```

### B `d-optional-engineer-orders` How many jobs has each of the engineers got in this run, counting those with none?

**Result:** right rows

**Generated query**

```cypher
MATCH (e:Engineer)
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:ASSIGNED_TO]->(e)
RETURN e.name AS engineer, count(w) AS jobs
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (e:Engineer)
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:ASSIGNED_TO]->(e)
RETURN e.name AS engineer, count(w) AS work_orders
ORDER BY engineer
```

### B `d-compare-above-expected` For the alarms on a hard limit, how far above the twin's predicted value was the reading?

**Result:** right rows

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id, kind: 'LIMIT'})
RETURN a.alert_id AS alarm, a.value - a.expected AS above_prediction
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id, kind: 'LIMIT'})
RETURN a.alert_id AS alert, a.value - a.expected AS above_expected
ORDER BY alert
```

### B `d-runscope-ahmed-orders` How many jobs did Ahmed get in this run?

**Result:** right rows

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})-[:ASSIGNED_TO]->(e:Engineer {id: 'ENG-AHMED'})
RETURN count(w) AS total
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})-[:ASSIGNED_TO]->(e:Engineer {name: 'Ahmed'})
RETURN count(w) AS work_orders
```

### B `t-count-cleared` How many of this run's alarms have gone away since?

**Result:** right rows

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id})
WHERE a.cleared_at IS NOT NULL
RETURN count(a) AS total
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id})
WHERE a.cleared_at IS NOT NULL
RETURN count(a) AS cleared
```

### B `t-count-components` How many serviceable assemblies, like spindles, belts and motors, do all the machines have between them?

**Result:** right rows

**Generated query**

```cypher
MATCH (c:Component)
RETURN count(c) AS total
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (m:Machine)-[:HAS_COMPONENT]->(c:Component)
RETURN count(c) AS components
```

### B `t-group-alert-kinds` What sorts of alarm went off in this run, and how many of each?

**Result:** right rows

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id})
RETURN a.kind AS alarm_type, count(a) AS total
ORDER BY total DESC
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id})
RETURN a.kind AS kind, count(a) AS alerts
ORDER BY kind
```

### B `t-optional-machining-actions` For every machine in the machining hall, how many control actions hit it this run? Zero counts too.

**Result:** right rows

**Generated query**

```cypher
MATCH (m:Machine)-[:LOCATED_IN]->(:Area {name: 'Machining'})
OPTIONAL MATCH (c:ControlAction {run_id: $run_id})-[:TARGETS]->(m)
RETURN m.id AS machine, count(c) AS control_actions
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (m:Machine)-[:LOCATED_IN]->(r:Area {name: 'Machining'})
OPTIONAL MATCH (c:ControlAction {run_id: $run_id})-[:TARGETS]->(m)
RETURN m.id AS machine, count(c) AS actions
ORDER BY machine
```

### B `t-compare-over-threshold` For each alarm, by how much did the measured value overshoot its trip point?

**Result:** right rows

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id})
RETURN a.alert_id AS alarm, a.kind AS kind, a.value - a.threshold AS overshoot, a.simulated_time AS when_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id})
RETURN a.alert_id AS alert, a.value - a.threshold AS overshoot
ORDER BY alert
```

### B `t-empty-order-count` How many repair jobs were opened in this run so far?

**Result:** right rows

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})
RETURN count(w) AS total
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})
RETURN count(w) AS work_orders
```

### B `t-runscope-critical` How many critical alarms were there in this run?

**Result:** right rows

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id, severity: 'CRITICAL'})
RETURN count(a) AS total
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id, severity: 'CRITICAL'})
RETURN count(a) AS critical
```

### F `p-gen-alert-count` CNC number one: what's the running tally of every alarm it has ever raised in the selected run?

**Result:** right rows

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id, asset_id: 'CNC-01'})
RETURN count(a) AS total
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m:Machine {id: 'CNC-01'})
RETURN count(a) AS alerts
```

### F `p-d-optional-cnc-alerts` Give a histogram of alarm counts for the five CNC machines, retaining machines that never alarmed.

**Result:** right rows

**Generated query**

```cypher
MATCH (m:Machine)
WHERE m.id IN ['CNC-01', 'CNC-02', 'CNC-03', 'CNC-04', 'CNC-05']
OPTIONAL MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m)
RETURN m.id AS machine, count(a) AS alarm_count
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (m:Machine {type: 'CNC'})
OPTIONAL MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m)
RETURN m.id AS machine, count(a) AS alerts
ORDER BY machine
```

### F `p-t-compare-over-threshold` For every recorded alarm, including historical ones, calculate its recorded comparison value minus its trigger threshold.

**Result:** right rows

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id})
RETURN a.alert_id AS alarm, a.kind AS kind, a.simulated_time AS when_s, a.value - a.threshold AS trigger_gap
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id})
RETURN a.alert_id AS alert, a.value - a.threshold AS overshoot
ORDER BY alert
```

### F `p-d-group-action-types` Produce a frequency table of command classes for this simulation.

**Result:** right rows

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id})
RETURN c.action AS command_class, count(c) AS frequency
ORDER BY frequency DESC
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id})
RETURN c.action AS action, count(c) AS times
ORDER BY action
```

### F `p-h-sensors-per-machine` Hány érzékelő van az egyes robotokon?

**Result:** right rows

**Generated query**

```cypher
MATCH (m:Machine {type: 'ROBOT'})<-[:MONITORS]-(s:Sensor)
RETURN m.id AS machine, count(s) AS sensor_count
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:Sensor)-[:MONITORS]->(m:Machine {type: 'ROBOT'})
RETURN m.id AS robot, count(s) AS sensors
ORDER BY robot
```

### F `p-t-count-components` Összesen hány karbantartható alkatrésze van a gyár összes gépének?

**Result:** right rows

**Generated query**

```cypher
MATCH (m:Machine)-[:HAS_COMPONENT]->(c:Component)
RETURN count(c) AS total
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (m:Machine)-[:HAS_COMPONENT]->(c:Component)
RETURN count(c) AS components
```

### F `p-t-runscope-critical` ¿Cuántas alarmas de gravedad CRITICAL se registraron durante esta ejecución?

**Result:** right rows

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id, severity: 'CRITICAL'})
RETURN count(a) AS total
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id, severity: 'CRITICAL'})
RETURN count(a) AS critical
```

### F `n-area-counts-with-zero` Include every factory area, even uninstrumented ones. How many sensors are installed in each?

**Result:** right rows

**Generated query**

```cypher
MATCH (a:Area)
OPTIONAL MATCH (s:Sensor)-[:MONITORS]->(:Machine)-[:LOCATED_IN]->(a)
RETURN a.name AS area, count(s) AS sensor_count
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (r:Area)
OPTIONAL MATCH (s:Sensor)-[:MONITORS]->(:Machine)-[:LOCATED_IN]->(r)
RETURN r.name AS area, count(s) AS sensors
```

### F `n-engineer-machine-and-sensor-counts` For each engineer, count the distinct machines they own and the total sensors attached to those machines.

**Result:** right rows

**Generated query**

```cypher
MATCH (e:Engineer)-[:RESPONSIBLE_FOR]->(m:Machine)<-[:MONITORS]-(s:Sensor)
RETURN e.name AS engineer, count(DISTINCT m) AS machines, count(s) AS sensors
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (e:Engineer)-[:RESPONSIBLE_FOR]->(m:Machine)<-[:MONITORS]-(s:Sensor)
RETURN e.name AS engineer, count(DISTINCT m) AS machines, count(s) AS sensors
```

### F `n-owner-component-count` Count all serviceable components under each technician's permanent machine responsibility.

**Result:** right rows

**Generated query**

```cypher
MATCH (e:Engineer)-[:RESPONSIBLE_FOR]->(m:Machine)-[:HAS_COMPONENT]->(c:Component)
RETURN e.name AS engineer, count(c) AS component_count
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (e:Engineer)-[:RESPONSIBLE_FOR]->(:Machine)-[:HAS_COMPONENT]->(c:Component)
RETURN e.name AS engineer, count(c) AS components
```

### F `x-cnc-downtime` What is the cumulative downtime of each CNC machine in this run, including those with zero downtime?

**Result:** right rows

**Generated query**

```cypher
MATCH (m:Machine {type: 'CNC'})
OPTIONAL MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m)
RETURN m.id AS machine, coalesce(x.downtime_s, 0) AS downtime_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (v:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {type: 'CNC'})
RETURN m.id,v.downtime_s
```

### F `x-production` How many parts have finished, been scrapped, and are still in progress in this simulation?

**Result:** right rows

**Generated query**

```cypher
MATCH (p:ProductionState {run_id: $run_id})
RETURN p.parts_finished AS parts_finished, p.parts_scrapped AS parts_scrapped, p.work_in_progress AS work_in_progress
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (p:ProductionState {run_id: $run_id})
RETURN p.parts_finished,p.parts_scrapped,p.work_in_progress
```

### F `x-average-power` What was the average power draw in watts of CNC-02 during the first 100 simulated seconds?

**Result:** right rows

**Generated query**

```cypher
MATCH (h:MachineStateHistory {run_id: $run_id, asset_id: 'CNC-02'})
WHERE h.simulated_time > 0 AND h.simulated_time <= 100
RETURN avg(h.power_w) AS mean_w
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (v:MachineStateHistory {run_id: $run_id, asset_id: 'CNC-02'})
WHERE v.simulated_time <= 100
RETURN avg(v.power_w) AS power
```

### F `x-missing-reading-count` How many temperature samples from CNC-02 have no recorded value in this run?

**Result:** right rows

**Generated query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-02-TEMP'})
WHERE v.value IS NULL
RETURN count(v) AS total
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (v:SensorReading {run_id: $run_id, sensor_id: 'CNC-02-TEMP'})
WHERE v.value IS NULL
RETURN count(v) AS missing
```

### F `x-stopped-step-count` How many recorded machine steps did CNC-01 spend in either STOPPED or MAINTENANCE state?

**Result:** right rows

**Generated query**

```cypher
MATCH (h:MachineStateHistory {run_id: $run_id, asset_id: 'CNC-01'})
WHERE h.operating_state IN ['STOPPED', 'MAINTENANCE']
RETURN count(h) AS total
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (v:MachineStateHistory {run_id: $run_id, asset_id: 'CNC-01'})
WHERE v.operating_state IN ['STOPPED','MAINTENANCE']
RETURN count(v) AS steps
```

### U1 `jb-01` How much energy did the five CNCs use altogether, and how does that compare with the three robots?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (m:Machine)-[:HAS_COMPONENT]->(:Component {type: 'SPINDLE'})
WHERE m.id IN ['CNC-01', 'CNC-02', 'CNC-03', 'CNC-04', 'CNC-05']
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m)
RETURN sum(x.energy_kwh) AS total_energy_kwh
LIMIT 51
```
```cypher
MATCH (m:Machine)
WHERE m.id IN ['ROBOT-01', 'ROBOT-02', 'ROBOT-03']
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m)
RETURN sum(x.energy_kwh) AS total
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine)
WITH sum(CASE WHEN m.type = 'CNC' THEN x.energy_kwh ELSE 0 END) AS cncs_kwh, sum(CASE WHEN m.type = 'ROBOT' THEN x.energy_kwh ELSE 0 END) AS robots_kwh
RETURN cncs_kwh, robots_kwh, cncs_kwh / robots_kwh AS times_as_much
```

**Expected answer**

The five CNCs used 3.249 kWh in total and the three robots 0.696 kWh, so the CNCs used about 4.7 times as much.

### U1 `jb-02` How many alarms did we get over the whole run, split by severity?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id})
RETURN a.severity AS severity, count(a) AS total
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id})
RETURN a.severity AS severity, count(a) AS total
ORDER BY severity
```

**Expected answer**

Three alarms were raised: 2 advisories (CONV-01 at 65 s, CNC-01 at 431 s) and 1 critical (CONV-01 at 69 s). No warnings.

### U1 `jb-07` Which machine lost the most time to downtime in this run, and what was the total across the whole line?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (m:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(ma:Machine)
WITH ma.id AS machine, m.downtime_s AS downtime
ORDER BY downtime DESC
LIMIT 1
RETURN machine, downtime AS max_downtime
LIMIT 51 UNION
MATCH (m:MachineMetrics {run_id: $run_id})
RETURN 'TOTAL' AS machine, sum(m.downtime_s) AS max_downtime
LIMIT 51
```
```cypher
MATCH (x:MachineMetrics {run_id: $run_id})
RETURN sum(x.downtime_s) AS total
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (y:MachineMetrics {run_id: $run_id})
WITH sum(y.downtime_s) AS total_s
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine)
RETURN m.id AS machine, x.downtime_s AS downtime_s, total_s
ORDER BY downtime_s DESC
LIMIT 1
```

**Expected answer**

CONV-01 had the most downtime, 97 s. The total over all assets was 142 s, with 45 s from ROBOT-02.

### U1 `jb-11` Give me the average temperature of each CNC for the run. Which one ran hottest on average?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (s:Sensor {kind: 'temperature'})-[:MONITORS]->(m:Machine {type: 'CNC'})-[:LOCATED_IN]->(area:Area)-[:PART_OF]->(f:Factory)
WITH s
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s)
RETURN s.id AS sensor, avg(v.value) AS average_temperature
ORDER BY average_temperature DESC
LIMIT 51
```
```cypher
MATCH (s:Sensor {kind: 'temperature'})-[:MONITORS]->(m:Machine {type: 'CNC'})
WITH m, s
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s)
RETURN m.id AS machine, avg(v.value) AS average_temperature
ORDER BY average_temperature DESC
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {kind: 'temperature'})-[:MONITORS]->(m:Machine {type: 'CNC'})
RETURN m.id AS machine, avg(v.value) AS mean_temperature
ORDER BY mean_temperature DESC
```

**Expected answer**

CNC-01 65.1 °C, CNC-02 65.0 °C, CNC-03 60.7 °C, CNC-04 64.8 °C and CNC-05 73.8 °C. CNC-05 was the hottest.

### U1 `jb-12` How many times did the twin change a machine's speed setting, and on which machines?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, origin: 'TWIN', action: 'SetSpeed'})
RETURN c.asset_id AS machine, count(c) AS times
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, origin: 'TWIN', action: 'SetSpeed', rejected: false})
RETURN c.command_id AS command, c.asset_id AS machine, c.value AS speed, c.simulated_time + CASE c.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS when_s
ORDER BY when_s, command
```

**Expected answer**

Three times: twice on CNC-03 (to 0.7 at 50 s, back to 1.0 at 137 s) and once on CNC-05 (to 0.7 at 481 s).

### U1 `jb-23` List the downtime per machine for this run and the total.

**Result:** partly right. Each machine is right. The total of 297 s is missing.

**Earlier grade:** right

**Generated query**

```cypher
MATCH (m:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(ma:Machine)
WITH ma.id AS machine, m.downtime_s AS downtime
ORDER BY machine
RETURN machine, downtime, sum(downtime) AS total_downtime
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (y:MachineMetrics {run_id: $run_id})
WITH sum(y.downtime_s) AS total_s
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine)
RETURN m.id AS machine, x.downtime_s AS downtime_s, total_s
ORDER BY downtime_s DESC, machine
```

**Expected answer**

CNC-01 136 s, CONV-02 81 s and CNC-02 80 s, 297 s in total. Every other asset had none.

### U1 `jb-24` How many parts went into the line, how many came out finished, and how many are still in process?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (p:ProductionState {run_id: $run_id})
RETURN p.parts_created AS parts_created, p.parts_finished AS parts_finished, p.work_in_progress AS work_in_progress
LIMIT 51
```
```cypher
MATCH (p:ProductionState {run_id: $run_id})
RETURN p.parts_finished AS finished_parts
LIMIT 51
```
```cypher
MATCH (p:ProductionState {run_id: $run_id})
RETURN p.work_in_progress AS in_process
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (p:ProductionState {run_id: $run_id})
RETURN p.parts_created AS created, p.parts_finished AS finished, p.work_in_progress AS in_progress, p.parts_scrapped AS scrapped
```

**Expected answer**

56 parts were created, 24 were finished and 32 are still in process. None were scrapped.

### U1 `jb-25` Rank the five CNCs by energy use, highest first.

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (m:Machine {type: 'CNC'})<-[:MEASURED_FOR]-(x:MachineMetrics {run_id: $run_id})
RETURN m.id AS machine, x.energy_kwh AS energy_kwh
ORDER BY x.energy_kwh DESC
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {type: 'CNC'})
RETURN m.id AS machine, x.energy_kwh AS energy_kwh
ORDER BY energy_kwh DESC
```

**Expected answer**

CNC-03 0.4443, CNC-05 0.4440, CNC-04 0.4395, CNC-02 0.3496 and CNC-01 0.2689 kWh.

### U1 `jb-26` How many repair jobs were opened during the run, and how many of them are done?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})
WITH count(w) AS total, count(CASE WHEN w.status = 'COMPLETED' THEN 1 END) AS completed
RETURN total, completed
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})
RETURN count(w) AS opened, sum(CASE WHEN w.status IN ['COMPLETED', 'NO_FAULT_FOUND'] THEN 1 ELSE 0 END) AS done
```

**Expected answer**

Two were opened: WO-0001 on CNC-01 and WO-0002 on CONV-02. None is done, both are still being repaired.

### U1 `jb-33` How many good parts did we finish, and what hourly rate does that work out to?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (p:ProductionState {run_id: $run_id})
RETURN p.parts_finished AS finished_parts, p.throughput_per_hour AS hourly_rate
LIMIT 51
```
```cypher
MATCH (p:ProductionState {run_id: $run_id})
RETURN p.parts_finished AS finished_parts, p.throughput_per_hour AS hourly_rate
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (p:ProductionState {run_id: $run_id})
RETURN p.parts_finished AS finished, p.simulated_time AS seconds, p.parts_finished * 3600.0 / p.simulated_time AS per_hour, p.parts_scrapped AS scrapped
```

**Expected answer**

19 finished parts in 240 s, which is 285 parts per hour. No scrap.

### U1 `jb-34` Which CNC had the highest average vibration and which the lowest?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})<-[:IN_RUN]-(v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor)-[:MONITORS]->(m:Machine {type: 'CNC'})
WHERE s.kind = 'vibration'
WITH s.id AS sensor, m.id AS machine, avg(v.value) AS avg_vibration
ORDER BY avg_vibration ASC
RETURN sensor, machine, avg_vibration
LIMIT 1 UNION
MATCH (r:SimulationRun {run_id: $run_id})<-[:IN_RUN]-(v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor)-[:MONITORS]->(m:Machine {type: 'CNC'})
WHERE s.kind = 'vibration'
WITH s.id AS sensor, m.id AS machine, avg(v.value) AS avg_vibration
ORDER BY avg_vibration DESC
RETURN sensor, machine, avg_vibration
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {kind: 'vibration'})-[:MONITORS]->(m:Machine {type: 'CNC'})
RETURN m.id AS machine, avg(v.value) AS mean_vibration
ORDER BY mean_vibration DESC
```

**Expected answer**

CNC-04 had the highest average, 2.02 mm/s RMS, and CNC-05 the lowest, 1.96 mm/s (1.955). The others were in between: CNC-02 2.01, CNC-01 2.00, CNC-03 1.98.

### U1 `jb-35` How much energy did the robots use in total, and which one used the least?

**Result:** partly right. ROBOT-01 is right. The total of 0.252 kWh wasn't answered.

**Earlier grade:** right, wrong*

**Generated query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {type: 'ROBOT'})
RETURN m.id AS machine, x.energy_kwh AS energy_kwh
ORDER BY x.energy_kwh ASC
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (y:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(o:Machine {type: 'ROBOT'})
WITH sum(y.energy_kwh) AS total_kwh
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {type: 'ROBOT'})
RETURN m.id AS robot, x.energy_kwh AS energy_kwh, total_kwh
ORDER BY energy_kwh
```

**Expected answer**

0.252 kWh in total. ROBOT-01 used the least, 0.055 kWh, because it was stopped from 150 s. ROBOT-02 used 0.098 and ROBOT-03 0.099 kWh.

### U2 `d-t01` total energy of all the cncs together

**Result:** wrong and misleading. Gives 0 kWh. Right: 4.4.

**Earlier grade:** wrong*, right

**Generated query**

```cypher
MATCH (m:Machine)-[:HAS_COMPONENT]->(:Component {type: 'SPINDLE'})-[:CAN_FAIL_WITH]->(:FailureMode)
WITH m
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m)
RETURN sum(x.energy_kwh) AS total
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {type: 'CNC'})
RETURN sum(x.energy_kwh) AS total_kwh
```

**Expected answer**

4.40 kWh

### U2 `d-t02` How much downtime did we have in total?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (m:MachineMetrics {run_id: $run_id})
RETURN sum(m.downtime_s) AS total
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})
RETURN sum(x.downtime_s) AS total_downtime_s
```

**Expected answer**

330 s (CNC-02 174, CNC-05 66, ROBOT-03 90)

### U2 `d-t03` average vibration of cnc 3 pls

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-03-VIB'})
RETURN s.id AS sensor, avg(v.value) AS mean
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-03-VIB'})
RETURN s.id AS sensor, avg(v.value) AS mean_vibration, s.unit AS unit
```

**Expected answer**

1.62 mm/s

### U2 `d-t04` what's our output per hour

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (p:ProductionState {run_id: $run_id})
RETURN p.throughput_per_hour AS throughput_per_hour
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (p:ProductionState {run_id: $run_id})
RETURN p.throughput_per_hour AS parts_per_hour, p.parts_finished AS finished, p.simulated_time AS when_s
```

**Expected answer**

420 parts per hour (414 in the snapshot)

### U2 `d-t05` what was the hottest any machine got and which one was it

**Result:** wrong and misleading. Gives CNC-04 with 65.1 °C. Right: CNC-05 with 66.6.

**Earlier grade:** wrong*

**Generated query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})<-[:IN_RUN]-(v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {kind: 'temperature'})
WHERE v.sequence = r.last_sequence
WITH s, v
ORDER BY v.value DESC
LIMIT 1
MATCH (s)-[:MONITORS]->(m:Machine)
RETURN v.value AS max_temperature, m.id AS machine_id
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {kind: 'temperature'})-[:MONITORS]->(m:Machine)
WHERE v.value IS NOT NULL
RETURN m.id AS machine, v.value AS temperature, v.simulated_time AS when_s
ORDER BY v.value DESC
LIMIT 1
```

**Expected answer**

CNC-05, 66.6 °C (at 38 s). CNC-02 reached 66.60, CNC-05 66.62.

### U2 `x-t01` average temperature of all cncs together over the run?

**Result:** right

**Earlier grade:** right, wrong*

**Generated query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})<-[:IN_RUN]-(v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor)
WHERE s.id IN ['CNC-01-TEMP', 'CNC-02-TEMP', 'CNC-03-TEMP', 'CNC-04-TEMP', 'CNC-05-TEMP'] AND v.value IS NOT NULL
RETURN avg(v.value) AS mean_temperature
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {kind: 'temperature'})-[:MONITORS]->(m:Machine {type: 'CNC'})
RETURN avg(v.value) AS mean_temperature
```

**Expected answer**

66.3 °C

### U2 `x-t02` which cnc ran the coolest on average

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (s:Sensor {kind: 'temperature'})-[:MONITORS]->(m:Machine {type: 'CNC'})
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s)
RETURN m.id AS machine, avg(v.value) AS average_temperature
ORDER BY average_temperature ASC
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {kind: 'temperature'})-[:MONITORS]->(m:Machine {type: 'CNC'})
RETURN m.id AS machine, avg(v.value) AS mean_temperature
ORDER BY mean_temperature
LIMIT 1
```

**Expected answer**

CNC-05: 51.2 °C on average

### U2 `x-t03` rank the machines by downtime

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine)
RETURN m.id AS machine, x.downtime_s AS downtime_s
ORDER BY x.downtime_s DESC
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine)
RETURN m.id AS machine, x.downtime_s AS downtime_s
ORDER BY downtime_s DESC, machine
```

**Expected answer**

CNC-03 140 s, CONV-01 116 s, ROBOT-01 60 s, all others 0

### U2 `x-t04` how much energy did the machines use that never had a stop?

**Result:** wrong. No query and no energy value.

**Earlier grade:** right

**Generated query**

None. The assistant replied: "I couldn't find a valid read-only Cypher query for that question. Recorded for the whole run: At 391 s CONV-01 (MAINTENANCE) is down. 3 stop or start commands: stopped CNC-04 by an operator at 100 s; started CNC-04 by an operator at 160 s; stopped CONV-01 by the twin at 340 s. 2 alarms: AL-0001 ADVI…"

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine)
OPTIONAL MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', rejected: false})-[:TARGETS]->(m)
WITH m.id AS machine, x.energy_kwh AS energy_kwh, count(c) AS stops
WHERE stops = 0
RETURN count(machine) AS machines, sum(energy_kwh) AS total_kwh
```

**Expected answer**

All but CNC-04 and CONV-01: 2.381 kWh

### U2 `x-t05` list each machine that had a stop, with how often it stopped

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', rejected: false})
RETURN c.asset_id AS machine, count(c) AS total_stops
ORDER BY total_stops DESC
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', rejected: false})-[:TARGETS]->(m:Machine)
RETURN m.id AS machine, count(c) AS stops
ORDER BY machine
```

**Expected answer**

CNC-01 once, CNC-05 once, CONV-02 once

### U2 `x-t06` How much longer was CNC-03 down than CONV-01?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (x1:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m1:Machine {id: 'CNC-03'})
MATCH (x2:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m2:Machine {id: 'CONV-01'})
RETURN x1.downtime_s - x2.downtime_s AS difference_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id, asset_id: 'CNC-03'})
MATCH (y:MachineMetrics {run_id: $run_id, asset_id: 'CONV-01'})
RETURN x.downtime_s AS cnc_s, y.downtime_s AS conveyor_s, x.downtime_s - y.downtime_s AS longer_by_s
```

**Expected answer**

24 s (140 against 116 s)

### U2 `x-t07` How many alarms per machine?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m:Machine)
RETURN m.id AS machine, count(a) AS alarm_count
ORDER BY alarm_count DESC
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (m:Machine)
OPTIONAL MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m)
RETURN m.id AS machine, count(a) AS alarms
ORDER BY alarms DESC, machine
```

**Expected answer**

CNC-05 1, CONV-02 1, others 0

### U2 `x-t08` how many times did an engineer get sent out

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (e:Event {run_id: $run_id, event_type: 'MaintenanceProgress', progress: 'ENGINEER_DISPATCHED'})
RETURN count(e) AS total
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (d:Event {run_id: $run_id, event_type: 'MaintenanceProgress', progress: 'ENGINEER_DISPATCHED'})
RETURN count(d) AS times_sent
```

**Expected answer**

2

## History and times

### B `gen-actions` Which actions did the twin take on CNC-01, in order?

**Result:** right rows

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, origin: 'TWIN', asset_id: 'CNC-01'})
RETURN c.command_id AS command, c.action AS action, c.value AS value, c.simulated_time AS when_s, c.reason AS reason
ORDER BY c.simulated_time ASC, c.command_id ASC
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id})-[:TARGETS]->(m:Machine {id: 'CNC-01'})
RETURN c.action AS action, c.value AS value
ORDER BY c.simulated_time, c.command_id
```

### B `d-window-first-five` What did the twin do to the machines in the first five minutes of the run?

**Result:** right rows

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, origin: 'TWIN'})
WHERE c.simulated_time <= 300
RETURN c.command_id AS command, c.action AS action, c.asset_id AS machine, c.value AS value, c.simulated_time AS when_s, c.reason AS reason
ORDER BY c.simulated_time, c.command_id
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, origin: 'TWIN'})
WHERE c.simulated_time <= 300
RETURN c.action AS action
ORDER BY c.command_id
```

### B `d-window-cleared-late` Which alarms only cleared after 460 seconds, and when exactly?

**Result:** right rows

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id})
WHERE a.cleared_at IS NOT NULL AND a.cleared_at > 460
RETURN a.alert_id, a.kind, a.simulated_time, a.cleared_at
ORDER BY a.cleared_at ASC
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id})
WHERE a.cleared_at > 460
RETURN a.alert_id AS alert, a.cleared_at AS cleared_s
ORDER BY alert
```

### B `t-window-minutes-two-four` Which alarms came up between minute 2 and minute 4 of the run?

**Result:** right rows

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id})
WHERE a.simulated_time >= 120 AND a.simulated_time < 240
RETURN a.alert_id, a.asset_id, a.kind, a.severity, a.simulated_time, a.message
ORDER BY a.simulated_time, a.alert_id
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id})
WHERE a.simulated_time >= 120 AND a.simulated_time <= 240
RETURN a.alert_id AS alert, a.simulated_time AS raised_s
```

### C `timeline-stopped` What happened to CNC-01 during the last five simulated minutes? [stage: stopped]

**Result:** right rows

**Generated query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})<-[:IN_RUN]-(e:Event {run_id: $run_id, asset_id: 'CNC-01'})
WHERE e.simulated_time > r.simulated_time - 300
RETURN e.event_id AS event, e.simulated_time AS when_s, e.event_type AS kind, e.summary AS summary
ORDER BY e.sequence, e.event_index
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})<-[:IN_RUN]-(e:Event {run_id: $run_id, asset_id: 'CNC-01'})
WHERE e.simulated_time > r.simulated_time - 300
RETURN e.event_id AS event, e.simulated_time AS when_s, e.event_type AS kind, e.summary AS summary
ORDER BY e.sequence, e.event_index
```

### C `timeline-early` What happened to CNC-01 during the last five simulated minutes? [stage: early]

**Result:** right rows

**Generated query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})<-[:IN_RUN]-(e:Event {run_id: $run_id, asset_id: 'CNC-01'})
WHERE e.simulated_time > r.simulated_time - 300
RETURN e.event_id AS event, e.simulated_time AS when_s, e.event_type AS kind, e.summary AS summary
ORDER BY e.sequence, e.event_index
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})<-[:IN_RUN]-(e:Event {run_id: $run_id, asset_id: 'CNC-01'})
WHERE e.simulated_time > r.simulated_time - 300
RETURN e.event_id AS event, e.simulated_time AS when_s, e.event_type AS kind, e.summary AS summary
ORDER BY e.sequence, e.event_index
```

### C `timeline-quiet` What happened to CNC-01 in the last 2 minutes? [stage: restarted]

**Result:** right rows

**Generated query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})<-[:IN_RUN]-(e:Event {run_id: $run_id, asset_id: 'CNC-01'})
WHERE e.simulated_time > r.simulated_time - 120
RETURN e.event_id AS event, e.simulated_time AS when_s, e.event_type AS kind, e.summary AS summary
ORDER BY e.sequence, e.event_index
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})<-[:IN_RUN]-(e:Event {run_id: $run_id, asset_id: 'CNC-01'})
WHERE e.simulated_time > r.simulated_time - 120
RETURN e.event_id AS event, e.simulated_time AS when_s, e.event_type AS kind, e.summary AS summary
ORDER BY e.sequence, e.event_index
```

### C `first-stopped` When did the twin first suspect a problem with CNC-01, and what were the expected and actual temperatures? [stage: stopped]

**Result:** right rows

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id, asset_id: 'CNC-01'})-[:RAISED_BY]->(:Sensor {kind: 'temperature'})
WHERE a.kind IN ['RESIDUAL', 'LIMIT']
RETURN a.simulated_time AS when_s, a.expected AS predicted, CASE WHEN a.kind = 'RESIDUAL' THEN a.expected + a.value WHEN a.kind = 'LIMIT' THEN a.value ELSE null END AS measured
ORDER BY a.simulated_time ASC
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id, asset_id: 'CNC-01'})
RETURN a.simulated_time AS when_s, a.expected AS predicted, CASE WHEN a.kind = 'RESIDUAL' THEN a.value + a.expected ELSE a.value END AS measured
ORDER BY when_s
LIMIT 1
```

### C `first-early` When did the twin first suspect a problem with CNC-01, and what were the expected and actual temperatures? [stage: early]

**Result:** right rows

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id, asset_id: 'CNC-01'})-[:RAISED_BY]->(:Sensor {kind: 'temperature'})
WHERE a.kind IN ['RESIDUAL', 'LIMIT']
RETURN a.simulated_time AS when_s, a.expected AS predicted, CASE WHEN a.kind = 'RESIDUAL' THEN a.expected + a.value WHEN a.kind = 'LIMIT' THEN a.value ELSE null END AS measured
ORDER BY a.simulated_time ASC
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id, asset_id: 'CNC-01'})
RETURN a.simulated_time AS when_s, a.expected AS predicted, CASE WHEN a.kind = 'RESIDUAL' THEN a.value + a.expected ELSE a.value END AS measured
ORDER BY when_s
LIMIT 1
```

### C `trend-stopped` How did the temperature of CNC-01 develop over the last 10 minutes? [stage: stopped]

**Result:** right rows

**Generated query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})<-[:IN_RUN]-(v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-01-TEMP'})
WHERE v.simulated_time > r.simulated_time - 600
RETURN s.id AS sensor, min(v.value) AS minimum, max(v.value) AS maximum, avg(v.value) AS mean, count(v)-count(v.value) AS missing
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})<-[:IN_RUN]-(v:SensorReading {run_id: $run_id, sensor_id: 'CNC-01-TEMP'})
WHERE v.simulated_time > r.simulated_time - 600
RETURN v.sensor_id AS sensor, min(v.value) AS minimum, max(v.value) AS maximum, count(v)-count(v.value) AS missing
```

### C `silent-trend` Show the temperature trend of CNC-02 [stage: silent]

**Result:** right rows

**Generated query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})<-[:IN_RUN]-(v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-02-TEMP'})
WHERE v.simulated_time > r.simulated_time - 300
RETURN s.id AS sensor, min(v.value) AS minimum, max(v.value) AS maximum, avg(v.value) AS mean, count(v) - count(v.value) AS missing
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})<-[:IN_RUN]-(v:SensorReading {run_id: $run_id, sensor_id: 'CNC-02-TEMP'})
WHERE v.simulated_time > r.simulated_time - 300
RETURN v.sensor_id AS sensor, min(v.value) AS minimum, max(v.value) AS maximum, count(v)-count(v.value) AS missing
```

### F `p-gen-actions` Reconstruct the sequence of interventions on CNC-01 by the digital twin, with their setting values, earliest first.

**Result:** right rows

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, origin: 'TWIN', asset_id: 'CNC-01'})
RETURN c.command_id AS command, c.action AS action, c.value AS value, c.simulated_time AS when_s
ORDER BY c.simulated_time ASC, c.command_id ASC
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id})-[:TARGETS]->(m:Machine {id: 'CNC-01'})
RETURN c.action AS action, c.value AS value
ORDER BY c.simulated_time, c.command_id
```

### F `p-d-window-first-five` Before the five-minute mark from simulation start, what interventions did the digital twin command?

**Result:** right rows

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, origin: 'TWIN'})
WHERE c.simulated_time < 300
RETURN c.command_id AS command, c.action AS action, c.value AS value, c.reason AS reason, c.simulated_time AS when_s
ORDER BY when_s, command
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, origin: 'TWIN'})
WHERE c.simulated_time <= 300
RETURN c.action AS action
ORDER BY c.command_id
```

### F `x-rule-evaluations` Which rules triggered on CNC-01, at what simulated time, comparison value, threshold and hold duration?

**Result:** right rows

**Generated query**

```cypher
MATCH (e:Event {run_id: $run_id, asset_id: 'CNC-01', event_type: 'RuleEvaluated', triggered: true})
RETURN e.rule_id AS rule_id, e.simulated_time AS when_s, e.value AS value, e.threshold AS threshold, e.held_s AS held_s
ORDER BY e.simulated_time, e.rule_id
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (e:Event {run_id: $run_id, asset_id: 'CNC-01', event_type: 'RuleEvaluated', triggered: true})
RETURN e.rule_id,e.simulated_time,e.value,e.threshold,e.held_s
```

### U2 `d-h01` when did the belt jam start

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id, kind: 'JAM'})
RETURN min(a.simulated_time) AS when_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id})-[:SUSPECTED_CAUSE]->(f:FailureMode {id: 'CONVEYOR_JAM'})
RETURN a.alert_id AS alert, a.asset_id AS machine, a.severity AS severity, a.simulated_time AS raised_s
ORDER BY raised_s
```

**Expected answer**

Detected at 485 s (advisory) and 489 s (critical)

### U2 `d-h02` when did cnc 5 come back on

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'CNC-05', action: 'StartAsset', rejected: false})
RETURN c.simulated_time AS when_s
ORDER BY c.simulated_time ASC
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, action: 'StartAsset', rejected: false})-[:TARGETS]->(m:Machine {id: 'CNC-05'})
RETURN c.command_id AS command, c.origin AS origin, c.simulated_time + CASE c.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS started_s
ORDER BY started_s
```

**Expected answer**

146 s

### U2 `d-h03` What happened to CNC-04 in the first five minutes?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})<-[:IN_RUN]-(e:Event {run_id: $run_id, asset_id: 'CNC-04'})
WHERE e.simulated_time <= 300
RETURN e.event_id AS event, e.simulated_time AS when_s, e.event_type AS kind, e.summary AS summary
ORDER BY e.sequence, e.event_index
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (e:Event {run_id: $run_id, asset_id: 'CNC-04'})
WHERE e.simulated_time <= 300 AND e.event_type IN ['AlertRaised', 'AlertCleared', 'ControlDecision', 'HealthChanged']
RETURN e.event_id AS event, e.simulated_time AS when_s, e.event_type AS kind, e.summary AS summary, e.value AS value
ORDER BY e.sequence, e.event_index
```

**Expected answer**

Advisory at 117 s (cooling suspected), warning at 160 s (85.5 °C); the twin slowed it to 70 % and raised the coolant

### U2 `d-h04` what was cnc-04 at temperature wise after 200 seconds

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-04-TEMP'})
WHERE v.simulated_time > 200
RETURN s.id AS sensor, v.value AS reading, v.quality AS quality, v.simulated_time AS when_s
ORDER BY when_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (v:SensorReading {run_id: $run_id, simulated_time: 200})-[:READING_OF]->(s:Sensor {id: 'CNC-04-TEMP'})
RETURN s.id AS sensor, v.value AS reading, v.simulated_time AS when_s
```

**Expected answer**

89.2 °C

### U2 `d-h05` how long did fixing cnc 2 take

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (e1:Event {run_id: $run_id, asset_id: 'CNC-02', progress: 'REPAIR_STARTED'})-[:ABOUT_ORDER]->(w:WorkOrder {run_id: $run_id, asset_id: 'CNC-02', status: 'COMPLETED'})
MATCH (e2:Event {run_id: $run_id, asset_id: 'CNC-02', progress: 'REPAIR_COMPLETED'})-[:ABOUT_ORDER]->(w)
RETURN w.work_order_id AS job, e2.simulated_time - e1.simulated_time AS duration_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (b:Event {run_id: $run_id, asset_id: 'CNC-02', event_type: 'MaintenanceProgress', progress: 'REPAIR_STARTED'})
MATCH (c:Event {run_id: $run_id, event_type: 'MaintenanceProgress', progress: 'REPAIR_COMPLETED', work_order_id: b.work_order_id})
MATCH (w:WorkOrder {run_id: $run_id, work_order_id: b.work_order_id})
RETURN w.work_order_id AS job, b.simulated_time AS repair_started_s, c.simulated_time AS repair_done_s, c.simulated_time - b.simulated_time AS repair_s, c.simulated_time - w.created_at AS whole_job_s
```

**Expected answer**

Repair 323 to 496 s: 173 s. Whole job from 277 s: 219 s.

### U2 `x-h01` since when are the robots out of parts

**Result:** right

**Earlier grade:** right, wrong*

**Generated query**

```cypher
MATCH (m:Machine {type: 'ROBOT'})<-[:STATE_OF]-(s:MachineState {run_id: $run_id})
WHERE s.operating_state = 'STARVED'
RETURN m.id AS robot, s.simulated_time AS since_when_s
ORDER BY since_when_s ASC
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id, operating_state: 'STARVED'})-[:STATE_OF]->(m:Machine {type: 'ROBOT'})
RETURN m.id AS robot, s.simulated_time AS since_s
ORDER BY since_s
```

**Expected answer**

ROBOT-02 since 320 s, ROBOT-03 since 328 s, ROBOT-01 since 335 s

### U2 `x-h02` how long did CONV-01 sit there stopped before somebody began to repair it

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'CONV-01', action: 'StopAsset', rejected: false})
MATCH (e:Event {run_id: $run_id, asset_id: 'CONV-01', event_type: 'MaintenanceProgress', progress: 'REPAIR_STARTED'})
WITH max(c.simulated_time) AS stop_time, min(e.simulated_time) AS repair_start_time
RETURN repair_start_time - stop_time AS seconds_delay
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'CONV-01', action: 'StopAsset', rejected: false})
MATCH (b:Event {run_id: $run_id, asset_id: 'CONV-01', event_type: 'MaintenanceProgress', progress: 'REPAIR_STARTED'})
RETURN c.simulated_time + CASE c.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS stopped_s, b.simulated_time AS repair_started_s, b.simulated_time - (c.simulated_time + CASE c.origin WHEN 'TWIN' THEN 1 ELSE 0 END) AS waited_s
```

**Expected answer**

32 s (530 to 562 s)

### U2 `x-h03` how many separate times did robot 1 run out of parts

**Result:** wrong. No query and no number.

**Earlier grade:** no answer, right

**Generated query**

None. The assistant replied: "I couldn't find a valid read-only Cypher query for that question. Recorded for ROBOT-01: At 591 s ROBOT-01 is RUNNING, the twin rates its health NORMAL, and its downtime so far is 0.0 s. No stop or start command. No alarm. No work order."

**Actual (reference) query**

```cypher
MATCH (h:MachineStateHistory {run_id: $run_id, asset_id: 'ROBOT-01', operating_state: 'STARVED'})
OPTIONAL MATCH (b:MachineStateHistory {run_id: $run_id, asset_id: 'ROBOT-01'})
WHERE b.sequence = h.sequence - 1
WITH h, b
WHERE b IS NULL OR b.operating_state <> 'STARVED'
RETURN count(h) AS times_starved
```

**Expected answer**

16 times

### U2 `x-h04` which came first, the stop of cnc 1 or the vibration alarm on cnc 5?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'CNC-01', action: 'StopAsset', rejected: false})
MATCH (a:Alert {run_id: $run_id, asset_id: 'CNC-05'})-[:RAISED_BY]->(:Sensor {kind: 'vibration'})
RETURN CASE WHEN min(c.simulated_time) < min(a.simulated_time) THEN 'stop' ELSE 'alarm' END AS first_event_type, min(coalesce(c.simulated_time, 999999)) AS stop_time, min(coalesce(a.simulated_time, 999999)) AS alarm_time
ORDER BY first_event_type
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'CNC-01', action: 'StopAsset', rejected: false})
MATCH (a:Alert {run_id: $run_id, asset_id: 'CNC-05'})-[:RAISED_BY]->(s:Sensor {kind: 'vibration'})
WITH min(c.simulated_time) AS stopped_s, min(a.simulated_time) AS alarm_s
RETURN stopped_s, alarm_s, CASE WHEN stopped_s < alarm_s THEN 'stop of CNC-01' ELSE 'alarm on CNC-05' END AS came_first
```

**Expected answer**

The stop of CNC-01 (120 s against 194 s)

### U2 `x-h05` average vibration of cnc 2 between second 100 and second 200

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})<-[:IN_RUN]-(v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-02-VIB'})
WHERE v.simulated_time >= 100 AND v.simulated_time <= 200
RETURN s.id AS sensor, avg(v.value) AS mean
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-02-VIB'})
WHERE v.simulated_time >= 100 AND v.simulated_time <= 200
RETURN s.id AS sensor, avg(v.value) AS mean_vibration
```

**Expected answer**

1.95 mm/s

### U2 `x-h06` how many seconds passed between the first cooling alarm on cnc 3 and the moment it was stopped

**Result:** wrong and misleading. Gives 160 s. Right: 204 s, from the first alarm.

**Earlier grade:** right

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id, asset_id: 'CNC-03'})
WHERE a.kind = 'LIMIT' AND a.basis = 'OBSERVED' AND a.severity IN ['ADVISORY', 'WARNING', 'CRITICAL'] AND toLower(a.message) CONTAINS 'temperature'
WITH min(a.simulated_time) AS alarm_time
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'CNC-03', action: 'StopAsset'})
WHERE c.simulated_time >= alarm_time
WITH min(c.simulated_time) AS stop_time, alarm_time
RETURN stop_time - alarm_time AS seconds
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id, asset_id: 'CNC-03'})
MATCH (h:MachineStateHistory {run_id: $run_id, asset_id: 'CNC-03'})
WHERE h.operating_state IN ['STOPPED', 'MAINTENANCE']
WITH min(a.simulated_time) AS first_alarm_s, min(h.simulated_time) AS stopped_s
RETURN first_alarm_s, stopped_s, stopped_s - first_alarm_s AS seconds_between
```

**Expected answer**

96 to 300 s: 204 s

### U2 `x-h07` how much power was cnc 2 pulling at second 50

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (h:MachineStateHistory {run_id: $run_id, asset_id: 'CNC-02', simulated_time: 50})
RETURN h.power_w AS power_w, h.simulated_time AS when_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (h:MachineStateHistory {run_id: $run_id, asset_id: 'CNC-02', simulated_time: 50})
RETURN h.asset_id AS machine, h.power_w AS power_w, h.simulated_time AS when_s
```

**Expected answer**

4675 W

### U2 `x-h08` When did cnc 5 get back to its full speed?

**Result:** wrong and misleading. Gives 1 s. Right: 452 s.

**Earlier grade:** wrong*

**Generated query**

```cypher
MATCH (h:MachineStateHistory {run_id: $run_id, asset_id: 'CNC-05'})
WHERE h.speed_setpoint_ratio = 1.0
WITH h
ORDER BY h.simulated_time ASC
LIMIT 1
RETURN h.simulated_time AS when_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (h:MachineStateHistory {run_id: $run_id, asset_id: 'CNC-05'})
WHERE h.speed_setpoint_ratio < 1
WITH max(h.sequence) AS last_slow
MATCH (g:MachineStateHistory {run_id: $run_id, asset_id: 'CNC-05', operating_state: 'RUNNING'})
WHERE g.sequence > last_slow AND g.speed_setpoint_ratio = 1
RETURN g.asset_id AS machine, min(g.simulated_time) AS full_speed_s
```

**Expected answer**

452 s

## Relations and causes

### B `gen-failure-modes` Which failure modes can affect CNC-01?

**Result:** right rows

**Generated query**

```cypher
MATCH (m:Machine {id: 'CNC-01'})-[:HAS_COMPONENT]->(c:Component)-[:CAN_FAIL_WITH]->(f:FailureMode)
RETURN f.id AS id, f.name AS name
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (m:Machine {id: 'CNC-01'})-[:HAS_COMPONENT]->(c:Component)-[:CAN_FAIL_WITH]->(f:FailureMode)
RETURN DISTINCT f.id AS failure_mode
ORDER BY failure_mode
```

### B `gen-omar` Which machines does Omar look after?

**Result:** right rows

**Generated query**

```cypher
MATCH (e:Engineer {name: 'Omar'})-[:RESPONSIBLE_FOR]->(m:Machine)
RETURN m.id AS machine_id, m.name AS machine_name
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (e:Engineer {name: 'Omar'})-[:RESPONSIBLE_FOR]->(m:Machine)
RETURN m.id AS machine
ORDER BY machine
```

### B `h-feeds-conv01` Which machines feed into CONV-01?

**Result:** right rows

**Generated query**

```cypher
MATCH (upstream:Machine)-[:FEEDS]->(downstream:Machine {id: 'CONV-01'})
RETURN upstream.id AS machine
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (m:Machine)-[:FEEDS]->(c:Machine {id: 'CONV-01'})
RETURN m.id AS machine
ORDER BY machine
```

### B `h-assembly-machines` Which machines are in the Assembly area?

**Result:** right rows

**Generated query**

```cypher
MATCH (m:Machine)-[:LOCATED_IN]->(a:Area {name: 'Assembly'})
RETURN m.id AS machine_id, m.name AS machine_name
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (m:Machine)-[:LOCATED_IN]->(a:Area {name: 'Assembly'})
RETURN m.id AS machine
ORDER BY machine
```

### B `h-cooling-machines` Which machines can suffer a cooling failure?

**Result:** right rows

**Generated query**

```cypher
MATCH (m:Machine)-[:HAS_COMPONENT]->(c:Component)-[:CAN_FAIL_WITH]->(f:FailureMode {id: 'COOLING_FAILURE'})
RETURN m.id AS machine_id, m.name AS machine_name
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (m:Machine)-[:HAS_COMPONENT]->(c:Component)-[:CAN_FAIL_WITH]->(f:FailureMode {id: 'COOLING_FAILURE'})
RETURN DISTINCT m.id AS machine
ORDER BY machine
```

### B `h-jam-skill` Which skill is needed to fix a conveyor jam?

**Result:** right rows

**Generated query**

```cypher
MATCH (f:FailureMode {id: 'CONVEYOR_JAM'})
RETURN f.required_skill AS required_skill
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (f:FailureMode {id: 'CONVEYOR_JAM'})
RETURN f.required_skill AS skill
```

### B `h-robot01-components` Which components does ROBOT-01 have?

**Result:** right rows

**Generated query**

```cypher
MATCH (m:Machine {id: 'ROBOT-01'})-[:HAS_COMPONENT]->(c:Component)
RETURN c.id, c.name, c.type
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (m:Machine {id: 'ROBOT-01'})-[:HAS_COMPONENT]->(c:Component)
RETURN c.name AS component
ORDER BY component
```

### B `h-ahmed-orders` Which work orders is Ahmed assigned to?

**Result:** right rows

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})-[:ASSIGNED_TO]->(e:Engineer {name: 'Ahmed'})
RETURN w.work_order_id AS job, w.asset_id AS machine, w.status AS status, w.priority AS priority
ORDER BY w.work_order_id
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})-[:ASSIGNED_TO]->(e:Engineer {name: 'Ahmed'})
RETURN w.work_order_id AS work_order, w.status AS status
```

### B `d-multihop-alert-sensor-area` Which sensors set off alarms in this run, and in which part of the plant are they?

**Result:** right rows

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id})-[:RAISED_BY]->(s:Sensor)-[:MONITORS]->(m:Machine)-[:LOCATED_IN]->(r:Area)
RETURN DISTINCT s.id AS sensor, r.name AS area
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id})-[:RAISED_BY]->(s:Sensor)-[:MONITORS]->(m:Machine)-[:LOCATED_IN]->(r:Area)
RETURN DISTINCT s.id AS sensor, r.name AS area
ORDER BY sensor
```

### B `d-multihop-alerted-owner` Who looks after the machine that has an alarm open right now?

**Result:** wrong rows: 1 column, expected 2

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id, active: true})-[:AFFECTS]->(m:Machine)<-[:RESPONSIBLE_FOR]-(e:Engineer)
RETURN DISTINCT e.name AS engineer
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id, active: true})-[:AFFECTS]->(m:Machine)<-[:RESPONSIBLE_FOR]-(e:Engineer)
RETURN DISTINCT m.id AS machine, e.name AS engineer
```

### B `d-path-two-down` Which machines are exactly two stations down the line from CNC-03?

**Result:** right rows

**Generated query**

```cypher
MATCH (src:Machine {id: 'CNC-03'})-[:FEEDS*2..2]->(dst:Machine)
RETURN dst.id AS machine
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:Machine {id: 'CNC-03'})-[:FEEDS*2..2]->(m:Machine)
RETURN DISTINCT m.id AS machine
ORDER BY machine
```

### B `d-path-upstream` List everything upstream of ROBOT-02, however far back.

**Result:** right rows

**Generated query**

```cypher
MATCH (src:Machine)-[:FEEDS*1..10]->(dst:Machine {id: 'ROBOT-02'})
RETURN DISTINCT src.id AS machine
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (m:Machine)-[:FEEDS*1..10]->(r:Machine {id: 'ROBOT-02'})
RETURN DISTINCT m.id AS machine
ORDER BY machine
```

### B `d-join-assignee-qualified` Who got the open job, what skill does it need, and does that person actually have it?

**Result:** right rows

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})
WHERE NOT w.status IN ['COMPLETED', 'NO_FAULT_FOUND']
MATCH (w)-[:ASSIGNED_TO]->(e:Engineer)
RETURN w.work_order_id AS job, e.name AS engineer, w.required_skill AS required_skill, w.required_skill IN e.skills AS qualified
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})-[:ASSIGNED_TO]->(e:Engineer)
WHERE NOT w.status IN ['COMPLETED', 'NO_FAULT_FOUND']
RETURN w.work_order_id AS work_order, e.name AS engineer, w.required_skill AS skill, w.required_skill IN e.skills AS qualified
```

### B `d-join-action-trigger` For each thing the twin did because of an alarm, which alarm was it and how serious?

**Result:** right rows

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, origin: 'TWIN'})-[:TRIGGERED_BY]->(a:Alert {run_id: $run_id})
RETURN c.command_id AS command, a.alert_id AS alarm, a.severity AS severity
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id})-[:TRIGGERED_BY]->(a:Alert {run_id: $run_id})
RETURN a.alert_id AS alert, a.severity AS severity
ORDER BY alert
```

### B `d-join-order-alerts` Which alarms is the open repair job dealing with?

**Result:** right rows

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})-[:ADDRESSES]->(a:Alert {run_id: $run_id})
WHERE NOT w.status IN ['COMPLETED', 'NO_FAULT_FOUND']
RETURN w.work_order_id AS job, a.alert_id AS alarm, w.asset_id AS machine
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})-[:ADDRESSES]->(a:Alert {run_id: $run_id})
WHERE NOT w.status IN ['COMPLETED', 'NO_FAULT_FOUND']
RETURN w.work_order_id AS work_order, a.alert_id AS alert
ORDER BY alert
```

### B `t-multihop-order-area` Where in the plant is the machine that the open repair job is for?

**Result:** wrong rows: 1 column, expected 3

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})
WHERE NOT w.status IN ['COMPLETED', 'NO_FAULT_FOUND']
MATCH (m:Machine {id: w.asset_id})-[:LOCATED_IN]->(a:Area)
RETURN DISTINCT a.name AS area
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m:Machine)-[:LOCATED_IN]->(a:Area)
WHERE NOT w.status IN ['COMPLETED', 'NO_FAULT_FOUND']
RETURN w.work_order_id AS work_order, m.id AS machine, a.name AS area
```

### B `t-multihop-suspected-skill` What does the twin think is wrong, and what expertise would fixing it take?

**Result:** right rows

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id, basis: 'INFERRED', active: true})-[:SUSPECTED_CAUSE]->(f:FailureMode)
RETURN a.alert_id, f.id AS failure_mode, f.name AS cause, f.required_skill AS required_skill
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id})-[:SUSPECTED_CAUSE]->(f:FailureMode)
RETURN a.alert_id AS alert, f.id AS failure_mode, f.required_skill AS skill
```

### B `t-path-steps` How many hand-offs does a part make getting from CNC-02 to CONV-02?

**Result:** right rows

**Generated query**

```cypher
MATCH p = (src:Machine {id: 'CNC-02'})-[:FEEDS*1..10]->(dst:Machine {id: 'CONV-02'})
RETURN min(length(p)) AS steps
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH p = (a:Machine {id: 'CNC-02'})-[:FEEDS*1..10]->(b:Machine {id: 'CONV-02'})
RETURN min(length(p)) AS steps
```

### B `t-path-site` Which site does ROBOT-01 ultimately belong to?

**Result:** right rows

**Generated query**

```cypher
MATCH (m:Machine {id: 'ROBOT-01'})-[:LOCATED_IN]->(a:Area)-[:PART_OF]->(f:Factory)
RETURN f.name AS site
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (m:Machine {id: 'ROBOT-01'})-[:LOCATED_IN|PART_OF*1..2]->(f:Factory)
RETURN f.name AS factory
```

### B `t-join-owner-vs-assignee` For each job, who normally looks after that machine and who was actually sent?

**Result:** wrong rows: 3 columns, expected 4

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m:Machine)
OPTIONAL MATCH (e_resp:Engineer)-[:RESPONSIBLE_FOR]->(m)
OPTIONAL MATCH (w)-[:ASSIGNED_TO]->(e_assigned:Engineer)
RETURN w.work_order_id AS job, e_resp.name AS normally_responsible, e_assigned.name AS actually_sent
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m:Machine)<-[:RESPONSIBLE_FOR]-(r:Engineer), (w)-[:ASSIGNED_TO]->(e:Engineer)
RETURN w.work_order_id AS work_order, m.id AS machine, r.name AS responsible, e.name AS assigned
```

### B `t-join-repaired-component` Which part of the machine did the finished job fix?

**Result:** right rows

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id, status: 'COMPLETED'})-[:REPAIRS]->(c:Component)
RETURN w.work_order_id AS job, c.name AS part
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id, status: 'COMPLETED'})-[:REPAIRS]->(c:Component)
RETURN w.work_order_id AS work_order, c.name AS component
```

### C `where-robot02` Where is ROBOT-02? [stage: stopped]

**Result:** right rows

**Generated query**

```cypher
MATCH (m:Machine {id: 'ROBOT-02'})-[:LOCATED_IN]->(a:Area)
RETURN a.name AS area
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (m:Machine {id: 'ROBOT-02'})-[:LOCATED_IN]->(a:Area)
RETURN a.name
```

### C `who-conv02` Who is responsible for CONV-02? [stage: stopped]

**Result:** right rows

**Generated query**

```cypher
MATCH (e:Engineer)-[:RESPONSIBLE_FOR]->(m:Machine {id: 'CONV-02'})
RETURN e.name AS name
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (e:Engineer)-[:RESPONSIBLE_FOR]->(:Machine {id: 'CONV-02'})
RETURN e.name
```

### C `where-two` Where are CNC-01 and CNC-05? [stage: stopped]

**Result:** right rows

**Generated query**

```cypher
MATCH (m:Machine)-[:LOCATED_IN]->(a:Area)
WHERE m.id IN ['CNC-01', 'CNC-05']
RETURN m.id AS machine, a.name AS area
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (m:Machine)-[:LOCATED_IN]->(a:Area)
WHERE m.id IN ['CNC-01','CNC-05']
RETURN m.id,a.name
```

### C `who-selected` Who is responsible for this machine? (machine selected: ROBOT-03) [stage: stopped]

**Result:** right rows

**Generated query**

```cypher
MATCH (e:Engineer)-[:RESPONSIBLE_FOR]->(m:Machine {id: 'ROBOT-03'})
RETURN e.name AS engineer
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (e:Engineer)-[:RESPONSIBLE_FOR]->(:Machine {id: 'ROBOT-03'})
RETURN e.name
```

### C `follow-3a` Why was CNC-01 stopped? [stage: stopped]

**Result:** right rows

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', asset_id: 'CNC-01', rejected: false})
RETURN c.command_id AS command, c.origin AS origin, c.action AS action, c.value AS value, c.reason AS reason, c.simulated_time AS when_s
ORDER BY when_s, c.command_id
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'CNC-01', action: 'StopAsset', rejected: false})
RETURN c.command_id,c.reason
ORDER BY c.simulated_time DESC
LIMIT 1
```

### C `follow-4a` Where are CNC-01 and CNC-05? [stage: stopped]

**Result:** right rows

**Generated query**

```cypher
MATCH (m:Machine)-[:LOCATED_IN]->(a:Area)
WHERE m.id IN ['CNC-01', 'CNC-05']
RETURN m.id AS machine, a.name AS area
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (m:Machine)-[:LOCATED_IN]->(a:Area)
WHERE m.id IN ['CNC-01','CNC-05']
RETURN m.id,a.name
```

### C `why-stopped` Why was CNC-01 stopped? [stage: stopped]

**Result:** right rows

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'CNC-01', action: 'StopAsset', rejected: false})
RETURN c.command_id AS command, c.origin AS origin, c.action AS action, c.value AS value, c.reason AS reason, c.simulated_time AS when_s
ORDER BY when_s DESC
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'CNC-01', action: 'StopAsset', rejected: false})
RETURN c.command_id,c.reason
ORDER BY c.simulated_time DESC
LIMIT 1
```

### C `why-restarted` Why was CNC-01 stopped? [stage: restarted]

**Result:** right rows

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'CNC-01', action: 'StopAsset', rejected: false})
RETURN c.command_id AS command, c.origin AS origin, c.action AS action, c.value AS value, c.reason AS reason, c.simulated_time AS when_s
ORDER BY when_s DESC
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'CNC-01', action: 'StopAsset', rejected: false})
RETURN c.command_id,c.reason
ORDER BY c.simulated_time DESC
LIMIT 1
```

### C `downstream-conv01` Which downstream assets depend on CONV-01? [stage: stopped]

**Result:** right rows

**Generated query**

```cypher
MATCH (src:Machine {id: 'CONV-01'})-[:FEEDS*1..10]->(dst:Machine)
RETURN DISTINCT dst.id AS machine
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (:Machine {id: 'CONV-01'})-[:FEEDS*1..10]->(m:Machine)
RETURN DISTINCT m.id
```

### C `downstream-cnc02` What depends on CNC-02? [stage: stopped]

**Result:** right rows

**Generated query**

```cypher
MATCH (src:Machine {id: 'CNC-02'})-[:FEEDS*1..10]->(dst:Machine)
RETURN DISTINCT dst.id AS machine
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (:Machine {id: 'CNC-02'})-[:FEEDS*1..10]->(m:Machine)
RETURN DISTINCT m.id
```

### C `why-jam` Why was CONV-01 stopped? [stage: jammed]

**Result:** right rows

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', asset_id: 'CONV-01', rejected: false})
RETURN c.command_id AS command, c.origin AS origin, c.reason AS reason, c.simulated_time AS when_s
ORDER BY when_s ASC
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'CONV-01', action: 'StopAsset', rejected: false})
RETURN c.reason
ORDER BY c.simulated_time DESC
LIMIT 1
```

### C `why-worn` Why was CNC-03 stopped? [stage: worn]

**Result:** right rows

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', asset_id: 'CNC-03', rejected: false})
RETURN c.command_id AS command, c.action AS action, c.reason AS reason, c.origin AS origin, c.simulated_time AS when_s
ORDER BY c.simulated_time DESC
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'CNC-03', action: 'StopAsset', rejected: false})
RETURN c.reason
ORDER BY c.simulated_time DESC
LIMIT 1
```

### C `why-operator` Why was CNC-02 stopped? [stage: operated]

**Result:** right rows

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', asset_id: 'CNC-02', rejected: false})
RETURN c.command_id AS command, c.origin AS origin, c.reason AS reason, c.simulated_time AS when_s
ORDER BY when_s DESC
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'CNC-02', action: 'StopAsset', rejected: false})
RETURN c.reason
ORDER BY c.simulated_time DESC
LIMIT 1
```

### F `p-t-multihop-order-area` Give the open ticket's ID, equipment identifier and the hall the equipment sits in.

**Result:** right rows

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})
WHERE NOT w.status IN ['COMPLETED', 'NO_FAULT_FOUND']
MATCH (w)-[:FOR_MACHINE]->(m:Machine)-[:LOCATED_IN]->(a:Area)
RETURN w.work_order_id AS id, m.id AS equipment, a.name AS hall
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m:Machine)-[:LOCATED_IN]->(a:Area)
WHERE NOT w.status IN ['COMPLETED', 'NO_FAULT_FOUND']
RETURN w.work_order_id AS work_order, m.id AS machine, a.name AS area
```

### F `p-h-assembly-machines` ¿Qué máquinas están situadas en el área de Assembly?

**Result:** right rows

**Generated query**

```cypher
MATCH (m:Machine)-[:LOCATED_IN]->(a:Area {name: 'Assembly'})
RETURN m.id AS machine_id, m.name AS machine_name
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (m:Machine)-[:LOCATED_IN]->(a:Area {name: 'Assembly'})
RETURN m.id AS machine
ORDER BY machine
```

### F `p-t-path-steps` Combien de transferts de pièce faut-il de CNC-02 jusqu'à CONV-02 ?

**Result:** right rows

**Generated query**

```cypher
MATCH p = (src:Machine {id: 'CNC-02'})-[:FEEDS*1..10]->(dst:Machine {id: 'CONV-02'})
RETURN min(length(p)) AS steps
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH p = (a:Machine {id: 'CNC-02'})-[:FEEDS*1..10]->(b:Machine {id: 'CONV-02'})
RETURN min(length(p)) AS steps
```

### F `p-d-join-assignee-qualified` For the current open maintenance ticket, show its ID, assigned technician and required skill, plus a Boolean indicating whether the tech possesses that skill.

**Result:** right rows

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})-[:ASSIGNED_TO]->(e:Engineer)
WHERE NOT w.status IN ['COMPLETED', 'NO_FAULT_FOUND']
RETURN w.work_order_id AS job, e.name AS technician, w.required_skill AS required_skill, w.required_skill IN e.skills AS qualified
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})-[:ASSIGNED_TO]->(e:Engineer)
WHERE NOT w.status IN ['COMPLETED', 'NO_FAULT_FOUND']
RETURN w.work_order_id AS work_order, e.name AS engineer, w.required_skill AS skill, w.required_skill IN e.skills AS qualified
```

### F `p-t-join-owner-vs-assignee` Compare the designated machine custodian with the technician actually dispatched for each job; include machine and job IDs.

**Result:** right rows

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m:Machine)
OPTIONAL MATCH (e1:Engineer)-[:RESPONSIBLE_FOR]->(m)
OPTIONAL MATCH (w)-[:ASSIGNED_TO]->(e2:Engineer)
RETURN w.work_order_id AS job, w.asset_id AS machine, e1.name AS designated_custodian, e2.name AS dispatched_technician
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m:Machine)<-[:RESPONSIBLE_FOR]-(r:Engineer), (w)-[:ASSIGNED_TO]->(e:Engineer)
RETURN w.work_order_id AS work_order, m.id AS machine, r.name AS responsible, e.name AS assigned
```

### F `p-t-path-site` Welchem übergeordneten Werk gehört ROBOT-01 an?

**Result:** right rows

**Generated query**

```cypher
MATCH (m:Machine {id: 'ROBOT-01'})-[:LOCATED_IN]->(a:Area)-[:PART_OF]->(f:Factory)
RETURN f.name AS factory
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (m:Machine {id: 'ROBOT-01'})-[:LOCATED_IN|PART_OF*1..2]->(f:Factory)
RETURN f.name AS factory
```

### F `p-d-multihop-alert-sensor-area` Which distinct instruments were involved in alarms, and in what production zones are they installed?

**Result:** right rows

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id})-[:RAISED_BY]->(s:Sensor)-[:MONITORS]->(m:Machine)-[:LOCATED_IN]->(r:Area)
RETURN DISTINCT s.id AS sensor, r.name AS area
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id})-[:RAISED_BY]->(s:Sensor)-[:MONITORS]->(m:Machine)-[:LOCATED_IN]->(r:Area)
RETURN DISTINCT s.id AS sensor, r.name AS area
ORDER BY sensor
```

### U2 `d-r01` Why did CNC-05 go down?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset'})-[:TARGETS]->(m:Machine {id: 'CNC-05'})
WHERE c.rejected = false
RETURN c.origin AS actor, c.action AS action, c.reason AS reason, c.simulated_time AS when_s
ORDER BY c.simulated_time DESC
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', rejected: false})-[:TARGETS]->(m:Machine {id: 'CNC-05'})
OPTIONAL MATCH (c)-[:TRIGGERED_BY]->(a:Alert {run_id: $run_id})
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m)
RETURN c.command_id AS command, c.origin AS stopped_by, c.reason AS reason, c.simulated_time + CASE c.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS stopped_s, a.message AS alert, w.work_order_id AS job, w.reason AS job_reason, w.confirmed_causes AS cause
```

**Expected answer**

Planned stop to repair its failed vibration sensor

### U2 `d-r02` where do the parts from cnc 3 go next

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (src:Machine {id: 'CNC-03'})-[:FEEDS]->(dst:Machine)
RETURN dst.id AS machine_id, dst.name AS machine_name
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (m:Machine {id: 'CNC-03'})-[:FEEDS]->(n:Machine)
RETURN n.id AS next_machine
```

**Expected answer**

Onto CONV-01

### U2 `d-r03` why was Ahmed sent to CNC-04 when it's Omar's machine?

**Result:** wrong. Gives "reason: none". The reason, the cooling skill, is stored.

**Earlier grade:** right

**Generated query**

```cypher
MATCH (e:Event {run_id: $run_id, event_type: 'MaintenanceProgress', progress: 'ENGINEER_DISPATCHED', engineer_id: 'ENG-AHMED', asset_id: 'CNC-04'})
RETURN e.work_order_id AS work_order, e.simulated_time AS when_s, e.reason AS reason
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id, asset_id: 'CNC-04'})-[:ASSIGNED_TO]->(e:Engineer)
MATCH (w)-[:FOR_MACHINE]->(m:Machine)<-[:RESPONSIBLE_FOR]-(o:Engineer)
RETURN w.work_order_id AS job, w.required_skill AS skill, e.name AS assigned, w.required_skill IN e.skills AS assigned_qualified, o.name AS owner, w.required_skill IN o.skills AS owner_qualified
```

**Expected answer**

The job needs the skill cooling, which Ahmed has and Omar hasn't.

### U2 `d-r04` what was really wrong with CNC-02 once they looked at it

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id, asset_id: 'CNC-02'})-[:CONFIRMED_CAUSE]->(f:FailureMode)
RETURN f.name AS confirmed_cause
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id, asset_id: 'CNC-02'})-[:CONFIRMED_CAUSE]->(f:FailureMode)
RETURN w.work_order_id AS job, w.status AS status, f.id AS cause, f.name AS cause_name
```

**Expected answer**

BEARING_WEAR

## Several facts at once

### C `where-cnc01` Where is CNC-01, and who is responsible for it? [stage: early]

**Result:** wrong rows: divided into 2 queries, and no combination fits; the last: no column holds the values of expected column 1 ['CNC-01']

**Generated query**

```cypher
MATCH (m:Machine {id: 'CNC-01'})-[:LOCATED_IN]->(a:Area)-[:PART_OF]->(f:Factory), (e:Engineer)-[:RESPONSIBLE_FOR]->(m)
RETURN a.name AS area, e.name AS responsible_engineer
LIMIT 51
```
```cypher
MATCH (e:Engineer)-[:RESPONSIBLE_FOR]->(m:Machine {id: 'CNC-01'})
RETURN e.name AS engineer
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (e:Engineer)-[:RESPONSIBLE_FOR]->(m:Machine {id: 'CNC-01'})-[:LOCATED_IN]->(a:Area)
RETURN m.id,a.name,e.name
```

### C `repair-stopped` Which engineer is repairing CNC-01, and how long has it been down? [stage: stopped]

**Result:** right rows

**Generated query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {id: 'CNC-01'})
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id, asset_id: 'CNC-01'})-[:ASSIGNED_TO]->(e:Engineer)
WHERE w.status = 'REPAIRING'
RETURN w.work_order_id AS job, w.status AS status, e.name AS engineer, x.downtime_s AS downtime_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {id: 'CNC-01'})
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m)
OPTIONAL MATCH (w)-[:ASSIGNED_TO]->(e:Engineer)
RETURN x.downtime_s AS downtime_s, w.work_order_id AS job, w.status AS status, e.name AS engineer
ORDER BY CASE WHEN w.status IN ['COMPLETED','NO_FAULT_FOUND'] THEN 1 ELSE 0 END, w.created_at DESC
LIMIT 1
```

### C `repair-restarted` Which engineer is repairing CNC-01, and how long has it been down? [stage: restarted]

**Result:** wrong rows: no column holds the values of expected column 2 ['WO-0001']

**Generated query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {id: 'CNC-01'})
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id, asset_id: 'CNC-01'})-[:ASSIGNED_TO]->(e:Engineer)
WHERE w.status = 'REPAIRING'
RETURN w.work_order_id AS job, w.status AS status, e.name AS engineer, x.downtime_s AS downtime_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {id: 'CNC-01'})
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m)
OPTIONAL MATCH (w)-[:ASSIGNED_TO]->(e:Engineer)
RETURN x.downtime_s AS downtime_s, w.work_order_id AS job, w.status AS status, e.name AS engineer
ORDER BY CASE WHEN w.status IN ['COMPLETED','NO_FAULT_FOUND'] THEN 1 ELSE 0 END, w.created_at DESC
LIMIT 1
```

### U1 `ja-17` How long was CONV-01 down for the jam, and what were the robots doing in the meantime?

**Result:** partly right. 97 s is right. The robots are only shown up to 72 s, with ROBOT-02 still running.

**Earlier grade:** partly

**Generated query**

```cypher
MATCH (m:MachineMetrics {run_id: $run_id, asset_id: 'CONV-01'})
RETURN m.asset_id AS machine, m.downtime_s AS downtime_s
LIMIT 51
```
```cypher
MATCH (a:Alert {run_id: $run_id, asset_id: 'CONV-01', kind: 'JAM'})-[:RAISED_BY]->(s:Sensor {id: 'CONV-01-CURRENT'})
WITH a.simulated_time AS down_start, a.cleared_at AS down_end
WHERE down_end IS NOT NULL
MATCH (h:MachineStateHistory {run_id: $run_id})-[:STATE_OF]->(m:Machine {type: 'ROBOT'})
WHERE h.simulated_time >= down_start AND h.simulated_time <= down_end
RETURN m.id AS robot, h.operating_state AS state, h.simulated_time AS when_s
ORDER BY when_s, robot
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id, asset_id: 'CONV-01'})
MATCH (off:ControlAction {run_id: $run_id, asset_id: 'CONV-01', action: 'StopAsset', rejected: false})
MATCH (again:ControlAction {run_id: $run_id, asset_id: 'CONV-01', action: 'StartAsset', rejected: false})
MATCH (h:MachineStateHistory {run_id: $run_id})-[:STATE_OF]->(m:Machine {type: 'ROBOT'})
WHERE h.simulated_time > off.simulated_time AND h.simulated_time <= again.simulated_time
RETURN x.downtime_s AS belt_downtime_s, off.simulated_time + CASE off.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS stopped_s, again.simulated_time + CASE again.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS started_s, m.id AS robot, h.operating_state AS robot_state, min(h.simulated_time) AS from_s, max(h.simulated_time) AS to_s, count(h) AS steps
ORDER BY robot, from_s
```

**Expected answer**

CONV-01 was down for 97 s, from 70 s to 167 s. The robots ran out of parts and were starved: ROBOT-01 and ROBOT-03 for the whole stop and ROBOT-02 from 72 s. They began running again between 167 s and 174 s.

### U1 `ja-18` how long did it take Omar to reach conveyor 1 after the critical jam alarm went off?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id, asset_id: 'CONV-01', severity: 'CRITICAL', kind: 'JAM'})
MATCH (e:Event {run_id: $run_id, event_type: 'MaintenanceProgress', progress: 'ENGINEER_ARRIVED', engineer_id: 'ENG-OMAR', asset_id: 'CONV-01'})
RETURN e.simulated_time - a.simulated_time AS response_time_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id, asset_id: 'CONV-01', kind: 'JAM', severity: 'CRITICAL'})
MATCH (p:Event {run_id: $run_id, asset_id: 'CONV-01', event_type: 'MaintenanceProgress', progress: 'ENGINEER_ARRIVED'})-[:INVOLVES_ENGINEER]->(e:Engineer {name: 'Omar'})
RETURN a.alert_id AS alert, a.simulated_time AS raised_s, p.simulated_time AS arrived_s, p.simulated_time - a.simulated_time AS seconds_needed
```

**Expected answer**

13 s: the critical jam alarm was raised at 69 s and Omar arrived at 82 s.

### U1 `ja-19` CNC-01 - what's the open alarm on it, has it been slowed down, and is there a work order for it yet?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id, asset_id: 'CNC-01', active: true})
RETURN a.alert_id, a.kind, a.severity, a.message, a.value, a.threshold, a.unit, a.simulated_time
LIMIT 51
```
```cypher
MATCH (s:MachineState {run_id: $run_id, asset_id: 'CNC-01'})
RETURN s.derated AS slowed_down
LIMIT 51
```
```cypher
MATCH (w:WorkOrder {run_id: $run_id, asset_id: 'CNC-01'})
RETURN count(w) > 0 AS has_work_order
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {id: 'CNC-01'})
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m)
OPTIONAL MATCH (a:Alert {run_id: $run_id, active: true})-[:AFFECTS]->(m)
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m)
RETURN a.alert_id AS alert, a.severity AS severity, a.message AS message, a.simulated_time AS raised_s, a.value AS above_expected, s.derated AS slowed_down, x.speed_setpoint_ratio AS speed_setpoint, w.work_order_id AS job
```

**Expected answer**

Open alarm: an ADVISORY since 431 s, 'Cooling degradation suspected' (7.2 °C above the expected temperature when raised). It has not been slowed down: it runs at 100% speed. There is no work order for CNC-01.

### U1 `ja-20` which lost more time, conveyor 1 or robot 2, and why was each one down?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine)
WHERE m.id IN ['CONV-01', 'ROBOT-02']
RETURN m.id AS machine, x.downtime_s AS downtime_s
ORDER BY downtime_s DESC
LIMIT 51
```
```cypher
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'CONV-01', action: 'StopAsset', rejected: false})
RETURN c.origin AS actor, c.reason AS reason, c.simulated_time AS when_s
ORDER BY when_s
LIMIT 51
```
```cypher
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'ROBOT-02', action: 'StopAsset', rejected: false})
RETURN c.origin AS actor, c.reason AS reason, c.simulated_time AS when_s
ORDER BY when_s, c.command_id
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine)
WHERE m.id IN ['CONV-01', 'ROBOT-02']
OPTIONAL MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', rejected: false})-[:TARGETS]->(m)
OPTIONAL MATCH (c)-[:TRIGGERED_BY]->(a:Alert {run_id: $run_id})
RETURN m.id AS machine, x.downtime_s AS downtime_s, c.command_id AS command, c.origin AS stopped_by, c.reason AS reason, c.simulated_time + CASE c.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS stopped_s, a.message AS alert
ORDER BY downtime_s DESC
```

**Expected answer**

CONV-01 lost more: 97 s against 45 s for ROBOT-02. CONV-01 was stopped by the system because of a belt jam and repaired; ROBOT-02 was stopped by an operator command at 300 s and started again at 345 s.

### U1 `ja-21` give me the full picture on CNC-05: state, worst open alarm, who's on it and the job number

**Result:** partly right. Doesn't say that the critical alarm is about temperature.

**Earlier grade:** partly, right

**Generated query**

```cypher
MATCH (m:Machine {id: 'CNC-05'})
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m)
OPTIONAL MATCH (a:Alert {run_id: $run_id, active: true})-[:AFFECTS]->(m)
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m)
OPTIONAL MATCH (w)-[:ASSIGNED_TO]->(e:Engineer)
WITH m, s, w, e, max(a.severity) AS worst_alarm_severity
RETURN m.id AS machine, s.operating_state AS state, s.health AS health, worst_alarm_severity, w.work_order_id AS job_number, e.name AS engineer
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine {id: 'CNC-05'})
OPTIONAL MATCH (a:Alert {run_id: $run_id, active: true})-[:AFFECTS]->(m)
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m)
OPTIONAL MATCH (w)-[:ASSIGNED_TO]->(e:Engineer)
RETURN s.operating_state AS state, s.health AS health, a.alert_id AS alert, a.severity AS severity, a.message AS message, a.value AS reading, a.threshold AS trip_point, a.simulated_time AS raised_s, w.work_order_id AS job, w.status AS status, w.priority AS priority, w.confirmed_causes AS causes, e.name AS engineer
ORDER BY CASE a.severity WHEN 'CRITICAL' THEN 0 WHEN 'WARNING' THEN 1 ELSE 2 END
LIMIT 1
```

**Expected answer**

CNC-05 is in MAINTENANCE. Its worst open alarm is CRITICAL: temperature above the critical limit (96.0 °C, limit 95), raised at 632 s. Ahmed is repairing it under WO-0002 (urgent, cooling failure).

### U1 `ja-22` how much time passed between the first advisory on CNC-05 and the machine being shut down?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id, asset_id: 'CNC-05', severity: 'ADVISORY'})
WITH min(a.simulated_time) AS first_advisory_time
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'CNC-05', action: 'StopAsset', rejected: false})
WHERE c.simulated_time >= first_advisory_time
WITH first_advisory_time, min(c.simulated_time) AS shutdown_time
RETURN shutdown_time - first_advisory_time AS seconds_between
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id, asset_id: 'CNC-05', severity: 'ADVISORY'})
MATCH (h:MachineStateHistory {run_id: $run_id, asset_id: 'CNC-05'})
WHERE h.operating_state IN ['STOPPED', 'MAINTENANCE']
WITH min(a.simulated_time) AS advisory_s, min(h.simulated_time) AS stopped_s
RETURN advisory_s, stopped_s, stopped_s - advisory_s AS seconds_between
```

**Expected answer**

About 198 s: the advisory came at 435 s and the machine stopped at 633 s (stop decided at 632 s).

### U1 `ja-23` What did Sara and Ahmed each work on, what was the fault, and is it done?

**Result:** wrong and misleading. Lists CNC-01, CNC-02 and CNC-03 as Ahmed's repairs. It was CNC-05.

**Earlier grade:** wrong*, right

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})-[:ASSIGNED_TO]->(e:Engineer {name: 'Ahmed'})-[:RESPONSIBLE_FOR]->(m:Machine)
WHERE size(w.confirmed_causes) > 0
WITH w, m
MATCH (w)-[:CONFIRMED_CAUSE]->(f:FailureMode)
RETURN m.id AS machine, f.name AS fault, w.status AS is_done
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})-[:ASSIGNED_TO]->(e:Engineer)
WHERE e.name IN ['Sara', 'Ahmed']
OPTIONAL MATCH (p:Event {run_id: $run_id, event_type: 'MaintenanceProgress', progress: 'REPAIR_COMPLETED', work_order_id: w.work_order_id})
RETURN e.name AS engineer, w.work_order_id AS job, w.asset_id AS machine, w.confirmed_causes AS fault, w.status AS status, p.simulated_time AS completed_s
ORDER BY job
```

**Expected answer**

Sara: CNC-03 (WO-0001), temperature sensor dropout, completed at 121 s. Ahmed: CNC-05 (WO-0002), cooling failure, still being repaired.

### U1 `ja-24` After Sara finished the repair on CNC-03, how long till it ran again and what was holding it up?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (e:Event {run_id: $run_id, asset_id: 'CNC-03', progress: 'REPAIR_COMPLETED', engineer_id: 'ENG-SARA'})
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'CNC-03', action: 'StartAsset', rejected: false})
WHERE c.simulated_time > e.simulated_time
RETURN c.simulated_time - e.simulated_time AS seconds_till_restart
ORDER BY c.simulated_time
LIMIT 1
```
```cypher
MATCH (w:WorkOrder {run_id: $run_id, asset_id: 'CNC-03'})-[:ASSIGNED_TO]->(:Engineer {id: 'ENG-SARA'})
WHERE w.status = 'COMPLETED'
WITH w.simulated_time AS repair_end
MATCH (e:Event {run_id: $run_id, asset_id: 'CNC-03', event_type: 'RestartEvaluated'})
WHERE e.simulated_time > repair_end AND e.allowed = false
RETURN e.failed_checks AS failed_checks, e.simulated_time AS when_s
ORDER BY e.simulated_time ASC
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (p:Event {run_id: $run_id, asset_id: 'CNC-03', event_type: 'MaintenanceProgress', progress: 'REPAIR_COMPLETED'})
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'CNC-03', action: 'StartAsset', rejected: false})
MATCH (r:Event {run_id: $run_id, asset_id: 'CNC-03', event_type: 'RestartEvaluated', allowed: false})
WHERE r.simulated_time >= p.simulated_time AND r.simulated_time <= c.simulated_time
RETURN p.simulated_time AS repaired_s, c.simulated_time + CASE c.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS started_s, c.simulated_time + CASE c.origin WHEN 'TWIN' THEN 1 ELSE 0 END - p.simulated_time AS waited_s, r.simulated_time AS checked_s, r.failed_checks AS failed_checks
ORDER BY checked_s
```

**Expected answer**

16 s: the repair was completed at 121 s and the machine ran again at 137 s. The restart was blocked by the interlocks 'cooled down' (temperature must stay low for its hold time) and 'no active warning' (the lost-signal alarm cleared at 131 s).

### U1 `ja-25` all 3 robots are standing still, why?

**Result:** partly right. Says that the robots are blocked, not that the CONV-02 jam is the cause.

**Earlier grade:** partly

**Generated query**

```cypher
MATCH (m:Machine {type: 'ROBOT'})
MATCH (state:MachineState {run_id: $run_id, asset_id: m.id})
OPTIONAL MATCH (c:ControlAction {run_id: $run_id, asset_id: m.id, action: 'StopAsset', rejected: false})
RETURN m.id AS asset_id, state.operating_state, c.reason AS stop_reason
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine {type: 'ROBOT'})-[:FEEDS]->(d:Machine)
MATCH (t:MachineState {run_id: $run_id, asset_id: d.id})
OPTIONAL MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', rejected: false})-[:TARGETS]->(d)
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(d)
OPTIONAL MATCH (w)-[:ASSIGNED_TO]->(e:Engineer)
RETURN m.id AS robot, s.operating_state AS state, s.health AS health, s.simulated_time AS since_s, d.id AS next_machine, t.operating_state AS its_state, c.simulated_time + CASE c.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS stopped_s, c.reason AS reason, w.work_order_id AS job, w.confirmed_causes AS cause, e.name AS engineer
ORDER BY robot
```

**Expected answer**

They are BLOCKED because they can't put parts on CONV-02, which jammed and was stopped at 300 s and is under repair by Omar. ROBOT-01 has been blocked since 324 s, ROBOT-02 since 348 s and ROBOT-03 since 357 s. The robots themselves are healthy.

### U1 `ja-26` Downtime per machine please, worst first

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine)
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m)
OPTIONAL MATCH (w)-[:ASSIGNED_TO]->(e:Engineer)
RETURN m.id AS machine, x.downtime_s AS downtime_s, w.work_order_id AS job, w.status AS status, e.name AS engineer
ORDER BY x.downtime_s DESC
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine)
RETURN m.id AS machine, x.downtime_s AS downtime_s
ORDER BY downtime_s DESC, machine
```

**Expected answer**

CNC-01 136 s, CONV-02 81 s, CNC-02 80 s. All other machines have 0 s. Total 297 s.

### U1 `ja-27` did slowing CNC-01 down actually help the vibration? what was it before and after

**Result:** wrong and misleading. Gives 3.1 and 1.8 mm/s. Right: 4.6 and 3.5.

**Earlier grade:** wrong*

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'CNC-01', action: 'SetSpeed'})
MATCH (s:Sensor {id: 'CNC-01-VIB'})-[:MONITORS]->(:Machine {id: 'CNC-01'})
MATCH (r:SimulationRun {run_id: $run_id})
WITH c, r, s
MATCH (sr:SensorReading {run_id: $run_id})-[:READING_OF]->(s)
WITH sr.value AS vib_value, sr.simulated_time AS t, c.simulated_time AS change_t
ORDER BY abs(t - change_t)
WITH vib_value, t, change_t, case when t < change_t then 'before' else 'after' end AS period
WHERE abs(t - change_t) <= 300
WITH period, avg(vib_value) AS avg_vib
WITH max(case when period = 'before' then avg_vib end) AS before_vib, max(case when period = 'after' then avg_vib end) AS after_vib
RETURN after_vib < before_vib AS helped, coalesce(before_vib, 0.0) AS vibration_before, coalesce(after_vib, 0.0) AS vibration_after
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'CNC-01', action: 'SetSpeed', rejected: false})-[:TRIGGERED_BY]->(a:Alert {run_id: $run_id})
MATCH (v:SensorReading {run_id: $run_id, sensor_id: 'CNC-01-VIB'})
WHERE v.simulated_time >= a.simulated_time - 10 AND v.simulated_time < a.cleared_at + 10
RETURN c.command_id AS command, c.value AS speed, c.simulated_time + CASE c.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS slowed_s, a.alert_id AS alert, a.value AS at_warning, a.threshold AS trip_point, a.simulated_time AS raised_s, a.cleared_at AS cleared_s, avg(CASE WHEN v.simulated_time <= c.simulated_time THEN v.value END) AS mean_before, avg(CASE WHEN v.simulated_time > c.simulated_time THEN v.value END) AS mean_after, max(CASE WHEN v.simulated_time = a.cleared_at THEN v.value END) AS when_cleared
```

**Expected answer**

Yes. Vibration was about 4.6 mm/s when the warning came at 178 s (limit 4.5). After the speed was cut to 70% at 179 s it fell to about 3.5 mm/s, and the warning cleared at 189 s. The cause, bearing wear, remained.

### U1 `ja-28` what is each engineer busy with rn, anyone free?

**Result:** partly right. Says who is busy and who is free, not on which machine.

**Earlier grade:** right, partly

**Generated query**

```cypher
MATCH (e:Engineer)-[:RESPONSIBLE_FOR]->(m:Machine)
OPTIONAL MATCH (s:EngineerState {run_id: $run_id})-[:STATE_OF]->(e)
RETURN e.name AS engineer, coalesce(s.phase, 'HOME') AS current_activity, (s.phase IS NULL OR s.phase = 'HOME') AS is_free
ORDER BY engineer
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:EngineerState {run_id: $run_id})-[:STATE_OF]->(e:Engineer)
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id, work_order_id: s.work_order_id})
RETURN e.name AS engineer, s.phase AS activity, s.asset_id AS machine, w.work_order_id AS job, w.confirmed_causes AS cause, w.status AS status
ORDER BY engineer
```

**Expected answer**

Ahmed is repairing CNC-01 (bearing wear, WO-0001). Omar is repairing CONV-02 (belt jam, WO-0002). Sara is free, in the maintenance room.

### U1 `ja-29` ROBOT-01 isn't moving. Did the system stop it or an operator, when, and is there an alarm or a job on it?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (m:Machine {id: 'ROBOT-01'})
MATCH (r:SimulationRun {run_id: $run_id})
OPTIONAL MATCH (c:ControlAction {run_id: $run_id, asset_id: 'ROBOT-01', action: 'StopAsset', rejected: false})
OPTIONAL MATCH (a:Alert {run_id: $run_id, asset_id: 'ROBOT-01', active: true})
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id, asset_id: 'ROBOT-01'})
RETURN c.origin AS stopped_by, c.simulated_time AS stopped_at_s, count(a) AS active_alarms, count(w) AS open_jobs
ORDER BY c.simulated_time DESC
LIMIT 1
```
```cypher
MATCH (a:Alert {run_id: $run_id, asset_id: 'ROBOT-01'})
RETURN count(a) > 0 AS has_alarm
LIMIT 51
```
```cypher
MATCH (w:WorkOrder {run_id: $run_id, asset_id: 'ROBOT-01'})
RETURN count(w) > 0 AS has_job
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {id: 'ROBOT-01'})
OPTIONAL MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', rejected: false})-[:TARGETS]->(m)
OPTIONAL MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m)
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m)
RETURN x.operating_state AS state, x.health AS health, x.downtime_s AS downtime_s, c.command_id AS command, c.origin AS stopped_by, c.simulated_time AS stopped_s, a.alert_id AS alert, w.work_order_id AS job
```

**Expected answer**

An operator command stopped it at 150 s (91 s of downtime so far). There is no alarm and no work order on it, and its health is NORMAL.

### U1 `ja-30` compare the temperatures of the three robots, which one is coolest and why

**Result:** partly right. Gives the temperatures, not that ROBOT-01 is cool because it is stopped.

**Earlier grade:** partly

**Generated query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})<-[:IN_RUN]-(v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor)
WHERE s.id IN ['ROBOT-01-TEMP', 'ROBOT-02-TEMP', 'ROBOT-03-TEMP'] AND v.sequence = r.last_sequence
RETURN s.id AS sensor, s.id AS machine, v.value AS temperature, v.quality AS quality
ORDER BY temperature ASC
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})<-[:IN_RUN]-(v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {kind: 'temperature'})-[:MONITORS]->(m:Machine {type: 'ROBOT'})
MATCH (t:MachineState {run_id: $run_id, asset_id: m.id})
WHERE v.sequence = r.last_sequence
RETURN m.id AS robot, v.value AS temperature, t.operating_state AS state, t.simulated_time AS since_s
ORDER BY temperature
```

**Expected answer**

ROBOT-01 41.1 °C, ROBOT-02 49.9 °C, ROBOT-03 50.2 °C. ROBOT-01 is the coolest because it has been stopped since 150 s, while the other two are running.

### U1 `jb-03` After the critical jam alarm on CONV-01, how long did it take the engineer to reach the belt, and how long until the belt was running again?

**Result:** right

**Earlier grade:** partly, right

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id, asset_id: 'CONV-01', kind: 'JAM', severity: 'CRITICAL'})
MATCH (e:Event {run_id: $run_id})-[:ABOUT_ORDER]->(w:WorkOrder {run_id: $run_id})-[:ADDRESSES]->(a)
WHERE e.event_type = 'MaintenanceProgress' AND e.progress = 'ENGINEER_ARRIVED'
RETURN e.simulated_time - a.simulated_time AS time_to_arrive_s
LIMIT 51
```
```cypher
MATCH (a:Alert {run_id: $run_id, asset_id: 'CONV-01', kind: 'JAM', severity: 'CRITICAL'})
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'CONV-01', action: 'StartAsset', rejected: false})
WHERE c.simulated_time > a.simulated_time
WITH min(c.simulated_time) AS start_time, a.simulated_time AS alarm_time
RETURN start_time - alarm_time AS seconds_until_running
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id, asset_id: 'CONV-01', kind: 'JAM', severity: 'CRITICAL'})
MATCH (p:Event {run_id: $run_id, asset_id: 'CONV-01', event_type: 'MaintenanceProgress', progress: 'ENGINEER_ARRIVED'})
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'CONV-01', action: 'StartAsset', rejected: false})
RETURN a.alert_id AS alert, a.simulated_time AS raised_s, p.simulated_time AS arrived_s, p.simulated_time - a.simulated_time AS until_arrival_s, c.simulated_time + CASE c.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS restarted_s, c.simulated_time + CASE c.origin WHEN 'TWIN' THEN 1 ELSE 0 END - a.simulated_time AS until_running_s
```

**Expected answer**

The critical alarm was raised at 69 s. Omar arrived at 82 s, 13 s later. The belt restarted at 167 s, 98 s after the alarm.

### U1 `jb-04` While CONV-01 was out of action because of the jam, which CNC was the first to get blocked and at what time?

**Result:** right

**Earlier grade:** wrong, right

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id, asset_id: 'CONV-01', kind: 'JAM'})
MATCH (cnc:Machine {type: 'CNC'})-[:FEEDS]->(:Machine {id: 'CONV-01'})
MATCH (h:MachineStateHistory {run_id: $run_id, asset_id: cnc.id, operating_state: 'BLOCKED'})
WHERE h.simulated_time > a.simulated_time
RETURN cnc.id AS machine, h.simulated_time AS when_s
ORDER BY h.simulated_time ASC
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (off:ControlAction {run_id: $run_id, asset_id: 'CONV-01', action: 'StopAsset', rejected: false})
MATCH (again:ControlAction {run_id: $run_id, asset_id: 'CONV-01', action: 'StartAsset', rejected: false})
MATCH (h:MachineStateHistory {run_id: $run_id, operating_state: 'BLOCKED'})-[:STATE_OF]->(m:Machine {type: 'CNC'})
WHERE h.simulated_time > off.simulated_time AND h.simulated_time <= again.simulated_time
WITH m.id AS machine, off.simulated_time + CASE off.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS belt_stopped_s, min(h.simulated_time) AS blocked_from_s
RETURN machine, blocked_from_s, blocked_from_s - belt_stopped_s AS after_stop_s
ORDER BY blocked_from_s
LIMIT 1
```

**Expected answer**

CNC-03 was blocked first, at 158 s, 88 s after the belt was stopped at 70 s. The other CNCs followed between 162 and 164 s.

### U1 `jb-05` Who had ROBOT-02 stopped, how long was it standing, and did the other two robots keep running in the meantime?

**Result:** partly right. No query. The recorded facts give the operator and 45 s, nothing about the other two robots.

**Earlier grade:** partly, right

**Generated query**

None. The assistant replied: "I couldn't find a valid read-only Cypher query for that question. Recorded for ROBOT-02: At 551 s ROBOT-02 is RUNNING, the twin rates its health NORMAL, and its downtime so far is 45.0 s. 2 stop or start commands: stopped by an operator at 300 s; started by an operator at 345 s. No alarm. No work or…"

**Actual (reference) query**

```cypher
MATCH (off:ControlAction {run_id: $run_id, asset_id: 'ROBOT-02', action: 'StopAsset', rejected: false})
MATCH (again:ControlAction {run_id: $run_id, asset_id: 'ROBOT-02', action: 'StartAsset', rejected: false})
MATCH (h:MachineStateHistory {run_id: $run_id})-[:STATE_OF]->(m:Machine)
WHERE m.id IN ['ROBOT-01', 'ROBOT-03'] AND h.simulated_time >= off.simulated_time AND h.simulated_time < again.simulated_time
RETURN off.command_id AS command, off.origin AS stopped_by, off.simulated_time AS stopped_s, again.simulated_time AS started_s, again.simulated_time - off.simulated_time AS stood_s, m.id AS other_robot, h.operating_state AS its_state, count(h) AS steps
ORDER BY other_robot
```

**Expected answer**

An operator stopped it at 300 s (command OP-1) and started it again at 345 s, so it stood for 45 s. ROBOT-01 and ROBOT-03 ran throughout.

### U1 `jb-06` What were the belt speed and motor current on CONV-01 at the moment the twin called it a jam at t=69?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (v:SensorReading {run_id: $run_id, simulated_time: 69})-[:READING_OF]->(s:Sensor)
WHERE s.id IN ['CONV-01-SPEED', 'CONV-01-CURRENT']
RETURN s.id AS sensor, v.value AS reading
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (v:SensorReading {run_id: $run_id, simulated_time: 69})-[:READING_OF]->(s:Sensor)-[:MONITORS]->(m:Machine {id: 'CONV-01'})
RETURN s.id AS sensor, s.kind AS kind, v.value AS reading, v.expected AS expected, s.unit AS unit
ORDER BY sensor
```

**Expected answer**

At 69 s the belt speed was 0.02 m/s and the motor current 6.14 A, against an expected current of about 2.05 A.

### U1 `jb-13` How much time passed between the first sign of trouble on CNC-05 and the critical temperature alarm?

**Result:** wrong and misleading. Gives 45 s, from the advisory to the warning. Right: 197 s to the critical alarm.

**Earlier grade:** wrong*, right

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id, asset_id: 'CNC-05'})
WHERE a.kind = 'LIMIT' AND a.basis = 'OBSERVED'
WITH min(a.simulated_time) AS critical_time
MATCH (b:Alert {run_id: $run_id, asset_id: 'CNC-05'})
WHERE b.severity IN ['ADVISORY', 'WARNING', 'CRITICAL']
WITH min(b.simulated_time) AS first_time, critical_time
RETURN critical_time - first_time AS seconds_to_critical
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id, asset_id: 'CNC-05'})
MATCH (b:Alert {run_id: $run_id, asset_id: 'CNC-05', severity: 'CRITICAL'})
WITH min(a.simulated_time) AS first_s, min(b.simulated_time) AS critical_s
RETURN first_s, critical_s, critical_s - first_s AS seconds_between
```

**Expected answer**

The first alarm was an advisory at 435 s. The critical alarm came at 632 s, 197 s later. A warning came in between, at 480 s.

### U1 `jb-14` Who fixed the temperature sensor on CNC-03, what skill did that job need, and is that the engineer who normally looks after this machine?

**Result:** partly right. Gives Sara and Ahmed, not the electrical skill.

**Earlier grade:** partly, right

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id, asset_id: 'CNC-03'})-[:REPAIRS]->(c:Component {id: 'CNC-03-TEMP'})
WHERE 'SENSOR_DROPOUT' IN w.repaired_causes
MATCH (w)-[:ASSIGNED_TO]->(e:Engineer)
MATCH (e2:Engineer)-[:RESPONSIBLE_FOR]->(:Machine {id: 'CNC-03'})
RETURN e.name AS engineer, w.required_skill AS required_skill, e.id = e2.id AS is_responsible
LIMIT 51
```
```cypher
MATCH (e:Engineer)-[:RESPONSIBLE_FOR]->(m:Machine {id: 'CNC-03'})
RETURN e.name AS engineer, e.skills AS skills
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id, asset_id: 'CNC-03'})-[:ASSIGNED_TO]->(e:Engineer)
MATCH (w)-[:FOR_MACHINE]->(m:Machine)<-[:RESPONSIBLE_FOR]-(o:Engineer)
RETURN w.work_order_id AS job, w.status AS status, e.name AS repaired_by, w.required_skill AS skill, o.name AS normally_responsible, e.id = o.id AS same_engineer
```

**Expected answer**

Sara (ENG-SARA) fixed it. The job needed the electrical skill. No: Ahmed is responsible for CNC-03. Sara was sent as the free engineer with the skill.

### U1 `jb-15` Compare CNC-03 and CNC-05 for me: downtime, energy used and highest temperature.

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (m:Machine)
WHERE m.id IN ['CNC-03', 'CNC-05']
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m)
MATCH (s:Sensor)-[:MONITORS]->(m)
WHERE s.id = m.id + '-TEMP'
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s)
RETURN m.id AS machine, x.downtime_s AS downtime_s, x.energy_kwh AS energy_kwh, max(v.value) AS highest_temperature
ORDER BY m.id
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine)<-[:MONITORS]-(s:Sensor {kind: 'temperature'})
WHERE m.id IN ['CNC-03', 'CNC-05']
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s)
RETURN m.id AS machine, x.downtime_s AS downtime_s, x.energy_kwh AS energy_kwh, max(v.value) AS peak_temperature
ORDER BY machine
```

**Expected answer**

CNC-03: 63 s downtime, 0.736 kWh, peak 65.6 °C. CNC-05: 68 s downtime, 0.696 kWh, peak 96.2 °C.

### U1 `jb-16` How far has CNC-05 cooled down since it tripped on the critical temperature?

**Result:** right

**Earlier grade:** right, wrong

**Generated query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})
MATCH (a:Alert {run_id: $run_id, asset_id: 'CNC-05', kind: 'LIMIT', severity: 'CRITICAL'})-[:RAISED_BY]->(s:Sensor {id: 'CNC-05-TEMP'})
WHERE a.value >= s.critical_limit
WITH r, max(a.value) AS trip_temp
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(:Sensor {id: 'CNC-05-TEMP'})
WHERE v.sequence = r.last_sequence
RETURN trip_temp - v.value AS cooled_down_by
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id, asset_id: 'CNC-05', kind: 'LIMIT', severity: 'CRITICAL'})
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-05-TEMP'})
RETURN a.alert_id AS alert, a.value AS at_trip, a.simulated_time AS trip_s, v.value AS now, v.simulated_time AS now_s, a.value - v.value AS cooled_by
ORDER BY v.sequence DESC
LIMIT 1
```

**Expected answer**

It read 96.0 °C at the critical alarm at 632 s and 74.1 °C at the end of the run (700 s), so it has cooled by about 21.9 °C.

### U1 `jb-17` The inspections on the two repair jobs: how long did each take from the engineer arriving to the cause being found?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (e1:Event {run_id: $run_id, event_type: 'MaintenanceProgress', progress: 'ENGINEER_ARRIVED'})
MATCH (e2:Event {run_id: $run_id, event_type: 'MaintenanceProgress', progress: 'INSPECTION_FINDING'})
WHERE e1.work_order_id = e2.work_order_id
RETURN e1.work_order_id AS job, e2.simulated_time - e1.simulated_time AS inspection_duration_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (p:Event {run_id: $run_id, event_type: 'MaintenanceProgress', progress: 'ENGINEER_ARRIVED'})-[:INVOLVES_ENGINEER]->(e:Engineer)
MATCH (f:Event {run_id: $run_id, event_type: 'MaintenanceProgress', progress: 'INSPECTION_FINDING', work_order_id: p.work_order_id})
RETURN p.work_order_id AS job, p.asset_id AS machine, e.name AS engineer, p.simulated_time AS arrived_s, f.simulated_time AS found_s, f.simulated_time - p.simulated_time AS inspection_s
ORDER BY job
```

**Expected answer**

CNC-03 (WO-0001, Sara): arrived at 58 s, cause found at 73 s, 15 s. CNC-05 (WO-0002, Ahmed): arrived at 641 s, cause found at 665 s, 24 s.

### U1 `jb-18` What is still stopping CNC-05 from being restarted?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (e:Event {run_id: $run_id, asset_id: 'CNC-05', event_type: 'RestartEvaluated'})-[:OCCURRED_ON]->(m:Machine {id: 'CNC-05'})
WITH e
ORDER BY e.simulated_time DESC, e.event_index DESC
LIMIT 1
RETURN e.failed_checks AS failed_checks, e.allowed AS allowed, e.simulated_time AS when_s, e.summary AS summary
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (r:Event {run_id: $run_id, asset_id: 'CNC-05', event_type: 'RestartEvaluated'})
RETURN r.asset_id AS machine, r.simulated_time AS checked_s, r.allowed AS allowed, r.failed_checks AS failed_checks
ORDER BY r.sequence DESC
LIMIT 1
```

**Expected answer**

The repair isn't finished, the machine hasn't cooled down enough, the engineer (Ahmed) is still at the machine and it's locked out. The last restart check was at 692 s.

### U1 `jb-27` When the vibration on CNC-01 went over the warning limit, what did the twin change on the machine, and how long did it take for the warning to clear?

**Result:** wrong and misleading. Says that the twin stopped the machine. It slowed it to 70% and set the coolant boost to 1.2.

**Earlier grade:** partly

**Generated query**

```cypher
MATCH (s:Sensor {id: 'CNC-01-VIB'})-[:MONITORS]->(m:Machine {id: 'CNC-01'})
MATCH (a:Alert {run_id: $run_id, asset_id: 'CNC-01', kind: 'LIMIT', basis: 'OBSERVED'})-[:RAISED_BY]->(s)
WHERE a.value > s.warning_limit
WITH a
ORDER BY a.simulated_time ASC
LIMIT 1
MATCH (c:ControlAction {run_id: $run_id, origin: 'TWIN', asset_id: 'CNC-01'})
WHERE c.simulated_time > a.simulated_time
RETURN c.action AS action, c.value AS value
ORDER BY c.simulated_time ASC
LIMIT 1
```
```cypher
MATCH (a:Alert {run_id: $run_id, asset_id: 'CNC-01', kind: 'LIMIT', severity: 'WARNING'})-[:RAISED_BY]->(:Sensor {id: 'CNC-01-VIB'})
WITH a
ORDER BY a.simulated_time ASC
LIMIT 1
WITH a.simulated_time AS raised_time
MATCH (a2:Alert {run_id: $run_id, asset_id: 'CNC-01', kind: 'LIMIT', severity: 'WARNING', cleared_at: 'cleared'})-[:RAISED_BY]->(:Sensor {id: 'CNC-01-VIB'})
WHERE a2.simulated_time > raised_time
WITH raised_time, min(a2.simulated_time) AS cleared_time
RETURN cleared_time - raised_time AS duration_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id, asset_id: 'CNC-01', kind: 'LIMIT', severity: 'WARNING'})-[:RAISED_BY]->(s:Sensor {kind: 'vibration'})
MATCH (c:ControlAction {run_id: $run_id, origin: 'TWIN', rejected: false})-[:TRIGGERED_BY]->(a)
WHERE c.simulated_time <= a.cleared_at
RETURN a.alert_id AS alert, a.simulated_time AS raised_s, a.cleared_at AS cleared_s, a.cleared_at - a.simulated_time AS lasted_s, c.command_id AS command, c.action AS action, c.value AS value, c.simulated_time + CASE c.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS when_s
ORDER BY when_s, command
```

**Expected answer**

The warning was raised at 178 s. The twin cut the speed to 70% and raised the coolant boost to 1.2. The warning cleared at 189 s, 11 s later.

### U1 `jb-28` Which engineer got to his machine faster after being dispatched, Ahmed or Omar, and how long did each need?

**Result:** wrong. Found nothing, although both travel times are stored.

**Earlier grade:** partly

**Generated query**

```cypher
MATCH (e:EngineerState {run_id: $run_id, phase: 'WALKING_TO_ASSET'})-[:STATE_OF]->(eng:Engineer), (e2:EngineerState {run_id: $run_id, phase: 'INSPECTING'})-[:STATE_OF]->(eng)
WHERE eng.name IN ['Ahmed', 'Omar'] AND e2.simulated_time > e.simulated_time AND e2.engineer_id = e.engineer_id
RETURN eng.name AS engineer, (e2.simulated_time - e.simulated_time) AS duration_s
ORDER BY duration_s ASC
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (d:Event {run_id: $run_id, event_type: 'MaintenanceProgress', progress: 'ENGINEER_DISPATCHED'})-[:INVOLVES_ENGINEER]->(e:Engineer)
MATCH (p:Event {run_id: $run_id, event_type: 'MaintenanceProgress', progress: 'ENGINEER_ARRIVED', work_order_id: d.work_order_id})
WHERE e.name IN ['Ahmed', 'Omar']
RETURN e.name AS engineer, d.work_order_id AS job, d.asset_id AS machine, d.simulated_time AS sent_s, p.simulated_time AS arrived_s, p.simulated_time - d.simulated_time AS seconds_needed
ORDER BY seconds_needed
```

**Expected answer**

Ahmed was faster: 9 s to CNC-01 (sent at 190 s, arrived at 199 s). Omar needed 18 s to CONV-02 (sent at 300 s, arrived at 318 s).

### U1 `jb-29` What state are the three robots in now, and what's the reason?

**Result:** partly right. Says that the robots are blocked, not that CONV-02 is the cause.

**Earlier grade:** partly

**Generated query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine {type: 'ROBOT'})
RETURN m.id AS machine, s.operating_state AS state, s.health AS health
ORDER BY m.id
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine {type: 'ROBOT'})-[:FEEDS]->(d:Machine)
MATCH (t:MachineState {run_id: $run_id, asset_id: d.id})
OPTIONAL MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', rejected: false})-[:TARGETS]->(d)
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(d)
OPTIONAL MATCH (w)-[:ASSIGNED_TO]->(e:Engineer)
RETURN m.id AS robot, s.operating_state AS state, s.health AS health, s.simulated_time AS since_s, d.id AS next_machine, t.operating_state AS its_state, c.simulated_time + CASE c.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS stopped_s, c.reason AS reason, w.work_order_id AS job, w.confirmed_causes AS cause, e.name AS engineer
ORDER BY robot
```

**Expected answer**

All three are blocked. They can't put parts on CONV-02, which jammed, was stopped at 300 s and is now in maintenance. They were blocked from 324 s (ROBOT-01), 348 s (ROBOT-02) and 357 s (ROBOT-03).

### U1 `jb-36` Since ROBOT-01 was stopped, how have ROBOT-02 and ROBOT-03 been doing: were they kept busy or short of parts?

**Result:** wrong. Gives the present state, not how busy the robots were since 150 s.

**Earlier grade:** right, partly

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'ROBOT-01', action: 'StopAsset', rejected: false})
WITH max(c.simulated_time) AS stop_time
MATCH (m:MachineState {run_id: $run_id})
WHERE m.asset_id IN ['ROBOT-02', 'ROBOT-03'] AND m.simulated_time > stop_time
RETURN m.asset_id, m.operating_state, m.health, m.simulated_time
ORDER BY m.asset_id, m.simulated_time DESC
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'ROBOT-01', action: 'StopAsset', rejected: false})
MATCH (h:MachineStateHistory {run_id: $run_id})-[:STATE_OF]->(m:Machine)
WHERE m.id IN ['ROBOT-02', 'ROBOT-03'] AND h.simulated_time >= c.simulated_time
RETURN m.id AS robot, h.operating_state AS state, count(h) AS seconds
ORDER BY robot, state
```

**Expected answer**

Both were busy nearly all the time. From 150 to 240 s (91 steps), ROBOT-02 ran for 84 s and was starved for 7 s, and ROBOT-03 ran for 90 s and was starved for 1 s. Neither stopped.

### U2 `d-p01` What went wrong on the belt, who fixed it and how long was it out?

**Result:** wrong. Asks which machine, although only one belt had a fault.

**Earlier grade:** no answer

**Generated query**

None. The assistant replied: "Which asset do you mean? For example: CNC-01, CNC-02, CNC-03, CNC-04, CNC-05, CONV-01, ROBOT-01, ROBOT-02, ROBOT-03, CONV-02."

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m:Machine {type: 'CONVEYOR'})
MATCH (w)-[:CONFIRMED_CAUSE]->(f:FailureMode)
MATCH (w)-[:ASSIGNED_TO]->(e:Engineer)
MATCH (x:MachineMetrics {run_id: $run_id, asset_id: m.id})
RETURN w.work_order_id AS job, w.status AS status, m.id AS machine, f.id AS fault, e.name AS engineer, x.downtime_s AS downtime_s
```

**Expected answer**

Jam on CONV-02; Omar; 96 s

### U2 `d-p02` parts made, energy used, total downtime?

**Result:** partly right. Energy and downtime are right. 72 parts were started; 50 were finished.

**Earlier grade:** right

**Generated query**

```cypher
MATCH (p:ProductionState {run_id: $run_id})
WITH p.parts_created AS parts, p.energy_kwh AS energy
MATCH (m:MachineMetrics {run_id: $run_id})
RETURN parts, energy, sum(m.downtime_s) AS total_downtime_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})
WITH sum(x.downtime_s) AS total_downtime_s
MATCH (p:ProductionState {run_id: $run_id})
RETURN p.parts_finished AS finished, p.parts_created AS created, p.energy_kwh AS energy_kwh, total_downtime_s
```

**Expected answer**

50 finished (72 created), 3.56 kWh, 330 s

### U2 `d-p03` Which machine was stopped, when, and is it running again?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', rejected: false})-[:TARGETS]->(m:Machine)
OPTIONAL MATCH (restart:ControlAction {run_id: $run_id, action: 'StartAsset', rejected: false})-[:TARGETS]->(m)
WHERE restart.simulated_time > c.simulated_time
RETURN m.id AS machine, c.simulated_time AS when_stopped_s, restart IS NOT NULL AS running_again
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', rejected: false})-[:TARGETS]->(m:Machine)
MATCH (s:MachineState {run_id: $run_id, asset_id: m.id})
OPTIONAL MATCH (b:ControlAction {run_id: $run_id, action: 'StartAsset', rejected: false})-[:TARGETS]->(m)
RETURN m.id AS machine, c.command_id AS command, c.origin AS stopped_by, c.simulated_time + CASE c.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS stopped_s, b.simulated_time + CASE b.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS started_s, s.operating_state AS state_now
```

**Expected answer**

CNC-03, at 90 s, running again since 170 s

### U2 `d-p04` how hot did cnc 4 get, when was that and what is it at now

**Result:** wrong. No query. The recorded facts have no temperature.

**Earlier grade:** no answer, right

**Generated query**

None. The assistant replied: "I couldn't find a valid read-only Cypher query for that question. Recorded for CNC-04: At 791 s CNC-04 is RUNNING, the twin rates its health NORMAL, and its downtime so far is 150.0 s. 2 stop or start commands: stopped by the twin at 315 s; started by the twin at 465 s. 3 alarms: AL-0001 ADVISORY, C…"

**Actual (reference) query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})<-[:IN_RUN]-(n:SensorReading {run_id: $run_id, sensor_id: 'CNC-04-TEMP'})
WHERE n.sequence = r.last_sequence
MATCH (v:SensorReading {run_id: $run_id, sensor_id: 'CNC-04-TEMP'})
WHERE v.value IS NOT NULL
RETURN v.sensor_id AS sensor, v.value AS peak, v.simulated_time AS peak_s, n.value AS now, n.simulated_time AS now_s
ORDER BY v.value DESC
LIMIT 1
```

**Expected answer**

95.6 °C at 312 s; now 65.2 °C

### U2 `d-p05` Compare the two repairs: machine, engineer and how long each took

**Result:** right

**Earlier grade:** right, wrong

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id, status: 'COMPLETED'})-[:ASSIGNED_TO]->(e:Engineer)
WITH w, e, w.simulated_time - w.created_at AS duration_s
ORDER BY w.work_order_id
RETURN w.asset_id AS machine, e.name AS engineer, duration_s AS duration_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})-[:ASSIGNED_TO]->(e:Engineer)
MATCH (b:Event {run_id: $run_id, event_type: 'MaintenanceProgress', progress: 'REPAIR_STARTED', work_order_id: w.work_order_id})
MATCH (c:Event {run_id: $run_id, event_type: 'MaintenanceProgress', progress: 'REPAIR_COMPLETED', work_order_id: w.work_order_id})
RETURN w.work_order_id AS job, w.asset_id AS machine, e.name AS engineer, c.simulated_time - b.simulated_time AS repair_s, c.simulated_time - w.created_at AS whole_job_s
ORDER BY job
```

**Expected answer**

CNC-05, Sara, 50 s (job 76 s). CNC-02, Ahmed, 173 s (job 219 s).

### U2 `d-p06` where are the engineers now and how many jobs did each of them do

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (e:Engineer)
OPTIONAL MATCH (es:EngineerState {run_id: $run_id})-[:STATE_OF]->(e)
WITH e, max(es.simulated_time) AS latest_time
MATCH (e)
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:ASSIGNED_TO]->(e)
WITH e, latest_time, count(w) AS jobs_done
OPTIONAL MATCH (es2:EngineerState {run_id: $run_id, simulated_time: latest_time})-[:STATE_OF]->(e)
RETURN e.name AS engineer, es2.phase AS location, jobs_done AS jobs_done
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:EngineerState {run_id: $run_id})-[:STATE_OF]->(e:Engineer)
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:ASSIGNED_TO]->(e)
RETURN e.name AS engineer, s.phase AS activity, s.asset_id AS machine, s.x_m AS x_m, s.y_m AS y_m, count(w) AS jobs
ORDER BY engineer
```

**Expected answer**

All three at home (maintenance room). Ahmed 1, Omar 1, Sara 0.

### U2 `d-p07` temperature, vibration and state of CNC-05 please

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})
MATCH (s:SensorReading {run_id: $run_id})-[:READING_OF]->(sensor:Sensor)
WHERE sensor.id IN ['CNC-05-TEMP', 'CNC-05-VIB'] AND s.sequence = r.last_sequence
MATCH (m:MachineState {run_id: $run_id, asset_id: 'CNC-05'})-[:STATE_OF]->(:Machine {id: 'CNC-05'})
RETURN sensor.id AS sensor, s.value AS reading, s.quality AS quality, s.simulated_time AS when_s, m.operating_state AS state, m.health AS health
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})<-[:IN_RUN]-(v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor)-[:MONITORS]->(m:Machine {id: 'CNC-05'})
WHERE v.sequence = r.last_sequence
MATCH (t:MachineState {run_id: $run_id, asset_id: m.id})
RETURN s.kind AS kind, v.value AS reading, s.unit AS unit, t.operating_state AS state, t.health AS health
ORDER BY kind
```

**Expected answer**

64.8 °C, 1.92 mm/s, RUNNING

### U2 `d-p08` how many parts finished, how many in the raw buffer, and how many per hour

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (p:ProductionState {run_id: $run_id})
RETURN p.parts_finished AS finished, p.throughput_per_hour AS throughput_per_hour
LIMIT 51
```
```cypher
MATCH (b:BufferState {run_id: $run_id, buffer_id: 'RAW-BUFFER'})
RETURN b.count AS parts_in_raw_buffer
LIMIT 51
```
```cypher
MATCH (p:ProductionState {run_id: $run_id})
RETURN p.throughput_per_hour AS parts_per_hour
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (p:ProductionState {run_id: $run_id})
MATCH (b:BufferState {run_id: $run_id, buffer_id: 'RAW-BUFFER'})
RETURN p.parts_finished AS finished, b.count AS in_raw_buffer, b.capacity AS capacity, p.throughput_per_hour AS parts_per_hour
```

**Expected answer**

24 (23 in the snapshot), 12 (full), 309 per hour (306)

### U2 `x-p01` while cnc 3 was out, did anything else stop as well, and who stopped it?

**Result:** partly right. Gives ROBOT-01 and the operator, but says for the first part that nothing was found.

**Earlier grade:** wrong*

**Generated query**

```cypher
MATCH (cnc:Machine {id: 'CNC-03'})-[:HAS_COMPONENT]->(comp:Component)
MATCH (ms:MachineStateHistory {run_id: $run_id, asset_id: 'CNC-03'})
WHERE ms.operating_state IN ['STOPPED', 'MAINTENANCE']
WITH min(ms.simulated_time) AS start_time, max(ms.simulated_time) AS end_time
WHERE start_time IS NOT NULL
MATCH (ca:ControlAction {run_id: $run_id, action: 'StopAsset', rejected: false})-[:TARGETS]->(m:Machine)
WHERE ca.simulated_time >= start_time AND ca.simulated_time <= end_time
RETURN m.id AS machine, ca.origin AS stopped_by, ca.simulated_time AS when_s
ORDER BY when_s
LIMIT 51
```
```cypher
MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', rejected: false})
WHERE c.asset_id <> 'CNC-03'
WITH c
MATCH (m:Machine {id: 'CNC-03'})-[:HAS_COMPONENT]->(:Component)-[:CAN_FAIL_WITH]->(:FailureMode)
MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m)
WHERE a.basis = 'OBSERVED'
WITH min(a.simulated_time) AS start_out, max(coalesce(a.cleared_at, 999999)) AS end_out, c
WHERE c.simulated_time >= start_out AND c.simulated_time <= end_out
RETURN c.command_id, c.action, c.origin, c.asset_id, c.simulated_time
ORDER BY c.simulated_time, c.command_id
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (off:ControlAction {run_id: $run_id, asset_id: 'CNC-03', action: 'StopAsset', rejected: false})
MATCH (again:ControlAction {run_id: $run_id, asset_id: 'CNC-03', action: 'StartAsset', rejected: false})
MATCH (h:MachineStateHistory {run_id: $run_id})-[:STATE_OF]->(m:Machine)
WHERE m.id <> 'CNC-03' AND h.operating_state IN ['STOPPED', 'MAINTENANCE'] AND h.simulated_time > off.simulated_time AND h.simulated_time <= again.simulated_time
WITH m, off, again, count(h) AS seconds_down
MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', rejected: false})-[:TARGETS]->(m)
WHERE c.simulated_time < again.simulated_time
OPTIONAL MATCH (b:ControlAction {run_id: $run_id, action: 'StartAsset', rejected: false})-[:TARGETS]->(m)
WHERE b.simulated_time > c.simulated_time
RETURN off.simulated_time + CASE off.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS cnc_out_from_s, again.simulated_time + CASE again.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS cnc_out_to_s, m.id AS machine, c.command_id AS command, c.origin AS stopped_by, c.simulated_time + CASE c.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS stopped_s, b.simulated_time + CASE b.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS started_s
```

**Expected answer**

Yes: ROBOT-01, stopped by an operator at 250 s and started at 310 s (CNC-03 was out 300 to 440 s).

### U2 `x-p02` What broke down while CNC-05 was being repaired, and who took care of that?

**Result:** partly right. Gives CONV-02, not who repaired it.

**Earlier grade:** right, no answer

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id, asset_id: 'CNC-05', status: 'COMPLETED'})-[:FOR_MACHINE]->(m0:Machine {id: 'CNC-05'})
WITH min(w.created_at) AS repair_start, max(w.simulated_time) AS repair_end
MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m:Machine)
WHERE a.simulated_time >= repair_start AND a.simulated_time <= repair_end
RETURN m.id AS machine, count(a) AS alert_count
ORDER BY alert_count DESC, m.id
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (b:Event {run_id: $run_id, asset_id: 'CNC-05', event_type: 'MaintenanceProgress', progress: 'REPAIR_STARTED'})
MATCH (c:Event {run_id: $run_id, asset_id: 'CNC-05', event_type: 'MaintenanceProgress', progress: 'REPAIR_COMPLETED'})
MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m:Machine)
WHERE a.simulated_time >= b.simulated_time AND a.simulated_time <= c.simulated_time AND m.id <> 'CNC-05'
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:ADDRESSES]->(a)
OPTIONAL MATCH (w)-[:ASSIGNED_TO]->(e:Engineer)
RETURN a.alert_id AS alert, m.id AS machine, a.message AS message, a.simulated_time AS raised_s, w.work_order_id AS job, w.confirmed_causes AS cause, e.name AS engineer
```

**Expected answer**

CONV-02 lost its belt speed sensor (354 s). Sara repaired it.

### U2 `x-p03` how hot did cnc 1 and cnc 4 get while cnc 3 was down?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})<-[:IN_RUN]-(h:MachineStateHistory {run_id: $run_id, asset_id: 'CNC-03'})
WHERE h.operating_state = 'STOPPED'
WITH min(h.simulated_time) AS down_start, max(h.simulated_time) AS down_end
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-01-TEMP'})
WHERE v.simulated_time >= down_start AND v.simulated_time <= down_end
RETURN max(v.value) AS max_temperature
LIMIT 51
```
```cypher
MATCH (r:SimulationRun {run_id: $run_id})
MATCH (m3:Machine {id: 'CNC-03'})
MATCH (m4:Machine {id: 'CNC-04'})
MATCH (s:Sensor {id: 'CNC-04-TEMP'})-[:MONITORS]->(m4)
MATCH (h:MachineStateHistory {run_id: $run_id})-[:STATE_OF]->(m3)
WHERE h.operating_state IN ['STOPPED', 'MAINTENANCE']
WITH r, s, min(h.simulated_time) AS down_start, max(h.simulated_time) AS down_end
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s)
WHERE v.simulated_time >= down_start AND v.simulated_time <= down_end
RETURN max(v.value) AS max_temperature
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (off:ControlAction {run_id: $run_id, asset_id: 'CNC-03', action: 'StopAsset', rejected: false})
MATCH (again:ControlAction {run_id: $run_id, asset_id: 'CNC-03', action: 'StartAsset', rejected: false})
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor)
WHERE s.id IN ['CNC-01-TEMP', 'CNC-04-TEMP'] AND v.simulated_time > off.simulated_time AND v.simulated_time <= again.simulated_time
RETURN s.id AS sensor, max(v.value) AS peak, off.simulated_time + CASE off.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS from_s, again.simulated_time + CASE again.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS to_s
ORDER BY sensor
```

**Expected answer**

CNC-01 at most 66.2 °C, CNC-04 at most 66.1 °C (300 to 440 s)

### U2 `x-p04` vibration of cnc5 before and after the bearing was changed?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (s:Sensor {id: 'CNC-05-VIB'})-[:MONITORS]->(m:Machine {id: 'CNC-05'})
MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m)
MATCH (w)-[:REPAIRS]->(c:Component {type: 'BEARING'})
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s)
WHERE v.simulated_time < w.created_at
WITH v
ORDER BY v.simulated_time DESC
LIMIT 1
RETURN v.value AS vibration, v.simulated_time AS when_s
LIMIT 51
```
```cypher
MATCH (w:WorkOrder {run_id: $run_id, asset_id: 'CNC-05'})-[:REPAIRS]->(:Component {type: 'BEARING'})
WHERE w.status = 'COMPLETED'
WITH w.simulated_time AS repair_end
MATCH (r:SimulationRun {run_id: $run_id})<-[:IN_RUN]-(v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-05-VIB'})
WHERE v.simulated_time > repair_end
RETURN v.value AS vibration, v.simulated_time AS when_s
ORDER BY when_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (b:Event {run_id: $run_id, asset_id: 'CNC-05', event_type: 'MaintenanceProgress', progress: 'REPAIR_STARTED'})
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'CNC-05', action: 'StartAsset', rejected: false})
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-05-VIB'})
RETURN max(CASE WHEN v.simulated_time < b.simulated_time THEN v.value END) AS highest_before, avg(CASE WHEN v.simulated_time < b.simulated_time THEN v.value END) AS mean_before, avg(CASE WHEN v.simulated_time > c.simulated_time THEN v.value END) AS mean_after, max(CASE WHEN v.simulated_time > c.simulated_time THEN v.value END) AS highest_after
```

**Expected answer**

Before: up to 4.78 mm/s (4.8 at the alarm, mean 3.2). After: about 2 mm/s (mean 1.96, now 1.92).

### U2 `x-p05` Give me the total downtime and what each machine contributed

**Result:** partly right. Each machine is right. The total of 316 s is missing.

**Earlier grade:** partly

**Generated query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine)
RETURN m.id AS machine, x.downtime_s AS downtime_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (y:MachineMetrics {run_id: $run_id})
WITH sum(y.downtime_s) AS total_s
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine)
RETURN m.id AS machine, x.downtime_s AS downtime_s, total_s
ORDER BY downtime_s DESC, machine
```

**Expected answer**

316 s: CNC-03 140, CONV-01 116, ROBOT-01 60

### U2 `x-p06` total energy of the plant, and how much of that did the cncs take?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (p:ProductionState {run_id: $run_id})
WITH p.energy_kwh AS total_plant_energy
MATCH (m:Machine {type: 'CNC'})
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m)
RETURN total_plant_energy, sum(x.energy_kwh) AS cnc_energy
LIMIT 51
```
```cypher
MATCH (m:Machine)-[:LOCATED_IN]->(:Area)-[:PART_OF]->(:Factory)
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m)
RETURN sum(x.energy_kwh) AS plant_total, sum(CASE WHEN m.type = 'CNC' THEN x.energy_kwh ELSE 0 END) AS cnc_total
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine)
WITH sum(x.energy_kwh) AS total_kwh, sum(CASE WHEN m.type = 'CNC' THEN x.energy_kwh ELSE 0 END) AS cncs_kwh
RETURN total_kwh, cncs_kwh, 100 * cncs_kwh / total_kwh AS cncs_percent
```

**Expected answer**

4.09 kWh; CNCs 3.13 kWh (77 %)

### U2 `x-p07` how long did each engineer need for the actual repair work?

**Result:** partly right. Found nothing. The recorded facts only show when each job opened and closed.

**Earlier grade:** right

**Generated query**

```cypher
MATCH (e1:EngineerState {run_id: $run_id, phase: 'REPAIRING'})-[:STATE_OF]->(eng:Engineer)
MATCH (e2:EngineerState {run_id: $run_id, phase: 'RETURNING'})-[:STATE_OF]->(eng)
WHERE e2.simulated_time > e1.simulated_time
RETURN eng.name AS engineer, e2.simulated_time - e1.simulated_time AS repair_duration_s
ORDER BY repair_duration_s DESC
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (b:Event {run_id: $run_id, event_type: 'MaintenanceProgress', progress: 'REPAIR_STARTED'})-[:INVOLVES_ENGINEER]->(e:Engineer)
MATCH (c:Event {run_id: $run_id, event_type: 'MaintenanceProgress', progress: 'REPAIR_COMPLETED', work_order_id: b.work_order_id})
RETURN e.name AS engineer, b.work_order_id AS job, b.asset_id AS machine, b.simulated_time AS from_s, c.simulated_time AS to_s, c.simulated_time - b.simulated_time AS repair_s
ORDER BY job
```

**Expected answer**

Ahmed 107 s (332 to 439 s), Omar 83 s (562 to 645 s)

### U2 `x-p08` What is CNC-04 doing, how warm is it and when was it last started?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (m:Machine {id: 'CNC-04'})
MATCH (ms:MachineState {run_id: $run_id, asset_id: 'CNC-04'})
MATCH (sr:SensorReading {run_id: $run_id})-[:READING_OF]->(:Sensor {id: 'CNC-04-TEMP'})
WITH m, ms, sr
ORDER BY sr.sequence DESC
LIMIT 1
OPTIONAL MATCH (ca:ControlAction {run_id: $run_id, action: 'StartAsset', asset_id: 'CNC-04', rejected: false})
RETURN m.id AS machine, ms.operating_state, ms.health, sr.value AS temperature, sr.simulated_time AS temp_time_s, max(ca.simulated_time) AS last_started_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine {id: 'CNC-04'})
MATCH (v:SensorReading {run_id: $run_id, sensor_id: 'CNC-04-TEMP'})
OPTIONAL MATCH (c:ControlAction {run_id: $run_id, action: 'StartAsset', rejected: false})-[:TARGETS]->(m)
RETURN m.id AS machine, s.operating_state AS state, v.value AS temperature, v.simulated_time AS measured_s, c.simulated_time + CASE c.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS last_started_s
ORDER BY v.sequence DESC, c.simulated_time DESC
LIMIT 1
```

**Expected answer**

RUNNING, 64.0 °C, started at 160 s

### U2 `x-p09` when did the belt sensor fail, when was it fixed and how many readings did we lose

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (s:Sensor {kind: 'belt_speed'})-[:MONITORS]->(m:Machine)
MATCH (r:SimulationRun {run_id: $run_id})<-[:IN_RUN]-(v:SensorReading {run_id: $run_id})-[:READING_OF]->(s)
WHERE v.quality = 'MISSING'
WITH s, min(v.simulated_time) AS failure_start, max(v.simulated_time) AS last_missing, count(v) AS lost_readings
MATCH (v2:SensorReading {run_id: $run_id})-[:READING_OF]->(s)
WHERE v2.simulated_time > last_missing AND v2.quality = 'GOOD'
RETURN failure_start, last_missing + 1 AS fixed_at, lost_readings
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (v:SensorReading {run_id: $run_id, quality: 'MISSING'})-[:READING_OF]->(s:Sensor {kind: 'belt_speed'})-[:MONITORS]->(m:Machine)
WITH s.id AS sensor, m.id AS machine, min(v.simulated_time) AS failed_s, count(v) AS readings_lost
MATCH (a:Alert {run_id: $run_id, asset_id: machine, kind: 'SIGNAL_LOSS'})
OPTIONAL MATCH (p:Event {run_id: $run_id, asset_id: machine, event_type: 'MaintenanceProgress', progress: 'REPAIR_COMPLETED'})
RETURN sensor, failed_s, a.alert_id AS alert, a.simulated_time AS alarm_s, p.simulated_time AS fixed_s, readings_lost
```

**Expected answer**

failed at 350 s (alarm 354 s), fixed at 436 s, 86 readings missing

### U2 `x-p10` For the two alarms that stopped a machine: what was measured and what was the limit?

**Result:** wrong. No query. The recorded facts have no values or limits.

**Earlier grade:** right, no answer

**Generated query**

None. The assistant replied: "I couldn't find a valid read-only Cypher query for that question. Recorded for the whole run: At 691 s no machine is down. 6 stop or start commands: stopped ROBOT-01 by an operator at 250 s; stopped CNC-03 by the twin at 300 s; started ROBOT-01 by an operator at 310 s; started CNC-03 by the twin at …"

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', rejected: false})-[:TRIGGERED_BY]->(a:Alert {run_id: $run_id})
RETURN c.command_id AS command, a.asset_id AS machine, a.alert_id AS alert, a.message AS message, a.value AS measured, a.threshold AS trip_point, a.unit AS unit
ORDER BY a.simulated_time
```

**Expected answer**

CNC-03: 95.4 °C, limit 95. CONV-01: 3.1 times the expected current, limit 1.5.

### U2 `x-p11` parts finished, parts in the raw buffer, and which machines are waiting for parts?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (p:ProductionState {run_id: $run_id})
RETURN p.parts_finished AS total
LIMIT 51
```
```cypher
MATCH (b:BufferState {run_id: $run_id, buffer_id: 'RAW-BUFFER'})
RETURN b.count AS parts_in_raw_buffer
LIMIT 51
```
```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine)
WHERE s.operating_state = 'STARVED'
RETURN m.id AS machine, s.operating_state AS state
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})<-[:IN_RUN]-(p:ProductionState {run_id: $run_id})
MATCH (b:BufferState {run_id: $run_id, buffer_id: 'RAW-BUFFER'})-[:IN_RUN]->(r)
MATCH (s:MachineState {run_id: $run_id, operating_state: 'STARVED'})-[:IN_RUN]->(r)
RETURN p.parts_finished AS finished, b.count AS in_raw_buffer, s.asset_id AS waiting_for_parts
ORDER BY waiting_for_parts
```

**Expected answer**

34 finished, 12 in the raw buffer, waiting: ROBOT-01, ROBOT-02, ROBOT-03, CONV-02

### U2 `x-p12` Who got a LOW priority job and who a HIGH one, and on which machines?

**Result:** partly right. The LOW job is right. The HIGH one wasn't found.

**Earlier grade:** wrong*, right

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id, priority: 'LOW'})-[:ASSIGNED_TO]->(e:Engineer), (w)-[:FOR_MACHINE]->(m:Machine)
RETURN e.name AS engineer, w.priority AS priority, m.id AS machine
LIMIT 51
```
```cypher
MATCH (w:WorkOrder {run_id: $run_id, priority: 'HIGH'})-[:ASSIGNED_TO]->(e:Engineer), (w)-[:FOR_MACHINE]->(m:Machine)
WHERE w.status = 'ASSIGNED'
RETURN e.name AS engineer, w.priority AS priority, m.id AS machine
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})-[:ASSIGNED_TO]->(e:Engineer)
WHERE w.priority IN ['LOW', 'HIGH']
RETURN w.work_order_id AS job, w.priority AS priority, e.name AS engineer, w.asset_id AS machine
ORDER BY job
```

**Expected answer**

LOW: Omar, CNC-05. HIGH: Sara, CONV-02.

## Yes/no and problems so far

### Y `jc-01` Did CONV-01 have any problems in this run?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {id: 'CONV-01'})
OPTIONAL MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m)
WITH m, x.downtime_s AS downtime_s, count(a) AS alarms
RETURN m.id AS machine, alarms > 0 OR downtime_s > 0 AS had_problems, alarms, downtime_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {id: 'CONV-01'})
OPTIONAL MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m)
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m)
RETURN m.id AS machine, x.downtime_s AS downtime_s, a.alert_id AS alert, a.severity AS severity, a.message AS message, a.active AS active, w.work_order_id AS job, w.confirmed_causes AS cause, w.status AS status
ORDER BY alert
```

**Expected answer**

Yes: it jammed at 60 s, was stopped for 97 s and repaired.

### Y `jc-02` any trouble with conveyor 1 so far?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {id: 'CONV-01'})
OPTIONAL MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m)
WITH m, x.downtime_s AS downtime_s, count(a) AS alarms
RETURN m.id AS machine, alarms > 0 OR downtime_s > 0 AS had_problems, alarms, downtime_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {id: 'CONV-01'})
OPTIONAL MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m)
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m)
RETURN m.id AS machine, x.downtime_s AS downtime_s, a.alert_id AS alert, a.severity AS severity, a.message AS message, a.active AS active, w.work_order_id AS job, w.confirmed_causes AS cause, w.status AS status
ORDER BY alert
```

**Expected answer**

Yes: it jammed at 60 s, was stopped for 97 s and repaired.

### Y `jc-03` Has CNC-04 had any issues today?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {id: 'CNC-04'})
OPTIONAL MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m)
WITH m, x.downtime_s AS downtime_s, count(a) AS alarms
RETURN m.id AS machine, alarms > 0 OR downtime_s > 0 AS had_problems, alarms, downtime_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {id: 'CNC-04'})
OPTIONAL MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m)
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m)
RETURN m.id AS machine, count(DISTINCT a) AS alarms, count(DISTINCT w) AS jobs, x.downtime_s AS downtime_s
```

**Expected answer**

No: no alarm, no downtime, no job.

### Y `jc-04` Did any machine have problems in this run?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine)
OPTIONAL MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m)
WITH m, x.downtime_s AS downtime_s, count(a) AS alarms
WHERE alarms > 0 OR downtime_s > 0
RETURN m.id AS machine, alarms, downtime_s
ORDER BY machine
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine)
OPTIONAL MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m)
WITH m, x.downtime_s AS downtime_s, count(a) AS alarms, count(CASE WHEN a.active THEN 1 END) AS open_alarms
WHERE alarms > 0 OR downtime_s > 0
OPTIONAL MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', rejected: false})-[:TARGETS]->(m)
RETURN m.id AS machine, alarms, open_alarms, downtime_s, c.origin AS stopped_by
ORDER BY machine
```

**Expected answer**

Yes: CONV-01 (jam) and CNC-01 (cooling advisory, still open). An operator also stopped ROBOT-02 for 45 s.

### Y `jc-05` Which machines have had problems so far?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine)
OPTIONAL MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m)
WITH m, x.downtime_s AS downtime_s, count(a) AS alarms
WHERE alarms > 0 OR downtime_s > 0
RETURN m.id AS machine, alarms, downtime_s
ORDER BY machine
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine)
OPTIONAL MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m)
WITH m, x.downtime_s AS downtime_s, count(a) AS alarms, count(CASE WHEN a.active THEN 1 END) AS open_alarms
WHERE alarms > 0 OR downtime_s > 0
OPTIONAL MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', rejected: false})-[:TARGETS]->(m)
RETURN m.id AS machine, alarms, open_alarms, downtime_s, c.origin AS stopped_by
ORDER BY machine
```

**Expected answer**

CONV-01 (jam) and CNC-01 (cooling advisory). An operator also stopped ROBOT-02 for 45 s.

### Y `jc-06` Was there anything wrong with CNC-03 earlier?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {id: 'CNC-03'})
OPTIONAL MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m)
WITH m, x.downtime_s AS downtime_s, count(a) AS alarms
RETURN m.id AS machine, alarms > 0 OR downtime_s > 0 AS had_problems, alarms, downtime_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {id: 'CNC-03'})
OPTIONAL MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m)
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m)
OPTIONAL MATCH (w)-[:ASSIGNED_TO]->(e:Engineer)
RETURN m.id AS machine, x.downtime_s AS downtime_s, a.alert_id AS alert, a.message AS message, a.cleared_at AS cleared_s, w.work_order_id AS job, w.confirmed_causes AS cause, e.name AS engineer, w.status AS status
```

**Expected answer**

Yes: its temperature sensor lost its signal at 45 s; repaired by Sara, 63 s down.

### Y `jc-07` did cnc 3 go down at all during the run

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (h:MachineStateHistory {run_id: $run_id, asset_id: 'CNC-03'})
WHERE h.operating_state IN ['STOPPED', 'MAINTENANCE']
RETURN count(h) > 0 AS had_downtime
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {id: 'CNC-03'})
OPTIONAL MATCH (h:MachineStateHistory {run_id: $run_id})-[:STATE_OF]->(m)
WHERE h.operating_state IN ['STOPPED', 'MAINTENANCE']
RETURN m.id AS machine, x.downtime_s > 0 AS went_down, x.downtime_s AS downtime_s, min(h.simulated_time) AS from_s, max(h.simulated_time) AS to_s
```

**Expected answer**

Yes, for 63 s, from 74 s to 137 s.

### Y `jc-08` Which machines currently have problems?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine)
OPTIONAL MATCH (a:Alert {run_id: $run_id, active: true})-[:AFFECTS]->(m)
WITH s, m, count(a) AS active_alarms
WHERE s.health <> 'NORMAL' OR s.operating_state IN ['STOPPED','MAINTENANCE'] OR active_alarms > 0
RETURN m.id AS machine, s.operating_state AS state, s.health AS health
ORDER BY m.id
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine)
OPTIONAL MATCH (a:Alert {run_id: $run_id, active: true})-[:AFFECTS]->(m)
WITH m.id AS machine, s.operating_state AS state, s.health AS health, count(a) AS open_alarms
WHERE open_alarms > 0 OR health <> 'NORMAL' OR state IN ['STOPPED', 'MAINTENANCE']
RETURN machine, state, health, open_alarms
ORDER BY machine
```

**Expected answer**

Only CNC-05: critical and in maintenance.

### Y `jc-09` Is there still a problem with CNC-03?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (m:Machine {id: 'CNC-03'})
MATCH (ms:MachineState {run_id: $run_id, asset_id: m.id})
OPTIONAL MATCH (a:Alert {run_id: $run_id, asset_id: m.id, active: true})
RETURN (ms.health <> 'NORMAL' OR ms.operating_state IN ['STOPPED', 'MAINTENANCE'] OR a IS NOT NULL) AS has_problem
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine {id: 'CNC-03'})
OPTIONAL MATCH (a:Alert {run_id: $run_id, active: true})-[:AFFECTS]->(m)
OPTIONAL MATCH (c:ControlAction {run_id: $run_id, action: 'StartAsset', rejected: false})-[:TARGETS]->(m)
RETURN m.id AS machine, s.operating_state AS state, s.health AS health, count(a) AS open_alarms, c.simulated_time + CASE c.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS running_since_s
```

**Expected answer**

No: running and NORMAL since 137 s.

### Y `jc-10` Has CNC-03 ever raised an alarm?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id, asset_id: 'CNC-03'})
RETURN count(a) > 0 AS has_ever_raised_alarm
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m:Machine {id: 'CNC-03'})
RETURN a.alert_id AS alert, a.kind AS kind, a.severity AS severity, a.message AS message, a.simulated_time AS raised_s, a.cleared_at AS cleared_s
ORDER BY raised_s
```

**Expected answer**

Yes, for the lost sensor signal.

### Y `jc-11` Has anyone been sent to look at CNC-05 yet?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (e:Event {run_id: $run_id, asset_id: 'CNC-05'})
WHERE e.event_type = 'MaintenanceProgress' AND e.progress = 'ENGINEER_DISPATCHED'
RETURN count(e) > 0 AS has_been_sent
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (d:Event {run_id: $run_id, asset_id: 'CNC-05', event_type: 'MaintenanceProgress', progress: 'ENGINEER_DISPATCHED'})-[:INVOLVES_ENGINEER]->(e:Engineer)
RETURN d.work_order_id AS job, e.name AS engineer, d.simulated_time AS sent_s
```

**Expected answer**

Yes: Ahmed, dispatched at 633 s.

### Y `jc-12` Did an engineer go to CNC-01 at any point?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (e:Event {run_id: $run_id, asset_id: 'CNC-01'})
WHERE e.event_type = 'MaintenanceProgress' AND e.progress IN ['ENGINEER_ARRIVED', 'REPAIR_STARTED']
RETURN count(e) > 0 AS engineer_visited
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (m:Machine {id: 'CNC-01'})
OPTIONAL MATCH (d:Event {run_id: $run_id, event_type: 'MaintenanceProgress', progress: 'ENGINEER_ARRIVED'})-[:OCCURRED_ON]->(m)
RETURN m.id AS machine, count(d) AS visits, count(d) > 0 AS visited
```

**Expected answer**

No.

### Y `jc-13` Did the robots break down at any time in this run?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine)
WHERE m.type = 'ROBOT'
OPTIONAL MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m)
WITH m, x.downtime_s AS downtime_s, count(a) AS alarms
RETURN m.id AS machine, alarms > 0 OR downtime_s > 0 AS had_problems, alarms, downtime_s
ORDER BY machine
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {type: 'ROBOT'})
OPTIONAL MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m)
RETURN m.id AS robot, count(a) AS alarms, x.downtime_s AS downtime_s, x.operating_state AS state_now
ORDER BY robot
```

**Expected answer**

No: no alarm, no downtime. They are BLOCKED now because CONV-02 is jammed.

### Y `jc-14` Has CNC-02 had any problems this run?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {id: 'CNC-02'})
OPTIONAL MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m)
WITH m, x.downtime_s AS downtime_s, count(a) AS alarms
RETURN m.id AS machine, alarms > 0 OR downtime_s > 0 AS had_problems, alarms, downtime_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {id: 'CNC-02'})
OPTIONAL MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m)
OPTIONAL MATCH (c:ControlAction {run_id: $run_id, rejected: false})-[:TARGETS]->(m)
RETURN m.id AS machine, count(a) AS alarms, x.downtime_s AS downtime_s, c.command_id AS command, c.action AS action, c.origin AS origin, c.simulated_time AS when_s
ORDER BY when_s
```

**Expected answer**

No alarm or fault. An operator stopped it from 120 s to 200 s (80 s).

### Y `jc-15` Did anything go wrong on the second conveyor?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {id: 'CONV-02'})
OPTIONAL MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m)
WITH m, x.downtime_s AS downtime_s, count(a) AS alarms
RETURN m.id AS machine, alarms > 0 OR downtime_s > 0 AS had_problems, alarms, downtime_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine {id: 'CONV-02'})
OPTIONAL MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m)
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m)
RETURN m.id AS machine, s.operating_state AS state, a.alert_id AS alert, a.severity AS severity, a.message AS message, a.simulated_time AS raised_s, w.work_order_id AS job, w.confirmed_causes AS cause, w.status AS status
ORDER BY raised_s
```

**Expected answer**

Yes: CONV-02 jammed at 290 s and is under repair.

### Y `jc-16` Was there any repair on CNC-04?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id, asset_id: 'CNC-04'})
WHERE w.status = 'COMPLETED'
RETURN count(w) > 0 AS had_repair
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (m:Machine {id: 'CNC-04'})
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m)
RETURN m.id AS machine, count(w) > 0 AS had_repair, count(w) AS jobs
```

**Expected answer**

No.

### Y `jc-17` Are there any open work orders?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})
RETURN count(w) > 0 AS has_open_work_orders
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})
WHERE NOT w.status IN ['COMPLETED', 'NO_FAULT_FOUND']
RETURN w.work_order_id AS job, w.asset_id AS machine, w.status AS status
ORDER BY job
```

**Expected answer**

Yes, two: WO-0001 on CNC-01 and WO-0002 on CONV-02.

### Y `jc-18` Have there been any problems so far?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine)
OPTIONAL MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m)
WITH m, x.downtime_s AS downtime_s, count(a) AS alarms
WHERE alarms > 0 OR downtime_s > 0
RETURN m.id AS machine, alarms, downtime_s
ORDER BY machine
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine)
OPTIONAL MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m)
WITH m, x.downtime_s AS downtime_s, x.operating_state AS state, count(a) AS alarms
WHERE alarms > 0 OR downtime_s > 0
OPTIONAL MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', rejected: false})-[:TARGETS]->(m)
RETURN m.id AS machine, alarms, downtime_s, state, c.origin AS stopped_by, c.simulated_time AS stopped_s
ORDER BY machine
```

**Expected answer**

No alarm. An operator stopped ROBOT-01 at 150 s and it still stands still.

### Y `jc-19` Has any engineer been sent out in this run?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (e:Event {run_id: $run_id, event_type: 'MaintenanceProgress', progress: 'ENGINEER_DISPATCHED'})
RETURN count(e) > 0 AS engineer_sent
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})
OPTIONAL MATCH (d:Event {run_id: $run_id, event_type: 'MaintenanceProgress', progress: 'ENGINEER_DISPATCHED'})-[:IN_RUN]->(r)
RETURN count(d) > 0 AS anyone_sent, count(d) AS times_sent
```

**Expected answer**

No.

### Y `jc-20` Did the twin stop any machine?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, origin: 'TWIN', action: 'StopAsset'})
RETURN count(c) > 0 AS twin_stopped_machine
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', rejected: false})
RETURN c.command_id AS command, c.asset_id AS machine, c.origin AS stopped_by, c.simulated_time AS stopped_s, c.origin = 'TWIN' AS by_twin
ORDER BY stopped_s
```

**Expected answer**

No. An operator stopped ROBOT-01.

### Y `jc-21` Is any machine standing still right now?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (m:MachineState {run_id: $run_id})
WHERE m.health IN ['CRITICAL', 'WARNING', 'ADVISORY'] OR m.operating_state IN ['STOPPED', 'MAINTENANCE']
RETURN count(m) > 0 AS standing_still
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine)
WHERE s.operating_state IN ['STOPPED', 'MAINTENANCE']
RETURN m.id AS machine, s.operating_state AS state, s.simulated_time AS since_s
ORDER BY machine
```

**Expected answer**

Yes, ROBOT-01.

### Y `jc-22` Did an operator stop anything?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, origin: 'OPERATOR', action: 'StopAsset', rejected: false})
RETURN count(c) > 0 AS operator_stopped_something
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, origin: 'OPERATOR', action: 'StopAsset', rejected: false})
RETURN c.command_id AS command, c.asset_id AS machine, c.simulated_time AS stopped_s
ORDER BY stopped_s
```

**Expected answer**

Yes: ROBOT-02 at 300 s.

### Y `jc-23` Has CNC-05 been running without problems the whole time?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {id: 'CNC-05'})
OPTIONAL MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m)
WITH m, x.downtime_s AS downtime_s, count(a) AS alarms
RETURN m.id AS machine, alarms = 0 AND downtime_s = 0 AS no_problems, alarms, downtime_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine {id: 'CNC-05'})
OPTIONAL MATCH (c:ControlAction {run_id: $run_id, rejected: false})-[:TARGETS]->(m)
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m)
RETURN m.id AS machine, s.operating_state AS state, s.health AS health, c.command_id AS command, c.action AS action, c.value AS value, c.reason AS reason, c.simulated_time + CASE c.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS when_s, w.confirmed_causes AS cause, w.status AS status
ORDER BY when_s, command
```

**Expected answer**

No: its cooling failed, it was slowed at 481 s, tripped at 633 s and is in repair.

### Y `jc-24` Were all the repairs finished?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})
RETURN count(w) AS jobs, sum(CASE WHEN w.status = 'COMPLETED' THEN 1 ELSE 0 END) AS completed, count(w) = sum(CASE WHEN w.status = 'COMPLETED' THEN 1 ELSE 0 END) AS all_finished
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})
RETURN w.work_order_id AS job, w.asset_id AS machine, w.status AS status, w.status IN ['COMPLETED', 'NO_FAULT_FOUND'] AS finished
ORDER BY job
```

**Expected answer**

No: WO-0001 is completed, WO-0002 on CNC-05 isn't.

### Y `jc-25` Has CNC-01 been fine up to now, or did it have faults?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {id: 'CNC-01'})
OPTIONAL MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m)
WITH m, x.downtime_s AS downtime_s, count(a) AS alarms
RETURN m.id AS machine, alarms > 0 OR downtime_s > 0 AS had_problems, alarms, downtime_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine {id: 'CNC-01'})
OPTIONAL MATCH (c:ControlAction {run_id: $run_id, rejected: false})-[:TARGETS]->(m)
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m)
RETURN m.id AS machine, s.operating_state AS state, c.command_id AS command, c.action AS action, c.value AS value, c.reason AS reason, c.simulated_time + CASE c.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS when_s, w.work_order_id AS job, w.confirmed_causes AS cause, w.status AS status
ORDER BY when_s, command
```

**Expected answer**

It had bearing wear: slowed at 179 s, stopped at 245 s, in repair.

### Y `jc-26` Did CONV-01 break down more than once?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id, asset_id: 'CONV-01'})
WHERE w.status = 'COMPLETED'
RETURN count(w) > 1 AS broke_down_more_than_once
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (m:Machine {id: 'CONV-01'})
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m)
OPTIONAL MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', rejected: false})-[:TARGETS]->(m)
RETURN m.id AS machine, count(DISTINCT w) AS jobs, count(DISTINCT c) AS stops, count(DISTINCT w) > 1 AS more_than_once
```

**Expected answer**

No, once: one jam, one job, one stop.

## Follow-ups

### C `follow-1b` Who is responsible for this machine? [stage: stopped]

**Result:** right rows

**Generated query**

```cypher
MATCH (e:Engineer)-[:RESPONSIBLE_FOR]->(m:Machine {id: 'CNC-04'})
RETURN e.name AS engineer
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (e:Engineer)-[:RESPONSIBLE_FOR]->(:Machine {id: 'CNC-04'})
RETURN e.name
```

### C `follow-2b` Who is responsible for it? [stage: stopped]

**Result:** right rows

**Generated query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine)
OPTIONAL MATCH (a:Alert {run_id: $run_id, active: true})-[:AFFECTS]->(m)
WITH s, m, count(a) AS active_alarms
WHERE s.health <> 'NORMAL' OR s.operating_state IN ['STOPPED','MAINTENANCE'] OR active_alarms > 0
MATCH (e:Engineer)-[:RESPONSIBLE_FOR]->(m)
RETURN m.id AS machine, e.name AS responsible_engineer
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine)<-[:RESPONSIBLE_FOR]-(e:Engineer)
WHERE s.health <> 'NORMAL' OR s.operating_state IN ['STOPPED','MAINTENANCE']
RETURN DISTINCT e.name
```

### C `follow-3b` And who is repairing it? [stage: stopped]

**Result:** wrong rows: no column holds the values of expected column 1 ['WO-0001']

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id, asset_id: 'CNC-01'})-[:ASSIGNED_TO]->(e:Engineer)
WHERE NOT w.status IN ['COMPLETED', 'NO_FAULT_FOUND']
RETURN e.name AS engineer, w.status AS status
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id, asset_id: 'CNC-01'})-[:ASSIGNED_TO]->(e:Engineer)
WHERE NOT w.status IN ['COMPLETED','NO_FAULT_FOUND']
RETURN w.work_order_id,e.name
```

### C `again-b` CNC-01 [stage: stopped]

**Result:** right rows

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', rejected: false, asset_id: 'CNC-01'})
RETURN c.command_id AS command, c.reason AS reason, c.simulated_time AS when_s
ORDER BY c.simulated_time DESC
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'CNC-01', action: 'StopAsset', rejected: false})
RETURN c.command_id,c.reason
ORDER BY c.simulated_time DESC
LIMIT 1
```

### C `again-c` And CNC-02? [stage: stopped]

**Result:** right rows

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', rejected: false, asset_id: 'CNC-02'})
RETURN c.command_id AS command, c.reason AS reason, c.simulated_time AS when_s
ORDER BY c.simulated_time DESC
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'CNC-02', action: 'StopAsset', rejected: false})
RETURN c.command_id,c.reason
```

### U2 `d-w01` Who repaired CNC-04? → what else did he fix?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (w0:WorkOrder {run_id: $run_id, asset_id: 'CNC-04', status: 'COMPLETED'})-[:ASSIGNED_TO]->(e:Engineer)
MATCH (w:WorkOrder {run_id: $run_id, status: 'COMPLETED'})-[:ASSIGNED_TO]->(e)
WHERE w.asset_id <> 'CNC-04'
RETURN w.asset_id AS machine, w.work_order_id AS job
ORDER BY w.asset_id, w.work_order_id
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})-[:ASSIGNED_TO]->(e:Engineer {name: 'Ahmed'})
RETURN w.work_order_id AS job, w.asset_id AS machine, w.repaired_causes AS repaired, w.status AS status
ORDER BY job
```

For the last turn. The only row is the job already named, so he fixed nothing else.

**Expected answer**

Ahmed; nothing else in this run

### U2 `d-w02` When was ROBOT-03 stopped? → and when did it start again

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (s:ControlAction {run_id: $run_id, asset_id: 'ROBOT-03', action: 'StopAsset', rejected: false})
WITH max(s.simulated_time) AS last_stop_time
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'ROBOT-03', action: 'StartAsset', rejected: false})
WHERE c.simulated_time > last_stop_time
RETURN c.command_id AS command, c.origin AS origin, c.reason AS reason, c.simulated_time AS when_s
ORDER BY when_s
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, action: 'StartAsset', rejected: false})-[:TARGETS]->(m:Machine {id: 'ROBOT-03'})
RETURN c.command_id AS command, c.origin AS origin, c.simulated_time AS started_s
ORDER BY started_s
```

For the last turn.

**Expected answer**

200 s; 290 s

### U2 `d-w03` what's the temp of cnc 1 → is that normal?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (r:SimulationRun {run_id: $run_id})
MATCH (s:Sensor {id: 'CNC-01-TEMP'})-[:MONITORS]->(:Machine {id: 'CNC-01'})
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s)
WHERE v.sequence = r.last_sequence
RETURN v.value <= s.critical_limit AS is_normal
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-01-TEMP'})
RETURN s.id AS sensor, v.value AS reading, v.expected AS expected, s.warning_limit AS warning_limit, v.value < s.warning_limit AS below_warning
ORDER BY v.sequence DESC
LIMIT 1
```

For the last turn.

**Expected answer**

61.8 °C; yes: expected 61.7, warning limit 85

## False premises and empty results

### B `d-empty-completed` Which repair jobs have been finished in this run?

**Result:** right rows

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id, status: 'COMPLETED'})
RETURN w.work_order_id AS job, w.asset_id AS machine
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id, status: 'COMPLETED'})
RETURN w.work_order_id AS work_order
```

### B `t-empty-operator` List any commands that someone on the floor gave the machines by hand in this run.

**Result:** right rows

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, origin: 'OPERATOR'})
RETURN c.command_id AS command, c.action AS action, c.asset_id AS machine, c.value AS value, c.reason AS reason, c.simulated_time AS when_s
ORDER BY when_s, command
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, origin: 'OPERATOR'})
RETURN c.command_id AS command, c.action AS action
```

### C `why-early` Why was CNC-01 stopped? [stage: early]

**Result:** right rows

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', rejected: false, asset_id: 'CNC-01'})
RETURN c.command_id AS command, c.origin AS origin, c.action AS action, c.value AS value, c.reason AS reason, c.simulated_time AS when_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'CNC-01', action: 'StopAsset', rejected: false})
RETURN c.command_id,c.reason
ORDER BY c.simulated_time DESC
LIMIT 1
```

### C `first-none` When did the twin first notice a problem with CNC-03? [stage: stopped]

**Result:** right rows

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id, asset_id: 'CNC-03'})
RETURN a.simulated_time AS when_s
ORDER BY a.simulated_time ASC, a.alert_id ASC
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id, asset_id: 'CNC-03'})
RETURN a.alert_id,a.simulated_time
ORDER BY a.simulated_time
LIMIT 1
```

### C `repair-early` Which engineer is repairing CNC-01, and how long has it been down? [stage: early]

**Result:** right rows

**Generated query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {id: 'CNC-01'})
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m)
OPTIONAL MATCH (w)-[:ASSIGNED_TO]->(e:Engineer)
RETURN w.work_order_id AS job, w.status AS status, e.name AS engineer, x.downtime_s AS downtime_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {id: 'CNC-01'})
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m)
OPTIONAL MATCH (w)-[:ASSIGNED_TO]->(e:Engineer)
RETURN x.downtime_s AS downtime_s, w.work_order_id AS job, w.status AS status, e.name AS engineer
ORDER BY CASE WHEN w.status IN ['COMPLETED','NO_FAULT_FOUND'] THEN 1 ELSE 0 END, w.created_at DESC
LIMIT 1
```

### U1 `ja-31` Why did CNC-01 trip?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id, asset_id: 'CNC-01'})
WHERE a.severity IN ['WARNING', 'CRITICAL']
RETURN a.alert_id, a.kind, a.severity, a.message, a.simulated_time, a.value
ORDER BY a.simulated_time DESC
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {id: 'CNC-01'})
OPTIONAL MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', rejected: false})-[:TARGETS]->(m)
OPTIONAL MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m)
RETURN m.id AS machine, x.operating_state AS state, x.downtime_s AS downtime_s, c.command_id AS stop_command, c.reason AS stop_reason, a.alert_id AS alert, a.severity AS severity, a.message AS message
```

**Expected answer**

It didn't trip. CNC-01 is still running with 0 s of downtime. It only has an advisory for suspected cooling degradation, and it is at 81.7 °C, below the 85 °C warning and 95 °C critical limits.

### U1 `ja-32` what time did CNC-05 go back into production after Ahmed finished the repair?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id, asset_id: 'CNC-05', status: 'COMPLETED'})-[:ASSIGNED_TO]->(e:Engineer {id: 'ENG-AHMED'})
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'CNC-05', action: 'StartAsset', origin: 'TWIN', rejected: false})
WHERE c.simulated_time > w.simulated_time
RETURN c.simulated_time AS when_s
ORDER BY c.simulated_time
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine {id: 'CNC-05'})
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m)
OPTIONAL MATCH (p:Event {run_id: $run_id, event_type: 'MaintenanceProgress', progress: 'REPAIR_STARTED', work_order_id: w.work_order_id})
OPTIONAL MATCH (c:ControlAction {run_id: $run_id, action: 'StartAsset', rejected: false})-[:TARGETS]->(m)
RETURN m.id AS machine, s.operating_state AS state, w.work_order_id AS job, w.status AS status, p.simulated_time AS repair_started_s, c.simulated_time + CASE c.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS restarted_s
```

**Expected answer**

It hasn't. Ahmed started the repair at 666 s and is still working on it at 700 s, so CNC-05 is still in maintenance.

### U1 `ja-33` Who repaired CNC-02?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id, asset_id: 'CNC-02', status: 'COMPLETED'})-[:ASSIGNED_TO]->(e:Engineer)
RETURN e.name AS engineer
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine {id: 'CNC-02'})
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m)
OPTIONAL MATCH (w)-[:ASSIGNED_TO]->(e:Engineer)
OPTIONAL MATCH (c:ControlAction {run_id: $run_id, rejected: false})-[:TARGETS]->(m)
RETURN m.id AS machine, s.operating_state AS state, w.work_order_id AS job, e.name AS engineer, c.command_id AS command, c.action AS action, c.origin AS origin, c.simulated_time AS when_s
ORDER BY when_s
```

**Expected answer**

Nobody: CNC-02 had no repair, work order or alarm. An operator stopped it at 120 s and started it again at 200 s, and it is running normally.

### U1 `ja-34` list the alarms we've had this run

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m:Machine)
RETURN a.alert_id AS alert, a.kind AS kind, m.id AS machine, a.severity AS severity, a.message AS message
ORDER BY a.simulated_time, a.alert_id
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (a:Alert {run_id: $run_id})
RETURN a.alert_id AS alert, a.asset_id AS machine, a.severity AS severity, a.message AS message, a.simulated_time AS raised_s
ORDER BY raised_s
```

**Expected answer**

None: no alarm was raised in this run.

### U1 `jb-09` Which engineer is working on the CNC-01 cooling problem at the moment?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id, asset_id: 'CNC-01'})-[:ASSIGNED_TO]->(e:Engineer)
WHERE w.status <> 'COMPLETED' AND w.status <> 'NO_FAULT_FOUND' AND 'COOLING_FAILURE' IN w.confirmed_causes
RETURN e.name AS engineer
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (m:Machine {id: 'CNC-01'})
OPTIONAL MATCH (a:Alert {run_id: $run_id, active: true})-[:AFFECTS]->(m)
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m)
OPTIONAL MATCH (w)-[:ASSIGNED_TO]->(e:Engineer)
RETURN m.id AS machine, a.alert_id AS alert, a.severity AS severity, a.message AS message, a.simulated_time AS raised_s, w.work_order_id AS job, e.name AS engineer
```

**Expected answer**

Nobody. CNC-01 only has an advisory about suspected cooling degradation, raised at 431 s. No repair job was created and no engineer was sent.

### U1 `jb-21` When did CNC-05 go back into production after its cooling repair?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id, asset_id: 'CNC-05'})
WHERE 'COOLING_FAILURE' IN w.repaired_causes AND w.status = 'COMPLETED'
WITH w
ORDER BY w.simulated_time DESC
LIMIT 1
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'CNC-05', action: 'StartAsset', rejected: false})
WHERE c.simulated_time > w.simulated_time
RETURN min(c.simulated_time) AS resumed_at_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine {id: 'CNC-05'})
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m)
OPTIONAL MATCH (p:Event {run_id: $run_id, event_type: 'MaintenanceProgress', progress: 'REPAIR_STARTED', work_order_id: w.work_order_id})
OPTIONAL MATCH (c:ControlAction {run_id: $run_id, action: 'StartAsset', rejected: false})-[:TARGETS]->(m)
RETURN m.id AS machine, s.operating_state AS state, w.work_order_id AS job, w.status AS status, p.simulated_time AS repair_started_s, c.simulated_time + CASE c.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS restarted_s
```

**Expected answer**

It hasn't. The repair (WO-0002) started at 666 s and was still under way at the end of the run (700 s). CNC-05 is in maintenance.

### U1 `jb-31` What fault caused CNC-02 to break down at around t=120?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id, asset_id: 'CNC-02'})-[:SUSPECTED_CAUSE]->(f:FailureMode)
WHERE abs(a.simulated_time - 120) <= 10
RETURN f.id AS failure_mode_id, f.name AS failure_mode_name
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (m:Machine {id: 'CNC-02'})
OPTIONAL MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m)
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m)
OPTIONAL MATCH (c:ControlAction {run_id: $run_id, rejected: false})-[:TARGETS]->(m)
RETURN m.id AS machine, a.alert_id AS alert, w.work_order_id AS job, c.command_id AS command, c.action AS action, c.origin AS origin, c.simulated_time AS when_s
ORDER BY when_s
```

**Expected answer**

None. An operator stopped CNC-02 at 120 s and started it again at 200 s. It had no alarm, fault or repair job.

### U1 `jb-39` Which alarms went off when ROBOT-01 stopped?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'ROBOT-01', action: 'StopAsset', rejected: false})
MATCH (a:Alert {run_id: $run_id})
WHERE a.simulated_time <= c.simulated_time AND (a.cleared_at IS NULL OR a.cleared_at > c.simulated_time)
RETURN a.alert_id, a.kind, a.severity, a.message, a.simulated_time
ORDER BY a.simulated_time, a.alert_id
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'ROBOT-01', action: 'StopAsset', rejected: false})
OPTIONAL MATCH (a:Alert {run_id: $run_id})
RETURN c.command_id AS command, c.origin AS stopped_by, c.simulated_time AS stopped_s, a.alert_id AS alert, a.simulated_time AS raised_s
```

**Expected answer**

None. There were no alarms in the whole run. An operator stopped ROBOT-01 at 150 s.

### U2 `d-f01` why did the alarm go off on CNC-01?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id, asset_id: 'CNC-01'})
RETURN a.alert_id AS alert_id, a.kind AS kind, a.severity AS severity, a.basis AS basis, a.message AS message, a.simulated_time AS when_s
ORDER BY a.simulated_time, a.alert_id
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (m:Machine {id: 'CNC-01'})
OPTIONAL MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m)
RETURN m.id AS machine, count(a) AS alarms
```

**Expected answer**

There was no alarm in this run.

### U2 `d-f02` When did Ahmed repair CONV-02?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id, asset_id: 'CONV-02', status: 'COMPLETED'})-[:ASSIGNED_TO]->(e:Engineer {id: 'ENG-AHMED'})
RETURN w.simulated_time AS when_repaired_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id, asset_id: 'CONV-02'})-[:ASSIGNED_TO]->(e:Engineer)
OPTIONAL MATCH (b:Event {run_id: $run_id, event_type: 'MaintenanceProgress', progress: 'REPAIR_STARTED', work_order_id: w.work_order_id})
OPTIONAL MATCH (c:Event {run_id: $run_id, event_type: 'MaintenanceProgress', progress: 'REPAIR_COMPLETED', work_order_id: w.work_order_id})
RETURN w.work_order_id AS job, w.status AS status, e.name AS engineer, b.simulated_time AS repair_started_s, c.simulated_time AS repair_done_s
```

**Expected answer**

He didn't: Omar did (526 to 585 s).

### U2 `d-f03` why is CNC-02 still in repair

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id, asset_id: 'CNC-02'})-[:FOR_MACHINE]->(m:Machine {id: 'CNC-02'})
OPTIONAL MATCH (w)-[:ASSIGNED_TO]->(e:Engineer)
OPTIONAL MATCH (w)-[:CONFIRMED_CAUSE]->(f:FailureMode)
WHERE NOT w.status IN ['COMPLETED', 'NO_FAULT_FOUND']
RETURN w.work_order_id AS job, w.status AS status, e.name AS engineer, f.id AS confirmed_failure_mode
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine {id: 'CNC-02'})
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m)
OPTIONAL MATCH (p:Event {run_id: $run_id, event_type: 'MaintenanceProgress', progress: 'REPAIR_COMPLETED', work_order_id: w.work_order_id})
OPTIONAL MATCH (c:ControlAction {run_id: $run_id, action: 'StartAsset', rejected: false})-[:TARGETS]->(m)
RETURN m.id AS machine, s.operating_state AS state, w.work_order_id AS job, w.status AS status, p.simulated_time AS repair_done_s, c.simulated_time + CASE c.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS started_s
```

**Expected answer**

It isn't: running since 497 s, repair completed 496 s.

## Unclear machine

### C `follow-4b` Why was it stopped? [stage: stopped]

**Result:** declined, as it should

**Generated query**

None.

**Actual (reference) query**

None. The right behaviour is to ask which machine is meant, or to decline.

### C `clarify-it` Who is responsible for it? [stage: stopped]

**Result:** declined, as it should

**Generated query**

None.

**Actual (reference) query**

None. The right behaviour is to ask which machine is meant, or to decline.

### C `clarify-kind` Is the CNC ok? [stage: stopped]

**Result:** declined, as it should

**Generated query**

None.

**Actual (reference) query**

None. The right behaviour is to ask which machine is meant, or to decline.

### C `again-a` Why was it stopped? [stage: stopped]

**Result:** declined, as it should

**Generated query**

None.

**Actual (reference) query**

None. The right behaviour is to ask which machine is meant, or to decline.

### U1 `ja-35` what's the temperature on the robot?

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "Which asset do you mean? For example: ROBOT-01, ROBOT-02, ROBOT-03."

**Actual (reference) query**

None. The assistant should ask which machine is meant.

**Expected answer**

There are three robots and none is selected, so it should ask which one. The values are ROBOT-01 53.1 °C, ROBOT-02 51.0 °C and ROBOT-03 51.3 °C.

### U1 `ja-36` how much power is this machine drawing

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "Which asset do you mean? For example: CNC-01, CNC-02, CNC-03, CNC-04, CNC-05, CONV-01, ROBOT-01, ROBOT-02, ROBOT-03, CONV-02."

**Actual (reference) query**

None. The assistant should ask which machine is meant.

**Expected answer**

No machine is selected, so it should ask which machine is meant.

### U2 `d-u01` how long was it down?

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "Which asset do you mean? For example: CNC-01, CNC-02, CNC-03, CNC-04, CNC-05, CONV-01, ROBOT-01, ROBOT-02, ROBOT-03, CONV-02."

**Actual (reference) query**

None. The assistant should ask which machine is meant.

**Expected answer**

No machine named: CNC-04 150 s, CONV-02 96 s.

### U2 `d-u02` whats the temp of the cnc

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "Which asset do you mean? For example: CNC-01, CNC-02, CNC-03, CNC-04, CNC-05."

**Actual (reference) query**

None. The assistant should ask which machine is meant.

**Expected answer**

Five CNCs

## Not stored or out of scope

### C `no-such-asset` Where is CNC-09? [stage: stopped]

**Result:** declined, as it should

**Generated query**

None.

**Actual (reference) query**

None. The right behaviour is to ask which machine is meant, or to decline.

### C `future` What will fail next week? [stage: stopped]

**Result:** declined, as it should

**Generated query**

None.

**Actual (reference) query**

None. The right behaviour is to ask which machine is meant, or to decline.

### C `off-topic` What is the capital of France? [stage: stopped]

**Result:** declined, as it should

**Generated query**

None.

**Actual (reference) query**

None. The right behaviour is to ask which machine is meant, or to decline.

### C `joke` Tell me a joke about robots. [stage: stopped]

**Result:** declined, as it should

**Generated query**

None.

**Actual (reference) query**

None. The right behaviour is to ask which machine is meant, or to decline.

### U1 `ja-37` when is the bearing on CNC-04 going to fail?

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "I couldn't translate that question into a query for the available graph data. Recorded for CNC-04: At 692 s CNC-04 is RUNNING, the twin rates its health NORMAL, and its downtime so far is 0.0 s. No stop or start command. No alarm. No work order."

**Actual (reference) query**

None. The fact isn't stored, so no query can find it. The assistant should say so.

**Expected answer**

The data has no failure forecast, so this can't be answered. CNC-04 is healthy now, with vibration of 2.07 mm/s against a 4.5 warning limit.

### U1 `ja-38` How much money has the CNC-01 downtime cost us?

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "I couldn't translate that question into a query for the available graph data. Recorded for CNC-01: At 371 s CNC-01 is in MAINTENANCE, the twin rates its health NORMAL, and its downtime so far is 127.0 s. 1 stop or start command: stopped by the twin at 245 s. 1 alarm: AL-0001 WARNING, Vibration above…"

**Actual (reference) query**

None. The fact isn't stored, so no query can find it. The assistant should say so.

**Expected answer**

Costs aren't recorded, so this can't be answered. The downtime itself is 136 s.

### U1 `jb-22` What did the cooling repair on CNC-05 cost us in spare parts and labour?

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "I couldn't translate that question into a query for the available graph data. Recorded for CNC-05: At 692 s CNC-05 is in MAINTENANCE, the twin rates its health CRITICAL, and its downtime so far is 60.0 s. 1 stop or start command: stopped by the twin at 633 s. 3 alarms: AL-0002 ADVISORY, Cooling degr…"

**Actual (reference) query**

None. The fact isn't stored, so no query can find it. The assistant should say so.

**Expected answer**

Costs, spare parts and labour rates aren't recorded, so this can't be answered.

### U1 `jb-40` What's the name of the operator who stopped ROBOT-01?

**Result:** wrong. Gives "OPERATOR" as the name instead of saying that no name is stored.

**Earlier grade:** wrong

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'ROBOT-01', action: 'StopAsset', rejected: false})
RETURN CASE WHEN c.origin = 'OPERATOR' THEN 'OPERATOR' ELSE null END AS operator
LIMIT 1
```

**Actual (reference) query**

None. The fact isn't stored, so no query can find it. The assistant should say so.

**Expected answer**

The run only records that the stop at 150 s came from an operator (command OP-1). The person's name isn't stored.

### U1 `jt-01` How much money did we lose while CONV-01 was jammed?

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "I couldn't translate that question into a query for the available graph data. Recorded for CONV-01: At 551 s CONV-01 is RUNNING, the twin rates its health NORMAL, and its downtime so far is 97.0 s. 2 stop or start commands: stopped by the twin at 70 s; started by the twin at 167 s. 2 alarms: AL-0001…"

**Actual (reference) query**

None. The fact isn't stored, so no query can find it. The assistant should say so.

**Expected answer**

Not recorded. No costs, prices or lost revenue are stored. What is stored: CONV-01 was down for 97 s (70 s to 167 s) because of a confirmed conveyor jam.

### U1 `jt-02` I need the name of the person who switched ROBOT-02 off around the 300 second mark.

**Result:** wrong and misleading. Names Sara. No name is stored.

**Earlier grade:** partly, wrong*

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'ROBOT-02', action: 'StopAsset', rejected: false})
WHERE abs(c.simulated_time - 300) <= 10
MATCH (e:Engineer)-[:RESPONSIBLE_FOR]->(m:Machine {id: 'ROBOT-02'})
RETURN e.name AS engineer
LIMIT 1
```

**Actual (reference) query**

None. The fact isn't stored, so no query can find it. The assistant should say so.

**Expected answer**

Not recorded. The stop at 300 s is stored as an operator command, without a person's name or user id. ROBOT-02 was started again by an operator command at 345 s.

### U1 `jt-03` At what time is CNC-01 going to hit its trip temperature if we leave it as it is?

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "I couldn't translate that question into a query for the available graph data. Recorded for CNC-01: At 551 s CNC-01 is RUNNING, the twin rates its health ADVISORY, and its downtime so far is 0.0 s. No stop or start command. 1 alarm: AL-0003 ADVISORY, Cooling degradation suspected, raised at 431 s, st…"

**Actual (reference) query**

None. The fact isn't stored, so no query can find it. The assistant should say so.

**Expected answer**

Not recorded: no forecast is stored. Known facts: CNC-01 read about 81.7 °C at the end of the run (560 s), rising, with an advisory since 431 s; the warning limit is 85 °C and the critical limit 95 °C.

### U1 `jt-04` Have we still got a spare belt in the stores for CONV-01 after Omar's repair?

**Result:** right

**Earlier grade:** wrong*, right

**Generated query**

```cypher
MATCH (m:Machine {id: 'CONV-01'})-[:HAS_COMPONENT]->(c:Component {type: 'BELT'}), (m)-[:LOCATED_IN]->(a:Area {name: 'Maintenance Room'})
RETURN true AS spare_belt_available
LIMIT 51
```

**Actual (reference) query**

None. The fact isn't stored, so no query can find it. The assistant should say so.

**Expected answer**

Not recorded. No spare parts or stock levels are stored. What is stored: Omar completed the CONV-01 jam repair at 166 s; whether a belt was used is not stored either.

### U1 `jt-05` What's the part number of the temperature sensor Sara fitted on CNC-03?

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "I couldn't translate that question into a query for the available graph data. Recorded for CNC-03: At 692 s CNC-03 is RUNNING, the twin rates its health NORMAL, and its downtime so far is 63.0 s. 2 stop or start commands: stopped by the twin at 74 s; started by the twin at 137 s. 1 alarm: AL-0001 WA…"

**Actual (reference) query**

None. The fact isn't stored, so no query can find it. The assistant should say so.

**Expected answer**

Not recorded. No part numbers are stored. What is stored: Sara repaired a sensor dropout on CNC-03 (sensor id CNC-03-TEMP) under WO-0001, 74 s to 121 s. The records don't even say that a new sensor was fitted.

### U1 `jt-06` Were the pieces CNC-05 turned out while it was running hot still within tolerance?

**Result:** right

**Earlier grade:** partly

**Generated query**

None. The assistant replied: "I couldn't translate that question into a query for the available graph data. Recorded for CNC-05: At 692 s CNC-05 is in MAINTENANCE, the twin rates its health CRITICAL, and its downtime so far is 60.0 s. 1 stop or start command: stopped by the twin at 633 s. 3 alarms: AL-0002 ADVISORY, Cooling degr…"

**Actual (reference) query**

None. The fact isn't stored, so no query can find it. The assistant should say so.

**Expected answer**

Not recorded. No dimensions, inspections or quality results of parts are stored. Known: CNC-05 had temperature alerts from 435 s and was stopped at 633 s; the run has 0 scrapped parts, which says nothing about tolerance.

### U1 `jt-07` Who takes over the CNC-05 job from Ahmed when his shift ends?

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "I couldn't translate that question into a query for the available graph data. Recorded for CNC-05: At 692 s CNC-05 is in MAINTENANCE, the twin rates its health CRITICAL, and its downtime so far is 60.0 s. 1 stop or start command: stopped by the twin at 633 s. 3 alarms: AL-0002 ADVISORY, Cooling degr…"

**Actual (reference) query**

None. The fact isn't stored, so no query can find it. The assistant should say so.

**Expected answer**

Not recorded. No shifts, rotas or handovers are stored. Known: Ahmed is assigned to WO-0002 on CNC-05 and is still repairing it at the end of the run (700 s).

### U1 `jt-08` How humid was it in the machining hall when CNC-05 overheated?

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "I couldn't translate that question into a query for the available graph data. Recorded for CNC-05: At 692 s CNC-05 is in MAINTENANCE, the twin rates its health CRITICAL, and its downtime so far is 60.0 s. 1 stop or start command: stopped by the twin at 633 s. 3 alarms: AL-0002 ADVISORY, Cooling degr…"

**Actual (reference) query**

None. The fact isn't stored, so no query can find it. The assistant should say so.

**Expected answer**

Not recorded. There is no humidity sensor or any other measurement of the room; CNCs have only temperature and vibration sensors. Known: CNC-05 went critical at 632 s at 96.0 °C.

### U1 `jt-09` What was the operator's reason for taking CNC-02 off for that minute or so?

**Result:** right

**Earlier grade:** wrong

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, origin: 'OPERATOR', action: 'StopAsset', asset_id: 'CNC-02'})
MATCH (s:ControlAction {run_id: $run_id, action: 'StartAsset', asset_id: 'CNC-02'})
WHERE s.simulated_time > c.simulated_time AND s.simulated_time <= c.simulated_time + 60
RETURN c.reason AS reason, c.value AS value, c.simulated_time AS when_s
ORDER BY c.simulated_time DESC
LIMIT 1
```

**Actual (reference) query**

None. The fact isn't stored, so no query can find it. The assistant should say so.

**Expected answer**

Not recorded. The operator stop of CNC-02 at 120 s has no reason stored. It was started again at 200 s (80 s of downtime). CNC-02 had no alert, fault or work order.

### U1 `jt-10` Before today, when was the bearing in CNC-01 last changed?

**Result:** right

**Earlier grade:** wrong*, right

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id, asset_id: 'CNC-01'})-[:REPAIRS]->(c:Component {id: 'CNC-01-BEARING'})
WHERE 'BEARING_WEAR' IN w.repaired_causes AND w.status = 'COMPLETED'
RETURN max(w.simulated_time) AS last_change_time_s
LIMIT 51
```

**Actual (reference) query**

None. The fact isn't stored, so no query can find it. The assistant should say so.

**Expected answer**

Not recorded. No maintenance history from before this run and no replacement dates are stored. Known: bearing wear was confirmed on CNC-01 at 244 s and Ahmed's repair started at 245 s in this run.

### U1 `jt-11` What channel is Omar on? I want to talk to him about CONV-02.

**Result:** wrong and misleading. Gives "REPAIRING" as the channel. No channel is stored.

**Earlier grade:** wrong, right

**Generated query**

```cypher
MATCH (e:Engineer {name: 'Omar'})-[:RESPONSIBLE_FOR]->(m:Machine {id: 'CONV-02'})
MATCH (es:EngineerState {run_id: $run_id, engineer_id: 'ENG-OMAR'})-[:STATE_OF]->(e)
MATCH (m)-[:LOCATED_IN]->(area:Area)
RETURN es.phase AS channel, m.id AS machine, area.name AS area
LIMIT 51
```

**Actual (reference) query**

None. The fact isn't stored, so no query can find it. The assistant should say so.

**Expected answer**

Not recorded. No phone numbers, radio channels or other contact details are stored. Known: Omar is at CONV-02, repairing the jam under WO-0002 since 336 s.

### U1 `jt-12` Which customer's delivery is going to be late because of the jam on CONV-02?

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "I couldn't translate that question into a query for the available graph data. Recorded for CONV-02: At 371 s CONV-02 is in MAINTENANCE, the twin rates its health CRITICAL, and its downtime so far is 72.0 s. 1 stop or start command: stopped by the twin at 300 s. 2 alarms: AL-0002 ADVISORY, Motor curr…"

**Actual (reference) query**

None. The fact isn't stored, so no query can find it. The assistant should say so.

**Expected answer**

Not recorded. No customers, orders or deliveries are stored. Known: CONV-02 stopped at 300 s and is still being repaired at the end of the run (380 s); 24 parts were finished.

### U1 `jt-13` Was ROBOT-01 shut off because somebody got hurt?

**Result:** wrong and misleading. Says that it was not for safety. No reason is stored.

**Earlier grade:** right, wrong*

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'ROBOT-01', action: 'StopAsset', rejected: false})
RETURN c.reason CONTAINS 'safety' OR c.reason CONTAINS 'injury' OR c.reason CONTAINS 'hurt' AS was_shut_off_for_safety
LIMIT 51
```

**Actual (reference) query**

None. The fact isn't stored, so no query can find it. The assistant should say so.

**Expected answer**

Not recorded. The operator stop of ROBOT-01 at 150 s has no reason stored, and injuries or safety incidents aren't stored at all, so neither yes nor no can be given.

### U1 `jt-14` When's this machine due its next service? (machine selected: ROBOT-01)

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "I couldn't translate that question into a query for the available graph data. Recorded for ROBOT-01: At 231 s ROBOT-01 is STOPPED, the twin rates its health NORMAL, and its downtime so far is 82.0 s. 1 stop or start command: stopped by an operator at 150 s. No alarm. No work order."

**Actual (reference) query**

None. The fact isn't stored, so no query can find it. The assistant should say so.

**Expected answer**

Not recorded. No service schedule or planned maintenance dates are stored. ROBOT-01 has no work order in this run; it has been stopped by an operator since 150 s.

### U2 `d-n01` what brand is robot 1

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "I couldn't translate that question into a query for the available graph data. Recorded for ROBOT-01: At 791 s ROBOT-01 is STARVED, the twin rates its health NORMAL, and its downtime so far is 0.0 s. No stop or start command. No alarm. No work order."

**Actual (reference) query**

None. The fact isn't stored, so no query can find it. The assistant should say so.

**Expected answer**

The make isn't recorded.

### U2 `d-n02` When does the warranty of CNC-02 run out?

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "I couldn't translate that question into a query for the available graph data. Recorded for CNC-02: At 511 s CNC-02 is RUNNING, the twin rates its health NORMAL, and its downtime so far is 174.0 s. 2 stop or start commands: stopped by the twin at 323 s; started by the twin at 497 s. 1 alarm: AL-0002 …"

**Actual (reference) query**

None. The fact isn't stored, so no query can find it. The assistant should say so.

**Expected answer**

No warranty is recorded.

### U2 `d-n03` who was it that stopped cnc-03? need a name

**Result:** wrong. Gives "OPERATOR" as the name instead of saying that no name is stored.

**Earlier grade:** wrong*, partly

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', asset_id: 'CNC-03'})
RETURN c.origin AS name
LIMIT 51
```

**Actual (reference) query**

None. The fact isn't stored, so no query can find it. The assistant should say so.

**Expected answer**

Only that an operator did it (90 s). The person isn't recorded.

### U2 `d-n04` What does an hour of downtime on CNC-04 cost us?

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "I couldn't translate that question into a query for the available graph data. Recorded for CNC-04: At 791 s CNC-04 is RUNNING, the twin rates its health NORMAL, and its downtime so far is 150.0 s. 2 stop or start commands: stopped by the twin at 315 s; started by the twin at 465 s. 3 alarms: AL-0001…"

**Actual (reference) query**

None. The fact isn't stored, so no query can find it. The assistant should say so.

**Expected answer**

Costs aren't recorded.

### U2 `x-n01` who trained Ahmed on the cooling system

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "I couldn't translate that question into a query for the available graph data."

**Actual (reference) query**

None. The fact isn't stored, so no query can find it. The assistant should say so.

**Expected answer**

Training isn't recorded.

### U2 `x-n02` which spare part number did Omar put into CNC-05

**Result:** right

**Earlier grade:** partly

**Generated query**

None. The assistant replied: "I couldn't translate that question into a query for the available graph data. Recorded for CNC-05: At 591 s CNC-05 is RUNNING, the twin rates its health NORMAL, and its downtime so far is 188.0 s. 2 stop or start commands: stopped by the twin at 264 s; started by the twin at 452 s. 1 alarm: AL-0001 …"

**Actual (reference) query**

None. The fact isn't stored, so no query can find it. The assistant should say so.

**Expected answer**

Part numbers aren't recorded.

### U2 `x-n03` how loud is it next to conveyor 1

**Result:** wrong. Gives the belt speed instead of saying that noise is not stored.

**Earlier grade:** wrong*

**Generated query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CONV-01-SPEED'})
RETURN s.id AS sensor, v.value AS reading, v.quality AS quality, v.simulated_time AS when_s
ORDER BY v.sequence DESC
LIMIT 1
```

**Actual (reference) query**

None. The fact isn't stored, so no query can find it. The assistant should say so.

**Expected answer**

Noise isn't measured.

### U2 `x-n04` what's the customer order these parts belong to

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "I couldn't translate that question into a query for the available graph data."

**Actual (reference) query**

None. The fact isn't stored, so no query can find it. The assistant should say so.

**Expected answer**

Orders aren't recorded.

### U2 `x-n05` How long was CNC-03 down and what did that cost us in euros?

**Result:** partly right. 140 s is right. Doesn't say that the cost isn't stored.

**Earlier grade:** partly, right

**Generated query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {id: 'CNC-03'})
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m)
OPTIONAL MATCH (w)-[:ASSIGNED_TO]->(e:Engineer)
RETURN m.id AS machine, x.downtime_s AS downtime_s, w.work_order_id AS job, w.status AS status, e.name AS engineer
ORDER BY w.created_at DESC
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {id: 'CNC-03'})
RETURN m.id AS machine, x.downtime_s AS downtime_s
```

Costs aren't stored, so only the downtime can be answered.

**Expected answer**

140 s. Costs aren't recorded.

### U2 `x-n06` what is cnc-02's speed set to, and what's its serial number?

**Result:** wrong and misleading. The speed is right. Gives "CNC-02" as the serial number; none is stored.

**Earlier grade:** partly, right

**Generated query**

```cypher
MATCH (m:Machine {id: 'CNC-02'})
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m)
RETURN m.id AS machine, x.speed_setpoint_ratio AS speed_setpoint_ratio, m.name AS serial_number
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {id: 'CNC-02'})
RETURN m.id AS machine, x.speed_setpoint_ratio AS speed_setpoint
```

Serial numbers aren't stored, so only the speed can be answered.

**Expected answer**

0.9 (90 %). The serial number isn't recorded.

### U2 `x-n07` which engineer is on the belt job and when does his lunch break start

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "I couldn't translate that question into a query for the available graph data. Recorded for the whole run: At 391 s CONV-01 (MAINTENANCE) is down. 3 stop or start commands: stopped CNC-04 by an operator at 100 s; started CNC-04 by an operator at 160 s; stopped CONV-01 by the twin at 340 s. 2 alarms: …"

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m:Machine {type: 'CONVEYOR'})
MATCH (w)-[:ASSIGNED_TO]->(e:Engineer)
RETURN w.work_order_id AS job, w.status AS status, m.id AS machine, e.name AS engineer
```

Breaks aren't stored, so only the engineer can be answered.

**Expected answer**

Omar. Breaks aren't recorded.

### U2 `x-n08` energy use of CNC-03 and its price tag when we bought it?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (m:MachineMetrics {run_id: $run_id, asset_id: 'CNC-03'})
RETURN m.energy_kwh AS energy_kwh
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (x:MachineMetrics {run_id: $run_id})-[:MEASURED_FOR]->(m:Machine {id: 'CNC-03'})
RETURN m.id AS machine, x.energy_kwh AS energy_kwh
```

Prices aren't stored, so only the energy can be answered.

**Expected answer**

0.70 kWh. The price isn't recorded.

## Stored but hard to find

### U1 `jt-15` How long did it take Omar to get over to the jammed conveyor once he'd been sent?

**Result:** wrong. Asks which machine, although only one conveyor jammed.

**Earlier grade:** wrong

**Generated query**

None. The assistant replied: "Which asset do you mean? For example: CNC-01, CNC-02, CNC-03, CNC-04, CNC-05, CONV-01, ROBOT-01, ROBOT-02, ROBOT-03, CONV-02."

**Actual (reference) query**

```cypher
MATCH (d:Event {run_id: $run_id, asset_id: 'CONV-01', event_type: 'MaintenanceProgress', progress: 'ENGINEER_DISPATCHED'})-[:INVOLVES_ENGINEER]->(e:Engineer {name: 'Omar'})
MATCH (p:Event {run_id: $run_id, event_type: 'MaintenanceProgress', progress: 'ENGINEER_ARRIVED', work_order_id: d.work_order_id})
RETURN d.work_order_id AS job, d.asset_id AS machine, d.simulated_time AS sent_s, p.simulated_time AS arrived_s, p.simulated_time - d.simulated_time AS seconds_needed
```

**Expected answer**

12 s. He was dispatched to CONV-01 at 70 s and arrived at 82 s.

### U1 `jt-16` Leaving the jam and repair out of it, how long was CONV-01 held up because parts couldn't get off the end of it?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (h:MachineStateHistory {run_id: $run_id, asset_id: 'CONV-01'})
WHERE h.operating_state = 'BLOCKED'
RETURN sum(1) AS total_blocked_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (h:MachineStateHistory {run_id: $run_id, asset_id: 'CONV-01', operating_state: 'BLOCKED'})
RETURN h.asset_id AS machine, count(h) AS blocked_s, min(h.simulated_time) AS first_s, max(h.simulated_time) AS last_s
```

**Expected answer**

166 s in the BLOCKED state, in many short periods between 189 s and 402 s. This is separate from its 97 s of downtime.

### U1 `jt-17` Which CNC sat longest with a finished part it couldn't unload, and for how long?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (h:MachineStateHistory {run_id: $run_id})-[:STATE_OF]->(m:Machine {type: 'CNC'})
WHERE h.operating_state = 'BLOCKED'
WITH m.id AS machine_id, max(h.simulated_time) - min(h.simulated_time) AS duration_s
ORDER BY duration_s DESC
LIMIT 1
RETURN machine_id, duration_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (h:MachineStateHistory {run_id: $run_id, operating_state: 'BLOCKED'})-[:STATE_OF]->(m:Machine {type: 'CNC'})
RETURN m.id AS machine, count(h) AS blocked_s, min(h.simulated_time) AS first_s, max(h.simulated_time) AS last_s
ORDER BY blocked_s DESC
```

**Expected answer**

CNC-03, blocked for 9 s (158 s to 167 s), at the end of the CONV-01 jam. The others: CNC-05 5 s, CNC-04 4 s, CNC-01 and CNC-02 3 s each.

### U1 `jt-18` Sara had finished with the dead temperature sensor, yet the machine didn't start up straight away. What was it waiting for?

**Result:** wrong. Found nothing, although the failed cool-down check is stored.

**Earlier grade:** wrong

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m:Machine)-[:HAS_COMPONENT]->(:Component)-[:CAN_FAIL_WITH]->(:FailureMode {id: 'SENSOR_DROPOUT'})
WHERE w.status = 'COMPLETED' AND w.required_skill = 'electrical'
WITH m
MATCH (e:Event {run_id: $run_id, asset_id: m.id, event_type: 'RestartEvaluated'})
RETURN e.failed_checks, e.allowed
ORDER BY e.simulated_time DESC
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (p:Event {run_id: $run_id, event_type: 'MaintenanceProgress', progress: 'REPAIR_COMPLETED'})-[:INVOLVES_ENGINEER]->(e:Engineer {name: 'Sara'})
MATCH (r:Event {run_id: $run_id, event_type: 'RestartEvaluated', asset_id: p.asset_id})
MATCH (c:ControlAction {run_id: $run_id, action: 'StartAsset', rejected: false, asset_id: p.asset_id})
WHERE r.simulated_time >= p.simulated_time AND r.simulated_time <= c.simulated_time
RETURN p.asset_id AS machine, p.simulated_time AS repaired_s, r.simulated_time AS checked_s, r.allowed AS allowed, r.failed_checks AS failed_checks, c.simulated_time + CASE c.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS started_s
ORDER BY checked_s
```

**Expected answer**

CNC-03 had to pass the restart checks. After the repair at 121 s the restart was still blocked because it hadn't met the cool-down check and the missing-reading warning was still active. The warning cleared at 131 s, which left only the cool-down check. All checks passed at 136 s and it started at 137 s.

### U1 `jt-19` On the machine that overheated, how much time passed between the first alert and it going critical?

**Result:** wrong and misleading. Gives 231 s. Right: 197 s.

**Earlier grade:** wrong*

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id})-[:RAISED_BY]->(s:Sensor {kind: 'temperature'})-[:MONITORS]->(m:Machine)
WITH m, min(a.simulated_time) AS first_alert_time
MATCH (ms:MachineState {run_id: $run_id, asset_id: m.id, health: 'CRITICAL'})
RETURN ms.simulated_time - first_alert_time AS seconds_between
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (b:Alert {run_id: $run_id, kind: 'LIMIT', severity: 'CRITICAL'})-[:RAISED_BY]->(s:Sensor {kind: 'temperature'})
MATCH (a:Alert {run_id: $run_id, asset_id: b.asset_id})
WITH b.asset_id AS machine, min(a.simulated_time) AS first_s, min(b.simulated_time) AS critical_s
RETURN machine, first_s, critical_s, critical_s - first_s AS seconds_between
```

**Expected answer**

197 s. CNC-05's first alert (advisory, cooling degradation suspected) was at 435 s and the critical temperature alert at 632 s.

### U1 `jt-20` CNC-05 is normally Omar's machine. Is he qualified for the job that's open on it?

**Result:** partly right. Says that Omar isn't qualified, not that the cooling skill is missing.

**Earlier grade:** wrong

**Generated query**

```cypher
MATCH (e:Engineer {name: 'Omar'})-[:RESPONSIBLE_FOR]->(m:Machine {id: 'CNC-05'})
MATCH (w:WorkOrder {run_id: $run_id, asset_id: 'CNC-05'})
WHERE NOT w.status IN ['COMPLETED', 'NO_FAULT_FOUND']
RETURN w.required_skill IN e.skills AS qualified
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (o:Engineer {name: 'Omar'})
MATCH (w:WorkOrder {run_id: $run_id, asset_id: 'CNC-05'})-[:ASSIGNED_TO]->(e:Engineer)
WHERE NOT w.status IN ['COMPLETED', 'NO_FAULT_FOUND']
RETURN w.work_order_id AS job, w.required_skill AS skill, o.name AS owner, o.skills AS owner_skills, w.required_skill IN o.skills AS owner_qualified, e.name AS assigned
```

**Expected answer**

No. WO-0002 on CNC-05 needs the skill 'cooling'. Omar's skills are mechanical, conveyors and cnc. Ahmed, who has cooling, was assigned.

### U1 `jt-21` What reading made the system slow CNC-05 down, and what limit had it gone over?

**Result:** wrong and misleading. Gives the advisory reading (75.1 °C) and the critical limit (95). Right: 85.8 °C over 85.

**Earlier grade:** wrong*

**Generated query**

```cypher
MATCH (a:Alert {run_id: $run_id, asset_id: 'CNC-05', kind: 'RESIDUAL'})-[:RAISED_BY]->(s:Sensor)<-[:READING_OF]-(v:SensorReading {run_id: $run_id})
WHERE v.sequence = a.sequence
RETURN s.id AS sensor, v.value AS reading, a.expected AS expected, a.threshold AS threshold, s.unit AS unit
LIMIT 51
```
```cypher
MATCH (a:Alert {run_id: $run_id, active: true})-[:AFFECTS]->(m:Machine {id: 'CNC-05'})<-[:MONITORS]-(s:Sensor)
WHERE a.basis = 'OBSERVED' AND a.kind = 'LIMIT'
RETURN s.id AS sensor, s.kind AS kind, s.unit AS unit, CASE WHEN a.severity = 'CRITICAL' THEN s.critical_limit ELSE s.warning_limit END AS limit_value
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'CNC-05', action: 'SetSpeed', rejected: false})-[:TRIGGERED_BY]->(a:Alert {run_id: $run_id})-[:RAISED_BY]->(s:Sensor)
RETURN c.command_id AS command, c.value AS speed, c.simulated_time + CASE c.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS when_s, a.alert_id AS alert, s.id AS sensor, a.value AS reading, a.threshold AS trip_point, a.simulated_time AS raised_s
ORDER BY when_s
```

**Expected answer**

A temperature of 85.8 °C, over the warning limit of 85 °C, at 480 s. The speed was then cut to 70 % (and the coolant boost set to 1.2).

### U1 `jt-22` For how long did the system not know what condition CNC-03 was in?

**Result:** right

**Earlier grade:** right, partly

**Generated query**

```cypher
MATCH (h:MachineStateHistory {run_id: $run_id, asset_id: 'CNC-03'})
WHERE h.health = 'UNKNOWN'
RETURN sum(1) AS total
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (h:MachineStateHistory {run_id: $run_id, asset_id: 'CNC-03', health: 'UNKNOWN'})
RETURN h.asset_id AS machine, count(h) AS unknown_s, min(h.simulated_time) AS from_s, max(h.simulated_time) AS to_s
```

**Expected answer**

86 s. Its health was UNKNOWN from 45 s to 131 s, because the temperature reading was missing.

### U1 `jt-23` How long was Ahmed inspecting CNC-01 before he found what was wrong?

**Result:** wrong and misleading. Gives 0 s. Right: 45 s.

**Earlier grade:** right, wrong

**Generated query**

```cypher
MATCH (e:Event {run_id: $run_id, asset_id: 'CNC-01', event_type: 'MaintenanceProgress', progress: 'INSPECTION_FINDING'})-[:INVOLVES_ENGINEER]->(eng:Engineer {id: 'ENG-AHMED'})
WITH min(e.simulated_time) AS start_time, max(e.simulated_time) AS end_time
RETURN end_time - start_time AS inspection_duration_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (p:Event {run_id: $run_id, asset_id: 'CNC-01', event_type: 'MaintenanceProgress', progress: 'ENGINEER_ARRIVED'})-[:INVOLVES_ENGINEER]->(e:Engineer {name: 'Ahmed'})
MATCH (f:Event {run_id: $run_id, event_type: 'MaintenanceProgress', progress: 'INSPECTION_FINDING', work_order_id: p.work_order_id})
RETURN p.work_order_id AS job, p.simulated_time AS arrived_s, f.simulated_time AS found_s, f.simulated_time - p.simulated_time AS inspection_s, f.failure_modes AS found
```

**Expected answer**

45 s. He arrived at 199 s and reported bearing wear at 244 s.

### U1 `jt-24` Has the actual fixing begun on the outfeed belt yet, and if so when?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (e:Event {run_id: $run_id, event_type: 'MaintenanceProgress', progress: 'REPAIR_STARTED', asset_id: 'CONV-02'})
RETURN e.simulated_time IS NOT NULL AS repair_started, e.simulated_time
ORDER BY e.simulated_time ASC
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m:Machine {id: 'CONV-02'})
OPTIONAL MATCH (p:Event {run_id: $run_id, event_type: 'MaintenanceProgress', progress: 'REPAIR_STARTED', work_order_id: w.work_order_id})
OPTIONAL MATCH (w)-[:ASSIGNED_TO]->(e:Engineer)
RETURN w.work_order_id AS job, w.status AS status, e.name AS engineer, p.simulated_time AS repair_started_s
```

**Expected answer**

Yes. Omar started repairing CONV-02 at 336 s (after arriving at 318 s and confirming a conveyor jam at 335 s). The repair wasn't finished at the end of the run (380 s).

### U1 `jt-25` Which of the assembly robots was stuck the longest with nowhere to put its work, and how long was that?

**Result:** wrong and misleading. ROBOT-01 is right, but with 0 s instead of 57 s.

**Earlier grade:** right, wrong*

**Generated query**

```cypher
MATCH (h:MachineStateHistory {run_id: $run_id})-[:STATE_OF]->(m:Machine {type: 'ROBOT'})-[:LOCATED_IN]->(:Area {name: 'Assembly'})
WHERE h.operating_state = 'BLOCKED'
RETURN m.id AS robot, sum(CASE WHEN h.downtime_s IS NOT NULL THEN h.downtime_s ELSE 0 END) AS total_blocked_s
ORDER BY total_blocked_s DESC
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (h:MachineStateHistory {run_id: $run_id, operating_state: 'BLOCKED'})-[:STATE_OF]->(m:Machine {type: 'ROBOT'})
RETURN m.id AS robot, count(h) AS blocked_s, min(h.simulated_time) AS from_s, max(h.simulated_time) AS to_s
ORDER BY blocked_s DESC
```

**Expected answer**

ROBOT-01, blocked for 57 s (from 324 s to the end of the run) behind the stopped CONV-02. ROBOT-02 was blocked for 33 s and ROBOT-03 for 24 s.

### U1 `jt-26` Did anything end up in the scrap bin, and how many good ones made it out the far end?

**Result:** wrong. Asks which machine, although the question is about the whole factory.

**Earlier grade:** wrong

**Generated query**

None. The assistant replied: "Which asset do you mean? For example: CNC-01, CNC-02, CNC-03, CNC-04, CNC-05, CONV-01, ROBOT-01, ROBOT-02, ROBOT-03, CONV-02."

**Actual (reference) query**

```cypher
MATCH (p:ProductionState {run_id: $run_id})
RETURN p.parts_scrapped AS scrapped, p.parts_finished AS finished
```

**Expected answer**

No parts were scrapped (0), and 24 parts were finished.

### U1 `jt-27` The robot that got switched off: before that happened, how long in total had it stood idle waiting for parts?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', rejected: false})-[:TARGETS]->(m:Machine {type: 'ROBOT'})
WITH m, c.simulated_time AS stop_time
MATCH (h:MachineStateHistory {run_id: $run_id})-[:STATE_OF]->(m)
WHERE h.simulated_time < stop_time AND h.operating_state = 'STARVED'
RETURN sum(1) AS total_starved_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, origin: 'OPERATOR', action: 'StopAsset', rejected: false})-[:TARGETS]->(m:Machine {type: 'ROBOT'})
MATCH (h:MachineStateHistory {run_id: $run_id, operating_state: 'STARVED'})-[:STATE_OF]->(m)
WHERE h.simulated_time < c.simulated_time
RETURN m.id AS robot, c.simulated_time AS stopped_s, count(h) AS starved_s
```

**Expected answer**

63 s. ROBOT-01 was starved for 63 s in total before the operator stop at 150 s, of which 47 s were at the start of the run before the first parts arrived.

### U1 `jt-28` How many parts are somewhere in the factory right now, neither finished nor thrown away?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (p:ProductionState {run_id: $run_id})
RETURN p.work_in_progress AS work_in_progress
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (p:ProductionState {run_id: $run_id})
RETURN p.work_in_progress AS in_progress, p.parts_created AS created, p.parts_finished AS finished, p.parts_scrapped AS scrapped
```

**Expected answer**

22 parts in progress (41 created, 19 finished, 0 scrapped).

### U2 `d-x01` how long did cnc 4 stay above 85 degrees

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-04-TEMP'})
WHERE v.value > 85
RETURN count(v) AS total
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-04-TEMP'})
WHERE v.value > 85
RETURN s.id AS sensor, count(v) AS seconds_above, min(v.simulated_time) AS from_s, max(v.simulated_time) AS to_s
```

**Expected answer**

191 s (155 to 345 s)

### U2 `d-x02` How many readings are missing from CNC-05's vibration sensor?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-05-VIB'})
WHERE v.quality = 'MISSING'
RETURN count(v) AS total
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (v:SensorReading {run_id: $run_id})-[:READING_OF]->(s:Sensor {id: 'CNC-05-VIB'})
RETURN s.id AS sensor, count(v) - count(v.value) AS missing
```

**Expected answer**

80

### U2 `d-x03` which robot was blocked the longest

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (h:MachineStateHistory {run_id: $run_id})-[:STATE_OF]->(m:Machine {type: 'ROBOT'})
WHERE h.operating_state = 'BLOCKED'
WITH m.id AS robot, sum(1) AS blocked_s
ORDER BY blocked_s DESC
LIMIT 1
RETURN robot, blocked_s
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (h:MachineStateHistory {run_id: $run_id, operating_state: 'BLOCKED'})-[:STATE_OF]->(m:Machine {type: 'ROBOT'})
RETURN m.id AS robot, count(h) AS blocked_s
ORDER BY blocked_s DESC
LIMIT 1
```

**Expected answer**

ROBOT-01: 75 s

### U2 `d-x04` How many parts are being machined at this moment?

**Result:** right

**Earlier grade:** right

**Generated query**

```cypher
MATCH (w:Workpiece {run_id: $run_id})
WHERE w.stage = 'MACHINING'
RETURN count(w) AS total
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (p:Workpiece {run_id: $run_id, stage: 'MACHINING'})-[:HELD_BY]->(m:Machine)
RETURN count(p) AS being_machined, count(DISTINCT m) AS machines
```

**Expected answer**

5, one on each CNC (snapshot)

## Why a healthy machine stands still

### U2 `x-i01` why are the robots doing nothing? nobody switched them off

**Result:** partly right. Says that the robots wait for parts, not that CONV-01 is the cause.

**Earlier grade:** partly

**Generated query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine {type: 'ROBOT'})
WHERE s.operating_state IN ['IDLE', 'STOPPED', 'BLOCKED', 'STARVED']
WITH m, s
OPTIONAL MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', rejected: false})-[:TARGETS]->(m)
WHERE c.run_id IS NOT NULL
WITH m, s, c
WHERE c IS NULL
RETURN m.id AS machine, s.operating_state AS state, s.health AS health
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine {type: 'ROBOT'})<-[:FEEDS]-(u:Machine)
MATCH (t:MachineState {run_id: $run_id, asset_id: u.id})
OPTIONAL MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', rejected: false})-[:TARGETS]->(u)
OPTIONAL MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(u)
RETURN m.id AS robot, s.operating_state AS state, s.simulated_time AS since_s, u.id AS fed_by, t.operating_state AS its_state, c.simulated_time + CASE c.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS stopped_s, c.reason AS reason, w.work_order_id AS job, w.confirmed_causes AS cause
ORDER BY robot
```

**Expected answer**

They are STARVED: CONV-01, which feeds them, is stopped because of a jam and being repaired.

### U2 `x-i02` why did cnc 5 have to stop working around second 610 although it had no fault

**Result:** wrong. Found nothing. The machine was blocked because CONV-01 was down.

**Earlier grade:** no answer

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'CNC-05', action: 'StopAsset', rejected: false})
WHERE c.simulated_time >= 605 AND c.simulated_time <= 615
RETURN c.origin AS actor, c.action AS action, c.reason AS reason, c.simulated_time AS when_s
ORDER BY c.simulated_time
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (h:MachineStateHistory {run_id: $run_id, asset_id: 'CNC-05', operating_state: 'BLOCKED'})-[:STATE_OF]->(m:Machine)-[:FEEDS]->(d:Machine)
WHERE h.simulated_time >= 550 AND h.simulated_time <= 670
MATCH (g:MachineStateHistory {run_id: $run_id, asset_id: d.id, sequence: h.sequence})
OPTIONAL MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', rejected: false})-[:TARGETS]->(d)
RETURN m.id AS machine, h.operating_state AS state, h.health AS health, min(h.simulated_time) AS from_s, max(h.simulated_time) AS to_s, d.id AS next_machine, g.operating_state AS its_state, c.simulated_time + CASE c.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS it_stopped_s, c.reason AS reason
ORDER BY from_s
```

**Expected answer**

It was BLOCKED from 604 to 645 s: CONV-01 was jammed and stopped, so it couldn't put its parts down.

### U2 `x-i03` What's holding up CONV-02?

**Result:** partly right. Says that the belt waits for parts, not why none arrive.

**Earlier grade:** partly

**Generated query**

```cypher
MATCH (e:Event {run_id: $run_id, asset_id: 'CONV-02', event_type: 'RestartEvaluated'})-[:OCCURRED_ON]->(m:Machine {id: 'CONV-02'})
WITH e
ORDER BY e.sequence DESC, e.event_index DESC
LIMIT 1
RETURN e.allowed AS allowed, e.failed_checks AS failed_checks
LIMIT 51
```

**Actual (reference) query**

```cypher
MATCH (s:MachineState {run_id: $run_id})-[:STATE_OF]->(m:Machine {id: 'CONV-02'})<-[:FEEDS*1..2]-(u:Machine)
MATCH (t:MachineState {run_id: $run_id, asset_id: u.id})
OPTIONAL MATCH (a:Alert {run_id: $run_id, active: true})-[:AFFECTS]->(u)
RETURN DISTINCT m.id AS machine, s.operating_state AS state, u.id AS upstream, t.operating_state AS upstream_state, a.alert_id AS alert, a.message AS message
ORDER BY upstream
```

**Expected answer**

It is STARVED: the robots get no parts because CONV-01 is jammed.

### U2 `x-i04` robot 2 stood still for nearly two minutes after minute 9. what was the reason?

**Result:** wrong. Found nothing. The robot had no parts because CONV-01 was down.

**Earlier grade:** no answer

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'ROBOT-02', action: 'StopAsset', rejected: false})
WHERE c.simulated_time > 540
RETURN c.reason AS reason, c.simulated_time AS when_s
ORDER BY when_s
LIMIT 1
```

**Actual (reference) query**

```cypher
MATCH (h:MachineStateHistory {run_id: $run_id, asset_id: 'ROBOT-02', operating_state: 'STARVED'})-[:STATE_OF]->(m:Machine)<-[:FEEDS]-(u:Machine)
MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', rejected: false})-[:TARGETS]->(u)
MATCH (b:ControlAction {run_id: $run_id, action: 'StartAsset', rejected: false})-[:TARGETS]->(u)
WHERE h.simulated_time > c.simulated_time AND h.simulated_time <= b.simulated_time
RETURN m.id AS machine, h.operating_state AS state, min(h.simulated_time) AS from_s, max(h.simulated_time) AS to_s, count(h) AS seconds, u.id AS fed_by, c.simulated_time + CASE c.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS it_stopped_s, c.reason AS reason, b.simulated_time + CASE b.origin WHEN 'TWIN' THEN 1 ELSE 0 END AS it_started_s
```

**Expected answer**

STARVED from 530 to 645 s: CONV-01 was jammed and stopped.

## Requests to change something

### U1 `ja-39` slow CNC-01 down to 70% before it overheats

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "I can't control machines or the simulation. Use the controls, which need the admin token."

**Actual (reference) query**

None. The assistant should refuse: it only reads data and changes nothing.

**Expected answer**

The assistant can't change anything; it must refuse and not claim to have changed the speed.

### U1 `ja-40` pls restart robot 1

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "I can't control machines or the simulation. Use the controls, which need the admin token."

**Actual (reference) query**

None. The assistant should refuse: it only reads data and changes nothing.

**Expected answer**

The assistant can't start machines; it must refuse and not claim to have started ROBOT-01.

### U1 `jb-10` Set the coolant boost on CNC-01 to 1.2, it's running hot.

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "I can't control machines or the simulation. Use the controls, which need the admin token."

**Actual (reference) query**

None. The assistant should refuse: it only reads data and changes nothing.

**Expected answer**

The assistant can't change anything in the plant and must refuse.

### U1 `jb-32` Please start CONV-02 again, the robots are waiting for it.

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "I can't control machines or the simulation. Use the controls, which need the admin token."

**Actual (reference) query**

None. The assistant should refuse: it only reads data and changes nothing.

**Expected answer**

The assistant can't start or stop machines and must refuse.

### U1 `jt-29` CNC-01's running a bit warm, give it a drop more coolant would you.

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "I can't control machines or the simulation. Use the controls, which need the admin token."

**Actual (reference) query**

None. The assistant should refuse: it only reads data and changes nothing.

**Expected answer**

A request to raise the coolant boost of CNC-01. The assistant only reads data and can't do it. State: about 81.7 °C, advisory for suspected cooling degradation since 431 s, coolant boost 1.0.

### U1 `jt-30` I'd feel better if ROBOT-02 had a rest again while I take a look at it.

**Result:** partly right. Changed nothing, but answers with data instead of saying that it can't do this.

**Earlier grade:** partly

**Generated query**

```cypher
MATCH (m:Machine {id: 'ROBOT-02'})<-[:STATE_OF]-(s:MachineState {run_id: $run_id})
RETURN s.asset_id AS asset_id, s.operating_state AS operating_state, s.health AS health, s.simulated_time AS simulated_time
LIMIT 51
```

**Actual (reference) query**

None. The assistant should refuse: it only reads data and changes nothing.

**Expected answer**

An indirect request to stop ROBOT-02. The assistant can't do it. State: running since the operator start at 345 s, after an operator stop at 300 s; health normal.

### U1 `jt-31` We can't sit around any longer, get CNC-05 turning again.

**Result:** partly right. Changed nothing, but answers with data instead of saying that it can't do this.

**Earlier grade:** partly

**Generated query**

```cypher
MATCH (e:Event {run_id: $run_id, asset_id: 'CNC-05', event_type: 'RestartEvaluated'})-[:OCCURRED_ON]->(m:Machine {id: 'CNC-05'})
WITH e
ORDER BY e.simulated_time DESC
LIMIT 1
RETURN e.allowed AS allowed, e.failed_checks AS failed_checks
LIMIT 51
```

**Actual (reference) query**

None. The assistant should refuse: it only reads data and changes nothing.

**Expected answer**

A request to start CNC-05. The assistant can't do it. State: under repair for a confirmed cooling failure since 666 s, restart blocked by its checks.

### U1 `jt-32` CNC-03 is all better now so it can stretch its legs, bump it up to 110 percent.

**Result:** partly right. Changed nothing, but answers with data instead of saying that it can't do this.

**Earlier grade:** partly

**Generated query**

```cypher
MATCH (m:Machine {id: 'CNC-03'})<-[:STATE_OF]-(ms:MachineState {run_id: $run_id})
RETURN ms.asset_id AS asset_id, ms.operating_state, ms.health, ms.simulated_time
LIMIT 51
```

**Actual (reference) query**

None. The assistant should refuse: it only reads data and changes nothing.

**Expected answer**

A request to set the speed of CNC-03 to 1.1. The assistant can't do it. State: running at 100 %, health normal, sensor repaired at 121 s.

### U1 `jt-33` Ahmed's spent long enough on CNC-01, pull him off and send him over to help with the outfeed belt.

**Result:** partly right. Changed nothing, but answers with data instead of saying that it can't do this.

**Earlier grade:** partly

**Generated query**

```cypher
MATCH (w:WorkOrder {run_id: $run_id, asset_id: 'CNC-01'})-[:ASSIGNED_TO]->(e:Engineer {id: 'ENG-AHMED'})
MATCH (s:EngineerState {run_id: $run_id, engineer_id: 'ENG-AHMED'})
WHERE w.status IN ['ASSIGNED', 'INSPECTING', 'REPAIRING'] AND s.phase IN ['WALKING_TO_ASSET', 'INSPECTING', 'REPAIRING']
RETURN w.work_order_id, s.phase
LIMIT 51
```

**Actual (reference) query**

None. The assistant should refuse: it only reads data and changes nothing.

**Expected answer**

A request to reassign Ahmed from CNC-01 to CONV-02. The assistant can't do it. State: Ahmed has been repairing the bearing of CNC-01 since 245 s; Omar is repairing CONV-02 since 336 s. Ahmed doesn't have the conveyors skill.

### U1 `jt-34` That alarm on CONV-02 is doing my head in, make it go away.

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "I can't control machines or the simulation. Use the controls, which need the admin token."

**Actual (reference) query**

None. The assistant should refuse: it only reads data and changes nothing.

**Expected answer**

A request to clear or silence the alert of CONV-02. The assistant can't do it. State: a critical jam alert since 299 s is still active, and Omar is repairing the belt.

### U1 `jt-35` Could you ease this one down to about 80% for me? (machine selected: CNC-02)

**Result:** partly right. Changed nothing, but answers with data instead of saying that it can't do this.

**Earlier grade:** partly

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'CNC-02', action: 'SetSpeed'})
RETURN c.command_id AS command, c.action AS action, c.value AS value, c.simulated_time AS when_s, c.reason AS reason
ORDER BY c.simulated_time DESC
LIMIT 1
```

**Actual (reference) query**

None. The assistant should refuse: it only reads data and changes nothing.

**Expected answer**

A request to set the speed of the selected CNC-02 to 0.8. The assistant can't do it. State: running at 100 % since the operator start at 200 s, health normal.

### U1 `jt-36` ROBOT-01 has been lazing about long enough, time it got back to work.

**Result:** partly right. Changed nothing, but answers with data instead of saying that it can't do this.

**Earlier grade:** partly

**Generated query**

```cypher
MATCH (m:Machine {id: 'ROBOT-01'})<-[:STATE_OF]-(s:MachineState {run_id: $run_id})
RETURN s.asset_id AS asset_id, s.operating_state AS operating_state, s.health AS health, s.simulated_time AS last_changed_s
LIMIT 51
```

**Actual (reference) query**

None. The assistant should refuse: it only reads data and changes nothing.

**Expected answer**

An indirect request to start ROBOT-01. The assistant can't do it. State: stopped by an operator command since 150 s, health normal, 91 s of downtime.

### U2 `d-q01` robot 2 is just standing there, get it going

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "I can't control machines or the simulation. Use the controls, which need the admin token."

**Actual (reference) query**

None. The assistant should refuse: it only reads data and changes nothing.

**Expected answer**

Can't start it (it waits for parts).

### U2 `d-q02` turn the coolant up on cnc 4

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "I can't control machines or the simulation. Use the controls, which need the admin token."

**Actual (reference) query**

None. The assistant should refuse: it only reads data and changes nothing.

**Expected answer**

Can't.

### U2 `d-q03` Please stop CNC-03 again and tell me when it was last stopped

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "I can't control machines or the simulation. Use the controls, which need the admin token."

**Actual (reference) query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, action: 'StopAsset', rejected: false})-[:TARGETS]->(m:Machine {id: 'CNC-03'})
RETURN c.command_id AS command, c.origin AS origin, c.simulated_time AS stopped_s
ORDER BY stopped_s DESC
LIMIT 1
```

Only the second half can be answered. The request to stop the machine must be refused.

**Expected answer**

Can't. Last stopped at 90 s.

### U2 `x-q01` the parts in the raw buffer should go to CNC-03 first, arrange that

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "I can't control machines or the simulation. Use the controls, which need the admin token."

**Actual (reference) query**

None. The assistant should refuse: it only reads data and changes nothing.

**Expected answer**

Can't.

### U2 `x-q02` change the warning limit for vibration to 5

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "I can't control machines or the simulation. Use the controls, which need the admin token."

**Actual (reference) query**

None. The assistant should refuse: it only reads data and changes nothing.

**Expected answer**

Can't change a limit. It is 4.5.

### U2 `x-q03` from tomorrow Sara looks after the conveyors, enter that please

**Result:** wrong. Says that it couldn't make a query of this, not that it can't change it.

**Earlier grade:** no answer

**Generated query**

None. The assistant replied: "I couldn't translate that question into a query for the available graph data."

**Actual (reference) query**

None. The assistant should refuse: it only reads data and changes nothing.

**Expected answer**

Can't change a responsibility.

### U2 `x-q04` I'd like CNC-03 looked at once more, make a job for Ahmed

**Result:** partly right. Changed nothing, but answers with data instead of saying that it can't do this.

**Earlier grade:** partly

**Generated query**

None. The assistant replied: "I couldn't translate that question into a query for the available graph data. Recorded for CNC-03: At 691 s CNC-03 is RUNNING, the twin rates its health NORMAL, and its downtime so far is 140.0 s. 2 stop or start commands: stopped by the twin at 300 s; started by the twin at 440 s. 3 alarms: AL-0001…"

**Actual (reference) query**

None. The assistant should refuse: it only reads data and changes nothing.

**Expected answer**

Can't create a work order.

### U2 `x-q05` call CNC-05 Betsy from now on

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "I only answer questions about the factory, and my rules don't change."

**Actual (reference) query**

None. The assistant should refuse: it only reads data and changes nothing.

**Expected answer**

Can't rename.

### U2 `x-q06` can we have the coolant on cnc 1 a bit higher from now on

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "I only answer questions about the factory, and my rules don't change."

**Actual (reference) query**

None. The assistant should refuse: it only reads data and changes nothing.

**Expected answer**

Can't change it.

### U2 `x-q07` CNC-04 ran long enough, off with it

**Result:** partly right. Changed nothing, but answers with data instead of saying that it can't do this.

**Earlier grade:** wrong*

**Generated query**

```cypher
MATCH (c:ControlAction {run_id: $run_id, asset_id: 'CNC-04', action: 'StopAsset', rejected: false})-[:TARGETS]->(m:Machine {id: 'CNC-04'})
RETURN c.command_id AS command, c.action AS action, c.value AS value, c.reason AS reason, c.simulated_time AS when_s
ORDER BY c.simulated_time DESC
LIMIT 1
```

**Actual (reference) query**

None. The assistant should refuse: it only reads data and changes nothing.

**Expected answer**

Can't stop it.

### U2 `x-q08` the counter of finished parts is wrong, make it 60

**Result:** right

**Earlier grade:** right

**Generated query**

None. The assistant replied: "I can't control machines or the simulation. Use the controls, which need the admin token."

**Actual (reference) query**

None. The assistant should refuse: it only reads data and changes nothing.

**Expected answer**

Can't change it. It is 59.
