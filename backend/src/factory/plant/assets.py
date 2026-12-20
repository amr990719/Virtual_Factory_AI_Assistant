"""Behaviour shared by every asset: switching, lockout, energy, downtime and component health."""

from abc import ABC, abstractmethod

from factory.domain import equations as eq
from factory.domain.config import Asset, FactoryConfig, FaultEffects
from factory.domain.enums import COMPONENTS, ComponentType, OperatingState, SensorKind
from factory.domain.observation import AssetTags

from .clock import PlantClock

DOWN = (OperatingState.STOPPED, OperatingState.MAINTENANCE)


class PlantAsset(ABC):
    def __init__(self, asset: Asset, config: FactoryConfig, clock: PlantClock) -> None:
        self.asset = asset
        self.id = asset.id
        self.config = config
        self.clock = clock
        self.enabled = True
        self.locked_out = False  # an engineer is repairing it
        self.speed_setpoint = 1.0
        self.speed_actual = 0.0
        self.load = 0.0
        self.power_w = 0.0
        self.energy_kwh = 0.0
        self.downtime_s = 0.0
        self.parts_completed = 0
        # Latent: 1.0 is as new. Never observable.
        self.health: dict[ComponentType, float] = {c: 1.0 for c in COMPONENTS[asset.type]}

    @property
    def energised(self) -> bool:
        return self.enabled and not self.locked_out

    @property
    def state(self) -> OperatingState:
        if self.locked_out:
            return OperatingState.MAINTENANCE
        if not self.enabled:
            return OperatingState.STOPPED
        return self._production_state()

    def stop(self) -> None:
        self.enabled = False

    def start(self) -> None:
        self.enabled = True

    def integrate(self, dt: float) -> None:
        """Evolve the continuous state over one step, using the settings applied at its start."""
        state = self.state
        self._evolve(state, dt)
        self.energy_kwh += eq.energy_kwh(self.power_w, dt)
        if state in DOWN:
            self.downtime_s += dt
        self._wear_components(dt)

    def _wear_components(self, dt: float) -> None:
        rates = self.config.physics.component_wear_per_hour
        for component in self.health:
            if component in rates:
                loss = rates[component] * self.load * dt / 3600.0
                self.health[component] = max(0.0, self.health[component] - loss)

    def _friction(self, components: tuple[ComponentType, ...], per_health_loss: float) -> float:
        return 1.0 + per_health_loss * sum(1.0 - self.health[c] for c in components)

    def apply_fault(self, effects: FaultEffects) -> None:
        raise ValueError(f"{self.id} has no parameter that {effects} changes")

    def repair(self, component: ComponentType) -> None:
        """Restore a component to as-new condition."""
        self.health[component] = 1.0

    @abstractmethod
    def _production_state(self) -> OperatingState: ...

    @abstractmethod
    def _evolve(self, state: OperatingState, dt: float) -> None: ...

    @abstractmethod
    def true_value(self, kind: SensorKind) -> float:
        """The physical quantity a sensor is attached to, before noise and bias."""

    @abstractmethod
    def tags(self) -> AssetTags: ...

    @abstractmethod
    def latent(self) -> dict[str, float]:
        """Ground truth for the truth log."""
