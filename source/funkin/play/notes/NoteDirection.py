"""NoteDirection ported from source/funkin/play/notes/NoteDirection.hx."""

from __future__ import annotations

from enum import IntEnum

from funkin.util.Constants import COLOR_NOTES


class NoteDirection(IntEnum):
    LEFT = 0
    DOWN = 1
    UP = 2
    RIGHT = 3

    @classmethod
    def from_int(cls, value: int) -> NoteDirection:
        # Haxe's integer remainder keeps the sign of a negative left operand.
        quotient = abs(value) // 4
        if value < 0:
            quotient = -quotient
        direction = value - quotient * 4
        try:
            return cls(direction)
        except ValueError:
            return cls.LEFT

    @property
    def name(self) -> str:
        return self.name_lower

    @property
    def name_lower(self) -> str:
        return ("left", "down", "up", "right")[int(self)]

    @property
    def name_upper(self) -> str:
        return self.name_lower.upper()

    @property
    def color(self) -> int:
        return COLOR_NOTES[int(self)]

    @property
    def color_name(self) -> str:
        return ("purple", "blue", "green", "red")[int(self)]

    def __str__(self) -> str:
        return self.name_lower
