"""Conductor timing ported from source/funkin/Conductor.hx."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable

from funkin.data.song.SongData import SongTimeChange
from funkin.util.Constants import (
    DEFAULT_BPM,
    DEFAULT_TIME_SIGNATURE_DEN,
    DEFAULT_TIME_SIGNATURE_NUM,
    MS_PER_SEC,
    SECS_PER_MIN,
    STEPS_PER_BEAT,
)

logger = logging.getLogger("funkin.conductor")


class Signal:
    """Small callback signal matching the add/remove/dispatch behavior of FlxSignal."""

    def __init__(self) -> None:
        self._callbacks: list[Callable[[], None]] = []

    def add(self, callback: Callable[[], None]) -> None:
        if callback not in self._callbacks:
            self._callbacks.append(callback)

    def remove(self, callback: Callable[[], None]) -> None:
        if callback in self._callbacks:
            self._callbacks.remove(callback)

    def dispatch(self) -> None:
        for callback in tuple(self._callbacks):
            callback()


class Conductor:
    """Musical timeline and conversion functions independent of the render/audio engine."""

    _singleton: Conductor | None = None
    measure_hit = Signal()
    beat_hit = Signal()
    step_hit = Signal()

    def __init__(self) -> None:
        self.on_measure_hit = Signal()
        self.on_beat_hit = Signal()
        self.on_step_hit = Signal()
        self.time_changes: list[SongTimeChange] = []
        self.current_time_change: SongTimeChange | None = None
        self.song_position = 0.0
        self.song_position_delta = 0.0
        self.instrumental_offset = 0.0
        self.format_offset = 0.0
        self.global_offset = 0
        self.bpm_override: float | None = None
        self.current_measure = 0
        self.current_beat = 0
        self.current_step = 0
        self.current_measure_time = 0.0
        self.current_beat_time = 0.0
        self.current_step_time = 0.0

    @classmethod
    def instance(cls) -> Conductor:
        if cls._singleton is None:
            cls._singleton = cls()
            cls._bind_singleton(cls._singleton)
        return cls._singleton

    @classmethod
    def reset(cls) -> None:
        if cls._singleton is not None:
            cls._unbind_singleton(cls._singleton)
        cls._singleton = cls()
        cls._bind_singleton(cls._singleton)

    @classmethod
    def _bind_singleton(cls, conductor: Conductor) -> None:
        conductor.on_measure_hit.add(cls.measure_hit.dispatch)
        conductor.on_beat_hit.add(cls.beat_hit.dispatch)
        conductor.on_step_hit.add(cls.step_hit.dispatch)

    @classmethod
    def _unbind_singleton(cls, conductor: Conductor) -> None:
        conductor.on_measure_hit.remove(cls.measure_hit.dispatch)
        conductor.on_beat_hit.remove(cls.beat_hit.dispatch)
        conductor.on_step_hit.remove(cls.step_hit.dispatch)

    @property
    def bpm(self) -> float:
        if self.bpm_override is not None:
            return self.bpm_override
        if self.current_time_change is None:
            return DEFAULT_BPM
        return self.current_time_change.bpm

    @property
    def starting_bpm(self) -> float:
        if self.bpm_override is not None:
            return self.bpm_override
        if not self.time_changes:
            return DEFAULT_BPM
        return self.time_changes[0].bpm

    @property
    def time_signature_numerator(self) -> int:
        if self.current_time_change is None:
            return DEFAULT_TIME_SIGNATURE_NUM
        return self.current_time_change.time_signature_num

    @property
    def time_signature_denominator(self) -> int:
        if self.current_time_change is None:
            return DEFAULT_TIME_SIGNATURE_DEN
        return self.current_time_change.time_signature_den

    @property
    def beat_length_ms(self) -> float:
        return (
            (SECS_PER_MIN / self.bpm)
            * MS_PER_SEC
            * (4 / self.time_signature_denominator)
        )

    @property
    def step_length_ms(self) -> float:
        return self.beat_length_ms / STEPS_PER_BEAT

    @property
    def measure_length_ms(self) -> float:
        return self.beat_length_ms * self.time_signature_numerator

    @property
    def beats_per_measure(self) -> float:
        return float(self.time_signature_numerator)

    @property
    def steps_per_measure(self) -> int:
        return self.time_signature_numerator * STEPS_PER_BEAT

    @property
    def combined_offset(self) -> float:
        return self.instrumental_offset + self.format_offset + self.global_offset

    def force_bpm(self, bpm: float | None) -> None:
        if bpm is not None and bpm <= 0:
            raise ValueError("forced BPM must be positive")
        self.bpm_override = bpm

    def map_time_changes(self, song_time_changes: Iterable[SongTimeChange]) -> None:
        """Sort and map changes to continuous beat positions, as in Haxe mapTimeChanges."""
        self.time_changes = []
        if isinstance(song_time_changes, list):
            song_time_changes.sort(key=lambda change: change.time_stamp)
            ordered_changes = song_time_changes
        else:
            ordered_changes = sorted(
                song_time_changes, key=lambda change: change.time_stamp
            )
        previous: SongTimeChange | None = None

        for change in ordered_changes:
            if change.time_stamp < 0:
                change.time_stamp = 0.0
            if change.time_stamp <= 0 or previous is None:
                change.beat_time = 0.0
            else:
                elapsed_beats = (
                    (change.time_stamp - previous.time_stamp)
                    * previous.bpm
                    / SECS_PER_MIN
                    / MS_PER_SEC
                    * (previous.time_signature_den / 4)
                )
                change.beat_time = round((previous.beat_time or 0.0) + elapsed_beats, 4)
            self.time_changes.append(change)
            previous = change

        if not self.time_changes:
            logger.warning("Conductor mapped no time changes")
        self.update(self.song_position, apply_offsets=False)

    def _time_change_at(self, ms: float) -> SongTimeChange | None:
        if not self.time_changes:
            return None
        position = max(ms, 0.0)
        selected = self.time_changes[0]
        for change in self.time_changes:
            if position < change.time_stamp:
                break
            selected = change
        return selected

    @staticmethod
    def _step_length_for(change: SongTimeChange) -> float:
        return (
            (SECS_PER_MIN / change.bpm)
            * MS_PER_SEC
            * (4 / change.time_signature_den)
            / STEPS_PER_BEAT
        )

    @staticmethod
    def _steps_per_measure_for(change: SongTimeChange) -> int:
        return change.time_signature_num * STEPS_PER_BEAT

    def update(
        self,
        song_position: float | None = None,
        apply_offsets: bool = True,
        force_dispatch: bool = False,
    ) -> None:
        """Update cached musical coordinates from a supplied audio position in ms."""
        position = self.song_position if song_position is None else song_position
        if apply_offsets:
            position += self.combined_offset
        old_measure, old_beat, old_step = (
            self.current_measure,
            self.current_beat,
            self.current_step,
        )
        self.song_position = position
        self.current_time_change = self._time_change_at(position)

        if self.time_changes and position > 0:
            change = self.current_time_change
            assert change is not None
            self.current_step_time = round(
                (change.beat_time or 0.0) * STEPS_PER_BEAT
                + (position - change.time_stamp) / self.step_length_ms,
                6,
            )
            self.current_beat_time = self.current_step_time / STEPS_PER_BEAT
            self.current_measure_time = self.get_time_in_measures(position)
        else:
            self.current_step_time = round(position / self.step_length_ms, 4)
            self.current_beat_time = self.current_step_time / STEPS_PER_BEAT
            self.current_measure_time = self.current_step_time / self.steps_per_measure

        self.current_step = int(self.current_step_time // 1)
        self.current_beat = int(self.current_beat_time // 1)
        self.current_measure = int(self.current_measure_time // 1)

        if force_dispatch or self.current_step != old_step:
            self.on_step_hit.dispatch()
        if force_dispatch or self.current_beat != old_beat:
            self.on_beat_hit.dispatch()
        if force_dispatch or self.current_measure != old_measure:
            self.on_measure_hit.dispatch()

    def get_time_with_delta(self) -> float:
        return self.song_position + self.song_position_delta

    def get_time_in_measures(self, ms: float) -> float:
        if not self.time_changes:
            return ms / self.step_length_ms / self.steps_per_measure
        position = max(ms, 0.0)
        selected = self.time_changes[0]
        result = 0.0
        for index, change in enumerate(self.time_changes):
            if position < change.time_stamp:
                break
            if index == len(self.time_changes) - 1:
                selected = change
                break
            next_change = self.time_changes[index + 1]
            if position < next_change.time_stamp:
                selected = change
                break
            result += (
                (next_change.time_stamp - change.time_stamp)
                / self._step_length_for(change)
                / self._steps_per_measure_for(change)
            )
            selected = next_change
        result += (
            (position - selected.time_stamp)
            / self._step_length_for(selected)
            / self._steps_per_measure_for(selected)
        )
        return result

    def get_measure_time_in_ms(self, measure_time: float) -> float:
        if not self.time_changes:
            return measure_time * self.step_length_ms * self.steps_per_measure
        target = max(measure_time, 0.0)
        previous_measure = 0.0
        previous_change = self.time_changes[0]
        for change in self.time_changes[1:]:
            change_measure = self.get_time_in_measures(change.time_stamp)
            if target < change_measure:
                break
            previous_change = change
            previous_measure = change_measure
        measure_ms = (
            self._step_length_for(previous_change)
            * self._steps_per_measure_for(previous_change)
        )
        return previous_change.time_stamp + (target - previous_measure) * measure_ms

    def get_time_in_steps(self, ms: float) -> float:
        if not self.time_changes:
            return float(int(ms / self.step_length_ms // 1))
        position = max(ms, 0.0)
        selected = self.time_changes[0]
        completed_steps = 0.0
        for index, change in enumerate(self.time_changes):
            if position < change.time_stamp:
                break
            if index == len(self.time_changes) - 1:
                selected = change
                break
            next_change = self.time_changes[index + 1]
            if position < next_change.time_stamp:
                selected = change
                break
            completed_steps += (
                (next_change.beat_time or 0.0) - (change.beat_time or 0.0)
            ) * STEPS_PER_BEAT
            selected = next_change
        return completed_steps + (position - selected.time_stamp) / self._step_length_for(selected)

    def get_step_time_in_ms(self, step_time: float) -> float:
        if not self.time_changes:
            return step_time * self.step_length_ms
        target = max(step_time, 0.0)
        selected = self.time_changes[0]
        elapsed_ms = 0.0
        for index, change in enumerate(self.time_changes):
            change_step = (change.beat_time or 0.0) * STEPS_PER_BEAT
            if target < change_step:
                break
            if index == len(self.time_changes) - 1:
                selected = change
                break
            next_change = self.time_changes[index + 1]
            next_step = (next_change.beat_time or 0.0) * STEPS_PER_BEAT
            if target < next_step:
                selected = change
                break
            elapsed_ms += next_change.time_stamp - change.time_stamp
            selected = next_change
        selected_step = (selected.beat_time or 0.0) * STEPS_PER_BEAT
        return elapsed_ms + (target - selected_step) * self._step_length_for(selected)

    def get_beat_time_in_ms(self, beat_time: float) -> float:
        if not self.time_changes:
            return beat_time * self.step_length_ms * STEPS_PER_BEAT
        selected = self.time_changes[0]
        for change in self.time_changes:
            if beat_time < (change.beat_time or 0.0):
                break
            selected = change
        return selected.time_stamp + (
            beat_time - (selected.beat_time or 0.0)
        ) * self._step_length_for(selected) * STEPS_PER_BEAT

    def get_time_change(self, ms: float) -> SongTimeChange:
        change = self._time_change_at(ms)
        return change if change is not None else SongTimeChange(0.0, DEFAULT_BPM)

    def get_type_length_at_ms(self, ms: float, type: str = "beat") -> float:
        if not self.time_changes:
            return 0.0
        change = self._time_change_at(ms)
        assert change is not None
        beat_length = (
            (SECS_PER_MIN / change.bpm)
            * MS_PER_SEC
            * (4 / change.time_signature_den)
        )
        match type.lower():
            case "measure" | "m":
                return beat_length * change.time_signature_num
            case "step" | "s":
                return beat_length / STEPS_PER_BEAT
            case "beat" | "b":
                return beat_length
            case _:
                return beat_length
