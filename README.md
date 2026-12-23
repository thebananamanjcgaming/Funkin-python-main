# Friday Night Funkin' Python Source Port

This repository is a source-port project: Python modules follow the Haxe project's `source/funkin/...` package layout and preserve source responsibilities and data semantics. It is not a standalone remake or a Haxe-to-Python syntax-renaming exercise.

---

## Port Status

### Core & Application

| Haxe Source | Python Port | Status |
| --- | --- | --- |
| `source/Main.hx` | `source/Main.py` | SDL2 accelerated window/renderer, sticker & fade transitions, Polymod initialization, volume tray, FPS/debug overlay, and boot/per-song asset preloading |
| `source/funkin/Conductor.hx` | `source/funkin/Conductor.py` | Time-change mapping, measure/beat/step conversions, timing updates, and signals |
| `source/funkin/save/Save.hx` | `source/funkin/save/Save.py` | Persistent save data for scores, ranks, and unlock progression |
| `source/funkin/save/Preferences.hx` | `source/funkin/save/Preferences.py` | User preferences storage (fullscreen, FPS cap, auto-pause, global offset, debug display) |

### Menus & UI

| Haxe Source | Python Port | Status |
| --- | --- | --- |
| `source/funkin/ui/title/TitleState.hx` | `source/funkin/ui/title/TitleState.py` | Beat-timed title intro, Enter-to-begin prompt, confirm transition, and persistent menu music |
| `source/funkin/ui/mainmenu/MainMenuState.hx` | `source/funkin/ui/mainmenu/MainMenuState.py` | Source atlas items, vertical spacing, camera parallax, Story Mode/Freeplay/Options/Credits actions |
| `source/funkin/ui/story/StoryMenuState.hx` | `source/funkin/ui/story/StoryMenuState.py` | Level-data-backed week selection, multi-song campaign playlist & score carryover, and shared difficulties |
| `source/funkin/ui/freeplay/FreeplayState.hx` | `source/funkin/ui/freeplay/FreeplayState.py` | Asset-backed capsule browser with song/difficulty selection, audio previews, rank badges, and character select transition |
| `source/funkin/ui/charselect/CharSelectState.hx` | `source/funkin/ui/charselect/CharSelectState.py` | Playable character selection screen integrated with Freeplay |
| `source/funkin/ui/results/ResultState.hx` | `source/funkin/ui/results/ResultState.py` & `RankSlam.py` | End-of-song results screen with score breakdown and rank slam animations |
| `source/funkin/ui/options/OptionsState.hx` | `source/funkin/ui/options/OptionsState.py` & `FunkinSoundTray.py` | Preferences/controls menus and global sound volume tray |
| `source/funkin/ui/credits/CreditsState.hx` | `source/funkin/ui/credits/CreditsState.py` | Scrollable credits rendered from shipped credits data (`CreditsDataHandler.py`) |
| `source/funkin/ui/transition/StickerSubState.hx` | `source/funkin/ui/transition/StickerSubState.py` | Song-specific sticker cover/reveal transitions between gameplay and menus |

### Gameplay, Cutscenes & Rendering

| Haxe Source | Python Port | Status |
| --- | --- | --- |
| `source/funkin/play/PlayState.hx` | `source/funkin/play/PlayState.py` | Gameplay loop with stages, characters, strumlines, upscroll notes, sustain trails, note splashes, hold covers, health HUD, and pause menu |
| `source/funkin/play/scoring/Scoring.hx` | `source/funkin/play/scoring/Scoring.py` | Legacy, Week 7, and PBOT1 scoring, hit windows, judgments, and ranks |
| `source/funkin/play/notes/NoteDirection.hx` | `source/funkin/play/notes/NoteDirection.py` | Directions, names, and note colors |
| `source/funkin/play/stage/Stage.hx` | `source/funkin/util/AssetRenderer.py` | Loads stage props, color backdrops, Sparrow/Packer atlases, and Adobe Animate atlases |
| `source/funkin/play/Blazin.hx` | `source/funkin/play/Blazin.py` & `Subtitles.py` | Weekend 1 Blazin' stage combat mechanics and timed subtitle rendering |
| `source/funkin/play/cutscene/...` | `source/funkin/play/cutscene/...` | Video (`VideoCutscene.py`), Animate Atlas (`AtlasCutscene.py`, `AnimCutscene.py`), Dialogue (`Conversation.py`), `Doppleganger.py`, `ThornsIntro.py`, `ScriptIntro.py`, and `SoundCutscene.py` |

### Song Data, Importers & Modding

| Haxe Source | Python Port | Status |
| --- | --- | --- |
| `source/funkin/data/song/...` | `SongRegistry.py`, `SongData.py`, `SongDataMigrator.py`, `SongDataUtils.py`, `SongNoteDataUtils.py` | Loads V-Slice metadata/charts, migrates 2.0.x/2.1.x formats to 2.2.x, and handles note/event utilities |
| `source/funkin/data/song/importer/...` | `FNFLegacyImporter.py`, `OsuManiaImporter.py`, `StepManiaImporter.py` | Imports legacy FNF JSON, Osu!Mania `.osu`, and StepMania `.sm`/`.ssc` charts |
| `source/funkin/modding/...` | `PolymodHandler.py`, `HScript.py`, `VSlice.py`, `StageScript.py`, `SpriteScript.py`, `ModuleHandler.py`, `AssetScanner.py` | Polymod mod loading, HScript interpreter/runtime bindings, scripted modules, and song/stage scripts |

### Asset Licensing
The official game assets (`FunkinCrew/funkin.assets`) are proprietary and are **not** distributed with this repository. Keep any local `assets/` directory private.

---

## Setup & Installation

### Requirements
* **Python 3.10 or newer** (tick **Add python.exe to PATH** in the Windows installer)
* **Packages:** `pygame-ce`, `numpy`, `opencv-python`, `imageio-ffmpeg`

### Quick Setup (Windows)
Run **`setup.bat`** (double-click in File Explorer or run from PowerShell/CMD) to install dependencies, switch to `pygame-ce`, verify module imports, and fetch the official assets into `assets/`:

```powershell
# Install into your global Python environment
.\setup.bat

# Or create and install into an isolated .venv folder
.\setup.bat venv
```

> **Tip:** During the `download_assets.py` step, press **`K`** at any time to skip downloading if you already have your own `assets/` folder.

### Manual Setup (macOS / Linux / Windows)
```bash
python -m pip install -r requirements.txt
python -m pip uninstall -y pygame
python -m pip install pygame-ce
python -m pip install -e .
python download_assets.py
```

---

## Running the Game

Once `assets/` is populated, run `main.py` (or double-click `main.py` in File Explorer):

```powershell
# Start at the title screen
python main.py

# Launch a specific chart directly (.json, .osu, .sm, .ssc)
python main.py --chart path\(\to\chart.\)json

# Launch a chart with custom metadata and difficulty
python main.py --chart path\(\to\chart.json --metadata path\to\metadata.\)json --difficulty hard

# Run module import checks and unit tests
python main.py --check

# Run module import checks only
python main.py --check --skip-tests
```

### Environment Flags
* **`FNF_PRELOAD_ALL=1`** — Preloads every base-game and mod stage/character at boot instead of loading them per song.
* **`FNF_PROFILE=1`** — Prints the top 35 slowest functions via `cProfile` when the game exits.

---

## Controls

### Menus
* **Title Screen:** Press **Enter** to skip the intro and advance to the main menu.
* **Main Menu:** **Up / Down** to navigate (**Story Mode**, **Freeplay**, **Options**, **Credits**), **Enter** to select, or **F2** to open a local `.json`, `.osu`, `.sm`, or `.ssc` chart file picker.
* **Story Mode & Freeplay:** **Up / Down** to select a week or song, **Left / Right** to change difficulty, and **Enter** to start. (Freeplay also supports switching playable characters via Character Select.)

### Gameplay & Results
* **Hit Notes:** **Arrow Keys** or **A / S / W / D** (clicking/tapping receptors and multitouch are also supported).
* **Volume Control:** **+ / -** or **0** (mute) anywhere via the volume tray.
* **Pause Menu:** Press **Esc** to pause/resume; use **Up / Down** and **Enter** for **Resume**, **Restart Song**, **Change Difficulty**, **Practice Mode**, or **Exit to Menu**.
* **Results Screen:** Press **Enter** or **Esc** to return to the previous menu, or **R** to retry.

---

## License

The upstream Apache 2.0 license is retained in `LICENSE.md`.