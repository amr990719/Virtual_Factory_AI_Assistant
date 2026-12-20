# Test results

Host for all results: Windows 10, 12 logical processors, Python 3.12.15, dependencies from `backend/uv.lock`.

## Milestone 3: databases, graph and API (2026-12-20)

| Check | Command, from `backend/` | Result |
|---|---|---|
| Tests, on real PostgreSQL 18 and Neo4j 5.26 | `uv run pytest -n 10` | 329 passed, 0 skipped, 217 s |
| Lint and format | `uv run ruff check --config pyproject.toml . ../eval`, and the same for `ruff format --check` | Clean |
| Types (strict) | `uv run mypy` | Clean, 63 files |
| Boundaries | `uv run lint-imports` | 5 contracts kept |
| Twin evaluation | `uv run python ../eval/twin_evaluation.py` | [Report](../eval/reports/twin.md) unchanged since Milestone 2 |
| Image and Compose | `docker compose up --build --detach --wait` in `deployment/` | Healthy after about 21 s |

### "Done when" criteria

| Criterion | Evidence |
|---|---|
| Integration tests pass on real databases | `test_persistence.py`, `test_projection.py` and `test_api.py`. Each test has its own PostgreSQL database. They fail, and are not skipped, when a database is missing |
| The projection shows its lag | The lag is in every live message, every graph answer, `/api/graph/status` and `/api/health`. In the drill below it rose to 100 steps and went back to 0 |
| The graph can be rebuilt | By the API, by `rebuild-graph`, and automatically when the graph is empty, belongs to another database or configuration, or a rebuild was interrupted. In the drill, a rebuild from 1147 changes gave the same picture of CNC-01 as before |

### Failure drill

On the Compose stack, with `cooling_failure` at 10×:

| What was done | What happened |
|---|---|
| Neo4j stopped before the advisory, started again after the derating | Health said `degraded` after 3.7 s and graph requests got 503. The simulation went on. After its restart, the graph caught up in 20 s |
| PostgreSQL restarted | Clients saw `RUNNING`, `WAITING_FOR_STORAGE`, `RUNNING` |
| Comparison with a headless run that nothing had disturbed | 480 of 480 steps were identical |
| Backend killed and started again | The old run is `INTERRUPTED`, and a new one runs |
| Backend stopped in an orderly way | Took 0.7 s. The run is `ENDED` |

The first attempt found a defect: when nothing changed in the factory, nobody noticed that Neo4j was gone, and health still said `ok`. The projector now checks the connection every second.

### Live updates

Measured with `eval/live_rate.py` on the Compose stack, with 3 clients for 20 s each:

| Pace | Messages per second | Median gap | Longest gap | Time dropped | Highest lag |
|---|---|---|---|---|---|
| 1× | 1.00 | 1000 ms | 1003 ms | 0 s | 1 step |
| 5× | 5.00 | 200 ms | 205 ms | 0 s | 2 steps |
| 10× | 10.00 | 100 ms | 112 ms | 0 s | 2 steps |

A message has 11 to 17 KB. These numbers, and the drill, are from the version after the review. It is a measurement on one host with nothing else running, not a guarantee.

### Do the tests notice bugs?

70 deliberate bugs were introduced one at a time, in scratch copies. Twelve were missed at first. Eleven of those got new tests and are caught now. The last one has no effect, because the outbox is applied in order. All 70 were tried again after the review, with the same outcome. So were 23 more, for the reviewer's findings, and each of them is caught.

### Independent review

A separate reviewing agent repeated all tests and wrote its own probes. It found the first criterion met, but not the other two in every case: a rebuild that was interrupted lost data for good, and during a rebuild the status claimed too much. All of its findings are fixed and have tests:

1. A new run requested during the very first commit ended the simulation, while health still said `ok`. It happened in 10 of 10 starts with an impatient client.
2. When `rebuild-graph` was killed while the backend was running, the projector continued on the half-empty graph. Its content was lost for good, and health said `ok`.
3. During a rebuild, graph answers were empty but claimed to be complete.
4. A wrong setting at the start printed passwords or the admin token.
5. When two backends started together, the one that lost reported a bug instead of the takeover.
6. A command that was waiting when the simulation halted stayed `QUEUED` for ever, or was unknown.
7. Five clients that asked for `resync` all the time slowed the simulation from 10 to 2.5 steps per second. Now they don't slow it down.
8. Some invalid input was answered with 500 instead of 422.
9. Six deliberate bugs went unnoticed, such as a retention that never runs.

Its probes were repeated on the fixed code, and each defect was put back to see a test fail. The probe that loses the answers to commits found nothing before or after the fixes. The last time it made 545 steps over 38 runs, with 106 lost answers, 32 cut connections and 37 resets. No step was lost, stored twice or published too early.

### Not verified

- The GitHub Actions workflow has not run, because the repository has no remote. The tests have only run on Windows. The backend itself ran on Linux, in its container.
- Nothing has run for days. The longest run that was stored had 6000 steps.
- Nothing from later milestones: Unity and AI.

## Milestone 2: digital twin (2026-12-20)

| Check | Command, from `backend/` | Result |
|---|---|---|
| Tests | `uv run pytest -n 10` | 201 passed, 0 skipped, 45 s |
| Lint and format | `uv run ruff check --config pyproject.toml . ../eval`, and the same for `ruff format --check` | Clean |
| Types (strict) | `uv run mypy` | Clean, 32 files |
| Boundaries | `uv run lint-imports` | 4 contracts kept |
| Twin evaluation | `uv run python ../eval/twin_evaluation.py` | [Report](../eval/reports/twin.md), 201 seeds per scenario |

### "Done when" criteria

| Criterion | Evidence |
|---|---|
| `cooling_failure` in the documented order | `test_cooling_failure_follows_the_documented_order`. With the scenario's seed: advisory 98 s, warning and derating 144 s, trip and work order 310 s, engineer arrives 320 s, finding 354 s, repair done and restart 464 s |
| The advisory comes before the warning | 39 to 49 s earlier in 201 of 201 runs |
| `nominal_baseline` has no alerts | 0 in 402 simulated hours |
| The predictive comparison is reported | No trip in 201 of 201 runs. With the scenario's seed, CNC-01 is down for 110 s instead of 154 s, and 3 parts are lost instead of 4 |

`bearing_wear` ends in a **planned** stop, not a vibration trip: the engineer who was sent after the warning arrives first. A separate test with faster wear covers the trip.

### Do the tests notice bugs?

67 deliberate bugs were introduced one at a time, in scratch copies: 62 in the twin, its settings and the session, and 5 repeated from Milestone 1. Eleven were missed at first. One of those was code that had no effect and another a special case that was no longer needed, so both were removed. The others got new tests. In the end every remaining bug is caught.

The bugs that don't touch the code changed after the first round were not all tried again.

### Independent review

A separate reviewing agent confirmed the four criteria, and found these defects outside the shipped scenarios. All are fixed and have tests:

1. A sensor that failed during a repair left the machine down for good, with nobody assigned.
2. An operator's stop in the same step as the twin's restart was acknowledged, but the machine ran.
3. An alert that outlived its inspection was never followed up.
4. The operator's coolant boost wasn't restored, and derating could raise a lower speed.
5. An operator command before the first step wasn't remembered.
6. A lost signal could stop the machine just after the reading had come back.
7. The record of a step didn't say what an operator had asked for.
8. Eight deliberate bugs went unnoticed, and the long random tests never put two faults on one machine.

The reviewer's own scripts were repeated on the fixed code. Their random test had 11 stuck episodes over 14 seeds before. Afterwards there was one, which was waiting for the operator who had stopped the machine.

### Measured pacing, plant and twin together

| Pace | Simulated | Wall time | Time dropped |
|---|---|---|---|
| 1× | 10 s | 10.00 s | 0 s |
| 5× | 50 s | 10.03 s | 0 s |
| 10× | 100 s | 10.01 s | 0 s |
| Unpaced | 7200 s | 3.06–3.10 s (3 runs) | – |

It is a measurement on one host with nothing else running, not a guarantee. Database writes and clients will add to it.

### Not verified

- The GitHub Actions workflow has not run, because the repository has no remote. Nothing has run on Linux.
- The twin's model uses the same equations as the plant. Nothing here shows how it would do with a less accurate model.
- Nothing from later milestones: databases, API, Unity and AI.

## Milestone 1: headless plant (2026-12-20)

| Check | Command, from `backend/` | Result |
|---|---|---|
| Tests | `uv run pytest` | 94 passed, 0 skipped, 30 s |
| Lint and format | `uv run ruff check .` and `uv run ruff format --check .` | Clean |
| Types (strict) | `uv run mypy` | Clean, 24 files |
| Boundaries | `uv run lint-imports` | 4 contracts kept |

### "Done when" criteria

| Criterion | Evidence |
|---|---|
| Calibration | `test_calibration.py`, 6 seeds. A separate sweep of 201 seeds met every target; see the [ranges](plant-model.md#calibration-of-cooling_failure). **Used a scripted test controller, not the twin.** Both were replaced in Milestone 2. |
| Determinism | `test_determinism.py`: identical outcomes at 1×, 5×, 10× and unpaced, through trip, repair and restart |
| Part conservation | `test_production_flow.py`: checked at every step, including under random stops, starts and speed changes |
| Jam | `TestConveyorJam`: full upstream buffers, starved robots, then recovery after the repair |

### Do the tests notice bugs?

20 deliberate bugs were introduced one at a time, in scratch copies. The suite failed for all 20. They include a duplicated part, a fake repair, a latent value hidden in a tag, and an ignored lockout.

### Independent review

A separate reviewing agent confirmed 7 defects after the first version passed its 76 tests. All are fixed and have regression tests:

1. The planned end of an inspection revealed the hidden fault.
2. A station could take or release one part in the step in which it was stopped.
3. A misspelled conveyor destination, or an effect that a machine doesn't have, was accepted and did nothing.
4. Changing pace was counted as host lag.
5. A stop requested before the runner had started was lost.
6. Tests missed disguised latent values, belt friction after a repair, and robot current and temperature.
7. A jammed conveyor without parts was reported as starved.

### Measured pacing

| Pace | Simulated | Wall time | Time dropped |
|---|---|---|---|
| 1× | 10 s | 10.01 s | 0 s |
| 5× | 50 s | 10.01 s | 0 s |
| 10× | 100 s | 10.01 s | 0 s |
| Unpaced | 7200 s | 1.80–1.82 s (3 runs) | – |

This is the plant alone. The twin, database writes and clients will add to it. It is a measurement on one host, not a guarantee.

### Not verified

- The GitHub Actions workflow has not run, because the repository has no remote. Its commands pass locally on Windows. Nothing has run on Linux.
- Nothing from later milestones: the twin, databases, API, Unity and AI.
