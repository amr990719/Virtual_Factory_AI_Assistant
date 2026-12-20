# 0009: A step is published only after it is stored

**Status:** accepted, 2026-12-20

**Context.** Clients must never see a step that a crash could undo. And a step must not be stored twice when it is unclear whether a commit worked.

**Decision.** `SimulationOwner` computes one step, stores it in one PostgreSQL transaction (readings, states, events, commands, work orders and the graph outbox), publishes it, and only then computes the next one.

- If storing fails, the same step is sent again, after 0.5 s to 5 s. No other step is computed meanwhile. So at most one step is pending, and simulated time stands still.
- The transaction first moves `runs.last_sequence` from *n − 1* to *n*. If that finds nothing to update, the step is either stored already, which is fine, or the run is no longer active, and the owner halts.
- A unique index allows only one `RUNNING` run. Starting a run closes any other. So a forgotten second backend stops at its next commit instead of writing into the history. Only the commands that it had accepted are still added, as rejected.
- Until the first step of a run is stored, no command and no other run is accepted.
- After a restart the old run is marked `INTERRUPTED` and a new one begins. SimPy's state can't be stored, so a run is never resumed.

**Alternatives.** Batching several steps per transaction would be faster, but clients would have to wait for the batch or see uncommitted steps. It isn't needed: see the measurements in [test-results.md](../test-results.md). The unpaced headless runs of `factory-sim` don't use the database.

**Consequences.** The simulation is only as available as PostgreSQL. That is intended, since PostgreSQL is the source of truth.
