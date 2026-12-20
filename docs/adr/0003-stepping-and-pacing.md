# 0003: Fixed steps inside SimPy, pacing outside

**Status:** accepted, 2026-12-20

**Context.** SimPy must manage the production processes, while machine temperatures follow differential equations. Pacing must not change outcomes.

**Decision.** `PlantClock.advance()` integrates the equations over one fixed step, runs SimPy to the end of that step, then fires a shared `tick` event. Machine cycles consume the running time integrated in the step, so a stop freezes them exactly. Arrivals, walking and repairs are ordinary SimPy timeouts and can fall inside a step.

`PacedRunner` is the only code that looks at the wall clock. If the host is slow, it drops wall time and reports it. It never skips a step or runs a burst to catch up.

`runtime/` is an addition to the spec's module list. It holds the simulation owner, which may import the plant and, from Milestone 2, the twin.

**Consequences.** Changes caused by a discrete event affect temperatures from the next step, an error of at most 1 s.
