"""Port of funkin.ui.credits.CreditsDataMacro.

The original is a Haxe compile-time macro (HARDCODED_CREDITS bakes credits.json into the
build). A Python port has no compile step, so this keeps the same fetch -> parse -> fallback
logic as a plain function; CreditsDataHandler.get_credits_data() already does the same thing
lazily at runtime, so nothing else needs to call this.
"""
from __future__ import annotations

import json

from funkin.ui.credits.CreditsData import CreditsData, CreditsDataMember, CreditsDataRole
from funkin.ui.credits.CreditsDataHandler import CreditsDataHandler


def fetch_json() -> str | None:
    file = CreditsDataHandler.fetch_credits_data()
    return file["contents"]


def parse_json(text: str) -> CreditsData | None:
    # "TODO: Use something with better validation" (as in the original): plain json parse.
    try:
        raw = json.loads(text)
        return CreditsData(
            entries=[
                CreditsDataRole(
                    header=e.get("header"),
                    body=[CreditsDataMember(line=m["line"]) for m in e.get("body", [])],
                    appendBackers=e.get("appendBackers", False),
                )
                for e in raw["entries"]
            ]
        )
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        print(f" ERROR  Failed to parse JSON data for credits.\n{error}")
        return None


def debug_print(data: CreditsData | None) -> None:
    if data is None:
        print(" INFO  CreditsData(NULL)")
    elif not data.entries:
        print(" INFO  CreditsData(EMPTY)")
    else:
        lines = sum(len(entry.body) for entry in data.entries)
        print(f" INFO  CreditsData({len(data.entries)} entries containing {lines} lines)")


def load_credits_data() -> CreditsData:
    print(" INFO  Hardcoding credits data...")
    text = fetch_json()
    if text is None:
        print(" WARNING  Could not fetch JSON data for credits.")
        return CreditsDataHandler.get_fallback()
    data = parse_json(text)
    if data is None:
        print(" WARNING  Could not parse JSON data for credits.")
        return CreditsDataHandler.get_fallback()
    debug_print(data)
    return data
