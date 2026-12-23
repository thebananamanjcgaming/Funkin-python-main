"""Scoring logic ported from source/funkin/play/scoring/Scoring.hx."""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from enum import Enum

from funkin.util.Constants import (
    RANK_EXCELLENT_THRESHOLD,
    RANK_GOOD_THRESHOLD,
    RANK_GREAT_THRESHOLD,
    RANK_PERFECT_THRESHOLD,
)

logger = logging.getLogger("funkin.scoring")


class ScoringSystem(str, Enum):
    LEGACY = "LEGACY"
    WEEK7 = "WEEK7"
    PBOT1 = "PBOT1"


@dataclass
class ScoreTallies:
    total_notes: int
    sick: int = 0
    good: int = 0
    missed: int = 0


@dataclass
class SaveScoreData:
    tallies: ScoreTallies


class Scoring:
    PBOT1_MAX_SCORE = 500
    PBOT1_SCORING_OFFSET = 54.99
    PBOT1_SCORING_SLOPE = 0.080
    PBOT1_MIN_SCORE = 9.0
    PBOT1_MISS_SCORE = -100
    PBOT1_PERFECT_THRESHOLD = 5.0
    PBOT1_MISS_THRESHOLD = 160.0
    PBOT1_KILLER_THRESHOLD = 12.5
    PBOT1_SICK_THRESHOLD = 45.0
    PBOT1_GOOD_THRESHOLD = 90.0
    PBOT1_BAD_THRESHOLD = 135.0
    PBOT1_SHIT_THRESHOLD = 160.0

    LEGACY_HIT_WINDOW = (10 / 60) * 1000
    LEGACY_SICK_THRESHOLD = 0.2
    LEGACY_GOOD_THRESHOLD = 0.75
    LEGACY_BAD_THRESHOLD = 0.9
    LEGACY_SHIT_THRESHOLD = 1.0
    LEGACY_SICK_SCORE = 350
    LEGACY_GOOD_SCORE = 200
    LEGACY_BAD_SCORE = 100
    LEGACY_SHIT_SCORE = 50
    LEGACY_MISS_SCORE = -10

    WEEK7_HIT_WINDOW = LEGACY_HIT_WINDOW
    WEEK7_BAD_THRESHOLD = 0.8
    WEEK7_GOOD_THRESHOLD = 0.55
    WEEK7_SICK_THRESHOLD = 0.2
    WEEK7_MISS_SCORE = -10
    WEEK7_SHIT_SCORE = 50
    WEEK7_BAD_SCORE = 100
    WEEK7_GOOD_SCORE = 200
    WEEK7_SICK_SCORE = 350

    @staticmethod
    def _system(system: ScoringSystem | str) -> ScoringSystem | None:
        try:
            return ScoringSystem(system)
        except ValueError:
            logger.error("Unknown scoring system: %s", system)
            return None

    @classmethod
    def score_note(
        cls, ms_timing: float, scoring_system: ScoringSystem | str = ScoringSystem.PBOT1
    ) -> int:
        system = cls._system(scoring_system)
        if system is None:
            return 0
        timing = abs(ms_timing)
        if system is ScoringSystem.LEGACY:
            if timing < cls.LEGACY_HIT_WINDOW * cls.LEGACY_SICK_THRESHOLD:
                return cls.LEGACY_SICK_SCORE
            if timing < cls.LEGACY_HIT_WINDOW * cls.LEGACY_GOOD_THRESHOLD:
                return cls.LEGACY_GOOD_SCORE
            if timing < cls.LEGACY_HIT_WINDOW * cls.LEGACY_BAD_THRESHOLD:
                return cls.LEGACY_BAD_SCORE
            if timing < cls.LEGACY_HIT_WINDOW * cls.LEGACY_SHIT_THRESHOLD:
                return cls.LEGACY_SHIT_SCORE
            return 0
        if system is ScoringSystem.WEEK7:
            if timing < cls.WEEK7_HIT_WINDOW * cls.WEEK7_SICK_THRESHOLD:
                return cls.WEEK7_SICK_SCORE
            if timing < cls.WEEK7_HIT_WINDOW * cls.WEEK7_GOOD_THRESHOLD:
                return cls.WEEK7_GOOD_SCORE
            if timing < cls.WEEK7_HIT_WINDOW * cls.WEEK7_BAD_THRESHOLD:
                return cls.WEEK7_BAD_SCORE
            if timing < cls.WEEK7_HIT_WINDOW:
                return cls.WEEK7_SHIT_SCORE
            return 0
        if timing > cls.PBOT1_MISS_THRESHOLD:
            return cls.PBOT1_MISS_SCORE
        if timing < cls.PBOT1_PERFECT_THRESHOLD:
            return cls.PBOT1_MAX_SCORE
        factor = 1.0 - (
            1.0
            / (
                1.0
                + math.exp(
                    -cls.PBOT1_SCORING_SLOPE
                    * (timing - cls.PBOT1_SCORING_OFFSET)
                )
            )
        )
        return int(cls.PBOT1_MAX_SCORE * factor + cls.PBOT1_MIN_SCORE)

    @classmethod
    def judge_note(
        cls, ms_timing: float, scoring_system: ScoringSystem | str = ScoringSystem.PBOT1
    ) -> str:
        system = cls._system(scoring_system)
        if system is None:
            return "miss"
        timing = abs(ms_timing)
        if system is ScoringSystem.PBOT1:
            if timing <= cls.PBOT1_SICK_THRESHOLD:
                return "sick"
            if timing <= cls.PBOT1_GOOD_THRESHOLD:
                return "good"
            if timing <= cls.PBOT1_BAD_THRESHOLD:
                return "bad"
            if timing <= cls.PBOT1_SHIT_THRESHOLD:
                return "shit"
            logger.warning(
                "Missed note: Bad timing (%s < %s)",
                timing,
                cls.PBOT1_SHIT_THRESHOLD,
            )
            return "miss"
        if system is ScoringSystem.LEGACY:
            if timing <= cls.LEGACY_HIT_WINDOW * cls.LEGACY_SICK_THRESHOLD:
                return "sick"
            if timing <= cls.LEGACY_HIT_WINDOW * cls.LEGACY_GOOD_THRESHOLD:
                return "good"
            if timing <= cls.LEGACY_HIT_WINDOW * cls.LEGACY_BAD_THRESHOLD:
                return "bad"
            if timing <= cls.LEGACY_HIT_WINDOW * cls.LEGACY_SHIT_THRESHOLD:
                return "shit"
            logger.warning("Missed note: Bad timing (%s)", timing)
            return "miss"
        if timing <= cls.WEEK7_HIT_WINDOW * cls.WEEK7_SICK_THRESHOLD:
            return "sick"
        if timing <= cls.WEEK7_HIT_WINDOW * cls.WEEK7_GOOD_THRESHOLD:
            return "good"
        if timing <= cls.WEEK7_HIT_WINDOW * cls.WEEK7_BAD_THRESHOLD:
            return "bad"
        if timing <= cls.WEEK7_HIT_WINDOW:
            return "shit"
        logger.warning("Missed note: Bad timing (%s)", timing)
        return "miss"

    @classmethod
    def get_miss_score(
        cls, scoring_system: ScoringSystem | str = ScoringSystem.PBOT1
    ) -> int:
        system = cls._system(scoring_system)
        if system is ScoringSystem.LEGACY:
            return cls.LEGACY_MISS_SCORE
        if system is ScoringSystem.WEEK7:
            return cls.WEEK7_MISS_SCORE
        if system is ScoringSystem.PBOT1:
            return cls.PBOT1_MISS_SCORE
        return 0

    @classmethod
    def tally_completion(cls, tallies: ScoreTallies | None) -> float:
        if tallies is None or tallies.total_notes == 0:
            return 0.0
        completion = (
            tallies.sick + tallies.good - tallies.missed
        ) / tallies.total_notes
        return min(max(completion, 0.0), 1.0)

    @classmethod
    def calculate_rank(cls, score_data: SaveScoreData | None) -> ScoringRank | None:
        if score_data is None or score_data.tallies.total_notes == 0:
            return None
        tallies = score_data.tallies
        if tallies.sick == tallies.total_notes:
            return ScoringRank.PERFECT_GOLD
        completion = cls.tally_completion(tallies)
        if completion == RANK_PERFECT_THRESHOLD:
            return ScoringRank.PERFECT
        if completion >= RANK_EXCELLENT_THRESHOLD:
            return ScoringRank.EXCELLENT
        if completion >= RANK_GREAT_THRESHOLD:
            return ScoringRank.GREAT
        if completion >= RANK_GOOD_THRESHOLD:
            return ScoringRank.GOOD
        return ScoringRank.SHIT


class ScoringRank(str, Enum):
    PERFECT_GOLD = "PERFECT_GOLD"
    PERFECT = "PERFECT"
    EXCELLENT = "EXCELLENT"
    GREAT = "GREAT"
    GOOD = "GOOD"
    SHIT = "SHIT"

    @property
    def value_for_comparison(self) -> int:
        return {
            ScoringRank.PERFECT_GOLD: 5,
            ScoringRank.PERFECT: 4,
            ScoringRank.EXCELLENT: 3,
            ScoringRank.GREAT: 2,
            ScoringRank.GOOD: 1,
            ScoringRank.SHIT: 0,
        }[self]

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, ScoringRank):
            return NotImplemented
        return self.value_for_comparison < other.value_for_comparison

    def __gt__(self, other: object) -> bool:
        if not isinstance(other, ScoringRank):
            return NotImplemented
        return self.value_for_comparison > other.value_for_comparison

    def __le__(self, other: object) -> bool:
        if not isinstance(other, ScoringRank):
            return NotImplemented
        return self.value_for_comparison <= other.value_for_comparison

    def __ge__(self, other: object) -> bool:
        if not isinstance(other, ScoringRank):
            return NotImplemented
        return self.value_for_comparison >= other.value_for_comparison

    def get_music_delay(self) -> float:
        return {
            self.PERFECT_GOLD: 95 / 24,
            self.PERFECT: 95 / 24,
            self.EXCELLENT: 0.0,
            self.GREAT: 5 / 24,
            self.GOOD: 3 / 24,
            self.SHIT: 2 / 24,
        }[self]

    def get_bf_delay(self) -> float:
        return {
            self.PERFECT_GOLD: 95 / 24,
            self.PERFECT: 95 / 24,
            self.EXCELLENT: 97 / 24,
            self.GREAT: 95 / 24,
            self.GOOD: 95 / 24,
            self.SHIT: 95 / 24,
        }[self]

    def get_flash_delay(self) -> float:
        return {
            self.PERFECT_GOLD: 129 / 24,
            self.PERFECT: 129 / 24,
            self.EXCELLENT: 122 / 24,
            self.GREAT: 109 / 24,
            self.GOOD: 107 / 24,
            self.SHIT: 186 / 24,
        }[self]

    def get_highscore_delay(self) -> float:
        return {
            self.PERFECT_GOLD: 140 / 24,
            self.PERFECT: 140 / 24,
            self.EXCELLENT: 140 / 24,
            self.GREAT: 129 / 24,
            self.GOOD: 127 / 24,
            self.SHIT: 207 / 24,
        }[self]

    def get_freeplay_rank_icon_asset(self) -> str:
        return {
            self.PERFECT_GOLD: "PERFECTSICK",
            self.PERFECT: "PERFECT",
            self.EXCELLENT: "EXCELLENT",
            self.GREAT: "GREAT",
            self.GOOD: "GOOD",
            self.SHIT: "LOSS",
        }[self]

    def get_hor_text_asset(self) -> str:
        rank = "PERFECT" if self is self.PERFECT_GOLD else self.value
        if self is self.SHIT:
            rank = "LOSS"
        return "resultScreen/rankText/rankScroll{}".format(rank)

    def get_ver_text_asset(self) -> str:
        rank = "PERFECT" if self is self.PERFECT_GOLD else self.value
        if self is self.SHIT:
            rank = "LOSS"
        return "resultScreen/rankText/rankText{}".format(rank)

    def get_ranking_freeplay_color(self) -> int:
        return {
            self.SHIT: 0xFF6044FF,
            self.GOOD: 0xFFEF8764,
            self.GREAT: 0xFFEAF6FF,
            self.EXCELLENT: 0xFFFDCB42,
            self.PERFECT: 0xFFFF58B4,
            self.PERFECT_GOLD: 0xFFFFB619,
        }[self]

    @staticmethod
    def compare_gt(a: ScoringRank | None, b: ScoringRank | None) -> bool:
        if a is not None and b is None:
            return True
        return a is not None and b is not None and a > b

    @staticmethod
    def compare_gteq(a: ScoringRank | None, b: ScoringRank | None) -> bool:
        if a is not None and b is None:
            return True
        return a is not None and b is not None and a >= b

    @staticmethod
    def compare_lt(a: ScoringRank | None, b: ScoringRank | None) -> bool:
        if a is not None and b is None:
            return True
        return a is not None and b is not None and a < b

    @staticmethod
    def compare_lteq(a: ScoringRank | None, b: ScoringRank | None) -> bool:
        if a is not None and b is None:
            return True
        return a is not None and b is not None and a <= b

    def __str__(self) -> str:
        return self.value
