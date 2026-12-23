"""Port of funkin.ui.credits.CreditsData (the typedefs)."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class CreditsDataMember:
    """A member of a specific person on the Funkin' Crew."""

    line: str


@dataclass
class CreditsDataRole:
    """The members of a specific role on the Funkin' Crew."""

    header: str | None = None                                  # @:optional
    body: list[CreditsDataMember] = field(default_factory=list)  # @:optional @:default([])
    appendBackers: bool = False                                # @:optional @:default(false)


@dataclass
class CreditsData:
    """The members of the Funkin' Crew, organized by their roles."""

    entries: list[CreditsDataRole] = field(default_factory=list)
