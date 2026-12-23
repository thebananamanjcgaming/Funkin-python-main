# Friday Night Funkin' Python source port

This repository is a source-port project: Python modules follow the Haxe
project's `source/funkin/...` package layout and preserve source responsibilities
and data semantics. It is not a standalone remake or a Haxe-to-Python
syntax-renaming exercise.

## Port status

| Haxe source | Python port | Status |
| --- | --- | --- |
| `source/Main.hx` | `source/Main.py` | Pygame startup, title/main-menu transitions, chart selection, and gameplay startup; HaxeFlixel save, mod, and window setup are not ported |
| `source/funkin/ui/title/TitleState.hx` | `source/funkin/ui/title/TitleState.py` | Beat-timed title intro, Enter-to-begin prompt, confirm transition, and persistent menu music |
| `source/funkin/ui/mainmenu/MainMenuState.hx` | `source/funkin/ui/mainmenu/MainMenuState.py` | Source atlas items, vertical spacing, camera parallax, Story Mode/Freeplay/Options/Credits actions |
| `source/funkin/ui/story/StoryMenuState.hx` | `source/funkin/ui/story/StoryMenuState.py` | Level-data-backed week selection, source art, shared difficulties, and first-song launch |
| `source/funkin/ui/freeplay/FreeplayState.hx` | `source/funkin/ui/freeplay/FreeplayState.py` | Asset-backed capsule browser with song and difficulty selection |
| `source/funkin/ui/options/OptionsState.hx` | `source/funkin/ui/options/OptionsState.py` | Preferences and controls pages with working fullscreen and frame-limit settings |
| `source/funkin/ui/credits/CreditsState.hx` | `source/funkin/ui/credits/CreditsState.py` | Scrollable credits rendered from the shipped credits data |
| `source/funkin/Conductor.hx` | `source/funkin/Conductor.py` | Time-change mapping, measure/beat/step conversions, timing updates, signals |
| `source/funkin/data/song/SongRegistry.hx` | `source/funkin/data/song/SongRegistry.py` | Loads FNF metadata/chart JSON and dispatches legacy formats |
| `source/funkin/data/song/SongData.hx` | `source/funkin/data/song/SongData.py` | Metadata, offsets, chart/events/notes, time changes and character models |
| `source/funkin/data/song/migrator/SongDataMigrator.hx` | `source/funkin/data/song/migrator/SongDataMigrator.py` | Migrates 2.0.x and 2.1.x metadata into the current 2.2.x structure |
| `source/funkin/data/song/importer/FNFLegacyImporter.hx` | `source/funkin/data/song/importer/FNFLegacyImporter.py` | Migrates Week 7 charts, including note lanes, BPM changes, and camera focus events |
| `source/funkin/data/song/importer/OsuManiaImporter.hx` | `source/funkin/data/song/importer/OsuManiaImporter.py` | Parses and migrates `.osu` Mania beatmaps and hold notes |
| `source/funkin/data/song/importer/StepManiaImporter.hx` | `source/funkin/data/song/importer/StepManiaImporter.py` | Parses `.sm`/`.ssc` charts, BPM changes, holds, mines, and fake notes |
| `source/funkin/data/song/SongDataUtils.hx` | `source/funkin/data/song/SongDataUtils.py` | Note/event transforms, sorting, filters, and clipboard serialization |
| `source/funkin/data/song/SongNoteDataUtils.hx` | `source/funkin/data/song/SongNoteDataUtils.py` | Stacked-note detection and note overwrite behavior |
| `source/funkin/play/notes/NoteDirection.hx` | `source/funkin/play/notes/NoteDirection.py` | Directions, names, note colors |
| `source/funkin/play/PlayState.hx` | `source/funkin/play/PlayState.py` | Pygame gameplay slice with song-selected stage/characters, source-derived strumline and health HUD layout, upscroll notes, directional singing, and animated receptors; upstream PlayState is not ported |
| `source/funkin/play/stage/Stage.hx` | `source/funkin/util/AssetRenderer.py` | Loads stage props and color backdrops, composes chart-selected character Animate-atlas frames, and renders note/receptor Sparrow atlases |
| `source/funkin/play/scoring/Scoring.hx` | `source/funkin/play/scoring/Scoring.py` | Legacy, Week 7, and PBOT1 scoring/judgments and ranks |

The data, timing, scoring, import, menu, and gameplay modules above are not a
complete conversion of the upstream project. The upstream checkout contains
hundreds of Haxe modules and depends on HaxeFlixel, Lime, OpenFL, and native
extensions. The Python menu now follows the upstream main-menu atlases and
layout. Story Mode selects a level and starts its first song; full campaign
sequencing, saves, mods, and platform systems remain unported. Options exposes
the working settings currently supported by this port. Gameplay draws the main
stage selected by the chart, the chart-selected character animations, both
note fields, and the health bar, icons, score, and judgment display from a
local `assets` checkout.
Mobile layout uses the source strumline scaling math and keeps the requested
upscroll behavior. Stage props and characters render when their local source
assets are present; animated stage props and several upstream gameplay systems
remain unported.

The official game assets are proprietary. Keep any local `assets` checkout
private and do not redistribute it with this Python project.

## Development

Python 3.10 or newer and Pygame are required. Install dependencies from this
folder and start with `main.py`. With the local assets installed, running it
without arguments starts at the source-style title screen; press Enter through
the intro to reach the main menu. You can also double-click `main.py` in
Windows Explorer:

```powershell
# Run from Funkin-main-python
python -m pip install -e .
python main.py

# Launch a specific chart directly
python main.py --chart path\to\chart

# Or run directly from its parent folder
python -m pip install -e .\Funkin-main-python
python .\Funkin-main-python\main.py
python .\Funkin-main-python\main.py --chart path\to\chart
```

The main menu follows the source order: **Story Mode**, **Freeplay**,
**Options**, and **Credits**. Story Mode uses the bundled level definitions;
select a week with **Up/Down**, difficulty with **Left/Right**, and start its
first song with **Enter**. Freeplay lists charts bundled in the local
`assets/preload/data/songs` folder; use **Up/Down** to select a song,
**Left/Right** to change difficulty, and **Enter** to play. Press **F2** from
the main menu to open a local FNF JSON, Osu!Mania `.osu`, or StepMania
`.sm`/`.ssc` chart; FNF metadata can be specified with `--metadata` when
launching a chart directly.
During gameplay use **arrow keys** or **A/S/W/D**, or tap/click a receptor;
multitouch is supported. **Esc** pauses/resumes; use **Up/Down** and **Enter**
in the pause menu for Resume, Restart Song, Change Difficulty, Practice Mode,
or Exit to Menu. After a result, **Enter/Esc** returns to the menu and **R**
retries. Songs launched from Story or Freeplay return to that selection
screen; directly opened charts return to Main. Notes scroll upward from below
the receptors.

Run `python main.py --check` to import-check ported modules and run tests, or
add `--skip-tests` for import checks only.

The title screen and main menu play the bundled menu track; gameplay selects
the instrumental and available character vocal stems from the chart's song ID.
Transitions fade between menu states. Character and stage selection follows
the loaded chart metadata, while the port remains an incremental gameplay
slice rather than a complete Haxe runtime.

The upstream Apache 2.0 license is retained in `LICENSE.md`.
