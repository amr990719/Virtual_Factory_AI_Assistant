# 0005: The plant does the work, the twin decides

**Status:** accepted, 2026-12-20

**Context.** Engineers are physical actors in the plant, but only the twin may plan maintenance. The repair must depend on what the inspection found.

**Decision.** A dispatched engineer walks, inspects, reports every cause they find, and waits. The twin then sends `AuthorizeRepair` with a cause, or `ReleaseEngineer`. The plant refuses a repair on a machine that isn't stopped, or by an engineer without the required skill. It locks the machine out until the repair ends. It never restarts a machine by itself.

`SENSOR_DROPOUT` has no entry in the component list, because the fault is in the installed sensor.

**Consequences.** Inspecting a running machine is possible, which `cooling_failure_predictive` needs. An engineer waits indefinitely if the twin never answers, so the twin must always decide.
