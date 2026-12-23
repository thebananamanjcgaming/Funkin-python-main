"""Legacy song metadata migrations ported from SongDataMigrator.hx."""

from __future__ import annotations

import re
from typing import Any

from funkin.util.Constants import DEFAULT_CHARTER


class SongDataMigrator:
    _VERSION_PATTERN = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:[-+].*)?$")

    @classmethod
    def migrate_metadata(cls, data: dict[str, Any]) -> dict[str, Any]:
        version = data.get("version")
        if version is None:
            return dict(data)
        if not isinstance(version, str):
            raise ValueError("song metadata version must be a semantic version string")
        match = cls._VERSION_PATTERN.fullmatch(version)
        if match is None:
            raise ValueError("invalid song metadata version: {!r}".format(version))
        major, minor, _patch = (int(value) for value in match.groups())

        if major == 2 and minor == 0:
            return cls._migrate_v2_0_0(data)
        if major == 2 and minor == 1:
            return cls._migrate_v2_1_0(data)
        if major == 2 and minor == 2:
            return dict(data)
        raise ValueError(
            "song metadata version {!r} cannot be migrated to 2.2.x".format(
                version
            )
        )

    @staticmethod
    def _base_metadata(data: dict[str, Any]) -> dict[str, Any]:
        result = dict(data)
        result["charter"] = data.get("charter", DEFAULT_CHARTER)
        return result

    @classmethod
    def _migrate_v2_1_0(cls, data: dict[str, Any]) -> dict[str, Any]:
        result = cls._base_metadata(data)
        raw_play_data = data.get("playData", {})
        if not isinstance(raw_play_data, dict):
            raise ValueError("legacy playData must be an object")

        play_data = dict(raw_play_data)
        play_data["noteStyle"] = play_data.pop("noteSkin", "funkin")
        play_data["ratings"] = {"default": 1}
        play_data["album"] = None
        result["playData"] = play_data
        return result

    @classmethod
    def _migrate_v2_0_0(cls, data: dict[str, Any]) -> dict[str, Any]:
        result = cls._base_metadata(data)
        raw_play_data = data.get("playData", {})
        if not isinstance(raw_play_data, dict):
            raise ValueError("legacy playData must be an object")

        play_data = dict(raw_play_data)
        raw_characters = play_data.pop("playableChars", {})
        if not isinstance(raw_characters, dict):
            raise ValueError("legacy playableChars must be an object")
        character_ids = iter(raw_characters)
        player_id = next(character_ids, None)
        player_data = raw_characters.get(player_id) if player_id is not None else None
        if player_id is None or player_data is None:
            characters = {
                "player": "bf",
                "girlfriend": "gf",
                "opponent": "dad",
            }
        else:
            if not isinstance(player_data, dict):
                raise ValueError("legacy playable character must be an object")
            characters = {
                "player": player_id,
                "girlfriend": player_data.get("g", player_data.get("girlfriend", "")),
                "opponent": player_data.get("o", player_data.get("opponent", "")),
                "instrumental": player_data.get("i", player_data.get("inst", "")),
            }

        play_data["characters"] = characters
        play_data["noteStyle"] = play_data.pop("noteSkin", "funkin")
        play_data["ratings"] = {"default": 1}
        play_data["album"] = None
        result["playData"] = play_data
        return result
