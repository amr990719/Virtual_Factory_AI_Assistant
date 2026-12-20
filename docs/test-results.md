# Test results

Host for all results: Windows 10, 12 logical processors, Python 3.12.15, dependencies from `backend/uv.lock`.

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
