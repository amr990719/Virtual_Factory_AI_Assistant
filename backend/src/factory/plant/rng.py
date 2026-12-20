"""Independent random streams.

Every consumer gets its own generator, derived from the seed, a stream name and an owner ID. So
sensor noise can't shift production outcomes, and a fault on one machine can't change the random
draws of another.
"""

import zlib
from enum import IntEnum

import numpy as np

from factory.domain.config import Triangular


class Stream(IntEnum):
    PROCESS = 1
    FAILURES = 2
    SENSOR_NOISE = 3
    MAINTENANCE = 4


def generator(seed: int, stream: Stream, owner: str) -> np.random.Generator:
    key = (int(stream), zlib.crc32(owner.encode()))
    return np.random.default_rng(np.random.SeedSequence(seed, spawn_key=key))


def triangular(rng: np.random.Generator, dist: Triangular) -> float:
    return float(rng.triangular(dist.low, dist.mode, dist.high))


def jitter(rng: np.random.Generator, spread: float) -> float:
    """A factor around 1.0: normal with the given standard deviation, clipped at 3 sigma."""
    return 1.0 + spread * float(np.clip(rng.standard_normal(), -3.0, 3.0))
