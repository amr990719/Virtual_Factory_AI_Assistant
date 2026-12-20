# 0007: The twin checks operator commands before the plant sees them

**Status:** accepted, 2026-12-20

**Context.** The Unity application and the API will let people start, stop and adjust machines. The plant accepts a start on any stopped machine that isn't locked out, even with an unrepaired fault. The restart interlocks belong to the twin.

**Decision.** `SimulationSession.submit()` queues an operator's command. At the next step the twin either accepts it or rejects it with a reason, using the interlocks it applies to itself. Accepted commands go to the plant after the twin's own commands of that step. The check already takes those into account: it rejects a start while the twin is stopping the machine, and a speed above a derating that is on its way. An operator's stop therefore always holds, even in the step in which the twin restarts the machine. The first version used the opposite order, and the restart won.

An operator's stop belongs to the operator: the twin repairs the machine but leaves the restart to them.

**Consequences.** There is one set of interlocks, with no way around it. An operator can't force an unsafe start, not even for a demonstration. The twin follows the acknowledgements, so it knows which commands the plant applied and restores the operator's settings after a fault. Each `StepRecord` contains the operator's commands with the reason for any rejection.
