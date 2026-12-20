# 0004: One random stream per consumer

**Status:** accepted, 2026-12-20

**Context.** The spec asks for separate generators for process disturbances, failures and sensor noise. Comparing `cooling_failure` with `cooling_failure_predictive` is also fairer when both see the same disturbances.

**Decision.** Each machine, sensor and engineer gets its own NumPy generator, derived from the run's seed, a stream (process, failures, sensor noise, maintenance) and its ID.

**Consequences.** A fault or command on one machine doesn't shift the random draws of another. Adding an asset doesn't change the existing streams. NumPy may change its distributions between versions, so it is pinned in `uv.lock`.
