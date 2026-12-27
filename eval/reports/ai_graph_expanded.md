# Generated queries: right rows

Planned by `qwen.qwen3-32b-v1:0`, each question asked 2 times. Rewritten by `eval/ai_accuracy.py`.
Templates and template fallback are disabled for this run.

| Section | Right rows | A query ran, wrong rows | Every query refused | No query | A template, its answer holding the expected values | Model unavailable |
|---|---|---|---|---|---|---|
| `generated` | 16 / 16 | 0 | 0 | 0 | 0 | 0 |
| `generated_unseen` | 20 / 20 | 0 | 0 | 0 | 0 | 0 |
| `generated_dev` | 58 / 58 | 0 | 0 | 0 | 0 | 0 |
| `generated_test` | 49 / 50 | 1 | 0 | 0 | 0 | 0 |

## Misses

- [0] `generated_test/t-multihop-suspected-skill` wrong_rows: no column holds the values of expected column 1 ['AL-0001'] Query: `MATCH (a:Alert {run_id: $run_id, active: true})-[:SUSPECTED_CAUSE]->(f:FailureMode) RETURN a.asset_id AS machine, f.id AS failure_mode, f.required_skill AS required_skill LIMIT 51`
