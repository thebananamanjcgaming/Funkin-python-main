"""Song data models ported from source/funkin/data/song/SongData.hx."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from funkin.util.Constants import (
    DEFAULT_NOTE_STYLE,
    DEFAULT_PREVIEW_END_TIME,
    DEFAULT_PREVIEW_START_TIME,
    DEFAULT_VARIATION,
    TITLE,
    VERSION,
)


SONG_METADATA_VERSION = "2.2.4"
SONG_CHART_DATA_VERSION = "2.0.0"
SONG_MUSIC_DATA_VERSION = "2.0.0"
DEFAULT_GENERATED_BY = "{} - {}".format(TITLE, VERSION)


class SongTimeFormat(str, Enum):
    TICKS = "ticks"
    FLOAT = "float"
    MILLISECONDS = "ms"


@dataclass
class SongOffsets:
    """Instrumental and vocal offsets, ported from SongData.hx lines 230-337."""

    instrumental: float = 0.0
    alt_instrumentals: dict[str, float] = field(default_factory=dict)
    vocals: dict[str, float] = field(default_factory=dict)
    alt_vocals: dict[str, dict[str, float]] = field(default_factory=dict)

    def get_instrumental_offset(self, instrumental: str | None = None) -> float:
        if not instrumental:
            return self.instrumental
        return self.alt_instrumentals.get(instrumental, self.instrumental)

    def set_instrumental_offset(
        self, value: float, instrumental: str | None = None
    ) -> float:
        if not instrumental:
            self.instrumental = value
        else:
            self.alt_instrumentals[instrumental] = value
        return value

    def get_vocal_offset(
        self, char_id: str, instrumental: str | None = None
    ) -> float:
        if instrumental is None:
            return self.vocals.get(char_id, 0.0)
        return self.alt_vocals.get(instrumental, {}).get(char_id, 0.0)

    def set_vocal_offset(self, char_id: str, value: float) -> float:
        self.vocals[char_id] = value
        return value

    def clone(self) -> SongOffsets:
        # SongOffsets.clone in the Haxe source does not copy altVocals.
        return SongOffsets(
            self.instrumental,
            self.alt_instrumentals.copy(),
            self.vocals.copy(),
        )


class SongMusicData:
    """Music-only metadata, ported from SongData.hx lines 343-421."""

    def __init__(
        self,
        song_name: str,
        artist: str,
        variation: str = DEFAULT_VARIATION,
    ) -> None:
        self.version = SONG_CHART_DATA_VERSION
        self.song_name = song_name
        self.artist = artist
        self.divisions: int | None = None
        self.looped: bool | None = False
        self.generated_by = DEFAULT_GENERATED_BY
        self.time_format = SongTimeFormat.MILLISECONDS
        self.time_changes = [SongTimeChange(0, 100)]
        self.variation = variation or DEFAULT_VARIATION

    def update_version_to_latest(self) -> None:
        self.version = SONG_MUSIC_DATA_VERSION
        self.generated_by = DEFAULT_GENERATED_BY

    def clone(self) -> SongMusicData:
        result = SongMusicData(self.song_name, self.artist, self.variation)
        result.version = self.version
        result.time_format = self.time_format
        result.divisions = self.divisions
        result.time_changes = [change.clone() for change in self.time_changes]
        result.looped = self.looped
        result.generated_by = self.generated_by
        return result

    def __str__(self) -> str:
        return "SongMusicData({} by {}, variation {})".format(
            self.song_name, self.artist, self.variation
        )


class SongPlayData:
    """Gameplay metadata nested in a song's metadata JSON."""

    def __init__(self) -> None:
        self.song_variations: list[str] = []
        self.difficulties: list[str] = []
        self.characters = SongCharacterData("bf", "gf", "dad")
        self.stage = "mainStage"
        self.note_style = DEFAULT_NOTE_STYLE
        self.ratings: dict[str, int] = {}
        self.album: str | None = None
        self.discord_rpc_image: str | None = None
        self.sticker_pack: str | None = None
        self.preview_start = DEFAULT_PREVIEW_START_TIME
        self.preview_end = DEFAULT_PREVIEW_END_TIME

    def clone(self) -> SongPlayData:
        result = SongPlayData()
        result.song_variations = list(self.song_variations)
        result.difficulties = list(self.difficulties)
        result.characters = self.characters.clone()
        result.stage = self.stage
        result.note_style = self.note_style
        result.ratings = self.ratings.copy()
        result.album = self.album
        result.discord_rpc_image = self.discord_rpc_image
        result.sticker_pack = self.sticker_pack
        result.preview_start = self.preview_start
        result.preview_end = self.preview_end
        return result

    def to_dict(self) -> dict[str, Any]:
        character_data: dict[str, Any] = {
            "player": self.characters.player,
            "girlfriend": self.characters.girlfriend,
            "opponent": self.characters.opponent,
            "instrumental": self.characters.instrumental,
            "altInstrumentals": list(self.characters.alt_instrumentals),
        }
        if self.characters.opponent_vocals is not None:
            character_data["opponentVocals"] = list(self.characters.opponent_vocals)
        if self.characters.player_vocals is not None:
            character_data["playerVocals"] = list(self.characters.player_vocals)
        result: dict[str, Any] = {
            "songVariations": list(self.song_variations),
            "difficulties": list(self.difficulties),
            "characters": character_data,
            "stage": self.stage,
            "noteStyle": self.note_style,
            "ratings": self.ratings.copy(),
            "previewStart": self.preview_start,
            "previewEnd": self.preview_end,
        }
        for key, value in (
            ("album", self.album),
            ("discordRPCImage", self.discord_rpc_image),
            ("stickerPack", self.sticker_pack),
        ):
            if value is not None:
                result[key] = value
        return result


class SongMetadata:
    """Top-level song metadata, ported from SongData.hx lines 17-149."""

    def __init__(
        self,
        song_name: str,
        artist: str,
        charter: str | None = None,
        variation: str | None = None,
    ) -> None:
        self.version = SONG_METADATA_VERSION
        self.song_name = song_name
        self.artist = artist
        self.charter = charter
        self.divisions: int | None = None
        self.looped = False
        self.offsets: SongOffsets | None = SongOffsets()
        self.play_data = SongPlayData()
        self.generated_by = DEFAULT_GENERATED_BY
        self.time_format = SongTimeFormat.MILLISECONDS
        self.time_changes = [SongTimeChange(0, 100)]
        self.variation = variation or DEFAULT_VARIATION

    def clone(self) -> SongMetadata:
        result = SongMetadata(
            self.song_name, self.artist, self.charter, self.variation
        )
        result.version = self.version
        result.time_format = self.time_format
        result.divisions = self.divisions
        result.offsets = self.offsets.clone() if self.offsets is not None else SongOffsets()
        result.time_changes = [change.clone() for change in self.time_changes]
        result.looped = self.looped
        result.play_data = self.play_data.clone()
        result.generated_by = self.generated_by
        return result

    def update_version_to_latest(self) -> None:
        self.version = SONG_METADATA_VERSION
        self.generated_by = DEFAULT_GENERATED_BY

    def to_dict(self) -> dict[str, Any]:
        self.update_version_to_latest()
        result: dict[str, Any] = {
            "version": self.version,
            "songName": self.song_name,
            "artist": self.artist,
            "looped": self.looped,
            "playData": self.play_data.to_dict(),
            "generatedBy": self.generated_by,
            "timeFormat": self.time_format.value,
            "timeChanges": [change.to_dict() for change in self.time_changes],
        }
        if self.charter is not None:
            result["charter"] = self.charter
        if self.divisions is not None:
            result["divisions"] = self.divisions
        if self.offsets is not None:
            result["offsets"] = {
                "instrumental": self.offsets.instrumental,
                "altInstrumentals": self.offsets.alt_instrumentals.copy(),
                "vocals": self.offsets.vocals.copy(),
                "altVocals": {
                    key: value.copy()
                    for key, value in self.offsets.alt_vocals.items()
                },
            }
        return result

    def serialize(self, pretty: bool = True) -> str:
        return json.dumps(
            self.to_dict(),
            indent=1 if pretty else None,
            separators=None if pretty else (",", ":"),
        )

    def __str__(self) -> str:
        return "SongMetadata({} by {}, charted by {}, variation {})".format(
            self.song_name, self.artist, self.charter, self.variation
        )

@dataclass
class SongTimeChange:
    """Tempo and time signature at a chart timestamp; Haxe source lines 157-224."""

    time_stamp: float
    bpm: float
    time_signature_num: int = 4
    time_signature_den: int = 4
    beat_time: float | None = None
    beat_tuplets: list[int] = field(default_factory=lambda: [4, 4, 4, 4])

    def __post_init__(self) -> None:
        if self.bpm <= 0:
            raise ValueError("bpm must be positive")
        if self.time_signature_num <= 0 or self.time_signature_den <= 0:
            raise ValueError("time signature values must be positive")
        if self.beat_tuplets is None:
            self.beat_tuplets = [4, 4, 4, 4]

    def clone(self) -> SongTimeChange:
        return SongTimeChange(
            self.time_stamp,
            self.bpm,
            self.time_signature_num,
            self.time_signature_den,
            self.beat_time,
            list(self.beat_tuplets),
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize using the compact field aliases accepted by SongData."""
        data: dict[str, Any] = {
            "t": self.time_stamp,
            "bpm": self.bpm,
            "n": self.time_signature_num,
            "d": self.time_signature_den,
            "bt": list(self.beat_tuplets),
        }
        if self.beat_time is not None:
            data["b"] = self.beat_time
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SongTimeChange:
        if "t" not in data or "bpm" not in data:
            raise ValueError("time change requires 't' and 'bpm'")
        tuplets = data.get("bt", [4, 4, 4, 4])
        if isinstance(tuplets, int):
            tuplets = [tuplets]
        if not isinstance(tuplets, list) or not all(
            isinstance(value, int) and not isinstance(value, bool) and value > 0
            for value in tuplets
        ):
            raise ValueError("'bt' must be a positive integer or list of positive integers")
        return cls(
            time_stamp=float(data["t"]),
            bpm=float(data["bpm"]),
            time_signature_num=int(data.get("n", 4)),
            time_signature_den=int(data.get("d", 4)),
            beat_time=float(data["b"]) if data.get("b") is not None else None,
            beat_tuplets=tuplets,
        )

    def __str__(self) -> str:
        return "SongTimeChange({}ms,{}bpm)".format(self.time_stamp, self.bpm)


@dataclass
class SongCharacterData:
    """Character and vocal-track IDs; Haxe source lines 519-566."""

    player: str = ""
    girlfriend: str = ""
    opponent: str = ""
    instrumental: str = ""
    alt_instrumentals: list[str] = field(default_factory=list)
    opponent_vocals: list[str] | None = None
    player_vocals: list[str] | None = None

    def __post_init__(self) -> None:
        if self.opponent_vocals is None:
            self.opponent_vocals = [self.opponent]
        if self.player_vocals is None:
            self.player_vocals = [self.player]

    def clone(self) -> SongCharacterData:
        # Match the upstream clone contract, which only copies alt instrumentals.
        result = SongCharacterData(
            self.player,
            self.girlfriend,
            self.opponent,
            self.instrumental,
        )
        result.alt_instrumentals = list(self.alt_instrumentals)
        return result


@dataclass
class NoteParamData:
    """Named custom note parameter; Haxe source lines 1423-1441."""

    name: str
    value: Any

    def clone(self) -> NoteParamData:
        return NoteParamData(self.name, self.value)

    def to_dict(self) -> dict[str, Any]:
        return {"n": self.name, "v": self.value}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> NoteParamData:
        if not isinstance(data.get("n"), str) or "v" not in data:
            raise ValueError("note parameter requires string 'n' and value 'v'")
        return cls(data["n"], data["v"])


class SongNoteData:
    """Raw note model and operators ported from SongData.hx lines 1047-1419."""

    def __init__(
        self,
        time: float,
        data: int,
        length: float = 0.0,
        kind: str | None = "",
        params: list[NoteParamData] | None = None,
    ) -> None:
        self._time = float(time)
        self.data = int(data)
        self._length = float(length)
        self._kind = kind or None
        self.params = list(params) if params is not None else []
        self._step_time: float | None = None
        self._step_length: float | None = None

    @property
    def time(self) -> float:
        return self._time

    @time.setter
    def time(self, value: float) -> None:
        self._time = float(value)
        self._step_time = None

    @property
    def length(self) -> float:
        return self._length

    @length.setter
    def length(self, value: float) -> None:
        self._length = float(value)
        self._step_length = None

    @property
    def kind(self) -> str | None:
        return self._kind

    @kind.setter
    def kind(self, value: str | None) -> None:
        self._kind = value or None

    @property
    def is_hold_note(self) -> bool:
        return self.length > 0

    def get_direction(self, strumline_size: int = 4) -> int:
        if strumline_size <= 0:
            raise ValueError("strumline_size must be positive")
        quotient = abs(self.data) // strumline_size
        if self.data < 0:
            quotient = -quotient
        return self.data - quotient * strumline_size

    def get_direction_name(self, strumline_size: int = 4) -> str:
        names = ("Left", "Down", "Up", "Right")
        direction = self.get_direction(strumline_size)
        return names[direction] if 0 <= direction < len(names) else "Unknown"

    def get_strumline_index(self, strumline_size: int = 4) -> int:
        if strumline_size <= 0:
            raise ValueError("strumline_size must be positive")
        return self.data // strumline_size

    def get_must_hit_note(self, strumline_size: int = 4) -> bool:
        return self.get_strumline_index(strumline_size) == 0

    def get_step_time(self, force: bool = False, conductor=None) -> float:
        if self._step_time is not None and not force:
            return self._step_time
        if conductor is None:
            from funkin.Conductor import Conductor

            conductor = Conductor.instance()
        self._step_time = conductor.get_time_in_steps(self.time)
        return self._step_time

    def get_step_length(self, force: bool = False, conductor=None) -> float:
        if self.length <= 0:
            return 0.0
        if self._step_length is not None and not force:
            return self._step_length
        if conductor is None:
            from funkin.Conductor import Conductor

            conductor = Conductor.instance()
        self._step_length = conductor.get_time_in_steps(
            self.time + self.length
        ) - self.get_step_time(conductor=conductor)
        return self._step_length

    def set_step_length(self, value: float, conductor=None) -> None:
        if value <= 0:
            self.length = 0.0
        else:
            if conductor is None:
                from funkin.Conductor import Conductor

                conductor = Conductor.instance()
            end_step = self.get_step_time(conductor=conductor) + value
            self.length = conductor.get_step_time_in_ms(end_step) - self.time
        self._step_length = None

    def clone_params(self) -> list[NoteParamData]:
        return [param.clone() for param in self.params]

    def clone(self) -> SongNoteData:
        return SongNoteData(
            self.time,
            self.data,
            self.length,
            self.kind,
            self.clone_params(),
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize using the aliases defined on SongNoteDataRaw in Haxe."""
        data: dict[str, Any] = {"t": self.time, "d": self.data}
        if self.length != 0:
            data["l"] = self.length
        if self.kind:
            data["k"] = self.kind
        if self.params:
            data["p"] = [param.to_dict() for param in self.params]
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SongNoteData:
        if "t" not in data or "d" not in data:
            raise ValueError("song note requires 't' and 'd'")
        raw_data = data["d"]
        if isinstance(raw_data, bool) or not isinstance(raw_data, int):
            raise ValueError("song note 'd' must be an integer")
        raw_params = data.get("p", [])
        if not isinstance(raw_params, list):
            raise ValueError("song note 'p' must be a list")
        params = [
            NoteParamData.from_dict(param)
            for param in raw_params
            if isinstance(param, dict)
        ]
        if len(params) != len(raw_params):
            raise ValueError("each song note parameter must be an object")
        return cls(
            time=float(data["t"]),
            data=raw_data,
            length=float(data.get("l", 0)),
            kind=data.get("k"),
            params=params,
        )

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, SongNoteData):
            return NotImplemented
        return (
            self.time == other.time
            and self.data == other.data
            and self.length == other.length
            and self.kind == other.kind
            and self.params == other.params
        )

    def __lt__(self, other: SongNoteData) -> bool:
        return self.time < other.time

    def __le__(self, other: SongNoteData) -> bool:
        return self.time <= other.time

    def __gt__(self, other: SongNoteData) -> bool:
        return self.time > other.time

    def __ge__(self, other: SongNoteData) -> bool:
        return self.time >= other.time

    def __str__(self) -> str:
        hold = "[{}ms hold] ".format(self.length) if self.length > 0 else ""
        kind = " [kind: {}]".format(self.kind) if self.kind else ""
        return "SongNoteData({}ms, {}{}{})".format(
            self.time, hold, self.data, kind
        )


class SongChartData:
    """Chart JSON container ported from SongData.hx lines 569-674."""

    def __init__(
        self,
        scroll_speed: dict[str, float] | None = None,
        events: list[SongEventData] | None = None,
        notes: dict[str, list[SongNoteData]] | None = None,
    ) -> None:
        self.version = SONG_CHART_DATA_VERSION
        self.scroll_speed = dict(scroll_speed or {})
        self.events = list(events or [])
        self.notes = {key: list(value) for key, value in (notes or {}).items()}
        self.generated_by = DEFAULT_GENERATED_BY
        self.variation = DEFAULT_VARIATION

    def get_scroll_speed(self, diff: str = "default") -> float:
        result = self.scroll_speed.get(diff, 0.0)
        if result == 0.0 and diff != "default":
            return self.get_scroll_speed("default")
        return 1.0 if result == 0.0 else result

    def set_scroll_speed(self, value: float, diff: str = "default") -> float:
        self.scroll_speed[diff] = value
        return value

    def get_notes(self, diff: str) -> list[SongNoteData]:
        result = self.notes.get(diff)
        if result is None and diff != "normal":
            return self.get_notes("normal")
        return result if result is not None else []

    def set_notes(self, value: list[SongNoteData], diff: str) -> list[SongNoteData]:
        self.notes[diff] = value
        return value

    def update_version_to_latest(self) -> None:
        self.version = SONG_CHART_DATA_VERSION
        self.generated_by = DEFAULT_GENERATED_BY

    def clone(self) -> SongChartData:
        result = SongChartData(
            self.scroll_speed.copy(),
            [event.clone() for event in self.events],
            {
                difficulty: [note.clone() for note in chart_notes]
                for difficulty, chart_notes in self.notes.items()
            },
        )
        result.version = self.version
        result.generated_by = self.generated_by
        result.variation = self.variation
        return result

    def to_dict(self) -> dict[str, Any]:
        self.update_version_to_latest()
        return {
            "version": self.version,
            "scrollSpeed": self.scroll_speed.copy(),
            "events": [event.to_dict() for event in self.events],
            "notes": {
                difficulty: [note.to_dict() for note in chart_notes]
                for difficulty, chart_notes in self.notes.items()
            },
            "generatedBy": self.generated_by,
        }

    def serialize(self, pretty: bool = True) -> str:
        return json.dumps(
            self.to_dict(),
            indent=1 if pretty else None,
            separators=None if pretty else (",", ":"),
        )

    def __str__(self) -> str:
        return "SongChartData({} events, {} difficulties, {})".format(
            len(self.events), len(self.notes), self.generated_by
        )


class SongEventData:
    """Song event model ported from SongData.hx lines 677-1044."""

    def __init__(self, time: float, event_kind: str, value: Any = None) -> None:
        self._time = float(time)
        self.event_kind = event_kind
        self.value = value
        self.activated = False
        self._step_time: float | None = None

    @property
    def time(self) -> float:
        return self._time

    @time.setter
    def time(self, value: float) -> None:
        self._time = float(value)
        self._step_time = None

    def get_step_time(self, force: bool = False, conductor=None) -> float:
        if self._step_time is not None and not force:
            return self._step_time
        if conductor is None:
            from funkin.Conductor import Conductor

            conductor = Conductor.instance()
        self._step_time = conductor.get_time_in_steps(self.time)
        return self._step_time

    def clone(self) -> SongEventData:
        return SongEventData(self.time, self.event_kind, self.value)

    def value_as_struct(self, default_key: str = "key") -> dict[str, Any]:
        if self.value is None:
            return {}
        if isinstance(self.value, dict):
            return self.value
        return {default_key: self.value}

    def get_dynamic(self, key: str) -> Any:
        return self.value.get(key) if isinstance(self.value, dict) else None

    def get_bool(self, key: str) -> bool | None:
        value = self.get_dynamic(key)
        return value if isinstance(value, bool) else None

    def get_int(self, key: str) -> int | None:
        value = self.get_dynamic(key)
        if isinstance(value, bool):
            return None
        if isinstance(value, int):
            return value
        if isinstance(value, str):
            try:
                return int(value)
            except ValueError:
                return None
        return None

    def get_float(self, key: str) -> float | None:
        value = self.get_dynamic(key)
        if isinstance(value, bool):
            return None
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, str):
            try:
                return float(value)
            except ValueError:
                return None
        return None

    def get_string(self, key: str) -> str | None:
        value = self.get_dynamic(key)
        return value if isinstance(value, str) else None

    def get_array(self, key: str) -> list[Any] | None:
        value = self.get_dynamic(key)
        return value if isinstance(value, list) else None

    def get_bool_array(self, key: str) -> list[bool] | None:
        value = self.get_array(key)
        if value is None or any(not isinstance(item, bool) for item in value):
            return None
        return value

    def get_float_array(self, key: str) -> list[float] | None:
        value = self.get_array(key)
        if value is None or any(
            isinstance(item, bool) or not isinstance(item, (int, float))
            for item in value
        ):
            return None
        return [float(item) for item in value]

    def get_string_array(self, key: str) -> list[str] | None:
        value = self.get_array(key)
        if value is None or any(not isinstance(item, str) for item in value):
            return None
        return value

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {"t": self.time, "e": self.event_kind}
        if self.value is not None:
            result["v"] = self.value
        return result

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SongEventData:
        if "t" not in data or not isinstance(data.get("e"), str):
            raise ValueError("song event requires timestamp 't' and kind 'e'")
        return cls(float(data["t"]), data["e"], data.get("v"))

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, SongEventData):
            return NotImplemented
        return (
            self.time == other.time
            and self.event_kind == other.event_kind
            and self.value == other.value
        )

    def __lt__(self, other: SongEventData) -> bool:
        return self.time < other.time

    def __le__(self, other: SongEventData) -> bool:
        return self.time <= other.time

    def __gt__(self, other: SongEventData) -> bool:
        return self.time > other.time

    def __ge__(self, other: SongEventData) -> bool:
        return self.time >= other.time

    def __str__(self) -> str:
        return "SongEventData({}ms, {}: {})".format(
            self.time, self.event_kind, self.value
        )
