"""Legacy chart structures ported from FNFLegacyData.hx."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


def _number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("{} must be a number".format(label))
    return float(value)


def _sections(value: Any, label: str) -> list[LegacyNoteSection]:
    if not isinstance(value, list):
        raise ValueError("{} must be an array of note sections".format(label))
    return [LegacyNoteSection.from_dict(item) for item in value]


@dataclass
class LegacyNote:
    time: float
    data: int
    length: float = 0.0
    alt: bool = False

    @classmethod
    def from_array(cls, value: Any, label: str) -> LegacyNote:
        if not isinstance(value, list) or len(value) < 2:
            raise ValueError("{} must contain at least time and direction".format(label))
        time = _number(value[0], label + " time")
        raw_data = value[1]
        if isinstance(raw_data, bool) or not isinstance(raw_data, int):
            raise ValueError("{} direction must be an integer".format(label))
        length = _number(value[2], label + " sustain length") if len(value) > 2 and value[2] is not None else 0.0
        alt = value[3] if len(value) > 3 and value[3] is not None else False
        if not isinstance(alt, bool):
            raise ValueError("{} alt flag must be a boolean".format(label))
        return cls(time, raw_data, length, alt)

    def get_kind(self) -> str:
        return "alt" if self.alt else ""


@dataclass
class LegacyNoteSection:
    must_hit_section: bool
    section_notes: list[LegacyNote]
    type_of_section: int | None = None
    length_in_steps: int | None = None
    change_bpm: bool | None = None
    bpm: float | None = None

    @classmethod
    def from_dict(cls, value: Any) -> LegacyNoteSection:
        if not isinstance(value, dict):
            raise ValueError("legacy note section must be an object")
        must_hit = value.get("mustHitSection", False)
        if not isinstance(must_hit, bool):
            raise ValueError("mustHitSection must be a boolean")
        raw_notes = value.get("sectionNotes", [])
        if not isinstance(raw_notes, list):
            raise ValueError("sectionNotes must be an array")
        notes = [
            LegacyNote.from_array(note, "sectionNotes[{}]".format(index))
            for index, note in enumerate(raw_notes)
        ]
        change_bpm = value.get("changeBPM")
        if change_bpm is not None and not isinstance(change_bpm, bool):
            raise ValueError("changeBPM must be a boolean")
        bpm = value.get("bpm")
        if bpm is not None:
            bpm = _number(bpm, "section bpm")
        return cls(
            must_hit_section=must_hit,
            section_notes=notes,
            type_of_section=value.get("typeOfSection"),
            length_in_steps=value.get("lengthInSteps"),
            change_bpm=change_bpm,
            bpm=bpm,
        )


@dataclass
class LegacySongData:
    player1: str
    player2: str
    speed: float | dict[str, float]
    stage_default: str | None
    bpm: float
    notes: list[LegacyNoteSection] | dict[str, list[LegacyNoteSection]]
    song: str

    @classmethod
    def from_dict(cls, value: Any) -> LegacySongData:
        if not isinstance(value, dict):
            raise ValueError("legacy song must be an object")
        raw_speed = value.get("speed", 1.0)
        if isinstance(raw_speed, dict):
            speed = {
                str(key): _number(item, "scroll speed {!r}".format(key))
                for key, item in raw_speed.items()
                if key in ("easy", "normal", "hard")
            }
        else:
            speed = _number(raw_speed, "scroll speed")

        raw_notes = value.get("notes", [])
        if isinstance(raw_notes, list):
            notes: list[LegacyNoteSection] | dict[str, list[LegacyNoteSection]] = _sections(
                raw_notes, "song notes"
            )
        elif isinstance(raw_notes, dict):
            notes = {
                str(key): _sections(item, "song notes {!r}".format(key))
                for key, item in raw_notes.items()
                if key in ("easy", "normal", "hard")
            }
        else:
            raise ValueError("song notes must be an array or difficulty object")

        stage_default = value.get("stageDefault")
        if stage_default is not None and not isinstance(stage_default, str):
            raise ValueError("stageDefault must be a string")
        player1 = value.get("player1", "bf")
        player2 = value.get("player2", "dad")
        song = value.get("song", "Import")
        if not all(isinstance(item, str) for item in (player1, player2, song)):
            raise ValueError("song name and character IDs must be strings")

        return cls(
            player1=player1,
            player2=player2,
            speed=speed,
            stage_default=stage_default,
            bpm=_number(value.get("bpm", 100), "song bpm"),
            notes=notes,
            song=song,
        )


@dataclass
class FNFLegacyData:
    song: LegacySongData

    @classmethod
    def from_dict(cls, value: Any) -> FNFLegacyData:
        if not isinstance(value, dict) or "song" not in value:
            raise ValueError("legacy chart must contain a song object")
        return cls(LegacySongData.from_dict(value["song"]))
