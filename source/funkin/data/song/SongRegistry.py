"""Local chart loading port based on source/funkin/data/song/SongRegistry.hx."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from funkin.data.song.SongData import (
    SongChartData,
    SongCharacterData,
    SongEventData,
    SongMetadata,
    SongNoteData,
    SongOffsets,
    SongPlayData,
    SongTimeChange,
    SongTimeFormat,
)


@dataclass(frozen=True)
class LoadedSong:
    metadata: SongMetadata
    chart: SongChartData
    difficulty: str
    song_id: str = ""

    @property
    def notes(self) -> list[SongNoteData]:
        return self.chart.get_notes(self.difficulty)


class SongRegistry:
    """Loads a metadata/chart pair from the FNF songs data layout."""

    DATA_PATH = Path("assets") / "data" / "songs"

    @classmethod
    def load_local_chart(
        cls,
        chart_path: Path | str,
        metadata_path: Path | str | None = None,
        difficulty: str = "normal",
    ) -> LoadedSong:
        chart_file = Path(chart_path).expanduser().resolve()
        if chart_file.suffix.lower() == ".osu":
            return cls._load_osu_chart(chart_file, metadata_path, difficulty)
        if chart_file.suffix.lower() in (".sm", ".ssc"):
            return cls._load_stepmania_chart(chart_file, metadata_path, difficulty)
        chart_data = cls._read_json(chart_file)
        if not isinstance(chart_data, dict):
            raise ValueError("chart root must be a JSON object")

        raw_legacy_song = chart_data.get("song")
        if isinstance(raw_legacy_song, dict):
            from funkin.data.song.importer.FNFLegacyData import FNFLegacyData
            from funkin.data.song.importer.FNFLegacyImporter import FNFLegacyImporter

            legacy_data = FNFLegacyData.from_dict(chart_data)
            chart = FNFLegacyImporter.migrate_chart_data(legacy_data, difficulty)
            if metadata_path is None:
                metadata = FNFLegacyImporter.migrate_metadata(
                    legacy_data, difficulty
                )
            else:
                metadata = cls._load_metadata(
                    cls._read_json(Path(metadata_path).expanduser().resolve())
                )
        elif metadata_path is None:
            inferred_metadata_path = cls._metadata_path_for(chart_file)
            metadata = (
                cls._load_metadata(cls._read_json(inferred_metadata_path))
                if inferred_metadata_path.is_file()
                else cls._default_metadata(chart_file, chart_data)
            )
        else:
            metadata = cls._load_metadata(
                cls._read_json(Path(metadata_path).expanduser().resolve())
            )

        if metadata.time_format is not SongTimeFormat.MILLISECONDS:
            raise ValueError(
                "Only millisecond ('ms') chart timestamps are supported by this "
                "runtime; convert this chart's timeFormat before loading"
            )

        if not isinstance(raw_legacy_song, dict):
            chart = cls._load_chart_data(chart_data)
        # The file name decides the variation: <id>-chart-<variation>.json
        variation = chart_file.stem.partition("-chart-")[2]
        if variation:
            metadata.variation = variation
        notes = chart.get_notes(difficulty)
        if not notes:
            raise ValueError(
                "No notes found for difficulty {!r} (or its normal fallback)".format(
                    difficulty
                )
            )
        return LoadedSong(
            metadata=metadata,
            chart=chart,
            difficulty=difficulty,
            song_id=cls._song_id_for_chart(chart_file),
        )

    @classmethod
    def _load_osu_chart(
        cls,
        chart_file: Path,
        metadata_path: Path | str | None,
        difficulty: str,
    ) -> LoadedSong:
        from funkin.data.song.importer.OsuManiaImporter import OsuManiaImporter

        content = chart_file.read_text(encoding="utf-8-sig")
        osu_data = OsuManiaImporter.parse_osu_file(content)
        chart = OsuManiaImporter.migrate_chart_data(osu_data, difficulty)
        if metadata_path is None:
            metadata = OsuManiaImporter.migrate_metadata(osu_data, difficulty)
        else:
            metadata = cls._load_metadata(
                cls._read_json(Path(metadata_path).expanduser().resolve())
            )
        notes = chart.get_notes(difficulty)
        if not notes:
            raise ValueError(
                "No notes found in Osu!Mania chart {!r}".format(str(chart_file))
            )
        return LoadedSong(
            metadata,
            chart,
            difficulty,
            cls._song_id_for_chart(chart_file),
        )

    @classmethod
    def _load_stepmania_chart(
        cls,
        chart_file: Path,
        metadata_path: Path | str | None,
        difficulty: str,
    ) -> LoadedSong:
        from funkin.data.song.importer.StepManiaImporter import StepManiaImporter

        importer = StepManiaImporter()
        step_data = importer.parse_step_mania_file(
            chart_file.read_text(encoding="utf-8-sig")
        )
        chart = importer.migrate_chart_data(step_data)
        if metadata_path is None:
            metadata = importer.migrate_chart_metadata(step_data)
        else:
            metadata = cls._load_metadata(
                cls._read_json(Path(metadata_path).expanduser().resolve())
            )
        selected_difficulty = difficulty
        if selected_difficulty not in chart.notes and difficulty == "normal":
            if chart.notes:
                selected_difficulty = next(iter(chart.notes))
        notes = chart.get_notes(selected_difficulty)
        if not notes:
            raise ValueError(
                "No notes found for difficulty {!r} in StepMania chart {!r}".format(
                    selected_difficulty, str(chart_file)
                )
            )
        return LoadedSong(
            metadata,
            chart,
            selected_difficulty,
            cls._song_id_for_chart(chart_file),
        )

    @staticmethod
    def _song_id_for_chart(chart_file: Path) -> str:
        return chart_file.parent.name or chart_file.stem

    @staticmethod
    def _read_json(path: Path) -> Any:
        with path.open("r", encoding="utf-8") as file:
            return json.load(file)

    @staticmethod
    def _metadata_path_for(chart_path: Path) -> Path:
        chart_name = chart_path.name
        match = re.fullmatch(r"(.+)-chart-(.+)\.json", chart_name)
        if match:  # <id>-chart-<variation>.json -> <id>-metadata-<variation>.json
            variant = chart_path.with_name(
                "{}-metadata-{}.json".format(match[1], match[2])
            )
            base = chart_path.with_name(match[1] + "-metadata.json")
            return variant if variant.is_file() or not base.is_file() else base
        if chart_name.endswith("-chart.json"):
            metadata_name = chart_name[: -len("-chart.json")] + "-metadata.json"
            return chart_path.with_name(metadata_name)
        return chart_path.with_name(chart_path.stem + "-metadata.json")

    @classmethod
    def _load_metadata(cls, data: Any) -> SongMetadata:
        if not isinstance(data, dict):
            raise ValueError("metadata root must be a JSON object")
        from funkin.data.song.migrator.SongDataMigrator import SongDataMigrator

        data = SongDataMigrator.migrate_metadata(data)
        name = data.get("songName", "Unknown")
        artist = data.get("artist", "Unknown")
        if not isinstance(name, str) or not isinstance(artist, str):
            raise ValueError("metadata songName and artist must be strings")

        metadata = SongMetadata(
            name,
            artist,
            charter=data.get("charter"),
            variation=data.get("variation", "default"),
        )
        time_format = data.get("timeFormat", "ms")
        try:
            metadata.time_format = SongTimeFormat(time_format)
        except ValueError as error:
            raise ValueError("unsupported song timeFormat: {!r}".format(time_format)) from error

        raw_changes = data.get("timeChanges", [{"t": 0, "bpm": 100}])
        if not isinstance(raw_changes, list):
            raise ValueError("metadata timeChanges must be a list")
        metadata.time_changes = [
            SongTimeChange.from_dict(change)
            for change in raw_changes
            if isinstance(change, dict)
        ]
        if len(metadata.time_changes) != len(raw_changes):
            raise ValueError("each metadata time change must be an object")

        raw_offsets = data.get("offsets")
        if raw_offsets is not None:
            if not isinstance(raw_offsets, dict):
                raise ValueError("metadata offsets must be an object")
            metadata.offsets = SongOffsets(
                instrumental=float(raw_offsets.get("instrumental", 0.0)),
                alt_instrumentals=dict(raw_offsets.get("altInstrumentals", {})),
                vocals=dict(raw_offsets.get("vocals", {})),
                alt_vocals={
                    key: dict(value)
                    for key, value in raw_offsets.get("altVocals", {}).items()
                },
            )

        raw_play_data = data.get("playData", {})
        if not isinstance(raw_play_data, dict):
            raise ValueError("metadata playData must be an object")
        metadata.play_data = cls._load_play_data(raw_play_data)
        metadata.divisions = data.get("divisions")
        metadata.looped = bool(data.get("looped", False))
        metadata.generated_by = str(data.get("generatedBy", metadata.generated_by))
        return metadata

    @staticmethod
    def _load_play_data(data: dict[str, Any]) -> SongPlayData:
        play_data = SongPlayData()
        play_data.song_variations = list(data.get("songVariations", []))
        play_data.difficulties = list(data.get("difficulties", []))
        raw_characters = data.get("characters", {})
        if not isinstance(raw_characters, dict):
            raise ValueError("playData characters must be an object")
        play_data.characters = SongCharacterData(
            player=raw_characters.get("player", "bf"),
            girlfriend=raw_characters.get("girlfriend", "gf"),
            opponent=raw_characters.get("opponent", "dad"),
            instrumental=raw_characters.get("instrumental", ""),
            alt_instrumentals=list(raw_characters.get("altInstrumentals", [])),
            opponent_vocals=raw_characters.get("opponentVocals"),
            player_vocals=raw_characters.get("playerVocals"),
        )
        play_data.stage = data.get("stage", "mainStage")
        play_data.note_style = data.get("noteStyle", "funkin")
        play_data.ratings = dict(data.get("ratings", {}))
        play_data.album = data.get("album")
        play_data.discord_rpc_image = data.get("discordRPCImage")
        play_data.sticker_pack = data.get("stickerPack")
        play_data.preview_start = float(data.get("previewStart", 0.0))
        play_data.preview_end = float(data.get("previewEnd", 0.2))
        return play_data

    @classmethod
    def _default_metadata(cls, chart_path: Path, chart_data: dict[str, Any]) -> SongMetadata:
        song_name = chart_data.get("songName", chart_path.parent.name)
        artist = chart_data.get("artist", "Unknown")
        bpm = chart_data.get("bpm", 100)
        if isinstance(bpm, bool) or not isinstance(bpm, (int, float)) or bpm <= 0:
            raise ValueError("chart bpm must be a positive number")
        metadata = SongMetadata(str(song_name), str(artist))
        metadata.time_changes = [SongTimeChange(0, float(bpm))]
        return metadata

    @staticmethod
    def _load_chart_data(data: dict[str, Any]) -> SongChartData:
        raw_notes = data.get("notes", {})
        if not isinstance(raw_notes, dict):
            raise ValueError("chart notes must map difficulty IDs to note arrays")
        notes: dict[str, list[SongNoteData]] = {}
        for difficulty, difficulty_notes in raw_notes.items():
            if not isinstance(difficulty_notes, list):
                raise ValueError("chart notes for {!r} must be a list".format(difficulty))
            parsed_notes = []
            for raw_note in difficulty_notes:
                if not isinstance(raw_note, dict):
                    raise ValueError("each chart note must be an object")
                parsed_notes.append(SongNoteData.from_dict(raw_note))
            notes[str(difficulty)] = sorted(parsed_notes, key=lambda note: note.time)

        raw_events = data.get("events", [])
        if not isinstance(raw_events, list):
            raise ValueError("chart events must be a list")
        events = []
        for raw_event in raw_events:
            if not isinstance(raw_event, dict):
                raise ValueError("each chart event must be an object")
            if "t" not in raw_event or not isinstance(raw_event.get("e"), str):
                raise ValueError("chart event requires timestamp 't' and kind 'e'")
            events.append(
                SongEventData(
                    float(raw_event["t"]),
                    raw_event["e"],
                    raw_event.get("v"),
                )
            )
        events.sort(key=lambda event: event.time)

        raw_scroll_speed = data.get("scrollSpeed", {})
        if not isinstance(raw_scroll_speed, dict):
            raise ValueError("chart scrollSpeed must be an object")
        scroll_speed = {
            str(key): float(value) for key, value in raw_scroll_speed.items()
        }
        return SongChartData(scroll_speed, events, notes)