# 0014: The picture follows committed steps, a little late

**Status:** accepted, 2026-12-20

**Context.** The backend commits one step per simulated second. Motion has to be smooth between steps, but the picture must never show something that the backend hasn't decided.

**Decision.** `PresentationClock` follows the latest committed step, about one step behind it. Every picture lies between two committed steps. Positions and progress are blended between them, while states, health and readings come from the earlier one.

- The floor and the dashboard get the same `Moment`, so they always show the same simulated time.
- The clock never passes the latest committed step. If nothing arrives, the factory stands still.
- While paused, it finishes the last step and stops exactly on it. If the connection is lost, the picture freezes and is marked as out of date.
- Poses are functions of the cycle's phase and progress. There are no animation clips that could run on by themselves.
- `Time.timeScale` stays at 1. The camera and the interface use wall-clock time and work while the factory is paused.

**Alternatives.** Extrapolating would remove the delay, but could show a part moving on a belt that has already stopped.

**Consequences.** The picture is between one and two steps late: up to 2 s at 1×, and 0.2 s at 10×.
