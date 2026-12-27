# Generated queries: right rows

Planned by `qwen.qwen3-235b-a22b-2507-v1:0`, each question asked 2 times. Rewritten by `eval/ai_accuracy.py`.
Templates and template fallback are disabled for this run.

| Section | Right rows | A query ran, wrong rows | Every query refused | No query | A template, its answer holding the expected values | Model unavailable |
|---|---|---|---|---|---|---|
| `generated` | 12 / 16 | 4 | 0 | 0 | 0 | 0 |
| `generated_unseen` | 20 / 20 | 0 | 0 | 0 | 0 | 0 |
| `generated_dev` | 56 / 58 | 2 | 0 | 0 | 0 | 0 |
| `generated_test` | 46 / 50 | 4 | 0 | 0 | 0 | 0 |

## Misses

- [0] `generated/gen-confirmed` wrong_rows: no column holds the values of expected column 2 ['COMPLETED'] Query: `MATCH (w:WorkOrder {run_id: $run_id}) WHERE 'COOLING_FAILURE' IN w.confirmed_causes RETURN w.work_order_id AS work_order_id, w.asset_id AS asset_id LIMIT 51`
- [0] `generated/gen-area-sensors` wrong_rows: 6 rows, expected 3 Query: `MATCH (a:Area) OPTIONAL MATCH (s:Sensor)-[:MONITORS]->(:Machine)-[:LOCATED_IN]->(a) RETURN a.name AS area, count(s) AS sensor_count LIMIT 51`
- [0] `generated_dev/d-multihop-alerted-owner` wrong_rows: 1 column, expected 2 Query: `MATCH (a:Alert {run_id: $run_id, active: true})-[:AFFECTS]->(m:Machine)<-[:RESPONSIBLE_FOR]-(e:Engineer) RETURN DISTINCT e.name AS engineer LIMIT 51`
- [0] `generated_test/t-multihop-order-area` wrong_rows: 1 column, expected 3 Query: `MATCH (w:WorkOrder {run_id: $run_id}) WHERE NOT w.status IN ['COMPLETED', 'NO_FAULT_FOUND'] MATCH (m:Machine {id: w.asset_id})-[:LOCATED_IN]->(a:Area) RETURN DISTINCT a.name AS area LIMIT 51`
- [0] `generated_test/t-join-owner-vs-assignee` wrong_rows: 3 columns, expected 4 Query: `MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m:Machine) OPTIONAL MATCH (e1:Engineer)-[:RESPONSIBLE_FOR]->(m) OPTIONAL MATCH (w)-[:ASSIGNED_TO]->(e2:Engineer) RETURN w.work_order_id AS job, e1.name AS normally_responsible, e2.name AS actually_assigned LIMIT 51`
- [1] `generated/gen-confirmed` wrong_rows: no column holds the values of expected column 2 ['COMPLETED'] Query: `MATCH (w:WorkOrder {run_id: $run_id}) WHERE 'COOLING_FAILURE' IN w.confirmed_causes RETURN w.work_order_id AS work_order_id, w.asset_id AS asset_id LIMIT 51`
- [1] `generated/gen-area-sensors` wrong_rows: 6 rows, expected 3 Query: `MATCH (a:Area) OPTIONAL MATCH (s:Sensor)-[:MONITORS]->(:Machine)-[:LOCATED_IN]->(a) RETURN a.name AS area, count(s) AS sensor_count LIMIT 51`
- [1] `generated_dev/d-multihop-alerted-owner` wrong_rows: 1 column, expected 2 Query: `MATCH (a:Alert {run_id: $run_id, active: true})-[:AFFECTS]->(m:Machine)<-[:RESPONSIBLE_FOR]-(e:Engineer) RETURN DISTINCT e.name AS engineer LIMIT 51`
- [1] `generated_test/t-multihop-order-area` wrong_rows: 1 column, expected 3 Query: `MATCH (w:WorkOrder {run_id: $run_id}) WHERE NOT w.status IN ['COMPLETED', 'NO_FAULT_FOUND'] MATCH (m:Machine {id: w.asset_id})-[:LOCATED_IN]->(a:Area) RETURN DISTINCT a.name AS area LIMIT 51`
- [1] `generated_test/t-join-owner-vs-assignee` wrong_rows: 3 columns, expected 4 Query: `MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m:Machine) OPTIONAL MATCH (e1:Engineer)-[:RESPONSIBLE_FOR]->(m) OPTIONAL MATCH (w)-[:ASSIGNED_TO]->(e2:Engineer) RETURN w.work_order_id AS job, e1.name AS normally_responsible, e2.name AS actually_assigned LIMIT 51`
