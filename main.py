"""Project entry point: play the port or run development checks."""

import argparse
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

print("Initializing compilation, asset caching/preloading, and boot sequence.")

PROJECT_ROOT = Path(__file__).resolve().parent
SOURCE_ROOT = PROJECT_ROOT / "source"
TEST_ROOT = PROJECT_ROOT / "tests"
PORTED_MODULES = (
    ("Conductor", "funkin.Conductor"),
    ("Application startup", "Main"),
    ("Main menu", "funkin.ui.mainmenu.MainMenuState"),
    ("Title screen", "funkin.ui.title.TitleState"),
    ("Freeplay chart browser", "funkin.ui.freeplay.FreeplayState"),
    ("Story week menu", "funkin.ui.story.StoryMenuState"),
    ("Options menu", "funkin.ui.options.OptionsState"),
    ("Credits menu", "funkin.ui.credits.CreditsState"),
    ("Math utilities", "funkin.util.MathUtil"),
    ("Gameplay state", "funkin.play.PlayState"),
    ("Asset-backed rendering", "funkin.util.AssetRenderer"),
    ("Music and sound playback", "funkin.util.AudioManager"),
    ("Song data", "funkin.data.song.SongData"),
    ("Song registry", "funkin.data.song.SongRegistry"),
    ("Song data version migrations", "funkin.data.song.migrator.SongDataMigrator"),
    ("Song editing utilities", "funkin.data.song.SongDataUtils"),
    ("Note stacking utilities", "funkin.data.song.SongNoteDataUtils"),
    ("Clipboard support", "funkin.util.ClipboardUtil"),
    ("FNF legacy chart importer", "funkin.data.song.importer.FNFLegacyImporter"),
    ("Osu!Mania chart importer", "funkin.data.song.importer.OsuManiaImporter"),
    ("Osu!Mania data models", "funkin.data.song.importer.OsuManiaData"),
    ("StepMania chart importer", "funkin.data.song.importer.StepManiaImporter"),
    ("StepMania data models", "funkin.data.song.importer.StepManiaData"),
    ("Note direction", "funkin.play.notes.NoteDirection"),
    ("Scoring", "funkin.play.scoring.Scoring"),
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Launch the Python source port or run development checks."
    )
    parser.add_argument(
        "--skip-tests",
        action="store_true",
        help="with --check, only import-check the currently ported modules",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="import-check ported modules and run the test suite instead of starting the game",
    )
    parser.add_argument(
        "--chart",
        type=Path,
        help="FNF chart JSON, Osu!Mania .osu, or StepMania .sm/.ssc file",
    )
    parser.add_argument("--metadata", type=Path, help="matching song metadata JSON file")
    parser.add_argument(
        "--difficulty",
        default="normal",
        help="chart difficulty ID (default: normal)",
    )
    return parser.parse_args()


def check_modules() -> bool:
    print("Checking translated modules:")
    success = True
    for label, module_name in PORTED_MODULES:
        try:
            importlib.import_module(module_name)
        except (ImportError, SyntaxError) as error:
            print("  FAIL  {} ({}): {}".format(label, module_name, error))
            success = False
        else:
            print("  OK    {} ({})".format(label, module_name))
    return success


def run_tests() -> int:
    environment = os.environ.copy()
    existing_path = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = str(SOURCE_ROOT)
    if existing_path:
        environment["PYTHONPATH"] += os.pathsep + existing_path

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "unittest",
            "discover",
            "-s",
            str(TEST_ROOT),
            "-v",
        ],
        cwd=str(PROJECT_ROOT),
        env=environment,
        check=False,
    )
    return result.returncode


def main() -> int:
    args = parse_args()
    if not SOURCE_ROOT.is_dir():
        print("Source directory not found: {}".format(SOURCE_ROOT), file=sys.stderr)
        return 2

    sys.path.insert(0, str(SOURCE_ROOT))
    if args.check or args.skip_tests:
        if not check_modules():
            return 1

        if not args.skip_tests:
            print("\nRunning source-port tests:")
            if run_tests() != 0:
                return 1

        print("\nSource-port checks passed.")
        return 0

    try:
        import pygame  # noqa: F401
    except ModuleNotFoundError as error:
        if error.name != "pygame":
            raise
        print(
            "Pygame is required. Install project dependencies with "
            "'python -m pip install -e .'",
            file=sys.stderr,
        )
        return 2

    try:
        from Main import run

        return run(
            chart_path=args.chart,
            metadata_path=args.metadata,
            difficulty=args.difficulty,
        )
    except (
        OSError,
        UnicodeError,
        json.JSONDecodeError,
        ValueError,
        RuntimeError,
        pygame.error,
    ) as error:
        print("Could not start the game: {}".format(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
