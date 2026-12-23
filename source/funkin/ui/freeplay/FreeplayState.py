"""Freeplay chart browser and difficulty selector."""

from __future__ import annotations

import json
import json
import math
import random
import re
from dataclasses import dataclass, field, replace
from pathlib import Path

import pygame

from funkin.data.song.SongRegistry import LoadedSong, SongRegistry
from funkin.save.Save import Save
from funkin.util.AudioManager import _set_music_volume
from funkin.ui.freeplay import RankSlam
from funkin.util.AssetRenderer import AssetRenderer, DEFAULT_ASSET_ROOT
from funkin.util.MathUtil import smooth_lerp_precision


# Layout is authored for the original 1280x720 Funkin' resolution.
VISIBLE_SONG_ROWS = 7
SONG_ROW_HEIGHT = 115
CAPSULE_BASE_X = 390
CAPSULE_SELECTED_Y = 249
NAME_OFFSET = 90
OVERHEAD_HEIGHT = 62
OST_NAME = "OFFICIAL OST"
CARD_ASSET = "preload:freeplay/freeplayBGweek1-bf"
PINK_BACK_ASSET = "preload:freeplay/pinkBack"
ANGLE_SLANT = 87
# (text, y, is_bright, px/sec; negative scrolls right)
CARD_TEXT_ROWS = (
    ("HOT BLOODED IN MORE WAYS THAN ONE", 150, False, 60),
    ("BOYFRIEND", 222, False, -60),
    ("PROTECT YO NUTS", 282, True, 60),
    ("BOYFRIEND", 352, False, -60),
    ("HOT BLOODED IN MORE WAYS THAN ONE", 412, False, 60),
    ("BOYFRIEND", 462, False, -60),
)
# Boyfriend DJ (bf.json: assetPath, idle label "Idle", useAnimatePosition).
# The timeline origin goes at FreeplayState's createFreeplayDJ(640, 366). If he
# looks misplaced, set DJ_USE_TIMELINE_ORIGIN = False to centre him on DJ_CENTER.
DJ_ASSET = "preload:freeplay/freeplay-boyfriend"
DJ_IDLE_LABEL = "Idle"
DJ_USE_TIMELINE_ORIGIN = True
DJ_POSITION = (640, 366)
DJ_CENTER = (240, 504)
DIGIT_COLOR = (0x55, 0xD8, 0xF0)
SORT_LETTERS = ("#", "♥", "ALL", "AB", "CD", "EFG", "HIJ", "KLM", "NOPQR", "STUV", "WXYZ")
RANDOM_DIFFICULTIES = ("easy", "normal", "hard")
SONG_DATA_ROOT = DEFAULT_ASSET_ROOT / "preload" / "data" / "songs"
CAPSULE_SCALE = 0.72
CAPSULE_WIDTH = 612
CAPSULE_HEIGHT = 132
BASE_LEVEL_ORDER = (
    "tutorial",
    "week1",
    "week2",
    "week3",
    "week4",
    "week5",
    "week6",
    "week7",
    "weekend1",
    "sserafim",
)

# ---------------------------------------------------------------------------
# Enter / exit transitions, following FreeplayState.hx (create / goBack),
# BackingCard.hx (onCreate / introDone / disappear) and SongMenuItem.hx
# (initJumpIn / doJumpOut).
#
# Enter: pinkBack slides in (quartOut 0.6s), a black slab slides in over the
# backdrop (quintOut 0.7s), the overhang bar drops (quartOut 0.3s), the hint
# rises (quartOut 0.8s) and the capsules jump in from the right while the DJ
# plays his intro. When the DJ intro ends (onDJIntroDone) the backdrop fades
# up from black, the card turns yellow with a glow flash, the difficulty label
# slides in and the rest of the HUD pops in.
# Exit: every group tweens out with expoIn (exitMovers) and capsules jump out.
# ---------------------------------------------------------------------------
LAYOUT_WIDTH = 1280
CARD_SLIDE_IN = 0.6
SLAB_SLIDE_IN = 0.7
OVERHANG_SLIDE_IN = 0.3
HINT_SLIDE_IN = 0.8
BACKDROP_FADE_IN = 0.6
DIFF_SLIDE_IN = 0.6
POP_DELAY = 1 / 24            # HUD text pops in 1/24s after onDJIntroDone
# Difficulty stars (AlbumRoll.setDifficultyStars): Animate asset folder + where the row sits on screen.
STARS_ASSET = "preload:freeplay/diffStars"   # folder holding Animation.json + spritemap1.json/png
STARS_BOTTOM = 292                           # row sits just above the album cover
STARS_CENTER = (-190, 150)                   # x is relative to the right edge of the screen
ALBUM_TITLE_DELAY = 0.75      # AlbumRoll.playIntro
CARD_PINK = (0xFF, 0xD4, 0xE9)    # BackingCard pinkBack before introDone
CARD_YELLOW = (0xFF, 0xD8, 0x63)  # ... after introDone
GLOW_IN = 0.45                # BackingCard.introDone cardGlow flash
GLOW_OUT = 0.25               # BackingCard.disappear
CARD_TINT_OUT = 0.25
# onDJIntroDone fires when the DJ's intro animation ends. Frame label "Intro"
# is 17 frames at 24 fps in both freeplay-boyfriend and freeplay-pico
# (Animation.json). Set DJ_INTRO_LABEL = "" to skip the DJ intro.
DJ_INTRO_LABEL = "Intro"
DJ_INTRO_SECONDS = 17 / 24
DIFF_ORDER = ("easy", "normal", "hard", "erect", "nightmare")
PREVIEW_DELAY, PREVIEW_VOLUME, PREVIEW_FADE, PREVIEW_DEFAULT_SECONDS = 0.25, 0.7, 2.0, 20.0
CS_DELAY = 0.25  # getCharSelectTransitionDelay default
DJ_CS_LABEL = "charSelect"  # DJ falls/leaves when heading to character select
# SongMenuItem xFrames / xPosOutLerpLol (24 fps, 7 frames).
CAPSULE_SQUASH = (1.7, 1.8, 0.85, 0.85, 0.97, 0.97, 1.0)
CAPSULE_OUT_X = (0.245, 0.75, 0.98, 0.98, 1.2)
# exitMovers: (target offset in 1280x720 px, seconds); all expoIn, all start at once.
EXIT_SPEEDS = {
    "card": 0.4, "slab": 0.4, "backdrop": 0.4, "dj": 0.5, "album": 0.4,
    "overhead_bar": 0.2, "overhead_text": 0.2, "hint": 0.2,
    "diff_label": 0.25, "diff_arrows": 0.26, "letters": 0.3, "score": 0.3,
}
EXIT_DURATION = max(EXIT_SPEEDS.values())  # goBack: longestTimer


def _clamp01(value: float) -> float:
    return 0.0 if value < 0.0 else 1.0 if value > 1.0 else value


def ease_quart_out(t: float) -> float:
    return 1.0 - (1.0 - _clamp01(t)) ** 4


def ease_quint_out(t: float) -> float:
    return 1.0 - (1.0 - _clamp01(t)) ** 5


def ease_expo_out(t: float) -> float:
    t = _clamp01(t)
    return 1.0 if t >= 1.0 else 1.0 - 2.0 ** (-10.0 * t)


def ease_expo_in(t: float) -> float:
    t = _clamp01(t)
    return 0.0 if t <= 0.0 else 2.0 ** (10.0 * (t - 1.0))


def ease_sine_out(t: float) -> float:
    return math.sin(_clamp01(t) * math.pi / 2.0)


def ease_circ_inout(t: float) -> float:
    t = _clamp01(t)
    return (1 - (1 - (2 * t) ** 2) ** 0.5) / 2 if t < 0.5 else ((1 - (-2 * t + 2) ** 2) ** 0.5 + 1) / 2


def ease_expo_in_(t: float) -> float:
    t = _clamp01(t)
    return 0.0 if t == 0 else 2 ** (10 * (t - 1))


def ease_quad_out(t: float) -> float:
    t = _clamp01(t)
    return 1.0 - (1.0 - t) ** 2


@dataclass(frozen=True)
class FreeplayChart:
    chart_path: Path
    metadata_path: Path | None
    song_name: str
    artist: str
    difficulties: tuple[str, ...]
    album: str = "volume1"
    icon: str = ""
    bpm: int = 0
    week: int | None = None
    ratings: dict[str, int] = field(default_factory=dict)
    # Difficulties that live in a variation file (erect, nightmare, ...):
    # difficulty -> (chart_path, metadata_path); album per such difficulty.
    variants: dict[str, tuple[Path, Path | None]] = field(default_factory=dict)
    albums: dict[str, str] = field(default_factory=dict)


def _player_of(metadata: dict) -> str:
    play = metadata.get("playData", {})
    chars = play.get("characters", {}) if isinstance(play, dict) else {}
    player = chars.get("player") if isinstance(chars, dict) else None
    return player if isinstance(player, str) else "bf"


# ownedChars from data/players/pico.json
PICO_OWNED_CHARS = frozenset((
    "pico", "pico-playable", "pico-pixel", "pico-blazin",
    "pico-christmas", "pico-dark", "pico-holding-nene",
))


def _owner_of(metadata: dict) -> str:
    """Which freeplay character lists a chart (PlayerRegistry ownedChars)."""
    return "pico" if _player_of(metadata) in PICO_OWNED_CHARS else "bf"


def _load_variations(chart_path: Path, character: str) -> list:
    """Sibling `<id>-chart-<variation>.json` files (erect, nightmare, ...).

    Only variations for the same player character are merged, so pico/bf
    swap variations don't show up as extra bf difficulties (like Haxe's
    getVariationsByCharacter)."""
    stem = chart_path.name[: -len("-chart.json")]
    prefix = stem + "-chart-"
    found = []
    for path in sorted(chart_path.parent.iterdir(), key=lambda p: p.name.casefold()):
        if not (path.name.startswith(prefix) and path.name.endswith(".json")):
            continue
        variation = path.name[len(prefix) : -len(".json")]
        meta_path = chart_path.with_name("{}-metadata-{}.json".format(stem, variation))
        try:
            variant_chart = json.loads(path.read_text(encoding="utf-8-sig"))
            variant_meta = (
                json.loads(meta_path.read_text(encoding="utf-8-sig"))
                if meta_path.is_file()
                else {}
            )
        except (OSError, ValueError):
            continue
        if not isinstance(variant_chart, dict) or not isinstance(variant_meta, dict):
            continue
        if _owner_of(variant_meta) != character:
            continue
        notes = variant_chart.get("notes", {})
        names = tuple(n for n in notes if isinstance(n, str)) if isinstance(notes, dict) else ()
        play = variant_meta.get("playData", {})
        configured = play.get("difficulties", []) if isinstance(play, dict) else []
        names = tuple(n for n in configured if n in names) or names
        if names:
            found.append((path, meta_path if meta_path.is_file() else None, names, variant_meta))
    return found


def _chart_extras(metadata: dict) -> dict:
    """Extra metadata shown on the capsules (icon, bpm, rating, album)."""
    play = metadata.get("playData", {})
    play = play if isinstance(play, dict) else {}
    chars = play.get("characters", {})
    opponent = chars.get("opponent") if isinstance(chars, dict) else None
    ratings = play.get("ratings", {})
    changes = metadata.get("timeChanges", [])
    bpm = 0
    if isinstance(changes, list) and changes and isinstance(changes[0], dict):
        value = changes[0].get("bpm", 0)
        bpm = round(value) if isinstance(value, (int, float)) else 0
    album = play.get("album")
    return {
        "album": album if isinstance(album, str) else "volume1",
        "icon": opponent if isinstance(opponent, str) else "",
        "bpm": bpm,
        "ratings": {
            k: v for k, v in ratings.items()
            if isinstance(k, str) and isinstance(v, int)
        } if isinstance(ratings, dict) else {},
    }


class FreeplayState:
    """Displays local FNF charts and starts the chosen difficulty."""

    def __init__(
        self,
        assets: AssetRenderer | None = None,
        song_data_root: Path = SONG_DATA_ROOT,
        character: str = "bf",
        from_char_select: bool = False,
    ) -> None:
        self.song_data_root = song_data_root
        self.character = character
        self.from_char_select = from_char_select  # skip the intro (FreeplayState.hx fromCharSelect)
        self._cs_tick: int | None = None   # tryOpenCharSelect() start
        self._cs_te: float | None = None   # seconds since then
        self._cs_cursor: int | None = None  # set while character select is open
        self.assets = assets or AssetRenderer()
        self._preview = None            # playing preview: {path, t0, len}
        self._preview_key = None
        self._preview_due: int | None = None
        self._rank_cache: dict = {}
        self._rank_cache_t = 0
        self._all_entries: list[FreeplayChart] = []
        self._diff_list: tuple[str, ...] = ()
        self.entries: list[FreeplayChart] = []
        self._load_entries(self.discover_charts(song_data_root))
        # Capsule 0 is the Random capsule, like the original.
        self._enter_tick: int | None = None
        self._exit_requested = False
        self._exit_tick: int | None = None
        self._t = 0.0           # seconds since the intro began (frozen on exit)
        self._ti = 0.0          # seconds since onDJIntroDone
        self._te: float | None = None  # seconds since goBack
        self._intro_done = False
        self._capsule_intro = True
        self._layer_surface: pygame.Surface | None = None
        self._return_to_menu = False
        self.return_to_menu = False
        self.error_message: str | None = None
        self._row_rects: list[tuple[int, pygame.Rect]] = []
        self._previous_difficulty_rect = pygame.Rect(0, 0, 48, 48)
        self._next_difficulty_rect = pygame.Rect(0, 0, 48, 48)
        self._row_positions: list[tuple[float, float]] | None = None
        self._last_scroll_tick: int | None = None
        self._pending_song: LoadedSong | None = None
        self._misc_cache: dict[str, pygame.Surface] = {}
        self._misc_meta: dict[str, object] = {}
        self._card_cache: dict[tuple[int, int], pygame.Surface] = {}
        self._song_name_surfaces: dict[
            tuple[str, bool, int], pygame.Surface
        ] = {}
        # FreeplayState.hx:163-165 - lerpScore/lerpCompletion/intendedScore.
        self._diff_anim: dict | None = None
        self._capsule_nudge_anim: dict | None = None
        self.audio_manager = None
        self._intended_score = 0
        self._intended_completion = 0.0
        self._lerp_score = 0.0
        self._lerp_completion = 0.0
        self._last_score_tick: int | None = None
        self._refresh_intended_score()

    @property
    def return_to_menu(self) -> bool:
        """True once the exit transition has finished."""
        return self._return_to_menu

    @return_to_menu.setter
    def return_to_menu(self, value: bool) -> None:
        self._return_to_menu = bool(value)
        if not value:  # state reused: play the intro again
            self._enter_tick = None
            self._exit_requested = False
            self._exit_tick = None
            self._t = self._ti = 0.0
            self._te = None
            self._intro_done = False
            self._capsule_intro = True
            self._row_positions = None
            self._last_score_tick = None

    @staticmethod
    def discover_charts(song_data_root: Path, character: str = "bf") -> list[FreeplayChart]:
        entries = []
        # Base game charts plus every loaded mod's data/songs (a mod song with the same
        # id and file name replaces the base one). Broken mod charts are skipped, not fatal.
        from funkin.modding.PolymodHandler import PolymodHandler
        by_key = {}
        for root_index, root in enumerate([Path(song_data_root)] + [Path(d) for d in PolymodHandler.find_dirs("data/songs")]):
            for found_path in root.rglob("*-chart.json"):
                if root_index:
                    try:
                        raw = json.loads(found_path.read_text(encoding="utf-8-sig"))
                        assert isinstance(raw, dict) and isinstance(raw.get("notes"), dict) and raw["notes"]
                    except Exception as error:
                        print("[freeplay] skipped mod chart {}: {!r}".format(found_path, error))
                        continue
                by_key[(found_path.parent.name.casefold(), found_path.name.casefold())] = found_path
        mod_count = sum(1 for p in by_key.values() if not str(p).startswith(str(song_data_root)))
        if mod_count:
            print("[freeplay] {} mod chart(s) found".format(mod_count))
        for chart_path in sorted(
            by_key.values(),
            key=lambda path: str(path).casefold(),
        ):
            metadata_path = chart_path.with_name(
                chart_path.name.replace("-chart.json", "-metadata.json")
            )
            metadata = (
                json.loads(metadata_path.read_text(encoding="utf-8-sig"))
                if metadata_path.is_file()
                else {}
            )
            chart_data = json.loads(chart_path.read_text(encoding="utf-8-sig"))
            if not isinstance(metadata, dict):
                raise ValueError(
                    "metadata root must be an object: {}".format(metadata_path)
                )
            if not isinstance(chart_data, dict):
                raise ValueError(
                    "chart root must be an object: {}".format(chart_path)
                )

            raw_notes = chart_data.get("notes", {})
            note_difficulties = (
                tuple(name for name in raw_notes if isinstance(name, str))
                if isinstance(raw_notes, dict)
                else ()
            )
            if not note_difficulties:
                raise ValueError(
                    "chart has no difficulty note maps: {}".format(chart_path)
                )
            play_data = metadata.get("playData", {})
            configured_difficulties = (
                play_data.get("difficulties", [])
                if isinstance(play_data, dict)
                else []
            )
            difficulties = tuple(
                name
                for name in configured_difficulties
                if isinstance(name, str) and name in note_difficulties
            )
            if not difficulties:
                difficulties = note_difficulties
            if not difficulties:
                continue

            found = _load_variations(chart_path, character)
            if _owner_of(metadata) != character:
                if not found:
                    continue
                difficulties = ()
                metadata = found[0][3]
            extras = _chart_extras(metadata)
            variants = {}
            albums = {}
            for v_chart, v_meta_path, v_names, v_meta in found:
                v_extras = _chart_extras(v_meta)
                extras["ratings"] = {**extras["ratings"], **v_extras["ratings"]}
                for name in v_names:
                    if name not in difficulties:
                        difficulties += (name,)
                        variants[name] = (v_chart, v_meta_path)
                        albums[name] = v_extras["album"]
            song_name = metadata.get(
                "songName", chart_data.get("songName")
            )
            artist = metadata.get("artist")
            entries.append(
                FreeplayChart(
                    chart_path=chart_path,
                    metadata_path=metadata_path,
                    song_name=(
                        song_name
                        if isinstance(song_name, str)
                        else chart_path.parent.name
                    ),
                    artist=artist if isinstance(artist, str) else "Unknown",
                    difficulties=difficulties,
                    variants=variants,
                    albums=albums,
                    **extras,
                )
            )
        levels = {}
        for level_dir in [Path(song_data_root).parent / "levels"] + [
            Path(d) for d in PolymodHandler.find_dirs("data/levels")
        ]:
            if level_dir.is_dir():
                for path in level_dir.glob("*.json"):
                    levels[path.stem] = path  # mod weeks come last, so they win
        if not levels:
            return sorted(entries, key=lambda entry: entry.song_name.casefold())
        level_ids = [
            level_id for level_id in BASE_LEVEL_ORDER if level_id in levels
        ]
        level_ids.extend(
            sorted(
                (level_id for level_id in levels if level_id not in BASE_LEVEL_ORDER),
                key=str.casefold,
            )
        )
        song_order: list[str] = []
        song_weeks: dict[str, int] = {}
        for level_id in level_ids:
            data = json.loads(levels[level_id].read_text(encoding="utf-8-sig"))
            if not isinstance(data, dict) or data.get("visible", True) is False:
                continue
            songs = data.get("songs", [])
            if isinstance(songs, list):
                song_order.extend(
                    song_id
                    for song_id in songs
                    if isinstance(song_id, str)
                )
                week_match = re.fullmatch(r"week(\d+)", level_id)
                if week_match:
                    for song_id in songs:
                        if isinstance(song_id, str):
                            song_weeks[song_id.casefold()] = int(week_match[1])

        entries_by_id = {
            entry.chart_path.parent.name.casefold(): entry
            for entry in entries
        }
        ordered_entries = []
        seen_ids = set()
        for song_id in song_order:
            normalized_id = song_id.casefold()
            entry = entries_by_id.get(normalized_id)
            if entry is not None and normalized_id not in seen_ids:
                ordered_entries.append(entry)
                seen_ids.add(normalized_id)
        ordered_entries.extend(
            sorted(
                (
                    entry
                    for entry in entries
                    if entry.chart_path.parent.name.casefold() not in seen_ids
                ),
                key=lambda entry: entry.song_name.casefold(),
            )
        )
        return [
            replace(
                entry,
                week=song_weeks.get(entry.chart_path.parent.name.casefold()),
            )
            for entry in ordered_entries
        ]

    @property
    def selected_chart(self) -> FreeplayChart | None:
        if not self.entries or self.selected_index == 0:
            return None
        return self.entries[self.selected_index - 1]

    def _capsule_count(self) -> int:
        return len(self.entries) + 1 if self.entries else 0

    def _difficulties(self) -> tuple[str, ...]:
        return self._diff_list  # every difficulty any song has; songs without the selected one are hidden

    def _load_entries(self, all_entries: list[FreeplayChart]) -> None:
        self._all_entries = all_entries
        names = {d for e in all_entries for d in e.difficulties}
        self._diff_list = tuple(sorted(
            names, key=lambda d: (DIFF_ORDER.index(d) if d in DIFF_ORDER else len(DIFF_ORDER), d)))
        self.difficulty_index = self._default_difficulty_index()
        self._filter_entries()

    def _filter_entries(self, keep: FreeplayChart | None = None) -> None:
        """generateSongList(): only songs that have the current difficulty; new ones jump in."""
        diff = self.selected_difficulty
        self.entries = [e for e in self._all_entries if diff is None or diff in e.difficulties]
        self.selected_index = (self.entries.index(keep) + 1 if keep in self.entries else 1) if self.entries else 0
        self._row_positions, self._row_rects = None, []
        self._capsule_intro = True

    @property
    def selected_difficulty(self) -> str | None:
        difficulties = self._difficulties()
        if not difficulties:
            return None
        return difficulties[min(self.difficulty_index, len(difficulties) - 1)]

    def handle_event(self, event: pygame.event.Event) -> LoadedSong | None:
        if self._exit_requested or not self._intro_done or self._cs_tick is not None:
            return None
        if self._cs_cursor is not None:
            self._char_select_event(event)
            return None
        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                self._go_back()
            elif event.key in (pygame.K_UP, pygame.K_w):
                self._change_song(-1)
            elif event.key in (pygame.K_DOWN, pygame.K_s):
                self._change_song(1)
            elif event.key in (pygame.K_LEFT, pygame.K_a):
                self._change_difficulty(-1)
            elif event.key in (pygame.K_RIGHT, pygame.K_d):
                self._change_difficulty(1)
            elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                self._confirm()
            elif event.key == pygame.K_TAB:
                self._open_char_select()
            elif event.key in (pygame.K_f, pygame.K_F5):
                # FreeplayState.hx:198-224 - F toggles favorite for the song.
                self._toggle_favorite()
        if event.type == pygame.MOUSEMOTION:
            self._select_song_at(event.pos)
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            if self._previous_difficulty_rect.collidepoint(event.pos):
                self._change_difficulty(-1)
            elif self._next_difficulty_rect.collidepoint(event.pos):
                self._change_difficulty(1)
            else:
                selected = self._select_song_at(event.pos)
                if selected is not None and getattr(event, "clicks", 1) > 1:
                    return self._load_selected_song()
                return None
        return self.consume_pending_song()

    # 3x3 grid like CharSelectSubState; cells without a character are locked.
    CS_SLOTS = {3: "pico", 4: "bf"}

    @staticmethod
    def _cs_rect(index: int) -> pygame.Rect:
        return pygame.Rect(472 + index % 3 * 116, 200 + index // 3 * 116, 104, 104)

    def _cs_sound(self, name: str) -> None:
        if self.audio_manager is not None:
            self.audio_manager.play_sound(name)

    def _open_char_select(self) -> None:
        """tryOpenCharSelect(): Main.py swaps to CharSelectState once charselect_ready."""
        if self._cs_tick is None:
            self._cs_sound("confirmMenu")
            self._cs_tick = pygame.time.get_ticks()
            try:
                pygame.mixer.music.fadeout(900)
            except pygame.error:
                pass

    @property
    def charselect_wipe(self) -> float | None:
        """0..1 progress of the gradient/fade wipe towards character select, else None."""
        return None if self._cs_te is None else max(0.0, min(1.0, self._cs_te / 0.9))

    def reenter_from_char_select(self, character: str) -> None:
        """FreeplayState.build({character, fromCharSelect: true})."""
        if character != self.character:
            self._switch_character(character)
        self._cs_tick = self._cs_te = None
        self.from_char_select = False  # play the normal freeplay entrance
        self.return_to_menu = False  # resets the intro clock so the intro plays again

    @property
    def charselect_ready(self) -> bool:
        return self._cs_te is not None and self._cs_te >= 0.9

    def _close_char_select(self) -> None:
        self._cs_cursor = None
        self._charselect = None
        if self.audio_manager is not None:
            self.audio_manager.play_menu_music(pygame.time.get_ticks())

    def _cs_confirm(self) -> None:
        character = self.CS_SLOTS.get(self._cs_cursor)
        if character is None:
            self._cs_sound("CS_locked")
            return
        self._cs_sound("CS_confirm")
        if character != self.character:
            self._switch_character(character)
        self._close_char_select()

    def _char_select_event(self, event: pygame.event.Event) -> None:
        self._charselect.handle_event(event)

    def _draw_char_select(self, screen: pygame.Surface, now_tick: int) -> None:
        state = self._charselect
        state.draw(screen, now_tick)
        if state.done:
            character = state.result
            self._close_char_select()
            if character is not None and character != self.character:
                self._switch_character(character)

    def _switch_character(self, character: str) -> None:
        entries = self.discover_charts(self.song_data_root, character)
        if not entries:
            self.error_message = "No songs found for " + character
            return
        self.character, self.error_message = character, None
        self._load_entries(entries)
        self._refresh_intended_score()

    def _go_back(self) -> None:
        if self._exit_requested:
            return
        if self.audio_manager is not None:
            self.audio_manager.play_sound("cancelMenu")
        # draw() timestamps this on its own clock and sets return_to_menu
        # once the exit movers have finished (goBack's longestTimer).
        self._exit_requested = True

    def _confirm(self) -> None:
        if self.audio_manager is not None:
            self.audio_manager.play_sound("confirmMenu")
        self._pending_song = self._load_selected_song()

    def _toggle_favorite(self) -> None:
        chart = self.selected_chart
        if chart is None:
            return
        save = Save.instance()
        song_id = chart.chart_path.parent.name.casefold()
        if save.is_song_favorited(song_id):
            save.unfavorite_song(song_id)
        else:
            save.favorite_song(song_id)
        if self.audio_manager is not None:
            self.audio_manager.play_sound("favsnap")

    def consume_pending_song(self) -> LoadedSong | None:
        song = getattr(self, "_pending_song", None)
        if song is not None:
            self._pending_song = None
        return song

    # ---- instrumental previews (playCurSongPreview) -------------------------
    def _preview_info(self):
        audio, chart, diff = self.audio_manager, self.selected_chart, self.selected_difficulty
        if audio is None:
            return None
        exts = (".ogg", ".mp3")
        root = audio.asset_root
        if chart is None:  # Random capsule: 'freeplayRandom'
            path = audio._find_optional_asset(root / "preload" / "music" / "freeplayRandom" / "freeplayRandom", exts)
            return (path, 0.0, None) if path else None
        chart_path, meta_path = chart.variants.get(diff, (chart.chart_path, chart.metadata_path))
        inst, start, length = "", 0.0, PREVIEW_DEFAULT_SECONDS
        try:
            play = json.loads(Path(meta_path).read_text(encoding="utf-8")).get("playData", {})
            inst = (play.get("characters") or {}).get("instrumental") or ""
            ps, pe = play.get("previewStart"), play.get("previewEnd")
            if isinstance(ps, (int, float)) and isinstance(pe, (int, float)) and pe > ps:
                start, length = ps / 1000.0, (pe - ps) / 1000.0
        except (OSError, ValueError, TypeError):
            pass
        for folder in dict.fromkeys((chart.chart_path.parent.name, chart.chart_path.parent.name.casefold())):
            for name in (("Inst-" + inst) if inst else None, "Inst"):
                path = name and audio._find_optional_asset(root / "songs" / folder / name, exts)
                if path:
                    return path, start, length
        return None

    def _start_preview(self, now_tick: int) -> None:
        self._preview_due, self._preview = None, None
        info = self._preview_info()
        if info is None:
            return
        path, start, length = info
        audio = self.audio_manager
        try:
            audio._ensure_mixer()
            pygame.mixer.music.load(str(path))
            _set_music_volume(0.0)
            try:
                pygame.mixer.music.play(loops=-1 if length is None else 0, start=start)
            except pygame.error:  # format can't seek: play from the top
                pygame.mixer.music.play(loops=-1 if length is None else 0)
        except pygame.error:
            return
        audio.current_music, audio._fade = path, None
        self._preview = {"path": path, "t0": now_tick, "len": length}

    def _update_preview(self, now_tick: int) -> None:
        audio = self.audio_manager
        if audio is None or not self._intro_done or self._exit_requested or self._cs_tick is not None:
            return
        preview = self._preview
        if preview is not None and audio.current_music != preview["path"]:  # something else took the music
            self._preview = preview = None
            self._preview_key = None
        key = (self.character, self.selected_index, self.selected_difficulty)
        if key != self._preview_key:
            self._preview_key = key
            self._preview_due = now_tick + round(PREVIEW_DELAY * 1000)
        if self._preview_due is not None and now_tick >= self._preview_due:
            self._start_preview(now_tick)
            return
        if preview is not None:
            t, length = (now_tick - preview["t0"]) / 1000.0, preview["len"]
            if length is not None and t >= length:  # previews loop: restart from previewStart
                self._start_preview(now_tick)
                return
            volume = PREVIEW_VOLUME * min(1.0, t / PREVIEW_FADE)
            if length is not None:
                volume *= max(0.0, min(1.0, (length - t) / PREVIEW_FADE))
            _set_music_volume(volume)

    # ---- capsule rank badges ---------------------------------------------------
    def _capsule_badge(self, entry: FreeplayChart, selected: bool, now_tick: int):
        if selected and (RankSlam.pending is not None or RankSlam._run is not None):
            return None  # the slam animates this capsule's badge
        diff = self.selected_difficulty
        if diff is None or diff not in entry.difficulties:
            return None
        if now_tick - self._rank_cache_t > 1000:
            self._rank_cache, self._rank_cache_t = {}, now_tick
        key = (entry.chart_path, diff)
        if key not in self._rank_cache:
            path = entry.variants.get(diff, (entry.chart_path,))[0]
            variation = path.stem.partition("-chart-")[2]
            save_diff = diff if variation in ("", "erect") else "{}-{}".format(diff, variation)
            rank = Save.instance().get_song_rank(entry.chart_path.parent.name.casefold(), save_diff)
            atlas = self._sparrow("freeplay/rankbadges")
            self._rank_cache[key] = None if rank is None else RankSlam._badge(self, rank, 0.9, atlas)
        return self._rank_cache[key]

    def _refresh_intended_score(self) -> None:
        """FreeplayState.hx:2445-2454 - load the saved score/completion."""
        chart = self.selected_chart
        difficulty = self.selected_difficulty
        if chart is None or difficulty is None:
            self._intended_score = 0
            self._intended_completion = 0.0
            return
        save = Save.instance()
        song_id = chart.chart_path.parent.name.casefold()
        path = chart.variants.get(difficulty, (chart.chart_path,))[0]
        variation = path.stem.partition("-chart-")[2]
        if variation not in ("", "erect"):
            difficulty = "{}-{}".format(difficulty, variation)
        score_data = save.get_song_score(song_id, difficulty)
        if score_data is not None:
            self._intended_score = score_data.get("score", 0)
            tallies = score_data.get("tallies", {})
            total = tallies.get("totalNotes", 0)
            if total > 0:
                hits = (
                    tallies.get("sick", 0)
                    + tallies.get("good", 0)
                    + tallies.get("bad", 0)
                    + tallies.get("shit", 0)
                )
                self._intended_completion = min(1.0, max(0.0, hits / total))
            else:
                self._intended_completion = 0.0
        else:
            self._intended_score = 0
            self._intended_completion = 0.0

    @property
    def exiting(self) -> bool:
        """True from the moment goBack starts until the state is reset."""
        return self._exit_requested

    def draw(
        self, screen: pygame.Surface, now_tick: int, underlay: bool = False
    ) -> None:
        """Draw the freeplay groups.

        With underlay=True the caller has already drawn something (the main
        menu) onto `screen`, so the flat background fill is skipped and that
        picture shows through behind the groups as they tween out.
        """
        if self._cs_cursor is not None:
            self._draw_char_select(screen, now_tick)
            return
        width, height = screen.get_size()
        self._advance_transition(now_tick)
        self._now_tick = now_tick
        self._update_preview(now_tick)
        if not underlay:
            screen.fill((7, 9, 28))

        layer = self._draw_layer
        layer(screen, "card", lambda s: self._draw_card(s, now_tick))
        self._draw_card_glow(screen)
        layer(screen, "dj", lambda s: self._draw_dj(s, now_tick))
        layer(screen, "slab", self._draw_slab)
        layer(screen, "backdrop", self._draw_backdrop)
        layer(
            screen, "album",
            lambda s: self._draw_album(s, show_title=self._ti >= ALBUM_TITLE_DELAY),
        )
        dx, dy = layer(screen, "capsules", lambda s: self._draw_capsules(s, now_tick))
        self._row_rects = [(i, rect.move(dx, dy)) for i, rect in self._row_rects]
        layer(screen, "overhead_bar", self._draw_overhead_bar)
        layer(screen, "overhead_text", self._draw_overhead_text)
        dx, dy = layer(
            screen, "diff_arrows", lambda s: self._draw_difficulty(s, now_tick, "arrows")
        )
        self._previous_difficulty_rect.move_ip(dx, dy)
        self._next_difficulty_rect.move_ip(dx, dy)
        layer(screen, "diff_label", lambda s: self._draw_difficulty(s, now_tick, "label"))
        layer(screen, "letters", self._draw_letters)
        if not self._layer_visible("score"):
            self._last_score_tick = None
        layer(screen, "score", lambda s: self._draw_score_panel(s, now_tick))

        def draw_hint(target: pygame.Surface) -> None:
            hint = self.assets.font(16).render(
                "UP / DOWN  SONG     LEFT / RIGHT  DIFFICULTY     ENTER  PLAY     ESC  BACK",
                True,
                (205, 214, 230),
            )
            target.blit(hint, (24, height - 28))

        layer(screen, "hint", draw_hint)

        def draw_cs_hint(target: pygame.Surface) -> None:
            # charSelectHint: 5by7 32px, grey, centred over x -40..1224, pulsing alpha 0.3 -> 0.9
            font = self.__dict__.get("_cs_font")
            if font is None:
                path = self.assets.asset_root / "fonts" / "5by7.ttf"
                font = self._cs_font = pygame.font.Font(str(path), 32) if path.is_file() else self.assets.font(32)
            text = font.render("Press [ TAB ] to change characters", True, (95, 95, 95))
            text.set_alpha(round(255 * (0.3 + 0.6 * (math.sin(now_tick / 1000.0 * 2) + 1) / 2)))
            target.blit(text, text.get_rect(midtop=(round(572 * width / LAYOUT_WIDTH), 18)))

        layer(screen, "cs_hint", draw_cs_hint)
        if self.error_message:
            error = self.assets.font(18).render(
                self.error_message, True, (255, 110, 110)
            )
            screen.blit(
                error, error.get_rect(center=(width // 2, height - 68))
            )

    # ------------------------------------------------------------------
    # Transitions
    # ------------------------------------------------------------------
    def _advance_transition(self, now_tick: int) -> None:
        if self._enter_tick is None:
            self._enter_tick = now_tick
            if self.from_char_select:
                self._enter_tick -= round((DJ_INTRO_SECONDS + 1.0) * 1000)
                self._capsule_intro = False
        if self._cs_tick is not None:
            self._cs_te = (now_tick - self._cs_tick) / 1000.0 - CS_DELAY  # <0 while the DJ plays his animation
        if self._exit_tick is None:
            # goBack clears every tween/timer, so the intro clock freezes there.
            self._t = max(0.0, (now_tick - self._enter_tick) / 1000.0)
            if self._exit_requested:
                self._exit_tick = now_tick
        self._te = (
            None if self._exit_tick is None else (now_tick - self._exit_tick) / 1000.0
        )
        self._ti = max(0.0, self._t - DJ_INTRO_SECONDS)
        if not self._intro_done and self._t >= DJ_INTRO_SECONDS:
            self._intro_done = True  # onDJIntroDone
        if self._te is not None and self._te >= EXIT_DURATION:
            self.return_to_menu = True

    def _layer_visible(self, name: str) -> bool:
        done, ti = self._intro_done, self._ti
        if name in ("backdrop", "album", "diff_label", "diff_arrows", "letters"):
            return done
        if name in ("overhead_text", "score"):
            return done and ti >= POP_DELAY
        if name == "slab":
            return not (done and ti >= BACKDROP_FADE_IN)
        return True

    def _layer_offset(self, name: str, width: int, height: int) -> tuple[int, int]:
        s = width / LAYOUT_WIDTH
        t, ti = self._t, self._ti
        _, pink_w, x0, _ = self._card_metrics()
        enter = (0.0, 0.0)
        target = (0.0, 0.0)  # exitMovers target, as an offset from the rest position
        if name == "card":
            enter = (-pink_w * (1.0 - ease_quart_out(t / CARD_SLIDE_IN)), 0.0)
            target = (-pink_w, 0.0)
        elif name == "slab":
            enter = ((width - x0) * (1.0 - ease_quint_out(t / SLAB_SLIDE_IN)), 0.0)
            target = (1.5 * width - x0, 0.0)
        elif name == "backdrop":
            target = (1.5 * width - x0, 0.0)
        elif name == "dj":
            target = (-1900.0 * s, 0.0)
        elif name == "album":
            target = (330.0 * s, 0.0)
        elif name == "overhead_bar":
            enter = (0.0, -OVERHEAD_HEIGHT * (1.0 - ease_quart_out(t / OVERHANG_SLIDE_IN)))
            target = (0.0, -float(OVERHEAD_HEIGHT))
        elif name == "overhead_text":
            target = (0.0, -172.0)
        elif name == "hint":
            enter = (0.0, 100.0 * (1.0 - ease_quart_out(t / HINT_SLIDE_IN)))
            target = (0.0, -float(height - 28 + 164))
        elif name == "cs_hint":
            enter = (0.0, -100.0 * (1.0 - ease_quart_out(t / 0.8)))
            target = (0.0, -200.0)
        elif name == "diff_label":
            enter = (-390.0 * s * (1.0 - ease_quart_out(ti / DIFF_SLIDE_IN)), 0.0)
            target = (-390.0 * s, 0.0)
        elif name == "diff_arrows":
            target = (-441.0 * s, 0.0)
        elif name == "letters":
            target = (0.0, -184.0)
        elif name == "score":
            target = (440.0 * s, 0.0)
        if self._cs_te is not None and name == "capsules":  # exitMoversCharSel: y -250, 0.8s, wait 0.1
            return 0, round(-250 * ease_expo_in(max(0.0, self._cs_te - 0.1) / 0.8))
        if self._te is None:
            return round(enter[0]), round(enter[1])
        amount = ease_expo_in(self._te / EXIT_SPEEDS.get(name, 0.25))
        return (
            round(enter[0] + (target[0] - enter[0]) * amount),
            round(enter[1] + (target[1] - enter[1]) * amount),
        )

    def _draw_layer(self, screen: pygame.Surface, name: str, draw_fn):
        """Draw one group, shifted by its transition offset; returns the offset."""
        if not self._layer_visible(name):
            return 0, 0
        dx, dy = self._layer_offset(name, screen.get_width(), screen.get_height())
        if not dx and not dy:
            draw_fn(screen)  # settled: no offscreen pass needed
            return 0, 0
        size = screen.get_size()
        surface = self._layer_surface
        if surface is None or surface.get_size() != size:
            surface = pygame.Surface(size, pygame.SRCALPHA)
            self._layer_surface = surface
        surface.fill((0, 0, 0, 0))
        draw_fn(surface)  # always run: it also advances lerps/animations
        if abs(dx) < size[0] and abs(dy) < size[1]:
            screen.blit(surface, (dx, dy))
        return dx, dy

    def _card_tint(self) -> tuple[int, int, int]:
        """pinkBack colour: pink until introDone, yellow after, pink again on exit."""
        if self._te is not None:
            amount = ease_quad_out(self._te / CARD_TINT_OUT)
            start, end = CARD_YELLOW, CARD_PINK
            if not self._intro_done:
                return CARD_PINK
            return tuple(round(a + (b - a) * amount) for a, b in zip(start, end))
        return CARD_YELLOW if self._intro_done else CARD_PINK

    def _draw_card_glow(self, screen: pygame.Surface) -> None:
        """cardGlow flash: introDone (0.45s) and disappear (0.25s), sineOut."""
        if self._te is not None:
            progress, duration = self._te / GLOW_OUT, GLOW_OUT
        elif self._intro_done:
            progress, duration = self._ti / GLOW_IN, GLOW_IN
        else:
            return
        if progress >= 1.0:
            return
        glow = self.assets.load_image("preload:freeplay/cardGlow")
        if glow is None:
            return
        glow = glow.convert_alpha()
        eased = ease_sine_out(progress)
        scale = 1.0 + 0.2 * eased
        size = (max(1, round(glow.get_width() * scale)), max(1, round(glow.get_height() * scale)))
        scaled = pygame.transform.smoothscale(glow, size)
        scaled.set_alpha(round(255 * (1.0 - eased)))
        center = (-30 + glow.get_width() / 2, -30 + glow.get_height() / 2)
        screen.blit(scaled, scaled.get_rect(center=(round(center[0]), round(center[1]))))

    # ------------------------------------------------------------------
    # Background layers
    # ------------------------------------------------------------------
    def _scrolling_row(
        self, screen, text: str, y: int, color, now_tick: int, speed: float, clip_w: int
    ) -> None:
        """BGScrollingText: repeats of the text, 20px apart, drifting at 60px/s."""
        key = "row:{}:{}".format(text, color)
        glyph = self._misc_cache.get(key)
        if glyph is None:
            glyph = self.assets.font(48).render(text, True, color).convert_alpha()
            self._misc_cache[key] = glyph
        period = glyph.get_width() + 20
        start = -(int(now_tick * speed / 1000) % period)
        x = start if speed > 0 else start - period
        while x < clip_w:
            screen.blit(glyph, (x, y))
            x += period

    def _card_metrics(self):
        cached = getattr(self, "_card_metrics_cache", None)
        if cached is None:
            pink = self.assets.load_image(PINK_BACK_ASSET)
            pink_w = pink.get_width() if pink is not None else 530
            x0 = round(pink_w * 0.74)
            cached = (pink, pink_w, x0, x0 + ANGLE_SLANT)
            self._card_metrics_cache = cached
        return cached

    def _draw_background(self, screen: pygame.Surface, now_tick: int = 0) -> None:
        screen.fill((7, 9, 28))
        self._draw_card(screen, now_tick)
        self._draw_backdrop(screen)

    def _draw_card(self, screen: pygame.Surface, now_tick: int) -> None:
        """BackingCard: tinted pinkBack, orange bars (after introDone) and the
        scrolling text rows."""
        width, height = screen.get_size()
        pink, pink_w, x0, edge_x = self._card_metrics()
        pico = self.character == "pico"

        if pico:
            self._draw_pico_card(screen, now_tick, edge_x)
        elif pink is not None:
            tint = self._card_tint()
            key = "pink:{}".format(tint)
            card = self._misc_cache.get(key)
            if card is None:
                card = pink.copy().convert_alpha()
                card.fill(tint + (255,), special_flags=pygame.BLEND_RGBA_MULT)
                if len(self._misc_cache) > 64:
                    self._misc_cache.clear()
                self._misc_cache[key] = card
            screen.blit(card, (0, 0))
        else:
            pygame.draw.rect(screen, self._card_tint(), (0, 0, edge_x, height))
        screen.set_clip(pygame.Rect(0, 0, 0 if pico else edge_x, height))  # BF-only decor
        if self._intro_done and self._te is None:  # orange bars: introDone .. disappear
            pygame.draw.rect(screen, (0xFE, 0xDA, 0x00), (84, 440, pink_w, 75))
            pygame.draw.rect(screen, (0xFF, 0xD4, 0x00), (0, 440, 100, 75))
        faint, bright = (255, 228, 120), (255, 255, 255)
        for text, y, color, speed in CARD_TEXT_ROWS:
            self._scrolling_row(screen, text, y, bright if color else faint, now_tick, speed, edge_x)
        screen.set_clip(None)

    def _backdrop_layer(self, width: int, height: int) -> pygame.Surface:
        """backingImage at pinkBack.width * 0.74 (FreeplayState.hx:340), masked
        by the slanted edge."""
        pico = self.character == "pico"
        _, _, x0, edge_x = self._card_metrics()
        layer = self._card_cache.get((width, height, self.character))
        if layer is None:
            layer = pygame.Surface((width, height), pygame.SRCALPHA)
            card_asset = "preload:freeplay/freeplayBGweek1-pico" if pico else CARD_ASSET
            image = self.assets.load_image(card_asset)
            if image is not None:
                w = max(1, round(image.get_width() * (height + 1) / image.get_height()))
                scaled = self.assets.scaled_image(card_asset, (w, height + 1))
                if scaled is not None:
                    layer.blit(scaled, (x0, 0))
            else:
                layer.fill((38, 24, 84, 255), (x0, 0, width - x0, height))
            mask = pygame.Surface((width, height), pygame.SRCALPHA)
            pygame.draw.polygon(
                mask, (255, 255, 255, 255),
                [(x0, 0), (width, 0), (width, height), (edge_x, height)],
            )
            layer.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
            self._card_cache[(width, height, self.character)] = layer
        return layer

    def _draw_backdrop(self, screen: pygame.Surface) -> None:
        """backingImage: fades up from black over 0.6s (expoOut) at onDJIntroDone."""
        width, height = screen.get_size()
        layer = self._backdrop_layer(width, height)
        brightness = ease_expo_out(self._ti / BACKDROP_FADE_IN)
        if brightness < 1.0:
            layer = layer.copy()
            value = round(255 * brightness)
            layer.fill((value, value, value, 255), special_flags=pygame.BLEND_RGBA_MULT)
        screen.blit(layer, (0, 0))

    def _draw_slab(self, screen: pygame.Surface) -> None:
        """blackOverlayBullshitLOLXD: black slab, same slanted shape as the backdrop."""
        width, height = screen.get_size()
        _, _, x0, edge_x = self._card_metrics()
        key = ("slab", width, height)
        slab = self._card_cache.get(key)
        if slab is None:
            slab = pygame.Surface((width, height), pygame.SRCALPHA)
            pygame.draw.polygon(
                slab, (0, 0, 0, 255),
                [(x0, 0), (width, 0), (width, height), (edge_x, height)],
            )
            self._card_cache[key] = slab
        screen.blit(slab, (0, 0))

    def _draw_pico_card(self, screen: pygame.Surface, now_tick: int, edge_x: int) -> None:
        """Approximation of Pico's backing card: glow plus scrolling art."""
        height = screen.get_height()
        screen.set_clip(pygame.Rect(0, 0, edge_x, height))
        screen.fill((0x24, 0x1C, 0x4A), (0, 0, edge_x, height))
        folder = "preload:freeplay/backingCards/pico/"
        glow = self.assets.load_image(folder + "glow")
        if glow is not None:
            screen.blit(glow, glow.get_rect(center=(edge_x // 3, height // 2)))
        # (image, y, pixels per second)
        for name, y, speed in (("lowerLoop", 440, 60), ("middleLoop", 330, -90)):
            image = self.assets.load_image(folder + name)
            if image is None:
                continue
            x = int(now_tick * speed / 1000) % image.get_width() - image.get_width()
            while x < edge_x:
                screen.blit(image, (x, y))
                x += image.get_width()
        screen.set_clip(None)

    def _draw_dj(self, screen: pygame.Surface, now_tick: int) -> None:
        """AnimateAtlasFreeplayDJ; bf.json: useAnimatePosition, idle = 'Idle'.
        Plays the intro animation first (Intro state), then idles."""
        renderer = self.assets
        asset = "preload:freeplay/freeplay-pico" if self.character == "pico" else DJ_ASSET
        position = DJ_POSITION if DJ_USE_TIMELINE_ORIGIN else DJ_CENTER
        animations = [{"name": "idle", "prefix": DJ_IDLE_LABEL, "looped": True}]
        leaving = self._cs_tick is not None
        if leaving:
            animations.append({"name": "cs", "prefix": DJ_CS_LABEL, "looped": False})
        intro = bool(DJ_INTRO_LABEL) and not self._intro_done and not leaving
        if intro:
            animations.append({"name": "intro", "prefix": DJ_INTRO_LABEL, "looped": False})
        previous = renderer.animate_props_use_timeline_origin
        renderer.animate_props_use_timeline_origin = DJ_USE_TIMELINE_ORIGIN
        try:
            drawn = None
            if leaving:  # dj.toCharSelect()
                frame = int(max(0, now_tick - self._cs_tick) * 24 / 1000)
                drawn = renderer.draw_animate_asset(screen, asset, animations, "cs", frame, position)
                if drawn is not False:
                    return
            if intro:
                drawn = renderer.draw_animate_asset(
                    screen, asset, animations, "intro", int(self._t * 24), position
                )
            if not intro or drawn is False:  # no intro animation available
                renderer.draw_animate_asset(
                    screen, asset, animations, "idle", now_tick * 24 // 1000, position
                )
        finally:
            renderer.animate_props_use_timeline_origin = previous

    def _sparrow(self, path: str):
        """Cached Sparrow atlas (animated difficulty labels, flames)."""
        cache = self.__dict__.setdefault("_sparrows", {})
        if path not in cache:
            from funkin.ui.results.ResultState import Sparrow
            cache[path] = Sparrow(self.assets, path)
        return cache[path]

    def _draw_difficulty_stars(self, screen: pygame.Surface, now_tick: int) -> None:
        """Rating stars from the 'diff stars' Animate asset: one 100-frame keyframe per rating (1..15), dot for 0."""
        entry = self.entries[self.selected_index - 1] if self.selected_index > 0 else None
        if entry is None:
            return
        diff = self.selected_difficulty
        rating = int(entry.ratings.get(diff, 0)) if diff in entry.ratings else 0
        base = (min(rating, 15) - 1) * 100 if rating >= 1 else 1500
        frame = base + ((now_tick * 24 // 1000) % 100 if rating >= 1 else 0)  # keyframe loops while held
        asset = self.__dict__.get("_stars_asset")
        if asset is None:  # the folder name differs between FNF versions
            asset = next((p for p in (STARS_ASSET, "preload:freeplay/freeplayStars", "preload:freeplay/diffstars")
                          if self.assets._load_animate_asset(p) is not None), STARS_ASSET)
            self._stars_asset = asset
        # Draw on a scratch layer, then place the row's real bounding box: left edge on the
        # album's left edge, sitting just above the cover (shrunk only if wider than the cover).
        size = screen.get_size()
        layer = self.__dict__.get("_stars_layer")
        if layer is None or layer.get_size() != size:
            layer = self._stars_layer = pygame.Surface(size, pygame.SRCALPHA)
        layer.fill((0, 0, 0, 0))
        try:
            self.assets.draw_animate_asset(
                layer, asset, [{"name": "stars", "prefix": "@timeline"}], "stars", frame,
                (size[0] + STARS_CENTER[0] - 330, STARS_CENTER[1] + 125), 1.0,
                top_left=True, timeline_origin=True,
            )
        except Exception:  # asset not installed: skip quietly
            return
        boxes = self.__dict__.setdefault("_stars_boxes", {})
        box = boxes.get(rating)
        if box is None:
            box = boxes[rating] = layer.get_bounding_rect()
        if box.width == 0:
            return
        row = layer.subsurface(box)
        fit = min(1.0, 264 / box.width)
        if fit < 1.0:
            row = pygame.transform.smoothscale(row, (round(box.width * fit), round(box.height * fit)))
        album_left = size[0] - 190 - 132
        screen.blit(row, (album_left, STARS_BOTTOM - row.get_height()))

    def _draw_album(self, screen: pygame.Surface, show_title: bool = True) -> None:
        width = screen.get_width()
        chart = self.selected_chart
        album = (
            chart.albums.get(self.selected_difficulty, chart.album)
            if chart is not None
            else "volume1"
        )
        art_key = "preload:freeplay/albumRoll/" + album
        art = self.assets.load_image(art_key)
        if art is not None:
            size = (264, max(1, round(art.get_height() * 264 / art.get_width())))
            scaled = self.assets.scaled_image(art_key, size)
            if scaled is not None:
                screen.blit(scaled, scaled.get_rect(center=(width - 190, 400)))
        self._draw_difficulty_stars(screen, self._now_tick)
        if not show_title:
            return
        title_key = art_key + "-text"
        if not self.assets.draw_atlas_animation(
            screen, title_key, "idle", (width - 250, 568), 0
        ):
            # Sheet holds several frames side by side; show only the first.
            title = self.assets.load_image(title_key)
            if title is not None:
                first = title.subsurface((0, 0, title.get_width() // 2, title.get_height()))
                screen.blit(first, first.get_rect(center=(width - 250, 568)))

    # ------------------------------------------------------------------
    # Capsules
    # ------------------------------------------------------------------
    @staticmethod
    def _draw_heart(screen: pygame.Surface, center: tuple[int, int], size: int, color) -> None:
        cx, cy = center
        r = size // 4
        pygame.draw.circle(screen, color, (cx - r, cy - r // 2), r)
        pygame.draw.circle(screen, color, (cx + r, cy - r // 2), r)
        pygame.draw.polygon(
            screen, color,
            [(cx - 2 * r, cy - r // 4), (cx + 2 * r, cy - r // 4), (cx, cy + 2 * r)],
        )

    def _draw_capsules(self, screen: pygame.Surface, now_tick: int) -> None:
        width, height = screen.get_size()
        self._row_rects = []
        count = self._capsule_count()
        if not count:
            text = self.assets.font(26).render("NO SONGS FOUND", True, (255, 255, 255))
            screen.blit(text, text.get_rect(center=(round(width * 0.67), 300)))
            return

        last = min(count, max(0, self.selected_index - 1) + VISIBLE_SONG_ROWS)
        first = max(0, last - VISIBLE_SONG_ROWS)
        row_width = round(CAPSULE_WIDTH * CAPSULE_SCALE)
        row_height = round(CAPSULE_HEIGHT * CAPSULE_SCALE)
        elapsed = (
            0.0
            if self._last_scroll_tick is None
            else max(0.0, (now_tick - self._last_scroll_tick) / 1000.0)
        )
        self._last_scroll_tick = now_tick
        if self._te is not None:
            elapsed = 0.0  # goBack: doLerp = false, doJumpOut = true
        self._update_row_positions(CAPSULE_BASE_X, CAPSULE_SELECTED_Y, elapsed)
        squash = 1.0
        out_x: float | None = None
        if self._te is not None:
            frame = int(self._te * 24)  # jump-out: one xFrames step per 1/24s
            if frame >= 1:
                step = min(frame - 1, len(CAPSULE_SQUASH) - 1)
                squash = CAPSULE_SQUASH[step]
                out_x = width * CAPSULE_OUT_X[min(step, len(CAPSULE_OUT_X) - 1)]
        else:
            frame = int(self._t * 24)  # jump-in
            if 1 <= frame <= len(CAPSULE_SQUASH):
                squash = CAPSULE_SQUASH[frame - 1]
        assert self._row_positions is not None

        small = self.assets.font(12)
        big = self.assets.font(30)
        for index in range(first, last):
            entry = self.entries[index - 1] if index > 0 else None
            position_x, position_y = self._row_positions[index]
            if out_x is not None:
                position_x = out_x
            if index == self.selected_index and self._capsule_nudge_anim:
                n = self._capsule_nudge_anim
                e = (now_tick - n["t0"]) / 1000.0
                if 0 <= e < 0.2:
                    position_x -= n["move"] * (ease_expo_out(e / 0.1) if e < 0.1 else 1 - ease_expo_in_((e - 0.1) / 0.1))
            rect = pygame.Rect(round(position_x), round(position_y), row_width, row_height)
            self._row_rects.append((index, rect.inflate(20, 12)))
            selected = index == self.selected_index
            animation = (
                "mp3 capsule w backing"
                if selected
                else "mp3 capsule w backing NOT SELECTED"
            )
            drew = self._draw_capsule_backing(
                screen,
                "preload:freeplay/freeplayCapsule/capsule/freeplayCapsule" + ("_pico" if self.character == "pico" else ""),
                animation,
                rect,
                (now_tick * 24 // 1000) % 8,
                squash,
            )
            if not drew:
                pygame.draw.rect(screen, (33, 37, 61), rect, border_radius=18)
                pygame.draw.rect(
                    screen,
                    (0, 170, 255) if selected else (63, 79, 120),
                    rect,
                    width=4 if selected else 2,
                    border_radius=18,
                )

            label = "Random" if entry is None else entry.song_name
            max_text_width = round(row_width * 0.58)
            name_key = (label, selected, max_text_width)
            name = self._song_name_surfaces.get(name_key)
            if name is None:
                name = self.assets.font(27).render(
                    label,
                    True,
                    (255, 255, 255) if selected else (195, 205, 225),
                )
                if name.get_width() > max_text_width:
                    ratio = max_text_width / name.get_width()
                    name = pygame.transform.smoothscale(
                        name, (max_text_width, max(1, round(name.get_height() * ratio)))
                    )
                self._song_name_surfaces[name_key] = name
            name_x = rect.x + NAME_OFFSET
            screen.blit(name, (name_x, rect.y + (rect.height - name.get_height()) // 2))

            dim = (170, 185, 215) if selected else (125, 140, 175)
            if entry is None:
                info = "...."
            else:
                parts = ["BPM {}".format(entry.bpm) if entry.bpm else "BPM ---", "...."]
                if entry.week is not None:
                    parts.append("WEEK {}".format(entry.week))
                info = "   ".join(parts)
            info_surface = small.render(info, True, dim)
            screen.blit(info_surface, (name_x, rect.centery + 20))

            if entry is not None:
                diff = self.selected_difficulty if selected else "normal"
                if diff not in entry.ratings:
                    diff = next(iter(entry.ratings), "normal")
                rating = big.render("{:02d}".format(entry.ratings.get(diff, 0)), True, dim)
                screen.blit(
                    rating,
                    (rect.right - 22 - rating.get_width(),
                     rect.centery - rating.get_height() // 2 - 4),
                )
                badge = self._capsule_badge(entry, selected, now_tick)
                if badge is not None:
                    screen.blit(badge, badge.get_rect(center=(rect.right - RankSlam.BADGE_DX, rect.centery)))
                label_surface = small.render("DIFFICULTY", True, dim)
                screen.blit(
                    label_surface,
                    (rect.right - 27 - label_surface.get_width(), rect.centery + 20),
                )
                if entry.icon:
                    self.assets.draw_atlas_animation(
                        screen,
                        "preload:freeplay/icons/{}pixel".format(entry.icon),
                        "idle",
                        (rect.x + 39, rect.centery),
                        (now_tick * 10 // 1000) % 2,
                        scale=2.0,
                        smooth=False,  # pixel art: nearest-neighbour
                    )
                song_id = entry.chart_path.parent.name.casefold()
                if Save.instance().is_song_favorited(song_id):
                    self._draw_heart(screen, (rect.right - 30, rect.y + 14), 16, (255, 80, 120))

    def _draw_capsule_backing(
        self, screen: pygame.Surface, asset: str, animation: str,
        rect: pygame.Rect, frame: int, squash: float,
    ) -> bool:
        """Capsule backing, stretched like SongMenuItem's jump-in/out frames
        (scale.x = k, scale.y = 1 / k)."""
        if abs(squash - 1.0) < 1e-3:
            return bool(self.assets.draw_atlas_animation(
                screen, asset, animation, rect.center, frame, scale=CAPSULE_SCALE,
            ))
        pad = rect.inflate(rect.width, rect.height)
        temp = pygame.Surface(pad.size, pygame.SRCALPHA)
        drew = self.assets.draw_atlas_animation(
            temp, asset, animation, (pad.width // 2, pad.height // 2), frame,
            scale=CAPSULE_SCALE,
        )
        if not drew:
            return False
        size = (max(1, round(pad.width * squash)), max(1, round(pad.height / squash)))
        squashed = pygame.transform.smoothscale(temp, size)
        screen.blit(squashed, squashed.get_rect(center=rect.center))
        return True

    def _update_row_positions(
        self, base_x: int, selected_y: int, elapsed: float
    ) -> None:
        targets = [
            (
                # Selected capsule sticks out furthest right; the rest tuck left.
                base_x - 44 * math.sqrt(abs(index - self.selected_index)),
                selected_y + (index - self.selected_index) * SONG_ROW_HEIGHT,
            )
            for index in range(self._capsule_count())
        ]
        if self._row_positions is None or len(self._row_positions) != len(targets):
            if self._capsule_intro:
                # initPosition(FlxG.width, 0): jump in from the right edge.
                self._row_positions = [(float(LAYOUT_WIDTH), y) for _, y in targets]
                self._capsule_intro = False
            else:
                self._row_positions = targets
                return
        self._row_positions = [
            (
                smooth_lerp_precision(cx, tx, elapsed, 0.256),
                smooth_lerp_precision(cy, ty, elapsed, 0.192),
            )
            for (cx, cy), (tx, ty) in zip(self._row_positions, targets)
        ]

    # ------------------------------------------------------------------
    # HUD
    # ------------------------------------------------------------------
    def _draw_overhead(self, screen: pygame.Surface) -> None:
        self._draw_overhead_bar(screen)
        self._draw_overhead_text(screen)

    def _draw_overhead_bar(self, screen: pygame.Surface) -> None:
        pygame.draw.rect(screen, (0, 0, 0), (0, 0, screen.get_width(), OVERHEAD_HEIGHT))

    def _draw_overhead_text(self, screen: pygame.Surface) -> None:
        width = screen.get_width()
        font = self.assets.font(40)
        left = font.render("FREEPLAY", True, (255, 255, 255))
        right = font.render(OST_NAME, True, (255, 255, 255))
        screen.blit(left, (20, (OVERHEAD_HEIGHT - left.get_height()) // 2))
        screen.blit(
            right,
            (width - 20 - right.get_width(), (OVERHEAD_HEIGHT - right.get_height()) // 2),
        )

    def _draw_letters(self, screen: pygame.Surface) -> None:
        """Visual-only sort tab strip (ALL is the active tab)."""
        font = self.assets.font(24)
        x, y = 408, 84
        screen.set_clip(pygame.Rect(396, 72, 400, 48))
        for letters in SORT_LETTERS:
            active = letters == "ALL"
            if letters == "♥":
                self._draw_heart(screen, (x + 10, y + 16), 20, (200, 205, 230))
                x += 28 + 8
                pygame.draw.circle(screen, (200, 205, 230), (x, y + 22), 3)
                x += 14
                continue
            surface = font.render(
                letters, True, (255, 255, 255) if active else (200, 205, 230)
            )
            screen.blit(surface, (x, y + (0 if active else 4)))
            x += surface.get_width() + 8
            pygame.draw.circle(screen, (200, 205, 230), (x, y + 22), 3)
            x += 14
        screen.set_clip(None)

    def _draw_score_panel(self, screen: pygame.Surface, now_tick: int) -> None:
        """FreeplayState.hx lerpScore/lerpCompletion with the original layout."""
        elapsed = (
            0.0
            if self._last_score_tick is None
            else max(0.0, (now_tick - self._last_score_tick) / 1000.0)
        )
        self._last_score_tick = now_tick
        self._lerp_score = smooth_lerp_precision(
            self._lerp_score, float(self._intended_score), elapsed, 0.031
        )
        self._lerp_completion = smooth_lerp_precision(
            self._lerp_completion, self._intended_completion, elapsed, 0.031
        )
        width = screen.get_width()
        right = width - 40

        # fnfHighscoreSpr: sparrow atlas, first frame (FreeplayState.hx:593-594).
        if not self.assets.draw_atlas_animation(
            screen, "preload:freeplay/highscore", "highscore small instance 1",
            (width - 276, 92), 0,
        ):
            text = self.assets.font(30).render("HIGHSCORE", True, (255, 190, 40))
            screen.blit(text, (width - 416, 72))

        # clearBox at (FlxG.width - 115, 65) (FreeplayState.hx:609).
        box = pygame.Rect(width - 115, 65, 90, 48)
        clear_img = self.assets.load_image("preload:freeplay/clearBox")
        if clear_img is not None:
            screen.blit(clear_img, box.topleft)
        else:
            pygame.draw.rect(screen, (0, 0, 0), box)
            cleared = self.assets.font(12).render("CLEARED", True, (255, 255, 255))
            screen.blit(cleared, cleared.get_rect(midtop=(box.centerx, box.y + 4)))
        percent = self.assets.font(26).render(
            "{}%".format(round(self._lerp_completion * 100)), True, (255, 255, 255)
        )
        screen.blit(percent, percent.get_rect(midright=(box.right - 8, box.bottom - 14)))

        digit_font = self.assets.font(54)
        cell = 44
        digits = "{:07d}".format(min(9999999, round(self._lerp_score)))
        for i, char in enumerate(digits):
            glyph = digit_font.render(char, True, DIGIT_COLOR)
            screen.blit(
                glyph,
                glyph.get_rect(center=(right - cell * len(digits) + cell * i + cell // 2, 160)),
            )

    def _draw_difficulty(
        self, screen: pygame.Surface, now_tick: int, part: str = "all"
    ) -> None:
        difficulty = self.selected_difficulty
        if difficulty is None:
            return
        if part in ("all", "arrows"):
            self._previous_difficulty_rect = pygame.Rect(20, 68, 58, 96)
            self._next_difficulty_rect = pygame.Rect(325, 68, 58, 96)
            for rect, flip in (
                (self._previous_difficulty_rect, False),
                (self._next_difficulty_rect, True),
            ):
                self.assets.draw_atlas_animation(
                    screen,
                    "preload:freeplay/freeplaySelector/freeplaySelector" + ("_pico" if self.character == "pico" else ""),
                    "arrow pointer loop",
                    rect.center,
                    (now_tick * 24 // 1000) % 15,
                    flip_x=flip,
                )
        if part not in ("all", "label"):
            return
        def label(name: str, dx: float = 0.0, dy: float = 0.0, alpha: int = 255) -> None:
            if name == "nightmare" and self._nightmare_label(screen, now_tick, dx, dy, alpha):
                return
            key = "preload:freeplay/freeplay" + name
            image = self.assets.load_image(key)
            center = (round(196 + dx), round(116 + dy))
            if image is None:
                surf = self.assets.font(26).render(name.upper(), True, (255, 255, 255))
            else:
                scale = min(2.5, 250 / image.get_width(), 90 / image.get_height())
                size = (max(1, round(image.get_width() * scale)), max(1, round(image.get_height() * scale)))
                surf = self.assets.scaled_image(key, size)
                if surf is None:
                    return
            if alpha < 255:
                surf = surf.copy()
                surf.set_alpha(alpha)
            screen.blit(surf, surf.get_rect(center=center))

        screen.set_clip(pygame.Rect(78, 40, 247, 150))  # scissor: labels slide out from / behind the two arrows
        anim = self._diff_anim
        elapsed = (now_tick - anim["t0"]) / 1000.0 if anim else 1.0
        if anim and 0 <= elapsed < 0.2:
            p = ease_circ_inout(elapsed / 0.2)
            d = anim["dir"]
            label(anim["old"], -d * 410 * p, 0, round(255 * (1 - p)))  # outgoing slides off and fades out
            first = elapsed < 1 / 24  # incoming: starts half transparent (5px high on the first tick), fades to full
            label(difficulty, d * 410 * (1 - p), -5 if first else 0, round(255 * (0.5 + 0.5 * p)))
        else:
            label(difficulty)
        screen.set_clip(None)

    def _nightmare_label(self, screen: pygame.Surface, now_tick: int, dx: float, dy: float, alpha: int) -> bool:
        """freeplaynightmare.xml ('idle', 25 frames) with freeplayFlame.xml fire loops behind it."""
        tex = self._sparrow("freeplay/freeplaynightmare")
        if not tex.n("idle"):
            return False
        tick = now_tick * 24 // 1000
        cx, cy = 196 + dx, 116 + dy
        flame = self._sparrow("freeplay/freeplayFlame")
        if flame.n("fire loop full instance 1"):
            for k in range(3):  # three flames across the word, offset in phase
                flame.draw(screen, "fire loop full instance 1", (tick + 3 * k) % 10,
                           cx - 54 + (k - 1) * 82, cy + 37 - 199, alpha=alpha)
        tex.draw(screen, "idle", tick % 25, cx - 105, cy - 37, alpha=alpha)
        return True

    def _change_song(self, amount: int) -> None:
        count = self._capsule_count()
        if not count:
            return
        previous = self.selected_index
        previous_difficulty = self.selected_difficulty
        self.selected_index = (self.selected_index + amount) % count
        if self.selected_index != previous:
            if self.audio_manager is not None:
                self.audio_manager.play_sound("scrollMenu", 0.4)
            kept = self._difficulties()
            self.difficulty_index = (
                kept.index(previous_difficulty)
                if previous_difficulty in kept
                else self._default_difficulty_index()
            )
            self.error_message = None
            self._refresh_intended_score()

    def _change_difficulty(self, amount: int) -> None:
        difficulties = self._difficulties()
        if not difficulties:
            return
        previous = self.difficulty_index
        old_name = self.selected_difficulty
        keep = self.selected_chart
        self.difficulty_index = (
            self.difficulty_index + amount
        ) % len(difficulties)
        if self.difficulty_index != previous:
            now = pygame.time.get_ticks()
            direction = 1 if amount > 0 else -1
            self._diff_anim = {"t0": now, "old": old_name, "dir": direction}
            self._capsule_nudge_anim = {"t0": now, "move": 15 * direction}
            if self.audio_manager is not None:
                self.audio_manager.play_sound("scrollMenu", 0.4)
            self.error_message = None
            self._filter_entries(keep)
            self._refresh_intended_score()

    def _default_difficulty_index(self) -> int:
        difficulties = self._difficulties()
        if "normal" not in difficulties:
            return 0
        return difficulties.index("normal")

    def _load_selected_song(self) -> LoadedSong | None:
        chart = self.selected_chart
        difficulty = self.selected_difficulty
        if difficulty is None:
            return None
        if chart is None:  # Random capsule: pick any chart with this difficulty.
            pool = [e for e in self.entries if difficulty in e.difficulties]
            chart = random.choice(pool or self.entries)
            if difficulty not in chart.difficulties:
                difficulty = chart.difficulties[0]
        try:
            # Erect/Nightmare etc. load from their variation's chart + metadata.
            chart_path, metadata_path = chart.variants.get(
                difficulty, (chart.chart_path, chart.metadata_path)
            )
            song = SongRegistry.load_local_chart(
                chart_path,
                metadata_path=metadata_path,
                difficulty=difficulty,
            )
        except (OSError, UnicodeError, ValueError, TypeError) as error:
            self.error_message = str(error)
            return None
        self.error_message = None
        return song

    def _select_song_at(self, position: tuple[int, int]) -> int | None:
        for entry_index, rect in self._row_rects:
            if rect.collidepoint(position):
                if entry_index != self.selected_index:
                    self.selected_index = entry_index
                    self.difficulty_index = self._default_difficulty_index()
                    self._refresh_intended_score()
                return entry_index
        return None