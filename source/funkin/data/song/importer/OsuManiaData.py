"""Osu!Mania source records ported from OsuManiaData.hx."""

from __future__ import annotations

from dataclasses import dataclass
from math import floor


@dataclass
class TimingPoint:
    time: float
    beat_length: float
    meter: int
    sample_set: int
    sample_index: int
    volume: int
    uninherited: int
    effects: int
    bpm: float | None = None
    sv: float | None = None

    def __post_init__(self) -> None:
        if self.uninherited == 1:
            self.bpm = floor((60000 / self.beat_length) * 10 + 0.5) / 10
        elif self.uninherited == 0:
            self.sv = self.beat_length / 100


@dataclass
class ManiaHitObject:
    time: int
    column: int
    hold_duration: int
