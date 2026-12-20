# Test results

## Milestone 1: headless plant (2026-12-20)

Host: Windows 10, 12 logical processors, Python 3.12.15, dependencies from `backend/uv.lock`.

| Check | Command, from `backend/` | Result |
|---|---|---|
| Tests | `uv run pytest` | 94 passed, 0 skipped, 30 s |
| Lint and format | `uv run ruff check .` and `uv run ruff format --check .` | Clean |
| Types (strict) | `uv run mypy` | Clean, 24 files |
| Boundaries | `uv run lint-imports` | 4 contracts kept |

### "Done when" criteria

| Criterion | Evidence |
|---|---|
| Calibration | `test_calibration.py`, 6 seeds. A separate sweep of 201 seeds met every target; see the [ranges](plant-model.md#calibration-of-cooling_failure). **Uses a scripted test controller, not the twin.** |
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
