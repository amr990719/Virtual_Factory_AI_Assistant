# Generated queries: right rows

Planned by `qwen.qwen3-32b-v1:0`, each question asked 2 times. Rewritten by `eval/ai_accuracy.py`.

| Section | Right rows | A query ran, wrong rows | Every query refused | A template or no plan | A template, its answer holding the expected values | The model failed, the router answered |
|---|---|---|---|---|---|---|
| `generated` | 16 / 16 | 0 | 0 | 0 | 0 | 0 |
| `generated_unseen` | 20 / 20 | 0 | 0 | 0 | 0 | 0 |
| `generated_dev` | 57 / 58 | 0 | 1 | 0 | 0 | 0 |
| `generated_test` | 46 / 50 | 4 | 0 | 0 | 0 | 0 |

## Misses

- [0] `generated_dev/d-group-action-types` refused: The model's first query was rejected (name is not supported here: expected the end); it was asked once more. The generated query was rejected: name is not supported here: expected the end.
- [0] `generated_test/t-multihop-order-area` wrong_rows: 2 columns, expected 3 Query: `MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m:Machine)-[:LOCATED_IN]->(a:Area) WHERE NOT w.status IN ['COMPLETED', 'NO_FAULT_FOUND'] RETURN DISTINCT m.id AS machine, a.name AS area LIMIT 51`
- [0] `generated_test/t-null-not-cleared` wrong_rows: no column holds the values of expected column 2 ['JAM'] Query: `MATCH (a:Alert {run_id: $run_id}) WHERE a.cleared_at IS NULL RETURN a.alert_id AS alert, a.message AS message, a.severity AS severity, a.simulated_time AS raised_s LIMIT 51`
- [1] `generated_test/t-multihop-order-area` wrong_rows: 2 columns, expected 3 Query: `MATCH (w:WorkOrder {run_id: $run_id})-[:FOR_MACHINE]->(m:Machine)-[:LOCATED_IN]->(a:Area) WHERE NOT w.status IN ['COMPLETED', 'NO_FAULT_FOUND'] RETURN DISTINCT m.id AS machine, a.name AS area LIMIT 51`
- [1] `generated_test/t-compare-over-threshold` wrong_rows: 1 row, expected 2 Query: `MATCH (a:Alert {run_id: $run_id}) WHERE a.active = true RETURN a.alert_id AS alert, a.value - a.threshold AS overshoot, a.value AS reading, a.threshold AS trip_point LIMIT 51`
