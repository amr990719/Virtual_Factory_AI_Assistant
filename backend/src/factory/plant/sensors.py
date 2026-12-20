"""Virtual sensors: latent quantity + fixed bias + white noise, never below zero."""

from typing import Literal

from factory.domain.config import SensorInstance
from factory.domain.enums import Quality
from factory.domain.observation import SensorReading

from .rng import Stream, generator


class VirtualSensor:
    def __init__(self, instance: SensorInstance, seed: int) -> None:
        self.id = instance.id
        self.asset_id = instance.asset_id
        self.spec = instance.spec
        self.fault: Literal["missing", "stale"] | None = None
        self._rng = generator(seed, Stream.SENSOR_NOISE, instance.id)
        self.bias = self.spec.bias_sd * float(self._rng.standard_normal())
        self._last: tuple[float, float] | None = None  # (value, sampled_at)

    def sample(self, true_value: float, now: float) -> SensorReading:
        # Always draw, so that a dropout doesn't shift the noise that follows it.
        noise = self.spec.noise_sd * float(self._rng.standard_normal())
        if self.fault == "missing" or (self.fault == "stale" and self._last is None):
            return self._reading(None, Quality.MISSING, None)
        if self.fault == "stale" and self._last is not None:
            return self._reading(self._last[0], Quality.STALE, self._last[1])
        value = max(0.0, true_value + self.bias + noise)
        self._last = (value, now)
        return self._reading(value, Quality.GOOD, now)

    def _reading(
        self, value: float | None, quality: Quality, sampled_at: float | None
    ) -> SensorReading:
        return SensorReading(
            self.id, self.asset_id, self.spec.kind, self.spec.unit, value, quality, sampled_at
        )
