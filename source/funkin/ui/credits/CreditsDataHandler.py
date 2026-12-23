"""Port of funkin.ui.credits.CreditsDataHandler."""
from __future__ import annotations

import json
from pathlib import Path

from funkin.ui.credits.CreditsData import CreditsData, CreditsDataMember, CreditsDataRole
from funkin.util.AssetRenderer import DEFAULT_ASSET_ROOT

BACKER_PUBLIC_URL = "https://funkin.me/backers"

# #if HARDCODED_CREDITS: "assets/exclude/data/credits.json", otherwise "assets/data/credits.json".
# This port keeps the data in the asset root, so both layouts (and the preload one) are searched.
HARDCODED_CREDITS = False
CREDITS_DATA_PATHS = (
    DEFAULT_ASSET_ROOT / "exclude" / "data" / "credits.json",
    DEFAULT_ASSET_ROOT / "preload" / "data" / "credits.json",
    DEFAULT_ASSET_ROOT / "data" / "credits.json",
)
CREDITS_DATA_PATH = CREDITS_DATA_PATHS[0] if HARDCODED_CREDITS else CREDITS_DATA_PATHS[1]


class CreditsDataHandler:
    BACKER_PUBLIC_URL = BACKER_PUBLIC_URL

    # Nullable because data may fail to parse.
    _credits_data: CreditsData | None = None

    @staticmethod
    def get_fallback() -> CreditsData:
        """If for some reason the full credits won't load, use this hardcoded data
        for the original Funkin' Crew."""
        return CreditsData(
            entries=[
                CreditsDataRole(
                    header="Founders",
                    body=[
                        CreditsDataMember(line="ninjamuffin99"),
                        CreditsDataMember(line="PhantomArcade"),
                        CreditsDataMember(line="Kawai Sprite"),
                        CreditsDataMember(line="evilsk8r"),
                    ],
                )
            ]
        )

    @staticmethod
    def fetch_backer_entries() -> list[str]:
        # TODO (as in the original): Implement a web request.
        return []

    @classmethod
    def get_credits_data(cls) -> CreditsData:
        """CREDITS_DATA getter: loaded lazily from the game folder when needed."""
        if cls._credits_data is None:
            cls._credits_data = cls.parse_credits_data(cls.fetch_credits_data())
            if cls._credits_data is None:
                # CreditsDataMacro's behavior when the JSON can't be fetched or parsed.
                cls._credits_data = cls.get_fallback()
        return cls._credits_data

    @staticmethod
    def fetch_credits_data() -> dict:
        for path in CREDITS_DATA_PATHS:
            if Path(path).is_file():
                return {
                    "fileName": str(path),
                    "contents": Path(path).read_text(encoding="utf-8-sig").strip(),
                }
        return {"fileName": str(CREDITS_DATA_PATH), "contents": None}

    @staticmethod
    def parse_credits_data(file: dict) -> CreditsData | None:
        """json2object parse with ignoreUnknownVariables = false (unknown keys are errors)."""
        if file["contents"] is None:
            return None
        print(f"[CREDITS] Parsing credits data from {file['fileName']}")
        errors: list[str] = []
        try:
            raw = json.loads(file["contents"])
        except ValueError as error:
            errors.append(str(error))
            raw = None
        value = CreditsDataHandler._parse_data(raw, errors) if raw is not None else None
        if errors:
            CreditsDataHandler.print_errors(errors, file["fileName"])
            return None
        return value

    @staticmethod
    def _parse_data(raw, errors: list[str]) -> CreditsData | None:
        if not isinstance(raw, dict):
            errors.append("credits data must be an object")
            return None
        for key in raw:
            if key != "entries":
                errors.append(f"unknown variable '{key}'")
        if not isinstance(raw.get("entries"), list):
            errors.append("variable 'entries' is required and must be an array")
            return None
        entries = []
        for i, entry in enumerate(raw["entries"]):
            if not isinstance(entry, dict):
                errors.append(f"entries[{i}] must be an object")
                continue
            for key in entry:
                if key not in ("header", "body", "appendBackers"):
                    errors.append(f"entries[{i}]: unknown variable '{key}'")
            header = entry.get("header")
            if header is not None and not isinstance(header, str):
                errors.append(f"entries[{i}].header must be a string")
            body = []
            for j, member in enumerate(entry.get("body", [])):
                if not isinstance(member, dict) or not isinstance(member.get("line"), str):
                    errors.append(f"entries[{i}].body[{j}]: 'line' is required and must be a string")
                    continue
                for key in member:
                    if key != "line":
                        errors.append(f"entries[{i}].body[{j}]: unknown variable '{key}'")
                body.append(CreditsDataMember(line=member["line"]))
            append = entry.get("appendBackers", False)
            if not isinstance(append, bool):
                errors.append(f"entries[{i}].appendBackers must be a boolean")
                append = False
            entries.append(CreditsDataRole(header=header, body=body, appendBackers=append))
        return CreditsData(entries=entries)

    @staticmethod
    def print_errors(errors: list[str], id: str = "") -> None:
        print(f"[CREDITS] Failed to parse credits data: {id}")
        for error in errors:
            print(f"  {error}")


def __getattr__(name):  # CreditsDataHandler.CREDITS_DATA
    if name == "CREDITS_DATA":
        return CreditsDataHandler.get_credits_data()
    raise AttributeError(name)
