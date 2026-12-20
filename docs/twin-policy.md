# What the twin does

The twin gets one `ObservationFrame` per simulated second and returns commands, events and a snapshot. It never sees the plant. The settings are in `backend/config/twin.yaml` and the code is in `backend/src/factory/twin/`. The thresholds are illustrative.

## What it knows

`TwinKnowledge` is everything the twin is told at the start: the assets and their nominal parameters, the sensors, the engineers and their skills, its own policy, and a catalogue of failure modes with symptoms and the skill needed. It isn't told about scenarios, what a fault does to the machine, repair times or sensor noise.

## Detecting

| Rule | Assets | Raised when | Severity |
|---|---|---|---|
| Residual | CNC, robot | Temperature is 5 °C above the model for 20 s | Advisory, *inferred* |
| Residual | Conveyor | Motor current is 0.8 A above the model for 5 s | Advisory, *inferred* |
| Temperature limit | CNC | 85 °C for 5 s; 95 °C for 5 s | Warning; critical |
| Temperature limit | Robot | 70 °C for 5 s; 80 °C for 5 s | Warning; critical |
| Vibration limit | CNC | 4.5 mm/s for 5 s; 7.1 mm/s for 5 s | Warning; critical |
| Jam | Conveyor | Belt below 30 % of its commanded speed, with 1.5 times the expected current, for 8 s | Critical |
| Lost signal | All | No valid reading for 5 s | Warning |

- **The model** is the machine equations with a healthy machine's parameters, driven by the observed load, speed and coolant boost. It restarts from the measured value after a repair.
- **Hold time:** a condition must hold without interruption. A missing reading interrupts it, because missing data proves nothing.
- **Hysteresis:** a warning clears at a lower limit than the one that raised it, for example below 80 °C for 10 s.
- **Latching:** a critical alert stays until the machine restarts, even when the reading is back to normal.
- **Causes:** an alert can name a *suspected* cause. Only an inspection *confirms* one.
- **Health** is `UNKNOWN` as soon as a reading is missing or stale, unless the asset is already `CRITICAL`.

## Reacting

| Situation | Reaction | Work order |
|---|---|---|
| Advisory | None, only recorded | None. `LOW` at once with `early_inspection`, otherwise after 600 s |
| Warning | Speed to at most 70 %, coolant boost 1.2 (CNC) | `LOW` when the warning clears, or `NORMAL` after 300 s |
| Lost signal | As for a warning, then a stop after 120 s without the reading | `HIGH` at once, for an electrician |
| Critical | Stop | `URGENT` at once |

The speed and the coolant boost go back to what the operator last asked for when the episode ends. Derating never raises a speed that was already lower.

## Fault episodes and work orders

An **episode** groups everything about one problem on one asset, from the first alert to the restart. Its ID is the correlation ID of every event. An asset has at most one open episode, and an episode at most one work order. A worse alert raises the priority of the open order instead of adding one.

Orders are assigned by priority, then age. The asset's responsible engineer goes if they are at home and have the skill. Otherwise the first free engineer with the skill goes, or the order waits.

```mermaid
stateDiagram-v2
    [*] --> QUEUED
    QUEUED --> ASSIGNED: engineer free
    ASSIGNED --> INSPECTING: arrived
    INSPECTING --> REPAIRING: cause confirmed, machine stopped
    INSPECTING --> NO_FAULT_FOUND: nothing found
    INSPECTING --> QUEUED: needs another skill
    REPAIRING --> COMPLETED: every cause repaired
    REPAIRING --> QUEUED: another cause is left
    COMPLETED --> QUEUED: an alert outlived the visit
    NO_FAULT_FOUND --> QUEUED: an alert outlived the visit
```

Each visit repairs one cause. If the inspection found several, the order is queued again for the rest.

A closed order is **reopened** when an alert of the same episode is still active some time after the visit. This happens when a sensor fails after the inspection, for example. The wait is 15 s for a lost signal, 300 s for a warning and 600 s for an advisory.

## Restarting

A machine that the twin stopped restarts only when every check passes:

| Check | Meaning |
|---|---|
| `repair_complete` | The work order is closed. Cooling down isn't enough |
| `readings_valid` | Every sensor of the asset gives a good, fresh reading |
| `cooled_down` | Each limited value has been below its restart limit for 15 s: 75 °C and 4.0 mm/s for a CNC, 60 °C for a robot |
| `no_active_warning` | No warning is active |
| `engineer_clear` | No engineer is working at the machine |
| `not_locked_out` | The machine isn't under maintenance |
| `no_manual_stop` | No operator has stopped it |

## Operators

An operator's command goes through the same checks before it reaches the plant:

- **Start** must pass the restart checks above, except the last one. A start by an operator ends their manual stop.
- **Speed** can't go above the derated speed, and the **coolant boost** can't be lowered, while the machine is derated.
- **Stop** always works, even in the same step as a restart by the twin. The twin never restarts a machine that an operator stopped, even after repairing it.
