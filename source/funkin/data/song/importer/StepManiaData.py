"""StepMania chart data structures ported from StepManiaData.hx."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class StepManiaChartType(str, Enum):
    DANCE_SINGLE = "dance-single"
    DANCE_DOUBLE = "dance-double"
    UNKNOWN = "unknown"


class StepManiaNoteType(str, Enum):
    TAP = "tap"
    HEAD = "head"
    TAIL = "tail"
    ROLL = "roll"
    MINE = "mine"
    FAKE = "fake"


@dataclass
class StepNote:
    beat: float
    column: int
    note_type: StepManiaNoteType

    @classmethod
    def from_symbol(cls, symbol: str, beat: float, column: int) -> StepNote:
        note_type = {
            "2": StepManiaNoteType.HEAD,
            "3": StepManiaNoteType.TAIL,
            "4": StepManiaNoteType.ROLL,
            "M": StepManiaNoteType.MINE,
            "F": StepManiaNoteType.FAKE,
        }.get(symbol, StepManiaNoteType.TAP)
        return cls(beat, column, note_type)


@dataclass
class StepDifficulty:
    name: str
    charter: str
    difficulty_rating: int
    chart_type: StepManiaChartType
    notes: list[StepNote] = field(default_factory=list)


@dataclass
class StepTimingPoint:
    bpm: float
    start_beat: float
    end_beat: float = float("inf")
    start_timestamp: float = 0.0
    end_timestamp: float = 0.0


@dataclass
class StepStop:
    start_beat: float
    duration: float
    start_timestamp: float = float("-inf")


@dataclass
class StepManiaMetadata:
    title: str = ""
    artist: str = ""
    genre: str = ""
    credit: str = ""
    banner: str = ""
    background: str = ""
    offset: float = 0.0
    sample_start: float = 0.0


@dataclass
class StepManiaData:
    metadata: StepManiaMetadata = field(default_factory=StepManiaMetadata)
    timing_points: list[StepTimingPoint] = field(default_factory=list)
    stops: list[StepStop] = field(default_factory=list)
    difficulties: list[StepDifficulty] = field(default_factory=list)
