"""FNF Week 7 chart migration ported from FNFLegacyImporter.hx."""

from __future__ import annotations

import json
from typing import Any

from funkin.data.song.SongData import (
    SongChartData,
    SongCharacterData,
    SongEventData,
    SongMetadata,
    SongNoteData,
    SongTimeChange,
)
from funkin.data.song.importer.FNFLegacyData import (
    FNFLegacyData,
    LegacyNoteSection,
    LegacySongData,
)
from funkin.util.Constants import DEFAULT_BPM, DEFAULT_VARIATION


class FNFLegacyImporter:
    STRUMLINE_SIZE = 4
    DIFFICULTIES = ("easy", "normal", "hard")

    @staticmethod
    def parse_legacy_data_raw(contents: str, file_name: str = "raw") -> FNFLegacyData:
        try:
            raw_data: Any = json.loads(contents)
            return FNFLegacyData.from_dict(raw_data)
        except (json.JSONDecodeError, TypeError, ValueError) as error:
            raise ValueError("could not parse legacy chart {!r}: {}".format(file_name, error)) from error

    @classmethod
    def migrate_metadata(
        cls, song_data: FNFLegacyData, difficulty: str = "normal"
    ) -> SongMetadata:
        legacy_song = song_data.song
        metadata = SongMetadata(
            "Import",
            "Unknown",
            "Unknown",
            DEFAULT_VARIATION,
        )
        metadata.generated_by = "Chart Editor Import (FNF Legacy)"
        metadata.play_data.stage = legacy_song.stage_default or "mainStage"
        metadata.song_name = legacy_song.song or "Import"
        metadata.play_data.difficulties = cls._difficulty_ids(
            legacy_song.notes, difficulty
        )
        metadata.play_data.song_variations = []
        metadata.time_changes = cls.rebuild_time_changes(song_data)
        metadata.play_data.characters = SongCharacterData(
            legacy_song.player1 or "bf",
            "gf",
            legacy_song.player2 or "dad",
        )
        return metadata

    @classmethod
    def migrate_chart_data(
        cls, song_data: FNFLegacyData, difficulty: str = "normal"
    ) -> SongChartData:
        legacy_song = song_data.song
        chart = SongChartData({difficulty: 1.0}, [], {difficulty: []})

        if isinstance(legacy_song.notes, list):
            chart.notes[difficulty] = cls.migrate_note_sections(legacy_song.notes)
        else:
            for diff in cls.DIFFICULTIES:
                sections = legacy_song.notes.get(diff)
                if sections is not None:
                    chart.notes[diff] = cls.migrate_note_sections(sections)

        chart.events = cls.rebuild_event_data(song_data)
        if isinstance(legacy_song.speed, dict):
            chart.scroll_speed.update(legacy_song.speed)
        else:
            chart.scroll_speed[difficulty] = legacy_song.speed
        return chart

    @classmethod
    def rebuild_event_data(cls, song_data: FNFLegacyData) -> list[SongEventData]:
        sections = cls._event_sections(song_data.song.notes)
        events: list[SongEventData] = []
        last_must_hit: bool | None = None
        for section in sections:
            if not section.section_notes:
                continue
            if section.must_hit_section != last_must_hit:
                last_must_hit = section.must_hit_section
                events.append(
                    SongEventData(
                        section.section_notes[0].time,
                        "FocusCamera",
                        {"char": 0 if section.must_hit_section else 1},
                    )
                )
        return events

    @classmethod
    def rebuild_time_changes(
        cls, song_data: FNFLegacyData
    ) -> list[SongTimeChange]:
        legacy_song = song_data.song
        changes = [
            SongTimeChange(
                0,
                legacy_song.bpm
                if legacy_song.bpm is not None
                else DEFAULT_BPM,
            )
        ]
        for section in cls._event_sections(legacy_song.notes):
            if section.change_bpm and section.section_notes:
                changes.append(
                    SongTimeChange(
                        section.section_notes[0].time,
                        section.bpm
                        if section.bpm is not None
                        else DEFAULT_BPM,
                    )
                )
        return changes

    @classmethod
    def migrate_note_sections(
        cls, sections: list[LegacyNoteSection]
    ) -> list[SongNoteData]:
        result: list[SongNoteData] = []
        for section in sections:
            for note in section.section_notes:
                note_data = note.data
                if note_data < 0:
                    continue
                if note_data > cls.STRUMLINE_SIZE * 2:
                    note_data %= cls.STRUMLINE_SIZE * 2
                if not section.must_hit_section:
                    if note_data >= cls.STRUMLINE_SIZE:
                        note_data -= cls.STRUMLINE_SIZE
                    else:
                        note_data += cls.STRUMLINE_SIZE
                result.append(
                    SongNoteData(
                        note.time,
                        note_data,
                        note.length,
                        note.get_kind(),
                    )
                )
        return result

    @classmethod
    def _difficulty_ids(
        cls,
        notes: list[LegacyNoteSection] | dict[str, list[LegacyNoteSection]],
        difficulty: str,
    ) -> list[str]:
        if isinstance(notes, list):
            return [difficulty]
        return [diff for diff in cls.DIFFICULTIES if notes.get(diff) is not None]

    @classmethod
    def _event_sections(
        cls, notes: list[LegacyNoteSection] | dict[str, list[LegacyNoteSection]]
    ) -> list[LegacyNoteSection]:
        if isinstance(notes, list):
            return notes
        selected: list[LegacyNoteSection] = []
        for diff in ("normal", "hard", "easy"):
            if notes.get(diff) is not None:
                selected = notes[diff]
        return selected
