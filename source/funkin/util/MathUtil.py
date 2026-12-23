"""Math helpers ported from the source MathUtil."""

from __future__ import annotations

import math


def smooth_lerp_precision(
    base: float,
    target: float,
    delta_time: float,
    duration: float,
    precision: float = 1 / 100,
) -> float:
    if delta_time == 0:
        return base
    if base == target:
        return target
    return target + (base - target) * math.pow(
        precision, delta_time / duration
    )
