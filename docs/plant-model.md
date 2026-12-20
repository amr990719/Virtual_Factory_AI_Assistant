# Plant model

The plant is illustrative. Its parameters and thresholds are **not calibrated for real industrial equipment**. All values below are in `backend/config/`, and the equations are in `backend/src/factory/domain/equations.py`.

## One step

The step length is `dt = 1 s` of simulated time. `Plant.step()` does this, in order:

1. Apply the queued commands, and acknowledge each one.
2. Integrate the continuous equations over the step, using the settings now in force.
3. Run the SimPy events up to the end of the step: cycles, transfers, arrivals, walking, repairs.
4. Write the latent state to the truth log.
5. Sample the 20 sensors and build the `ObservationFrame`.

Wall-clock pacing only decides when the next step runs. It never changes `dt`.

## CNC

| Equation | Units |
|---|---|
| `T_next = T + dt · (Q_gen − k_eff · (T − T_ambient)) / C_thermal` | °C |
| `Q_gen = k_q · P_elec · (1 + c_wear · wear)` | W |
| `P_elec = P_idle + P_load · load · r`, or 0 when stopped or under maintenance | W |
| `k_eff = k_forced · cooling_efficiency · coolant_boost + k_natural` | W/K |
| `v = 0.8 + 1.2 · r² + 6 · wear · r` | mm/s RMS |
| `d(wear)/dt = wear_rate · load · r · 2^(max(0, T − 70) / 10)` | 1/s |

`r` is the actual speed divided by the nominal speed. It follows its setpoint with a 1.5 s first-order lag.

| Parameter | Value | Parameter | Value |
|---|---|---|---|
| `C_thermal` | 5000 J/K | `P_idle` | 800 W |
| `k_forced` | 44 W/K | `P_load` | 3400 W |
| `k_natural` | 20 W/K | `T_ambient` | 25 °C |
| `k_q` | 0.61 | `c_wear` | 0.10 |

Equilibrium temperatures at a mean load of 1.0:

| Cooling efficiency | Speed | Equilibrium |
|---|---|---|
| 1.0 (healthy) | 100 % | 65 °C |
| 0.1 (failed) | 100 % | 130 °C |
| 0.1 (failed) | 70 % | 104.5 °C |

Explicit Euler needs `dt · k / C` well below 1. Configuration with a value above 0.2 is rejected; the CNC is at 0.015.

## Robots and conveyors

- **Drive current:** `I = (I_idle + I_load · torque) · friction`, in A. Power is `P = V · I`, with an effective voltage of 400 V.
- **Robot temperature:** the same heat balance, with `Q = 0.25 · P`, `C = 4000 J/K` and `k = 16 W/K`. The duty cycle drives it.
- **Belt load:** the number of parts on the belt divided by its capacity.
- **Jam:** belt speed drops to 5 % of the command and friction triples, so current is high and speed is low.
- **Energy:** `E = Σ P · dt / 3 600 000`, in kWh.

## Production flow

```mermaid
flowchart LR
    S[Supplier] --> R["Raw buffer (12)"] --> C["CNC-01..05<br/>40 s cycle"] --> O["Output (2 each)"] --> V1["CONV-01<br/>17 m, 0.6 m/s"]
    V1 --> A["Assembly buffer (6)"] --> B["ROBOT-01..03<br/>18 s cycle"] --> P["Output (1 each)"] --> V2["CONV-02<br/>13 m"] --> F[Finished goods]
```

- The CNCs are the bottleneck, at about 450 parts per hour.
- Waiting stations are served in the order in which they started waiting.
- **Interrupted parts:** by default a part in a stopped machine stays clamped and continues where it was. With `interrupted_part_policy: scrap` it is removed and counted as scrap.
- A part that is not finished or scrapped is always in exactly one buffer, machine or belt position.

## Faults

Faults change model parameters only. They never set a temperature or a status.

| Failure mode | Parameter change | Repair |
|---|---|---|
| `COOLING_DEGRADED` | `cooling_efficiency` = 0.5 | Back to 1.0 |
| `COOLING_FAILURE` | `cooling_efficiency` = 0.1 | Back to 1.0 |
| `BEARING_WEAR` | Wear rate rises from 1e-7 to 0.003 per second | Wear and rate reset |
| `CONVEYOR_JAM` | Belt speed × 0.05, friction × 3 | Both reset |
| `SENSOR_DROPOUT` | One sensor stops sending samples | Sensor restored |

Repairing one component leaves faults on other components in place. Cooling down repairs nothing.

## Calibration of `cooling_failure`

CNC-01 loses its cooling at t = 60 s. Measured on 2026-12-20 over the scenario's seed and seeds 0 to 199:

| Target (§5) | Seed 1001 | Range over 201 runs |
|---|---|---|
| Residual above 5 °C for 20 s, 20–60 s after the fault | 38 s | 35–40 s |
| 85 °C warning, 60–120 s after the fault | 84 s | 77–86 s |
| 95 °C trip, 120–240 s after the warning | 166 s | 131–173 s |
| Below 75 °C before the repair finishes | 85.5 s before | 61–104 s before |
| Restart before t = 600 s | t = 464 s | t = 418–476 s |

**These runs used a scripted test controller, not the twin**, which is Milestone 2. The controller applies the §6 temperature policy to measured values.

Per-part load varies by 1 % (standard deviation). At 2 %, the shortest warning-to-trip time over the same seeds was exactly 120 s, with no margin.

## Simplifications

- A pallet changer swaps parts while the spindle turns, so a busy CNC never drops to idle power between cycles.
- The coolant pump keeps running while a CNC is stopped, as `k_eff` has no term for the machine state.
- Spindle health is tracked in the truth log but affects nothing.
- Engineers walk a fixed route along the aisle and don't avoid each other.
- Sensors have white noise and a constant bias, with no drift or response lag.
- Machines have no warm-up period. Scenarios start at the nominal operating temperature, with empty conveyors.
