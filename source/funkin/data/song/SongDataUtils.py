"""Song editing operations ported from SongDataUtils.hx."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from funkin.data.song.SongData import SongEventData, SongNoteData, SongTimeChange


@dataclass
class SongClipboardItems:
    notes: list[SongNoteData]
    events: list[SongEventData]
    valid: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "notes": [note.to_dict() for note in self.notes],
            "events": [event.to_dict() for event in self.events],
        }

    @classmethod
    def from_dict(cls, data: Any) -> SongClipboardItems:
        if not isinstance(data, dict):
            raise ValueError("clipboard data must be an object")
        notes = data.get("notes")
        events = data.get("events")
        if not isinstance(notes, list) or not isinstance(events, list):
            raise ValueError("clipboard data requires notes and events arrays")
        if not all(isinstance(item, dict) for item in notes + events):
            raise ValueError("clipboard notes and events must be objects")
        valid = data.get("valid", True)
        if not isinstance(valid, bool):
            raise ValueError("clipboard valid flag must be a boolean")
        return cls(
            [SongNoteData.from_dict(item) for item in notes],
            [SongEventData.from_dict(item) for item in events],
            valid,
        )


class SongDataUtils:
    @staticmethod
    def offset_song_note_data(
        notes: list[SongNoteData], offset: float
    ) -> list[SongNoteData]:
        return [
            SongNoteData(note.time + offset, note.data, note.length, note.kind)
            for note in notes
        ]

    @staticmethod
    def offset_song_event_data(
        events: list[SongEventData], offset: float
    ) -> list[SongEventData]:
        return [
            SongEventData(event.time + offset, event.event_kind, event.value)
            for event in events
        ]

    @staticmethod
    def clamp_song_note_data(
        notes: list[SongNoteData], start_time: float, end_time: float
    ) -> list[SongNoteData]:
        return [
            note for note in notes if start_time <= note.time <= end_time
        ]

    @staticmethod
    def clamp_song_event_data(
        events: list[SongEventData], start_time: float, end_time: float
    ) -> list[SongEventData]:
        return [
            event for event in events if start_time <= event.time <= end_time
        ]

    @staticmethod
    def subtract_notes(
        notes: list[SongNoteData], subtrahend: list[SongNoteData]
    ) -> list[SongNoteData]:
        if not notes or not subtrahend:
            return notes
        return [note for note in notes if note not in subtrahend]

    @staticmethod
    def subtract_events(
        events: list[SongEventData], subtrahend: list[SongEventData]
    ) -> list[SongEventData]:
        if not events or not subtrahend:
            return events
        return [event for event in events if event not in subtrahend]

    @staticmethod
    def flip_notes(
        notes: list[SongNoteData], strumline_size: int = 4
    ) -> list[SongNoteData]:
        if strumline_size <= 0:
            raise ValueError("strumline_size must be positive")
        return [
            SongNoteData(
                note.time,
                note.data + strumline_size
                if note.data < strumline_size
                else note.data - strumline_size,
                note.length,
                note.kind,
            )
            for note in notes
        ]

    @classmethod
    def mirror_notes(
        cls,
        notes: list[SongNoteData],
        strumline_size: int = 4,
        flip: bool = False,
        mirror_x: bool = True,
        mirror_y: bool = True,
    ) -> list[SongNoteData]:
        if strumline_size <= 0:
            raise ValueError("strumline_size must be positive")
        if not notes:
            return []

        min_time = max_time = notes[0].time
        min_strumline = max_strumline = notes[0].data
        for note in notes:
            if flip:
                min_strumline = min(min_strumline, note.data)
                max_strumline = max(max_strumline, note.data)
            min_time = min(min_time, note.time)
            max_time = max(max_time, note.time)

        time_midpoint = min_time + (max_time - min_time) / 2
        source_notes = notes
        if flip and min_strumline < strumline_size < max_strumline:
            source_notes = cls.flip_notes(notes, strumline_size)

        result: list[SongNoteData] = []
        for note in source_notes:
            data = note.data
            time = note.time
            if mirror_x:
                if data < strumline_size:
                    data = strumline_size - 1 - data
                else:
                    data = strumline_size + strumline_size * 2 - 1 - data
            if mirror_y:
                time = 2 * time_midpoint - time
            result.append(SongNoteData(time, data, note.length, note.kind))
        return result

    @classmethod
    def build_note_clipboard(
        cls, notes: list[SongNoteData], time_offset: int | None = None
    ) -> list[SongNoteData]:
        if not notes:
            return notes
        if time_offset is None:
            time_offset = int(notes[0].time)
        return cls.offset_song_note_data(cls.sort_notes(notes), -time_offset)

    @classmethod
    def build_event_clipboard(
        cls, events: list[SongEventData], time_offset: int | None = None
    ) -> list[SongEventData]:
        if not events:
            return events
        if time_offset is None:
            time_offset = int(events[0].time)
        return cls.offset_song_event_data(cls.sort_events(events), -time_offset)

    @staticmethod
    def sort_notes(
        notes: list[SongNoteData], desc: bool = False
    ) -> list[SongNoteData]:
        notes.sort(key=lambda note: note.time, reverse=desc)
        return notes

    @staticmethod
    def sort_events(
        events: list[SongEventData], desc: bool = False
    ) -> list[SongEventData]:
        events.sort(key=lambda event: event.time, reverse=desc)
        return events

    @staticmethod
    def sort_time_changes(
        time_changes: list[SongTimeChange], desc: bool = False
    ) -> list[SongTimeChange]:
        time_changes.sort(key=lambda change: change.time_stamp, reverse=desc)
        return time_changes

    @staticmethod
    def write_items_to_clipboard(data: SongClipboardItems) -> None:
        from funkin.util.ClipboardUtil import ClipboardUtil

        ClipboardUtil.set_clipboard(json.dumps(data.to_dict(), indent=1))

    @staticmethod
    def read_items_from_clipboard() -> SongClipboardItems:
        from funkin.util.ClipboardUtil import ClipboardUtil

        contents = ClipboardUtil.get_clipboard()
        try:
            return SongClipboardItems.from_dict(json.loads(contents))
        except (json.JSONDecodeError, TypeError, ValueError) as error:
            raise ValueError("clipboard does not contain valid song data") from error

    @staticmethod
    def get_notes_in_time_range(
        notes: list[SongNoteData], start: float, end: float
    ) -> list[SongNoteData]:
        return [note for note in notes if start <= note.time <= end]

    @staticmethod
    def get_events_in_time_range(
        events: list[SongEventData], start: float, end: float
    ) -> list[SongEventData]:
        return [event for event in events if start <= event.time <= end]

    @staticmethod
    def get_notes_in_data_range(
        notes: list[SongNoteData], start: int, end: int
    ) -> list[SongNoteData]:
        return [note for note in notes if start <= note.data <= end]

    @staticmethod
    def get_notes_with_data(
        notes: list[SongNoteData], data: list[int]
    ) -> list[SongNoteData]:
        allowed = set(data)
        return [note for note in notes if note.data in allowed]

    @staticmethod
    def get_events_with_kind(
        events: list[SongEventData], kinds: list[str]
    ) -> list[SongEventData]:
        allowed = set(kinds)
        return [event for event in events if event.event_kind in allowed]
