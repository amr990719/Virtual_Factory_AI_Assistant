"""Pure machine equations. Units: W, J/K, W/K, s, °C, mm/s, kWh.

The plant calls these with latent parameters. The twin (Milestone 2) calls the thermal ones with
nominal parameters, which is what makes its residual meaningful. Nothing here holds state.
"""

import math

from .config import CncPhysics

JOULES_PER_KWH = 3_600_000.0


def cnc_power(p: CncPhysics, load: float, speed_ratio: float) -> float:
    """P_elec = P_idle + P_load · load · (speed / speed_nominal), for an energised machine."""
    return p.p_idle_w + p.p_load_w * load * speed_ratio


def cnc_heat(p: CncPhysics, power_w: float, bearing_wear: float) -> float:
    """Q_gen = k_q · P_elec · (1 + c_wear · bearing_wear)."""
    return p.k_q * power_w * (1.0 + p.c_wear * bearing_wear)


def cnc_cooling(p: CncPhysics, cooling_efficiency: float, coolant_boost: float) -> float:
    """k_eff = k_forced · cooling_efficiency · coolant_boost + k_natural."""
    return p.k_forced_w_per_k * cooling_efficiency * coolant_boost + p.k_natural_w_per_k


def thermal_step(
    temp_c: float, heat_w: float, k_w_per_k: float, ambient_c: float, c_j_per_k: float, dt_s: float
) -> float:
    """Explicit Euler step of C · dT/dt = Q − k · (T − T_ambient)."""
    return temp_c + dt_s * (heat_w - k_w_per_k * (temp_c - ambient_c)) / c_j_per_k


def thermal_equilibrium(heat_w: float, k_w_per_k: float, ambient_c: float) -> float:
    return ambient_c + heat_w / k_w_per_k


def vibration(p: CncPhysics, bearing_wear: float, speed_ratio: float) -> float:
    """Noise-free v = 0.8 + 1.2 · r² + 6 · wear · r, in mm/s RMS."""
    return (
        p.vibration_base
        + p.vibration_speed * speed_ratio**2
        + p.vibration_wear * bearing_wear * speed_ratio
    )


def bearing_wear_rate(
    p: CncPhysics, base_rate_per_s: float, load: float, speed_ratio: float, temp_c: float
) -> float:
    """Wear per second. Doubles for every 10 °C above 70 °C."""
    heat_factor = math.pow(2.0, max(0.0, temp_c - p.wear_reference_temp_c) / 10.0)
    return base_rate_per_s * load * speed_ratio * heat_factor


def first_order_lag(value: float, target: float, tau_s: float, dt_s: float) -> float:
    """Exact solution of a first-order lag over one step, so it is stable for any dt."""
    return target + (value - target) * math.exp(-dt_s / tau_s)


def energy_kwh(power_w: float, dt_s: float) -> float:
    return power_w * dt_s / JOULES_PER_KWH
