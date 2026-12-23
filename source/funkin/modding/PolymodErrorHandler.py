"""Port of funkin.modding.PolymodErrorHandler: collects and prints mod problems."""
from __future__ import annotations

errors: list[tuple[str, str, str]] = []  # (severity, code, message)


def on_error(code: str, message: str, severity: str = "error") -> None:
    errors.append((severity, code, message))
    print(f"[POLYMOD {severity.upper()}] {code}: {message}")


def warn(code: str, message: str) -> None:
    on_error(code, message, "warning")


def clear() -> None:
    errors.clear()
