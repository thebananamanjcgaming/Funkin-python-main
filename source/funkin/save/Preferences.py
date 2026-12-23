"""Persistent user options (funkin.save.Preferences), stored inside the save file."""

from __future__ import annotations

import pygame

from funkin.save.Save import Save

DEFAULTS: dict = {
    "downscroll": False,
    "strumlineBackgroundOpacity": 0,
    "flashingLights": True,
    "zoomCamera": True,
    "subtitles": True,
    "debugDisplay": "Off",  # Off / Simple / Advanced
    "debugDisplayBGOpacity": 50,
    "autoPause": True,
    "autoFullscreen": False,
    "unlockedFramerate": False,
    "framerate": 120,
    "globalOffset": 0,
    "volumeLevel": 10,  # 0-10 sound tray steps
    "muted": False,
    # Keyboard bindings, two per note lane (0 = unbound).
    "noteKeys": {
        "LEFT": [pygame.K_LEFT, pygame.K_a],
        "DOWN": [pygame.K_DOWN, pygame.K_s],
        "UP": [pygame.K_UP, pygame.K_w],
        "RIGHT": [pygame.K_RIGHT, pygame.K_d],
    },
}


class Preferences:
    @staticmethod
    def _options() -> dict:
        return Save.instance().data.setdefault("options", {})

    @staticmethod
    def get(name: str):
        value = Preferences._options().get(name, DEFAULTS[name])
        if name == "noteKeys":  # tolerate hand-edited / partial saves
            merged = {lane: list(keys) for lane, keys in DEFAULTS["noteKeys"].items()}
            for lane, keys in (value or {}).items():
                if lane in merged and isinstance(keys, list) and len(keys) == 2:
                    merged[lane] = [int(k) for k in keys]
            return merged
        return value

    @staticmethod
    def set(name: str, value, flush: bool = True) -> None:
        Preferences._options()[name] = value
        if flush:
            Save.instance().flush()

    @staticmethod
    def frame_limit() -> int:
        """Value for Clock.tick(): 0 means unlimited."""
        if Preferences.get("unlockedFramerate"):
            return 0
        return max(30, int(Preferences.get("framerate")))

    @staticmethod
    def reset_note_keys() -> None:
        Preferences.set("noteKeys", {k: list(v) for k, v in DEFAULTS["noteKeys"].items()})
