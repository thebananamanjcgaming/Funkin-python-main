"""Osu!Mania parser and chart migration ported from OsuManiaImporter.hx."""

from __future__ import annotations

from typing import Any

from funkin.data.song.SongData import (
    SongChartData,
    SongCharacterData,
    SongMetadata,
    SongNoteData,
    SongTimeChange,
)
from funkin.data.song.importer.OsuManiaData import ManiaHitObject, TimingPoint
from funkin.util.Constants import DEFAULT_ARTIST, DEFAULT_BPM, DEFAULT_CHARTER


class OsuManiaImporter:
    NON_CSV_SECTIONS = {"General", "Editor", "Metadata", "Difficulty"}
    STRUMLINE_SIZE = 4
    DEFAULT_SCROLL_SPEED = 1.0

    @classmethod
    def parse_osu_file(cls, content: str) -> dict[str, Any]:
        result: dict[str, Any] = {}
        current_section: str | None = None
        for line_number, raw_line in enumerate(content.splitlines(), start=1):
            line = raw_line.strip()
            if not line or line.startswith("//"):
                continue
            if line.startswith("[") and line.endswith("]"):
                current_section = line[1:-1]
                result[current_section] = (
                    {} if current_section in cls.NON_CSV_SECTIONS else []
                )
                continue
            if current_section is None:
                continue
            if current_section in cls.NON_CSV_SECTIONS:
                if ":" not in line:
                    raise ValueError(
                        "invalid key/value at .osu line {}".format(line_number)
                    )
                key, raw_value = line.split(":", 1)
                result[current_section][key.strip()] = cls._parse_value(
                    raw_value.strip()
                )
            else:
                result[current_section].append(line)
        return result

    @staticmethod
    def _parse_value(value: str) -> Any:
        try:
            if "." in value:
                return float(value)
            return int(value)
        except ValueError:
            return value

    @classmethod
    def migrate_metadata(
        cls, song_data: dict[str, Any], difficulty: str = "normal"
    ) -> SongMetadata:
        metadata_source = song_data.get("Metadata", {})
        difficulty_source = song_data.get("Difficulty", {})
        artist = (
            metadata_source.get("ArtistUnicode")
            or metadata_source.get("Artist")
            or DEFAULT_ARTIST
        )
        charter = metadata_source.get("Creator") or DEFAULT_CHARTER
        title = (
            metadata_source.get("TitleUnicode")
            or metadata_source.get("Title")
            or "Import"
        )
        metadata = SongMetadata("Import", str(artist), str(charter))
        metadata.generated_by = "Chart Editor Import (Osu!Mania)"
        metadata.play_data.stage = "mainStage"
        metadata.song_name = str(title)
        metadata.play_data.difficulties = [difficulty]
        metadata.play_data.song_variations = []
        metadata.time_changes = cls.rebuild_time_changes(song_data)
        metadata.play_data.characters = SongCharacterData("bf", "gf", "dad")
        raw_rating = difficulty_source.get("OverallDifficulty", 0)
        metadata.play_data.ratings[difficulty] = int(raw_rating)
        return metadata

    @classmethod
    def rebuild_time_changes(
        cls, song_data: dict[str, Any]
    ) -> list[SongTimeChange]:
        points = cls._parse_timing_points(song_data.get("TimingPoints", []))
        bpm_points = [point for point in points if point.uninherited == 1]
        if not bpm_points:
            return [SongTimeChange(0, DEFAULT_BPM)]
        return [
            SongTimeChange(
                0 if index == 0 else point.time,
                point.bpm if point.bpm is not None else DEFAULT_BPM,
            )
            for index, point in enumerate(bpm_points)
        ]

    @classmethod
    def migrate_chart_data(
        cls, song_data: dict[str, Any], difficulty: str = "normal"
    ) -> SongChartData:
        difficulty_source = song_data.get("Difficulty", {})
        raw_key_count = difficulty_source.get("CircleSize", 4)
        if isinstance(raw_key_count, bool) or not isinstance(raw_key_count, (int, float)):
            raise ValueError("Osu!Mania CircleSize must be a number")
        key_count = int(raw_key_count)
        if key_count <= 0:
            raise ValueError("Osu!Mania CircleSize must be positive")

        hit_objects = cls._parse_hit_objects(
            song_data.get("HitObjects", []), key_count
        )
        notes = cls._convert_notes(hit_objects, key_count)
        return SongChartData(
            {difficulty: cls.DEFAULT_SCROLL_SPEED},
            [],
            {difficulty: notes},
        )

    @staticmethod
    def _parse_timing_points(lines: Any) -> list[TimingPoint]:
        if not isinstance(lines, list):
            raise ValueError("Osu!Mania TimingPoints must be an array")
        result = []
        for index, line in enumerate(lines):
            if not isinstance(line, str):
                raise ValueError("Osu!Mania timing point must be text")
            parts = line.split(",")
            if len(parts) < 8:
                raise ValueError(
                    "Osu!Mania timing point {} has fewer than 8 fields".format(index)
                )
            try:
                result.append(
                    TimingPoint(
                        float(parts[0]),
                        float(parts[1]),
                        int(parts[2]),
                        int(parts[3]),
                        int(parts[4]),
                        int(parts[5]),
                        int(parts[6]),
                        int(parts[7]),
                    )
                )
            except ValueError as error:
                raise ValueError(
                    "Osu!Mania timing point {} contains an invalid number".format(
                        index
                    )
                ) from error
        return result

    @staticmethod
    def _parse_hit_objects(
        lines: Any, columns: int
    ) -> list[ManiaHitObject]:
        if not isinstance(lines, list):
            raise ValueError("Osu!Mania HitObjects must be an array")
        result = []
        for index, line in enumerate(lines):
            if not isinstance(line, str):
                raise ValueError("Osu!Mania hit object must be text")
            parts = line.split(",")
            if len(parts) < 5:
                raise ValueError(
                    "Osu!Mania hit object {} has fewer than 5 fields".format(index)
                )
            try:
                x = int(parts[0])
                time = int(parts[2])
                kind = int(parts[3])
                column = int(x / (512 / columns))
                hold_duration = 0
                if kind & 128:
                    hold_end = int(parts[5].split(":", 1)[0])
                    hold_duration = hold_end - time
                result.append(ManiaHitObject(time, column, hold_duration))
            except (IndexError, ValueError, ZeroDivisionError) as error:
                raise ValueError(
                    "Osu!Mania hit object {} contains invalid data".format(index)
                ) from error
        return result

    @classmethod
    def _convert_notes(
        cls, hit_objects: list[ManiaHitObject], key_count: int
    ) -> list[SongNoteData]:
        result = []
        for hit_object in hit_objects:
            data = hit_object.column % (key_count * 2)
            if key_count <= cls.STRUMLINE_SIZE:
                data -= cls.STRUMLINE_SIZE
                offset = abs(key_count - cls.STRUMLINE_SIZE)
                data += key_count + offset
            result.append(
                SongNoteData(
                    hit_object.time,
                    data,
                    hit_object.hold_duration,
                    "",
                )
            )
        return result
