"""Asset-backed stage and Sparrow-atlas rendering for the gameplay harness."""

from __future__ import annotations

import ctypes
import json
import bisect
import math
import os
import random
import re
import sys
import time
import zlib
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

import pygame


PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_ASSET_ROOT = PROJECT_ROOT / "assets"
ATLAS_FRAME_NUMBER = re.compile(r"(\d+)$")

# --- Performance tuning ----------------------------------------------------
# While the camera zoom is tweening (zoom bops, camera zooms) every sprite
# wants a new pixel size each frame. Re-running smoothscale or re-composing
# symbol timelines for sizes that are never used again is what causes the lag,
# so during motion cheap scaling is used and full quality returns once the zoom
# has settled. Set FAST_SCALE_WHILE_ZOOMING = False to always use full quality.
FAST_SCALE_WHILE_ZOOMING = True
SCALE_SETTLE_MS = 160
ANIMATE_COMPOSE_STEP = 1.03  # symbol frames are composed on a 3% scale grid while zooming
_FRAME_MATCH_CACHE: dict[tuple[int, str], tuple[dict, list]] = {}
# Atlas frames whose scaled size exceeds this many pixels are drawn cropped to the screen.
HUGE_SPRITE_PIXELS = 25_000_000
# Above this, a size seen only once (a zoom-tween step) is drawn cropped, not cached.
LARGE_SPRITE_PIXELS = 2_000_000


def _total_system_memory_bytes() -> int | None:
    """Total physical RAM, or None if it can't be read (psutil, POSIX, then Windows)."""
    try:
        import psutil

        return int(psutil.virtual_memory().total)
    except Exception:
        pass
    try:
        return int(os.sysconf("SC_PAGE_SIZE")) * int(os.sysconf("SC_PHYS_PAGES"))
    except (ValueError, OSError, AttributeError):
        pass
    try:
        class _MemoryStatus(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        status = _MemoryStatus()
        status.dwLength = ctypes.sizeof(_MemoryStatus)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return int(status.ullTotalPhys)
    except Exception:
        pass
    return None


# Image caches may use up to half of the machine's RAM in total (fixed at load).
# Falls back to 1 GiB if the amount of RAM can't be read.
SYSTEM_MEMORY_BYTES = _total_system_memory_bytes()
CACHE_BUDGET_BYTES = (SYSTEM_MEMORY_BYTES // 2) if SYSTEM_MEMORY_BYTES else 1024 * 1024 * 1024
# How the budget is split between the renderer's caches (sums to 1.0).
CACHE_SHARE_FRAMES = 0.50
CACHE_SHARE_ANIMATE = 0.40   # composed Adobe Animate character frames
CACHE_SHARE_STAGE_BASE = 0.30
CACHE_SHARE_STAGE_TINTED = 0.15
CACHE_SHARE_STAGE_TRANSIENT = 0.05


def _surface_bytes(value) -> int:
    """Approximate memory of a cached value: a Surface, or a tuple/list/dict holding some."""
    if hasattr(value, "get_width"):
        return value.get_width() * value.get_height() * 4
    if isinstance(value, dict):
        value = value.values()
    if isinstance(value, (tuple, list)) or type(value).__name__ == "dict_values":
        return sum(_surface_bytes(item) for item in value)
    return 0


from funkin.util import MixedCharacter
class _CachedFont:
    """pygame Font whose render() results are cached: HUD text, receptor glyphs and
    countdown numbers were re-rendered from the font file every single frame."""

    __slots__ = ("_font", "_cache")

    def __init__(self, font) -> None:
        self._font = font
        self._cache: dict = {}

    def render(self, text, antialias, color, background=None):
        color = tuple(color)
        key = (text, bool(antialias), color,
               None if background is None else tuple(background))
        surface = self._cache.get(key)
        if surface is None:
            if len(self._cache) >= 256:
                self._cache.clear()
            if background is None:
                surface = self._font.render(text, antialias, color)
            else:
                surface = self._font.render(text, antialias, color, background)
            self._cache[key] = surface
        else:
            surface.set_alpha(255)  # callers fade a surface with set_alpha()
        return surface

    def __getattr__(self, name):
        return getattr(self._font, name)


def _evict_oldest(cache: dict, max_entries: int, share: float = 0.25) -> None:
    n = len(cache)
    if n >= max_entries:
        for key in list(cache)[: max(1, max_entries // 4)]:
            cache.pop(key, None)
    if n & 31:
        return
    max_bytes = int(CACHE_BUDGET_BYTES * share)
    total = sum(_surface_bytes(value) for value in cache.values())
    if total <= max_bytes:
        return
    for key in list(cache):
        value = cache.pop(key)
        total -= _surface_bytes(value)
        if total <= max_bytes * 0.75:
            break

# FNF/Flixel world resolution. Stage JSON positions are in these pixels.
GAME_WIDTH = 1280.0
GAME_HEIGHT = 720.0
PACKER_FRAME = re.compile(r"^(.*?)\s*=\s*(-?\d+)\s+(-?\d+)\s+(\d+)\s+(\d+)$")
# Secondary atlases of a character (pico misses, deaths) use the main atlas'
# idle box as their origin. Set False to restore bottom-centre anchoring.
SHARED_ATLAS_ORIGIN = True
# Nudge (Flixel world px) for the A-Bot speaker if it sits off Nene's feet.
ABOT_NUDGE = (0.0, 0.0)
# aBotViz bars: cumulative x/y steps left to right (ABotVis.hx).
ABOT_VIZ_STEP_X = (0, 59, 56, 66, 54, 52, 51)
ABOT_VIZ_STEP_Y = (0, -8, -3.5, -0.4, 0.5, 4.7, 7)

ATLAS_TEXT_SPECIAL_PREFIXES = {
    "&": "-andpersand-",
    "😠": "-angry faic-",
    "'": "-apostraphie-",
    "\\": "-back slash-",
    ",": "-comma-",
    "-": "-dash-",
    "↓": "-down arrow-",
    "”": "-end quote-",
    "!": "-exclamation point-",
    "/": "-forward slash-",
    ">": "-greater than-",
    "♥": "-heart-",
    "♡": "-heart-",
    "←": "-left arrow-",
    "<": "-less than-",
    "*": "-multiply x-",
    ".": "-period-",
    "?": "-question mark-",
    "→": "-right arrow-",
    "“": "-start quote-",
    "↑": "-up arrow-",
}


@dataclass(frozen=True)
class AtlasFrame:
    """One Sparrow/packer sub-texture.

    x/y/width/height: the region as *stored* on the sheet. For rotated frames
    the displayed image is that region turned 90 degrees, i.e. height x width.
    frame_x/frame_y/frame_width/frame_height: Starling "trim" data. The sprite's
    real box is frame_width x frame_height and the crop is drawn at
    (-frame_x, -frame_y) inside it. frame_width/height of 0 means untrimmed.
    """

    name: str
    x: int
    y: int
    width: int
    height: int
    rotated: bool = False
    frame_x: int = 0
    frame_y: int = 0
    frame_width: int = 0
    frame_height: int = 0

    @property
    def box_size(self) -> tuple[int, int]:
        display_w, display_h = (
            (self.height, self.width) if self.rotated else (self.width, self.height)
        )
        return (
            self.frame_width or display_w,
            self.frame_height or display_h,
        )


@dataclass(frozen=True)
class AnimateSprite:
    image: pygame.Surface
    rect: pygame.Rect
    rotated: bool


class BlazinStageController:
    """phillyBlazin.hxc: darkened characters, lightning strikes and rain."""

    FLASH_LAYERS = (("skyAdditive", 0.7, 1.5), ("foregroundMultiply", 0.64, 1.5),
                    ("additionalLighten", 0.3, 0.3))

    def __init__(self, renderer, stage_id: str):
        self.renderer, self.stage_id = renderer, stage_id
        self.rng = random.Random()
        self.char_alpha = 1.0
        self.rain = None
        self._reset(0.0)

    def _reset(self, position: float) -> None:
        self.clock = position
        self.next_strike = max(0.0, position) + 3000.0
        self.strike = None
        self.bolt_x = 0

    def advance(self, position: float, beat_ms: float = 500.0) -> None:
        if position < self.clock - 1000.0:  # song restarted
            self._reset(position)
        self.clock = position
        if position >= self.next_strike:
            self.strike = position
            self.next_strike = position + self.rng.uniform(7000.0, 15000.0)
            self.bolt_x = self.rng.randint(*((-250, 280) if self.rng.random() < 0.65 else (780, 900)))
            self._thunder()
        self._apply_state()

    def _since_strike(self) -> float:
        return 999.0 if self.strike is None else (self.clock - self.strike) / 1000.0

    def _apply_state(self) -> None:
        state, t = self.renderer.prop_state, self._since_strike()
        for name, peak, fade in self.FLASH_LAYERS:
            alpha = peak * max(0.0, 1.0 - t / fade)
            state[name] = {"visible": alpha > 0.0, "alpha": alpha}
        state["lightning"] = {"visible": t < 1.5, "anim": "strike",
                              "anim_time": t * 1000.0, "x": self.bolt_x}

    def tint(self, role: str) -> int:
        """Grey level the character is multiplied by."""
        rest = 0x88 if role == "gf" else 0xDE
        u = min(1.0, max(0.0, self._since_strike() / 0.3))
        return round(0x60 + (rest - 0x60) * u)

    def _thunder(self) -> None:
        path = self.renderer._find_sound("Lightning{}".format(self.rng.randint(1, 3)))
        if path is not None and pygame.mixer.get_init():
            try:
                pygame.mixer.Sound(str(path)).play()
            except pygame.error:
                pass

    def draw_overlay(self, screen) -> None:
        """Two scrolling sheets of streaks: a cheap stand-in for the rain
        shader, which would be far too slow to run per pixel on the CPU."""
        width, height = screen.get_size()
        if self.rain is None or self.rain[0].get_size() != (width, height):
            self.rain = [self._rain_sheet(width, height, *look) for look in
                         ((420, 22, (26, 30, 46)), (150, 46, (44, 52, 74)))]
        now = pygame.time.get_ticks() / 1000.0
        for sheet, speed in zip(self.rain, (700.0, 1150.0)):
            y = int(now * speed) % height
            x = int(now * speed * 0.18) % width
            for ox in (x, x - width):
                for oy in (y, y - height):
                    screen.blit(sheet, (ox, oy), special_flags=pygame.BLEND_RGB_ADD)

    @staticmethod
    def _rain_sheet(width, height, count, length, color):
        sheet, rng = pygame.Surface((width, height)), random.Random(count)
        for _ in range(count):
            x, y = rng.randrange(width), rng.randrange(height)
            for ox in (0, -width):  # wrap, so the sheet tiles without seams
                for oy in (0, -height):
                    pygame.draw.aaline(sheet, color, (x + ox, y + oy),
                                       (x + ox + length * 0.18, y + oy + length))
        return sheet


class SpookyStageController:
    """Week 2 spookyMansion(.hxc / Erect.hxc): random lightning strikes.

    * beat 4 of "spookeez": strike without thunder; otherwise 10% chance per
      beat once beat > lastStrikeBeat + random(8..24), with a random thunder_1/2.
    * Normal stage: halloweenBG plays its "lightning" animation.
    * Erect stage: bgLight/stairsLight flash and the characters blink out
      (Sequence at 0.06s and 0.12s, then 1.5s linear fade back).
    * BF and GF play "scared" (PlayState reads `pop_scared()`).
    """

    def __init__(self, renderer: "AssetRenderer", stage_id: str, seed=None) -> None:
        self.renderer = renderer
        self.erect = stage_id.endswith("Erect")
        self.stage_id = stage_id
        self.rng = random.Random(seed)
        self._duration = None
        self.reset_all()

    def reset_all(self) -> None:
        self.last_pos: float | None = None
        self.last_beat = -1
        self.strike_beat = 0
        self.offset = 8
        self.clock = 0.0
        self.flash_start: float | None = None
        self.scared = False
        self.char_alpha = 1.0
        self._apply_state()

    def pop_scared(self) -> bool:
        scared, self.scared = self.scared, False
        return scared

    def _thunder(self) -> None:
        path = self.renderer._find_sound(self.rng.choice(("thunder_1", "thunder_2")))
        if path is None:
            return
        try:
            import pygame.mixer as mixer

            if mixer.get_init():
                mixer.Sound(str(path)).play()
        except Exception:
            pass

    def strike(self, sound: bool, beat: int) -> None:
        if sound:
            self._thunder()
        self.flash_start = self.clock
        self.strike_beat = beat
        self.offset = self.rng.randint(8, 24)
        self.scared = True

    def on_beat(self, beat: int) -> None:
        if beat == 4 and self.renderer.current_song_id == "spookeez":
            self.strike(False, beat)
        if self.rng.random() < 0.10 and beat > self.strike_beat + self.offset:
            self.strike(True, beat)

    def advance(self, song_position_ms: float, crochet_ms: float) -> None:
        crochet_ms = max(1.0, float(crochet_ms))
        if self.last_pos is not None and song_position_ms < self.last_pos - 50.0:
            self.reset_all()
        dt = 0.0
        if self.last_pos is not None:
            dt = min(max(0.0, song_position_ms - self.last_pos), 250.0)
        self.last_pos = song_position_ms
        self.clock += dt
        beat = int(song_position_ms // crochet_ms) if song_position_ms >= 0 else -1
        if beat > self.last_beat:
            for b in range(max(self.last_beat + 1, beat - 7), beat + 1):
                self.on_beat(b)
            self.last_beat = beat
        self._apply_state()

    def _apply_state(self) -> None:
        state = self.renderer.prop_state
        t = None if self.flash_start is None else (self.clock - self.flash_start) / 1000.0
        if not self.erect:
            if self._duration is None:  # real length of the "lightning" animation
                self._duration = (
                    self.renderer.prop_animation_duration_ms(self.stage_id, "halloweenBG", "lightning")
                    or 1500.0
                )
            if t is not None and t * 1000.0 < self._duration:
                state["halloweenBG"] = {"anim": "lightning", "anim_time": t * 1000.0}
            else:
                state.pop("halloweenBG", None)
            return
        alpha, self.char_alpha = 0.0, 1.0
        if t is not None:
            if t < 0.06:
                alpha, self.char_alpha = 1.0, 0.0
            elif t < 0.12:
                alpha, self.char_alpha = 0.0, 1.0
            else:
                u = min((t - 0.12) / 1.5, 1.0)
                alpha, self.char_alpha = 1.0 - u, u
        for key in ("bgLight", "stairsLight"):
            state[key] = {"alpha": alpha, "visible": alpha > 0.0}

    def gf_animation(self):
        return None


class PhillyStageController:
    """Week 3 Philly: window lights, passing train, train sound, GF hair.

    Driven purely by song position (call advance() once per frame; the
    renderer does it automatically from draw_stage_scene). Logic follows the
    original Week 3 PlayState, reconstructed from memory (unverified against
    the current game scripts):

      * every 4 beats a random window colour is lit, then fades out
      * on beats where beat % 8 == 4: 30% chance to start the train, only
        after a cooldown
      * train_passes plays; 4.7s in the train starts moving 400px per 1/24s,
        GF plays hairBlow; it wraps 8 times, then resets and GF plays hairFall
    """

    LIGHT_COLORS = (
        (0x31, 0xA2, 0xFD),
        (0x31, 0xFD, 0x8C),
        (0xFB, 0x33, 0xF5),
        (0xFB, 0xA6, 0x33),
        (0xFD, 0x45, 0x31),
    )
    SOUND_DELAY_MS = 4700.0
    STEP_MS = 1000.0 / 24.0
    STEP_PX = 400.0
    TRAIN_CARS = 8
    HAIR_FALL_MS = 500.0

    def __init__(self, renderer: "AssetRenderer", stage_id: str, seed=None) -> None:
        self.renderer = renderer
        self.stage_id = stage_id
        self.rng = random.Random(seed)
        props = renderer._stage_props.get(stage_id, ())

        def base(prop: dict) -> str:
            path = str(prop.get("assetPath", "")).replace("\\", "/")
            return path.rsplit("/", 1)[-1].rsplit(":", 1)[-1].lower()

        self.train_key = None
        self.home = (2000.0, 360.0)
        self.windows: list[str] = []
        for prop in props:
            key = renderer._prop_key(prop)
            name = base(prop)
            if name == "train":
                self.train_key = key
                position = renderer._vector2(prop.get("position", [2000.0, 360.0]))
                self.home = position
            elif re.fullmatch(r"win\d*", name):
                self.windows.append(key)
        self.sound = None
        self.reset_all()

    def reset_all(self) -> None:
        self._stop_sound()
        self.last_pos: float | None = None
        self.last_beat = -1
        self.train_x = self.home[0]
        self.moving = False
        self.started_moving = False
        self.finishing = False
        self.cars = self.TRAIN_CARS
        self.cooldown = 0
        self.moving_ms = 0.0
        self.step_acc = 0.0
        self.hair: tuple[str, float] | None = None  # (animation, started_at)
        self.clock = 0.0
        self.light_alpha = 0.0
        self.light_index = -1
        self._apply_state()

    # -- sound ---------------------------------------------------------
    def _play_sound(self) -> None:
        path = self.renderer._find_sound("train_passes")
        if path is None:
            return
        try:
            import pygame.mixer as mixer

            if mixer.get_init():
                self.sound = mixer.Sound(str(path))
                self.sound.play()
        except Exception:
            self.sound = None

    def _stop_sound(self) -> None:
        if getattr(self, "sound", None) is not None:
            try:
                self.sound.stop()
            except Exception:
                pass
        self.sound = None

    # -- events --------------------------------------------------------
    def on_beat(self, beat: int, crochet_ms: float) -> None:
        if not self.moving:
            self.cooldown += 1
        if (
            beat % 8 == 4
            and not self.moving
            and self.cooldown > 8
            and self.rng.random() < 0.30
        ):
            self.cooldown = self.rng.randint(-4, 0)
            self.start_train()
        if beat % 4 == 0 and self.windows:
            self.light_index = self.rng.randrange(len(self.LIGHT_COLORS))
            self.light_alpha = 1.0
            self.light_window = self.rng.randrange(len(self.windows))

    def start_train(self) -> None:
        self.moving = True
        self.moving_ms = 0.0
        self.step_acc = 0.0
        self._stop_sound()
        self._play_sound()

    def _reset_train(self) -> None:
        if self.started_moving:  # trainReset(): hairFall only if the train had started
            self.hair = ("hairFall", self.clock)
        self.train_x = GAME_WIDTH + 200.0
        self.moving = False
        self.cars = self.TRAIN_CARS
        self.finishing = False
        self.started_moving = False

    def _step(self) -> None:
        if self.moving_ms >= self.SOUND_DELAY_MS and not self.started_moving:
            self.started_moving = True
            self.hair = ("hairBlow", self.clock)
        if self.started_moving:
            self.train_x -= self.STEP_PX
            if self.train_x < -2000 and not self.finishing:
                self.train_x = -1150.0
                self.cars -= 1
                if self.cars <= 0:
                    self.finishing = True
            if self.train_x < -4000 and self.finishing:
                self._reset_train()

    # -- per-frame -----------------------------------------------------
    def advance(self, song_position_ms: float, crochet_ms: float) -> None:
        crochet_ms = max(1.0, float(crochet_ms))
        if self.last_pos is not None and song_position_ms < self.last_pos - 50.0:
            self.reset_all()  # song restarted / seeked back
        dt = 0.0
        if self.last_pos is not None:
            dt = min(max(0.0, song_position_ms - self.last_pos), 250.0)
        self.last_pos = song_position_ms
        self.clock += dt

        beat = int(song_position_ms // crochet_ms) if song_position_ms >= 0 else -1
        if beat > self.last_beat:
            for b in range(max(self.last_beat + 1, beat - 7), beat + 1):
                self.on_beat(b, crochet_ms)
            self.last_beat = beat

        if self.moving:
            self.moving_ms += dt
            self.step_acc += dt
            guard = 0
            while self.step_acc >= self.STEP_MS and guard < 16:
                self.step_acc -= self.STEP_MS
                self._step()
                guard += 1
        if self.light_alpha > 0.0:
            self.light_alpha = max(
                0.0, self.light_alpha - (crochet_ms / 1000.0) * (dt / 1000.0) * 1.5
            )
        if self.hair and self.hair[0] == "hairFall":
            if self.clock - self.hair[1] > self.HAIR_FALL_MS:
                self.hair = None
        self._apply_state()

    def _apply_state(self) -> None:
        state = self.renderer.prop_state
        if self.train_key is not None:
            state[self.train_key] = {"x": self.train_x}
        single = len(self.windows) == 1
        for index, key in enumerate(self.windows):
            lit = (
                self.light_alpha > 0.0
                and self.light_index >= 0
                and (single or index == getattr(self, "light_window", 0))
            )
            entry = {"visible": lit, "alpha": self.light_alpha}
            if lit and single:
                entry["color"] = self.LIGHT_COLORS[self.light_index]
            state[key] = entry

    def gf_animation(self) -> tuple[str, float] | None:
        """(animation name, elapsed ms) GF must play instead of dancing."""
        if self.hair is None:
            return None
        return self.hair[0], max(0.0, self.clock - self.hair[1])


@dataclass
class TankmanRunner:
    """A script-spawned background tankman (Week 7 "TankmenBG").

    Runs across the stage until `strum_time`, then plays the "John Shot"
    animation and is removed. Spawn from your chart/stage logic, then call
    AssetRenderer.draw_tankman_runner every frame. Constants are the original
    Week 7 values, reconstructed from memory of the old source (unverified
    against the current script).
    """

    strum_time: float
    y: float
    going_right: bool = False
    seed: int = 0
    shot_variant: int = 1
    run_speed: float = 0.7  # px per ms
    ending_offset: float = 100.0
    frame_rate: float = 24.0

    @classmethod
    def spawn(
        cls, strum_time: float, y: float, going_right: bool, seed: int = 0
    ) -> "TankmanRunner":
        rng = random.Random(seed ^ int(strum_time))
        return cls(
            strum_time,
            y,
            going_right,
            seed,
            shot_variant=rng.randint(1, 2),
            run_speed=rng.uniform(0.6, 1.0),
            ending_offset=rng.uniform(50.0, 200.0),
        )

    def x_at(self, song_position_ms: float) -> float:
        elapsed = song_position_ms - self.strum_time
        if self.going_right:
            return (GAME_WIDTH * 0.02 - self.ending_offset) + elapsed * self.run_speed
        return (GAME_WIDTH * 0.74 + self.ending_offset) - elapsed * self.run_speed

    def finished(self, song_position_ms: float) -> bool:
        return song_position_ms > self.strum_time + 12 / self.frame_rate * 1000.0


# (left, top, width, height) of a composed Animate frame, in timeline space.
IdleBounds = tuple[float, float, float, float]


class AssetRenderer:
    """Loads local FNF assets and draws stage props and character/note atlases."""

    # Flixel-Animate puts the timeline origin at the sprite position. Stage
    # props drawn through draw_animate_asset currently treat the composed crop
    # as the sprite (False). Flip to True if animateatlas props sit in the wrong
    # place relative to the stage JSON position.
    animate_props_use_timeline_origin = False

    # Stage-prop animations default to looped=False (AnimationData's default in
    # the game). Set True only if props that should loop lack the key in JSON.
    prop_animations_default_loop = False

    # Special-note animations -> animation used if the character lacks them.
    ANIMATION_FALLBACKS = {"ugh": "singUP", "hehPretty": "singUP", "hehPrettyGood": "singUP"}

    # Fallback zIndex per stage role when the stage JSON omits one.
    DEFAULT_ROLE_Z_INDEX = {"gf": 100.0, "dad": 200.0, "bf": 300.0}

    def __init__(self, asset_root: Path = DEFAULT_ASSET_ROOT) -> None:
        if not AssetRenderer._budget_announced:
            AssetRenderer._budget_announced = True
            if SYSTEM_MEMORY_BYTES:
                print(
                    "[AssetRenderer] image cache budget {} MB (half of {} MB RAM)".format(
                        CACHE_BUDGET_BYTES >> 20, SYSTEM_MEMORY_BYTES >> 20
                    )
                )
            else:
                print(
                    "[AssetRenderer] RAM size unknown; image cache budget {} MB".format(
                        CACHE_BUDGET_BYTES >> 20
                    )
                )
        self.asset_root = Path(asset_root)
        self._images: dict[Path, pygame.Surface] = {}
        self._missing_images: set[Path] = set()
        self._resolved_paths: dict[tuple[str, str, str], Path] = {}
        self._atlases: dict[
            Path, tuple[pygame.Surface, dict[str, AtlasFrame]] | None
        ] = {}
        self._packer_atlases: dict[
            Path, tuple[pygame.Surface, dict[str, AtlasFrame]] | None
        ] = {}
        self._frame_surfaces: dict[tuple[Path, str], pygame.Surface] = {}
        self._scaled_frame_surfaces: dict[
            tuple[Path, str, int, int, bool, bool], pygame.Surface
        ] = {}
        self._scaled_images: dict[tuple[Path, tuple[int, int]], pygame.Surface] = {}
        self._sustain_frames: dict[
            tuple[int, float], tuple[pygame.Surface, pygame.Surface]
        ] = {}
        self._sustain_strips: dict[tuple, pygame.Surface] = {}
        self._stage_surfaces: dict[
            tuple[Path, int, int, bool, bool, float, int], pygame.Surface
        ] = {}
        self._fonts: dict[int, pygame.font.Font] = {}
        self._stage_base_surfaces: dict[tuple, pygame.Surface] = {}
        # Per-prop runtime overrides (x, y, alpha, color, visible), keyed by
        # prop name. Controllers write here; draw_stage reads it.
        self.prop_state: dict[str, dict] = {}
        self._stage_controllers: dict[str, object | None] = {}
        self._sound_paths: dict[str, Path | None] = {}
        self._stage_data: dict[str, dict | None] = {}
        self._stage_props: dict[str, tuple[dict, ...]] = {}
        self._rendered_stage_key: tuple[object, ...] | None = None
        self._rendered_stage: pygame.Surface | None = None
        self._rendered_stage_has_props = False
        self._animate_characters: dict[str, tuple[dict, dict, dict, dict]] = {}
        self._character_definitions: dict[str, dict | None] = {}
        self._animate_assets: dict[str, tuple[dict, dict, dict] | None] = {}
        # Value: (surface, left, top) in timeline space, or None if empty.
        # Frames are composed at the final screen scale so every part is
        # rounded once, at screen resolution (no source-res rounding + rescale).
        self._animate_frames: dict[
            tuple, tuple[pygame.Surface, int, int] | None
        ] = {}
        self._flipped_animate_frames: dict[tuple, pygame.Surface] = {}
        self._animate_frame_bytes = 0
        self.compose_stats = [0, 0.0]  # frames composed, ms spent composing
        self._compose_smooth = True
        self._character_idle_sizes: dict[str, tuple[float, float]] = {}
        self._character_idle_bounds: dict[str, IdleBounds] = {}
        self._scale_state: dict[object, tuple[float, int]] = {}
        self._stage_transient_surfaces: dict[tuple, pygame.Surface] = {}

    # ------------------------------------------------------------------
    # Stage drawing
    # ------------------------------------------------------------------

    def draw_main_stage(
        self,
        screen: pygame.Surface,
        background_color: tuple[int, int, int] | None = None,
    ) -> bool:
        return self.draw_stage(screen, "mainStage", background_color)

    def draw_stage(
        self,
        screen: pygame.Surface,
        stage_id: str,
        background_color: tuple[int, int, int] | None = None,
        *,
        camera_reference: tuple[float, float] | None = None,
        camera_position: tuple[float, float] | None = None,
        camera_zoom: float = 1.0,
        z_index_range: tuple[float | None, float | None] | None = None,
        current_position: float = 0.0,
        beat_length_ms: float = 500.0,
    ) -> bool:
        stage = self._load_stage_data(stage_id)
        if stage is None:
            return False
        props = self._stage_props.get(stage_id, ())
        if not props:
            return False
        has_animated_props = (
            any(prop.get("animations") for prop in props)
            or bool(self.prop_state)
            or any(prop.get("name") in self.prop_motion for prop in props)
            or any(prop.get("tile") for prop in props)
            or stage_id in self.STAGE_WIGGLE
        )
        has_camera_transform = (
            camera_reference is not None and camera_position is not None
        )
        stage_cache_key = (stage_id, screen.get_size(), background_color)
        if has_camera_transform:
            stage_cache_key += (
                camera_reference,
                camera_position,
                camera_zoom,
            )
        if (
            not has_camera_transform
            and z_index_range is None
            and not has_animated_props
            and stage_cache_key == self._rendered_stage_key
        ):
            assert self._rendered_stage is not None
            screen.blit(self._rendered_stage, (0, 0))
            return self._rendered_stage_has_props

        if has_camera_transform:
            stage_surface = screen
            if background_color is not None:
                stage_surface.fill(background_color)
        elif z_index_range is not None:
            stage_surface = pygame.Surface(screen.get_size(), pygame.SRCALPHA)
        elif background_color is None:
            stage_surface = pygame.Surface(screen.get_size(), pygame.SRCALPHA)
        else:
            stage_surface = pygame.Surface(screen.get_size())
            if pygame.display.get_surface() is not None:
                stage_surface = stage_surface.convert()
            stage_surface.fill(background_color)
        scale, offset_x, offset_y = self._stage_transform(
            screen, stage, not has_camera_transform
        )
        center_x = screen.get_width() / 2
        center_y = screen.get_height() / 2
        render_zoom = camera_zoom if has_camera_transform else 1.0
        zoom_moving = has_camera_transform and self._scale_moving(
            ("stage", stage_id), camera_zoom
        )
        camera_shift_x = 0.0
        camera_shift_y = 0.0
        if has_camera_transform:
            assert camera_reference is not None and camera_position is not None
            camera_shift_x = (
                camera_reference[0] - camera_position[0]
            ) * scale * camera_zoom
            camera_shift_y = (
                camera_reference[1] - camera_position[1]
            ) * scale * camera_zoom
        drew_prop = False

        for prop in props:
            state = self.prop_state.get(self._prop_key(prop)) or {}
            if prop.get("scriptOnly") and state.get("visible") is not True:
                continue
            prop_z_index = float(state.get("zIndex", prop.get("zIndex", 0)))
            if z_index_range is not None:
                lower_z_index, upper_z_index = z_index_range
                if lower_z_index is not None and prop_z_index <= lower_z_index:
                    continue
                if upper_z_index is not None and prop_z_index > upper_z_index:
                    continue
            asset_path = prop.get("assetPath")
            if not isinstance(asset_path, str):
                continue
            if state.get("visible") is False:
                continue
            position = self._vector2(prop.get("position", [0.0, 0.0]))
            if "x" in state or "y" in state:
                position = (
                    float(state.get("x", position[0])),
                    float(state.get("y", position[1])),
                )
            forced = self.STAGE_PROP_POSITIONS.get(stage_id, {}).get(prop.get("name"))
            if forced is not None:
                position = forced
            position, motion_angle = self._apply_prop_motion(
                stage_id, prop, position, current_position
            )
            prop_scale = self._vector2(prop.get("scale", [1.0, 1.0]))
            scroll = self._vector2(prop.get("scroll", [0.0, 0.0]))
            x = float(position[0]) * scale + offset_x * float(scroll[0])
            y = float(position[1]) * scale + offset_y * float(scroll[1])
            if has_camera_transform:
                x = (
                    center_x
                    + (x - center_x) * camera_zoom
                    + camera_shift_x * float(scroll[0])
                )
                y = (
                    center_y
                    + (y - center_y) * camera_zoom
                    + camera_shift_y * float(scroll[1])
                )
            animations = prop.get("animations")
            if isinstance(animations, list) and animations:
                # schoolErect 'freaks' ships alpha 0 (hidden); the animated path
                # used to ignore it and draw the sprite anyway.
                if float(prop.get("alpha", 1.0)) * float(state.get("alpha", 1.0)) <= 0.0:
                    continue
                animations = [a for a in animations if isinstance(a, dict)]
                if not animations:
                    continue
                by_name = {a.get("name"): a for a in animations}
                try:
                    dance_every = max(0.0, float(prop.get("danceEvery", 0) or 0))
                except (TypeError, ValueError):
                    dance_every = 0.0
                position_ms = max(0.0, current_position)
                if current_position < 0:  # countdown / intro: props made from an atlas animate before the song starts
                    self._intro_clock0 = min(getattr(self, "_intro_clock0", 0.0), current_position)
                forced_anim = by_name.get(state.get("anim")) if state.get("anim") else None
                if forced_anim is not None:  # e.g. halloweenBG "lightning"
                    animation = forced_anim
                    animation_time = float(state.get("anim_time", 0.0))
                elif dance_every:
                    # Docs: plays idle, or alternates danceLeft/danceRight,
                    # every `danceEvery` beats (0.25 granularity supported).
                    period = max(1.0, beat_length_ms * dance_every)
                    step = int(position_ms // period)
                    animation_time = position_ms - step * period
                    suffix = self.prop_idle_suffix.get(prop.get("name"), "")
                    left, right = "danceLeft" + suffix, "danceRight" + suffix
                    if left not in by_name or right not in by_name:
                        left, right = "danceLeft", "danceRight"
                    if left in by_name and right in by_name:
                        animation = by_name[left if step % 2 == 0 else right]
                    else:
                        animation = (
                            by_name.get("idle")
                            or by_name.get(prop.get("startingAnimation"))
                            or animations[0]
                        )
                elif prop.get("startingAnimation") in by_name:
                    animation = by_name[prop["startingAnimation"]]
                    animation_time = position_ms
                    if prop.get("animType") == "animateatlas":
                        # an atlas prop's animation runs on the stage clock, which starts with the countdown
                        animation_time = current_position - getattr(self, "_intro_clock0", 0.0)
                else:
                    # No startingAnimation and no bopping: nothing plays, so
                    # show the first frame instead of free-running animation.
                    animation = animations[0]
                    animation_time = 0.0
                prefix = animation.get("prefix")
                if prop.get("animType") == "packer" and not isinstance(prefix, str):
                    # Packer props (school/schoolErect 'treesBG') list only frameIndices:
                    # an empty prefix matches every trees_N frame, indices pick the order.
                    prefix = ""
                if not isinstance(prefix, str) or (not prefix and prop.get("animType") != "packer"):
                    continue
                frame_rate = float(animation.get("frameRate", 24) or 24)
                frame_index = int(animation_time * frame_rate / 1000)
                prop_looped = bool(
                    animation.get("looped", self.prop_animations_default_loop)
                )
                prop_smooth = not bool(prop.get("isPixel", False)) and not zoom_moving
                stage_dir = stage.get("directory", "shared")
                if not isinstance(stage_dir, str) or stage_dir.startswith("Generated By") or ":" in stage_dir:
                    stage_dir = "shared"
                atlas_path = (
                    asset_path
                    if ":" in asset_path
                    else "{}:{}".format(stage_dir, asset_path)
                )
                animation_scale = (
                    scale * prop_scale[0] * render_zoom
                )
                anim_type = prop.get("animType", "sparrow")
                indices = animation.get("frameIndices")
                if not (
                    isinstance(indices, list)
                    and indices
                    and all(isinstance(i, int) for i in indices)
                ):
                    indices = None
                anim_offsets = animation.get("offsets")
                static_x, static_y = x, y
                if isinstance(anim_offsets, (list, tuple)) and len(anim_offsets) >= 2:
                    # Flixel draws at position - offset.
                    x -= float(anim_offsets[0]) * animation_scale
                    y -= float(anim_offsets[1]) * animation_scale
                blend_mode = self._prop_blend(prop)
                draw_target = stage_surface
                if blend_mode:  # data-driven: "blend": "add" / "multiply" in the stage JSON
                    draw_target = self.__dict__.get("_blend_scratch")
                    if draw_target is None or draw_target.get_size() != stage_surface.get_size():
                        draw_target = self._blend_scratch = pygame.Surface(stage_surface.get_size(), pygame.SRCALPHA)
                    else:
                        prev_dirty = self.__dict__.get("_blend_dirty")
                        if prev_dirty:
                            draw_target.fill((0, 0, 0, 0), prev_dirty)
                        else:
                            draw_target.fill((0, 0, 0, 0))
                    self._last_blit_rect = None
                if anim_type == "animateatlas":
                    rendered = self.draw_animate_asset(
                        draw_target,
                        atlas_path,
                        animations,
                        animation["name"],
                        frame_index,
                        (x, y),
                        scale=animation_scale,
                        top_left=True,
                        timeline_origin=bool(prop.get("timelineOrigin")),
                    )
                elif anim_type == "packer":
                    rendered = self.draw_packer_animation(
                        draw_target,
                        atlas_path,
                        prefix,
                        (x, y),
                        frame_index=frame_index,
                        scale=animation_scale,
                        flip_x=bool(prop.get("flipX")) != bool(animation.get("flipX")),
                        top_left=True,
                        frame_indices=indices,
                        looped=prop_looped,
                        smooth=prop_smooth,
                        angle=motion_angle + float(prop.get("angle", 0.0) or 0.0),
                    )
                else:
                    rendered = self.draw_atlas_animation(
                        draw_target,
                        atlas_path,
                        prefix,
                        (x, y),
                        frame_index=frame_index,
                        scale=animation_scale,
                        flip_x=bool(prop.get("flipX")) != bool(animation.get("flipX")),
                        top_left=True,
                        frame_indices=indices,
                        looped=prop_looped,
                        smooth=prop_smooth,
                        angle=motion_angle + float(prop.get("angle", 0.0) or 0.0),
                    )
                if blend_mode:
                    layer_alpha = round(255 * float(prop.get("alpha", 1.0)) * float(state.get("alpha", 1.0)))
                    used = self._last_blit_rect or draw_target.get_bounding_rect()
                    self._blend_dirty = used
                    if used.width and used.height:
                        self._blit_blended(stage_surface, draw_target.subsurface(used), used.topleft,
                                           max(0, min(255, layer_alpha)), blend_mode)
                drew_prop = rendered or drew_prop
                if rendered or self._prop_atlas_exists(
                    anim_type, atlas_path
                ):
                    # An atlas exists but the prefix matched nothing: drawing
                    # the raw sheet as a "static image" would be wrong.
                    continue
                # Atlas missing/unreadable: draw the plain image if one exists
                # instead of dropping the prop entirely.
                x, y = static_x, static_y
            if asset_path.startswith("#"):
                try:
                    color = pygame.Color(asset_path)
                except ValueError:
                    continue
                rect_left = round(x)
                rect_top = round(y)
                width = max(
                    1, round(x + prop_scale[0] * scale * render_zoom) - rect_left
                )
                height = max(
                    1, round(y + prop_scale[1] * scale * render_zoom) - rect_top
                )
                # Solid-colour props (screens / overlays) honour alpha: a script's `alpha = 0` hides them.
                solid_alpha = (
                    float(prop.get("alpha", 1.0)) * float(state.get("alpha", 1.0)) * color.a / 255.0
                )
                if solid_alpha <= 0.0:
                    continue
                solid = pygame.Rect(rect_left, rect_top, width, height)
                if solid_alpha >= 1.0:
                    pygame.draw.rect(stage_surface, color, solid)
                else:
                    visible = solid.clip(stage_surface.get_clip())
                    if visible.width > 0 and visible.height > 0:
                        veil = pygame.Surface(visible.size)
                        veil.fill((color.r, color.g, color.b))
                        veil.set_alpha(int(255 * min(solid_alpha, 1.0)))
                        stage_surface.blit(veil, visible.topleft)
                drew_prop = True
                continue

            stage_dir = stage.get("directory", "shared")
            if not isinstance(stage_dir, str) or stage_dir.startswith("Generated By") or ":" in stage_dir:
                stage_dir = "shared"
            image = self.load_image(asset_path, stage_dir)
            if image is None:
                continue
            if prop.get("tile"):  # FlxTiledSprite (horizontal repeat, scrolling)
                self._draw_tiled_prop(
                    stage_surface, image, x, y,
                    scale * prop_scale[0] * render_zoom, prop, current_position,
                )
                drew_prop = True
                continue
            width_f = image.get_width() * scale * prop_scale[0] * render_zoom
            height_f = image.get_height() * scale * prop_scale[1] * render_zoom
            left = round(x)
            top = round(y)
            width = max(1, round(x + width_f) - left)
            height = max(1, round(y + height_f) - top)
            smooth = not bool(prop.get("isPixel", False)) and not zoom_moving
            angle = float(prop.get("angle", 0.0)) + motion_angle
            flip_x = bool(prop.get("flipX"))
            flip_y = bool(prop.get("flipY"))
            blend = None
            if stage_id == "phillyBlazin":
                blend = {"skyAdditive": "add", "additionalLighten": "add",
                         "foregroundMultiply": "mult"}.get(prop.get("name"))
            blend = self._prop_blend(prop) or blend
            alpha = max(
                0,
                min(
                    255,
                    round(
                        float(prop.get("alpha", 1.0))
                        * float(state.get("alpha", 1.0))
                        * 255
                    ),
                ),
            )
            tint = state.get("color")
            image_path = self._resolve_path(
                asset_path, ".png", stage_dir
            )
            base_key = (image_path, width, height, flip_x, flip_y, angle, smooth)
            base = self._stage_base_surfaces.get(base_key)
            if base is None:
                base = self._stage_transient_surfaces.get(base_key)
            if base is None:
                base = self._scale_surface(image, (width, height), smooth)
                if flip_x or flip_y:
                    base = pygame.transform.flip(base, flip_x, flip_y)
                if angle:
                    base = pygame.transform.rotate(base, -angle)
                # Sizes made while the zoom tweens go to a small throwaway
                # cache so they can't push the settled, full-quality ones out.
                if zoom_moving:
                    _evict_oldest(self._stage_transient_surfaces, 48, CACHE_SHARE_STAGE_TRANSIENT)
                    self._stage_transient_surfaces[base_key] = base
                else:
                    _evict_oldest(self._stage_base_surfaces, 96, CACHE_SHARE_STAGE_BASE)
                    self._stage_base_surfaces[base_key] = base
            if blend is not None:
                self._blit_blended(stage_surface, base, (left, top), alpha, blend)
                drew_prop = True
                continue
            if alpha >= 255 and not tint:
                scaled = base
            else:
                # Alpha/tint can change every frame (window lights fading),
                # so only the cheap copy is redone, never the rescale.
                surface_cache_key = base_key + (alpha, tuple(tint) if tint else None)
                scaled = self._stage_surfaces.get(surface_cache_key)
                if scaled is None:
                    scaled = base.copy()
                    if tint:
                        scaled.fill(
                            (int(tint[0]), int(tint[1]), int(tint[2]), 255),
                            special_flags=pygame.BLEND_RGBA_MULT,
                        )
                    if alpha < 255:
                        scaled.set_alpha(alpha)
                    _evict_oldest(self._stage_surfaces, 128, CACHE_SHARE_STAGE_TINTED)
                    self._stage_surfaces[surface_cache_key] = scaled
            if angle:
                # Flixel rotates about the sprite centre.
                blit_pos = (
                    round(left + width / 2 - scaled.get_width() / 2),
                    round(top + height / 2 - scaled.get_height() / 2),
                )
            else:
                blit_pos = (left, top)
            wiggle = self.STAGE_WIGGLE.get(stage_id, {}).get(prop.get("name"))
            if wiggle is not None:
                self._blit_wiggle(stage_surface, scaled, blit_pos, wiggle, current_position)
            else:
                stage_surface.blit(scaled, blit_pos)
            drew_prop = True

        if not has_camera_transform:
            if (
                z_index_range is None
                and not has_animated_props
            ):
                self._rendered_stage_key = stage_cache_key
                self._rendered_stage = stage_surface
                self._rendered_stage_has_props = drew_prop
            screen.blit(stage_surface, (0, 0))
        return drew_prop

    @staticmethod
    def animation_frame(elapsed_ms: float, frame_rate: float = 24.0) -> int:
        """Frame index from elapsed song/animation time.

        Drive animations from the song clock, never from "frames drawn", so
        they stay locked to 24fps regardless of the display refresh rate.
        """
        return max(0, int(elapsed_ms * frame_rate / 1000.0))

    def draw_stage_scene(
        self,
        screen: pygame.Surface,
        stage_id: str,
        characters: list,
        background_color: tuple[int, int, int] | None = None,
        *,
        camera_reference: tuple[float, float] | None = None,
        camera_position: tuple[float, float] | None = None,
        camera_zoom: float = 1.0,
        current_position: float = 0.0,
        beat_length_ms: float = 500.0,
    ) -> bool:
        """Draw props and characters in one zIndex-sorted pass.

        `characters` is a list of (role_id, draw_fn) where draw_fn(screen)
        draws that character. Props with zIndex <= a character's zIndex are
        drawn before it, higher ones after, so foreground props (e.g. the tank
        guys in front) land on top. The background is filled once here, since
        a fill inside each ranged draw_stage call would erase earlier layers.
        """
        controller = self.stage_controller(stage_id)
        if controller is not None:
            controller.advance(current_position, beat_length_ms)
        if background_color is not None:
            screen.fill(background_color)
        ordered = sorted(
            (
                (
                    self.stage_character_z_index(
                        stage_id,
                        role_id,
                        self.DEFAULT_ROLE_Z_INDEX.get(role_id, 0.0),
                    ),
                    index,
                    draw_fn,
                )
                for index, (role_id, draw_fn) in enumerate(characters)
            ),
            key=lambda item: (item[0], item[1]),
        )
        drew = False
        lower: float | None = None
        for z_index, _, draw_fn in ordered:
            drew = (
                self.draw_stage(
                    screen,
                    stage_id,
                    None,
                    camera_reference=camera_reference,
                    camera_position=camera_position,
                    camera_zoom=camera_zoom,
                    z_index_range=(lower, z_index),
                    current_position=current_position,
                    beat_length_ms=beat_length_ms,
                )
                or drew
            )
            draw_fn(screen)
            lower = z_index
        drew = (
            self.draw_stage(
                screen,
                stage_id,
                None,
                camera_reference=camera_reference,
                camera_position=camera_position,
                camera_zoom=camera_zoom,
                z_index_range=(lower, None),
                current_position=current_position,
                beat_length_ms=beat_length_ms,
            )
            or drew
        )
        return drew

    def draw_tankman_runner(
        self,
        screen: pygame.Surface,
        stage_id: str,
        runner: TankmanRunner,
        song_position_ms: float,
        *,
        atlas_path: str = "week7:tankmanKilled1",
        camera_reference: tuple[float, float] | None = None,
        camera_position: tuple[float, float] | None = None,
        camera_zoom: float = 1.0,
        sprite_scale: float = 1.0,
    ) -> bool:
        """Draw one runner; returns False once it is finished/off-screen."""
        stage = self._load_stage_data(stage_id)
        if stage is None or runner.finished(song_position_ms):
            return False
        # TankmanSprite.hxc: x only updates while running; it freezes once shot.
        wx = runner.x_at(min(song_position_ms, runner.strum_time))
        if wx >= GAME_WIDTH * 1.2 or wx <= -GAME_WIDTH * 0.5:
            return False
        shot = song_position_ms >= runner.strum_time
        has_camera = camera_reference is not None and camera_position is not None
        scale, offset_x, offset_y = self._stage_transform(
            screen, stage, not has_camera
        )
        zoom = camera_zoom if has_camera else 1.0
        x = wx * scale + offset_x
        y = runner.y * scale + offset_y
        if has_camera:
            cx, cy = screen.get_width() / 2, screen.get_height() / 2
            x = cx + (x - cx) * zoom + (camera_reference[0] - camera_position[0]) * scale * zoom
            y = cy + (y - cy) * zoom + (camera_reference[1] - camera_position[1]) * scale * zoom
        if shot:  # TankmanSprite.hxc sets offset.x=300, offset.y=200 for both directions
            x -= 300 * scale * zoom
            y -= 200 * scale * zoom
        if shot:
            prefix = "John Shot {}".format(runner.shot_variant)
            frame = int(
                (song_position_ms - runner.strum_time) * runner.frame_rate / 1000.0
            )
            looped = False
        else:
            prefix = "tankman running"
            # Original starts each runner on a random frame of the loop.
            frame = int(
                (song_position_ms - runner.strum_time) * runner.frame_rate / 1000.0
            ) + runner.seed
            looped = True
        return self.draw_atlas_animation(
            screen,
            atlas_path,
            prefix,
            (x, y),
            frame_index=max(0, frame),
            scale=scale * zoom * sprite_scale,
            flip_x=runner.going_right,
            top_left=True,
            looped=looped,
        )

    def stage_has_data(self, stage_id: str) -> bool:
        return self._load_stage_data(stage_id) is not None

    def stage_character_scale(
        self, stage_id: str, role_id: str, fallback: float = 1.0
    ) -> float:
        """Per-role scale from the stage JSON, matching StageDataCharacter.scale."""
        stage = self._load_stage_data(stage_id)
        if stage is None:
            return fallback
        character = stage.get("characters", {}).get(role_id)
        if not isinstance(character, dict):
            return fallback
        return float(character.get("scale", fallback))

    def stage_character_z_index(
        self, stage_id: str, role_id: str, default: float
    ) -> float:
        stage = self._load_stage_data(stage_id)
        if stage is None:
            return default
        character = stage.get("characters", {}).get(role_id)
        if not isinstance(character, dict):
            return default
        return float(character.get("zIndex", default))

    def stage_camera_data(
        self,
        stage_id: str,
        role_id: str,
        character_id: str,
        character_scale: float = 1.0,
    ) -> tuple[tuple[float, float], tuple[float, float] | None, float]:
        stage = self._load_stage_data(stage_id)
        if stage is None:
            return (640.0, 600.0), None, 1.05

        characters = stage.get("characters", {})
        character_x = [
            float(character["position"][0])
            for character in characters.values()
            if "position" in character
        ]
        reference = (
            sum(character_x) / len(character_x) if character_x else 640.0,
            next(
                (
                    float(prop["position"][1])
                    for prop in stage.get("props", [])
                    if prop.get("name") == "stageFront"
                ),
                600.0,
            ),
        )

        role = characters.get(role_id)
        if role is None or "position" not in role:
            return reference, None, float(stage.get("cameraZoom", 1.0))

        character_id = self._resolve_gameplay_character_id(character_id)
        definition = self._load_character_definition(character_id) or {}
        # Stage cameraOffsets take priority; fall back to nothing rather than
        # a role-based constant so stage JSON values always win (Stage.hx:465).
        role_offsets = self._vector2(role.get("cameraOffsets", [0.0, 0.0]))
        character_offsets = self._vector2(
            definition.get("cameraOffsets", [0.0, 0.0])
        )
        _, character_height = self._character_idle_size(
            character_id, definition
        )
        height_scale = (
            float(character_scale)
            * float(role.get("scale", 1.0))
        )
        focus = (
            float(role["position"][0]) + role_offsets[0] + character_offsets[0],
            float(role["position"][1])
            - character_height * height_scale / 2
            + role_offsets[1]
            + character_offsets[1],
        )
        return reference, focus, float(stage.get("cameraZoom", 1.0))

    # ------------------------------------------------------------------
    # Character sizing (idle box is the fixed anchor for every animation)
    # ------------------------------------------------------------------

    def _character_idle_size(
        self, character_id: str, definition: dict
    ) -> tuple[float, float]:
        """Idle box size (already multiplied by the definition scale).

        Also records unscaled idle bounds in timeline space for animate-atlas
        characters, which is the reference every other pose is drawn against.
        """
        if character_id in self._character_idle_sizes:
            return self._character_idle_sizes[character_id]

        animation = self._find_character_animation(definition, "idle")
        prefix = animation.get("prefix") if animation is not None else None
        if not isinstance(prefix, str) or not prefix:
            self._character_idle_sizes[character_id] = (0.0, 0.0)
            return 0.0, 0.0

        mixed = MixedCharacter.idle_size(self, definition)
        if mixed is not None:
            self._character_idle_sizes[character_id] = mixed
            return mixed

        render_type = definition.get("renderType")
        dimensions: tuple[float, float] | None = None
        if render_type in ("animateatlas", "multianimateatlas"):
            loaded = self._load_animate_character(character_id)
            if loaded is not None:
                _, animation_data, symbols, sprites = loaded
                tag = self._find_animate_tag(animation_data, prefix)
                if tag is not None:
                    bounds = self._animate_frame_bounds(
                        animation_data, symbols, sprites, int(tag.get("I", 0))
                    )
                    if bounds is not None:
                        dimensions = (bounds[2], bounds[3])
                        self._character_idle_bounds[character_id] = bounds
        else:
            asset_path = animation.get(
                "assetPath", definition.get("assetPath")
            )
            if isinstance(asset_path, str):
                atlas = (
                    self._load_packer_atlas(asset_path)
                    if render_type == "packer"
                    else self._load_atlas(asset_path)
                )
                if atlas is not None:
                    frames = self._find_frames(atlas[1], prefix)
                    if frames:
                        box_w, box_h = frames[0].box_size
                        dimensions = (float(box_w), float(box_h))

        if dimensions is None:
            dimensions = (0.0, 0.0)
        else:
            definition_scale = float(definition.get("scale", 1.0))
            dimensions = (
                dimensions[0] * definition_scale,
                dimensions[1] * definition_scale,
            )
        self._character_idle_sizes[character_id] = dimensions
        return dimensions

    @staticmethod
    def _animate_long_to_short(data: dict) -> dict:
        """Convert the long-key Animate JSON (ANIMATION/TIMELINE/LAYERS/...) to
        the short-key form (AN/TL/L/...) the rest of this renderer reads."""

        def matrix(m: dict | None) -> list[float]:
            if not m:
                return [1, 0, 0, 1, 0, 0]
            return [
                m.get("m00", 1), m.get("m01", 0), m.get("m10", 0),
                m.get("m11", 1), m.get("m30", 0), m.get("m31", 0),
            ]

        loop_modes = {"loop": "LP", "play once": "PO", "single frame": "SF"}

        def element(e: dict) -> dict:
            out: dict = {}
            symbol = e.get("SYMBOL_Instance")
            if symbol is not None:
                out["SI"] = {
                    "SN": symbol.get("SYMBOL_name", ""),
                    "IN": symbol.get("Instance_Name", ""),
                    "FF": symbol.get("firstFrame", 0),
                    "LP": loop_modes.get(symbol.get("loop", "loop"), "LP"),
                    "MX": matrix(symbol.get("Matrix3D")),
                }
            sprite = e.get("ATLAS_SPRITE_instance")
            if sprite is not None:
                out["ASI"] = {
                    "N": sprite.get("name", ""),
                    "MX": matrix(sprite.get("Matrix3D")),
                }
            return out

        def timeline(t: dict) -> dict:
            layers = []
            for layer in t.get("LAYERS", []):
                frames = []
                for f in layer.get("Frames", []):
                    frame = {
                        "I": f.get("index", 0),
                        "DU": f.get("duration", 1),
                        "E": [element(e) for e in f.get("elements", [])],
                    }
                    if f.get("name"):
                        frame["N"] = f["name"]
                    frames.append(frame)
                layers.append({"LN": layer.get("Layer_name", ""), "FR": frames})
            return {"L": layers}

        anim = data["ANIMATION"]
        return {
            "AN": {
                "N": anim.get("name", ""),
                "SN": anim.get("SYMBOL_name", ""),
                "TL": timeline(anim.get("TIMELINE", {})),
            },
            "SD": {
                "S": [
                    {"SN": s.get("SYMBOL_name", ""), "TL": timeline(s.get("TIMELINE", {}))}
                    for s in data.get("SYMBOL_DICTIONARY", {}).get("Symbols", [])
                ]
            },
            "MD": {"FRT": data.get("metadata", {}).get("framerate", 24)},
        }

    @staticmethod
    def _m3d_to_mx(node) -> None:
        """Newer short-key exports store a 16-value (column-major) "M3D" where
        this renderer reads a 6-value "MX". Without this every part is drawn
        unscaled at the timeline origin."""
        if isinstance(node, dict):
            m = node.get("M3D")
            if isinstance(m, list) and len(m) == 16:
                node["MX"] = [m[0], m[1], m[4], m[5], m[12], m[13]]
            for value in node.values():
                AssetRenderer._m3d_to_mx(value)
        elif isinstance(node, list):
            for value in node:
                AssetRenderer._m3d_to_mx(value)

    @staticmethod
    def _find_animate_tag(animation_data: dict, prefix: str) -> dict | None:
        layers = animation_data["AN"]["TL"]["L"]
        if prefix == "@timeline":
            # Assets with no frame labels (abot): the whole timeline is one clip.
            total = max(
                (f.get("I", 0) + f.get("DU", 1) for l in layers for f in l.get("FR", [])),
                default=1,
            )
            return {"I": 0, "DU": total, "N": "@timeline"}
        tag = next(
            (
                frame
                for layer in layers
                for frame in layer.get("FR", [])
                if frame.get("N") == prefix
            ),
            None,
        )
        if tag is None:
            normalized = str(prefix).strip().casefold()  # Animate labels like "up "
            tag = next(
                (
                    frame
                    for layer in layers
                    for frame in layer.get("FR", [])
                    if str(frame.get("N", "")).strip().casefold() == normalized
                ),
                None,
            )
        return tag

    # ------------------------------------------------------------------
    # Characters
    # ------------------------------------------------------------------

    def draw_stage_character(
        self,
        screen: pygame.Surface,
        character_id: str,
        atlas_path: str,
        prefix: str,
        frame_index: int,
        scale: float = 1.0,
        flip_x: bool = False,
        stage_id: str = "mainStage",
    ) -> bool:
        stage = self._load_stage_data(stage_id)
        if stage is None:
            return False
        character = stage.get("characters", {}).get(character_id)
        if character is None or "position" not in character:
            return False

        stage_scale, offset_x, offset_y = self._stage_transform(screen, stage)
        position = character["position"]
        anchor = (
            round(float(position[0]) * stage_scale + offset_x),
            round(float(position[1]) * stage_scale + offset_y),
        )
        return self.draw_atlas_animation(
            screen,
            atlas_path,
            prefix,
            anchor,
            frame_index,
            stage_scale * scale,
            flip_x=flip_x,
            bottom_center=True,
        )

    def draw_animate_stage_character(self, screen, *args, **kwargs) -> bool:
        stage_id = kwargs.get("stage_id", "")
        role = kwargs.get("position_id")
        if role in self.hidden_roles:
            return True
        alpha = self.character_alpha(stage_id)
        adjust, rim = self._stage_shading(stage_id, role)
        animation = str(kwargs.get("animation_name") or (args[1] if len(args) > 1 else ""))
        if rim is not None and "death" in animation.lower():
            rim = adjust = None  # the game removes the shader on game over
        controller = self._stage_controllers.get(stage_id)
        tint = None
        if hasattr(controller, "tint") and "death" not in animation.lower():
            tint = controller.tint(role)
        if alpha >= 1.0 and adjust is None and tint is None:
            drawn = self._draw_animate_stage_character(screen, *args, **kwargs)
            if drawn is False and any(k in animation.lower() for k in ("intro", "still")):
                from funkin.play.cutscene.log import log_once
                log_once(f"renderer could NOT DRAW animation {animation!r} (args {args[:2]})")
            return drawn
        if alpha <= 0.0:
            return True
        drawn = self._draw_shaded_pose(screen, adjust, rim, alpha, args, kwargs, tint)
        if drawn is False and any(k in animation.lower() for k in ("intro", "still")):
            from funkin.play.cutscene.log import log_once
            log_once(f"renderer could NOT DRAW shaded animation {animation!r} (args {args[:2]})")
        return drawn

    def _stage_shading(self, stage_id: str, role):
        """(colour grade, rim light) for a character: the built-in erect tables, else whatever the mod's stage
        script sets (DropShadowShader / AdjustColorShader), else a default rim for any "...Erect" stage."""
        adjust = self.STAGE_CHARACTER_ADJUST.get(stage_id, {}).get(role)
        rim = self.STAGE_RIM.get(stage_id, {}).get(role)
        if adjust is None and rim is None and stage_id not in self.STAGE_CHARACTER_ADJUST:
            from funkin.modding.ModRules import stage_shading
            shading = stage_shading(stage_id)
            if shading:
                adjust = shading["adjust"].get(role)
                if adjust is not None:
                    adjust = tuple(int(round(v)) for v in adjust)
                rim = shading["rim"].get(role)
        if rim is not None and adjust is None:
            adjust = (0, 0, 0, 0)  # rim light only: the shader still runs, with a neutral colour grade
        return adjust, rim

    def draw_stage_overlay(self, screen, stage_id: str) -> None:
        """Full-screen weather, drawn over the stage but under the HUD."""
        controller = self._stage_controllers.get(stage_id)
        if hasattr(controller, "draw_overlay"):
            controller.draw_overlay(screen)

    def _blit_blended(self, dest, image, position, alpha, mode) -> None:
        """HaxeFlixel ADD / MULTIPLY blending with a fading alpha."""
        if alpha <= 0:
            return
        area = pygame.Rect((round(position[0]), round(position[1])), image.get_size())
        visible = dest.get_clip().clip(area)
        if visible.width <= 0 or visible.height <= 0:
            return
        sub = image.subsurface(visible.move(-area.x, -area.y))
        scratch = self.__dict__.get("_blend_layer")
        if scratch is None or scratch.get_width() < visible.width or scratch.get_height() < visible.height:
            scratch = self._blend_layer = pygame.Surface(
                (max(visible.width, 1280), max(visible.height, 720))
            ).convert()
        layer = scratch.subsurface((0, 0, visible.width, visible.height))
        layer.fill((0, 0, 0) if mode == "add" else (255, 255, 255))
        if alpha < 255:
            sub = sub.copy()
            sub.set_alpha(alpha)
        layer.blit(sub, (0, 0))
        flag = pygame.BLEND_RGB_ADD if mode == "add" else pygame.BLEND_RGB_MULT
        dest.blit(layer, visible.topleft, special_flags=flag)

    def _draw_shaded_pose(self, screen, adjust, rim, alpha, args, kwargs, tint=None) -> bool:
        """Draw and shade each pose once, at zoom 1. Camera zooms, bops and pans
        then only resize and move that finished picture."""
        names = ("character_id", "animation_name", "frame_index", "scale")
        call = dict(zip(names, args), **kwargs)
        stage_id = call.get("stage_id", "mainStage")
        role = call.get("position_id") or call["character_id"]
        stage = self._load_stage_data(stage_id)
        character = (stage or {}).get("characters", {}).get(role)
        if character is None or "position" not in character:
            return False

        reference = call.get("camera_reference")
        position = call.get("camera_position")
        has_camera = reference is not None and position is not None
        zoom = call.get("camera_zoom", 1.0) if has_camera else 1.0
        stage_scale, offset_x, offset_y = self._stage_transform(screen, stage, not has_camera)
        screen_w, screen_h = screen.get_size()
        scroll = self._vector2(character.get("scroll", [1.0, 1.0]))
        anchor = (
            float(character["position"][0]) * stage_scale + offset_x,
            float(character["position"][1]) * stage_scale + offset_y,
        )
        feet = list(anchor)
        if has_camera:
            for i, centre in enumerate((screen_w / 2, screen_h / 2)):
                shift = (reference[i] - position[i]) * stage_scale * zoom
                feet[i] = centre + (anchor[i] - centre) * zoom + shift * scroll[i]

        override = self._character_override(stage_id, role)
        hair = None
        if override is not None:  # e.g. hair blowing: runs on its own clock
            hair = (override[0], self.animation_frame(override[1], 24.0))
        anim_name = hair[0] if hair is not None else call["animation_name"]
        raw_frame = hair[1] if hair is not None else call["frame_index"]
        char_id = call["character_id"]
        anim_len = self.character_animation_frames(char_id, anim_name)
        if anim_len and anim_len > 0:
            looped = anim_name in ("idle", "hairBlow") or anim_name.startswith("dance") or anim_name.endswith("-hold")
            wrapped_frame = (raw_frame % anim_len) if looped else min(raw_frame, anim_len - 1)
        else:
            wrapped_frame = raw_frame
        self._current_pose_cache_id = (stage_id, role, char_id, anim_name, wrapped_frame)
        key = (stage_id, role, char_id, anim_name, wrapped_frame, adjust, rim, screen.get_size())
        cache = self.__dict__.setdefault("_pose_cache", {})
        pose = cache.get(key)
        if pose is None:
            pose = self._render_pose(screen, call, adjust, rim, stage_scale, anchor, scroll,
                                     stage, character["position"])
            if pose is None:
                return False
            _evict_oldest(cache, 4096, CACHE_SHARE_ANIMATE)
            cache[key] = pose

        image, left, top = pose[0], pose[1], pose[2]
        if image is None:
            return True
        factor = float(call.get("scale", 1.0)) * zoom
        size = (max(1, round(image.get_width() * factor)),
                max(1, round(image.get_height() * factor)))
        if size != image.get_size():
            scaled = pose[3]
            if not isinstance(scaled, dict):
                scaled = pose[3] = {}
            hit = scaled.get(size)
            if hit is None:
                if len(scaled) >= 8:
                    scaled.pop(next(iter(scaled)))
                hit = scaled[size] = (
                    pygame.transform.smoothscale(image, size)
                    if image.get_bitsize() in (24, 32)
                    else pygame.transform.scale(image, size)
                )
            image = hit
        if tint is not None:  # FlxSprite.color: multiply, changes during lightning
            image = image.copy()
            image.fill((tint, tint, tint), special_flags=pygame.BLEND_RGB_MULT)
        image.set_alpha(int(255 * min(1.0, alpha)))
        screen.blit(image, (round(feet[0] + left * factor), round(feet[1] + top * factor)))
        return True

    def _render_pose(self, screen, call, adjust, rim, stage_scale, anchor, scroll,
                     stage=None, position=None):
        """[image, left, top, scaled copy], with left/top relative to the feet."""
        screen_w, screen_h = screen.get_size()
        # The pose is drawn into a layer much bigger than the screen. A layer
        # only as big as the screen cut the top off tall characters (the pixel
        # weeb ones, drawn at 6x, lost the top of their heads).
        layer_size = (screen_w * 2, screen_h * 2)
        layer = self.__dict__.get("_grade_layer")
        dirty = self.__dict__.get("_grade_dirty", "all")
        if layer is None or layer.get_size() != layer_size:
            layer = self._grade_layer = pygame.Surface(layer_size, pygame.SRCALPHA)
        elif dirty == "all":
            layer.fill((0, 0, 0, 0))
        elif dirty is not None:  # only wipe what the last pose drew, not 15 MB
            layer.fill((0, 0, 0, 0), dirty)
        self._grade_dirty = "all"
        # _stage_transform depends on the surface size, so work it out for the
        # layer and shrink `scale` so a sprite pixel keeps its on-screen size.
        layer_scale, layer_x, layer_y = self._stage_transform(layer, stage, False)
        layer_anchor = (
            float(position[0]) * layer_scale + layer_x,
            float(position[1]) * layer_scale + layer_y,
        )
        # Aim a stand-in camera so the feet land low in the middle of the layer.
        target = (layer_size[0] / 2, layer_size[1] * 0.8)
        camera = tuple(
            -(target[i] - layer_anchor[i]) / (layer_scale * (scroll[i] or 1.0)) for i in range(2)
        )
        options = dict(call, scale=stage_scale / layer_scale, camera_reference=(0.0, 0.0),
                       camera_position=camera, camera_zoom=1.0)
        self._last_char_rect = None
        if not self._draw_animate_stage_character(layer, **options):
            return None
        rect = self._last_char_rect if self._last_char_rect is not None else layer.get_bounding_rect()
        if rect.width == 0 or rect.height == 0:
            self._grade_dirty = None
            return [None, 0, 0, None]
        self._grade_dirty = rect
        image = layer.subsurface(rect).copy()
        if rim is not None:
            image = self._rim_lit(image, rect, layer_size, adjust, rim)
        elif adjust is not None:
            image = self._graded(image, adjust)
        return [image, rect.left - target[0], rect.top - target[1], None]

    # DropShadowShader rim light, from the stage scripts:
    # role -> (angle in degrees, 90 = from above; brightness threshold;
    #          width in sprite-sheet pixels; RGB colour)
    STAGE_RIM = {
        "tankmanBattlefieldErect": {
            "bf": (90, 0.1, 15, (0xDF, 0xEF, 0x3C)),
            "gf": (90, 0.1, 15, (0xDF, 0xEF, 0x3C)),
            "dad": (25, 0.3, 15, (0xDF, 0xEF, 0x3C)),
        },
        "schoolErect": {
            "bf": (90, 0.1, 5, (0x52, 0x35, 0x1D)),
            "gf": (90, 0.3, 3, (0x52, 0x35, 0x1D)),
            "dad": (90, 0.1, 5, (0x52, 0x35, 0x1D)),
        },
    }

    def _rim_lit(self, part, rect, screen_size, adjust, rim):
        angle, threshold, width, color = rim
        scale = self._last_pixel_scale
        radians = math.radians(angle)
        dx = round(width * scale * math.cos(radians))
        dy = -round(width * scale * math.sin(radians))
        # A character cut off by the screen edge must not glow along the cut.
        edges = (rect.left <= 0, rect.top <= 0,
                 rect.right >= screen_size[0], rect.bottom >= screen_size[1])
        cache = self.__dict__.setdefault("_graded_cache", {})
        key = (adjust, rim, dx, dy, edges, part.get_size(), id(part))
        lit = cache.get(key)
        if lit is None:
            lit = part.copy()
            try:
                self._drop_shadow(lit, adjust, threshold, color, dx, dy,
                                  max(1, round(scale)), edges)
            except ImportError:
                print("[AssetRenderer] numpy missing: rim light disabled (pip install numpy)")
            _evict_oldest(cache, 4096, CACHE_SHARE_ANIMATE)
            cache[key] = lit
        return lit

    def _drop_shadow(self, surface, adjust, threshold, color, dx, dy, texel, edges):
        """CPU version of FunkinCrew's DropShadowShader.hx fragment shader."""
        import numpy as np

        rgb = pygame.surfarray.pixels3d(surface)      # indexed [x, y]
        alpha_view = pygame.surfarray.pixels_alpha(surface)
        alpha = alpha_view.astype(np.float32) / 255.0
        w, h = alpha.shape
        luma = (rgb @ np.array((0.2126, 0.7152, 0.0722), np.float32)) / 255.0 * alpha

        # Difference-based anti-aliasing around the threshold.
        padded = np.pad(luma, ((0, texel), (0, texel)), mode="edge")
        delta = (
            np.abs(padded[texel:, :h] - luma)
            + np.abs(padded[:w, texel:] - luma)
            + np.abs(padded[texel:, texel:] - luma) * 0.7
        ) / 2.7 * 2.0
        t = np.clip((luma - threshold + delta) / np.maximum(2.0 * delta, 1e-5), 0.0, 1.0)
        intensity = t * t * (3.0 - 2.0 * t)

        # Alpha found "width" pixels towards the light; no pixel there = rim.
        shadow = np.zeros_like(alpha)
        left, top, right, bottom = edges
        if left:
            shadow[: max(0, -dx), :] = 1.0
        if right and dx > 0:
            shadow[max(0, w - dx) :, :] = 1.0
        if top:
            shadow[:, : max(0, -dy)] = 1.0
        if bottom and dy > 0:
            shadow[:, max(0, h - dy) :] = 1.0
        if abs(dx) < w and abs(dy) < h:
            shadow[max(0, -dx) : w - max(0, dx), max(0, -dy) : h - max(0, dy)] = alpha[
                max(0, dx) : w - max(0, -dx), max(0, dy) : h - max(0, -dy)
            ]
        light = (1.0 - shadow) * intensity

        q = (rgb >> 2).astype(np.int32)
        based = self._shader_adjust_table(adjust).take(
            (q[..., 0] << 12) | (q[..., 1] << 6) | q[..., 2], axis=0
        )
        out = based + light[..., None] * np.array(color, np.float32)
        rgb[:] = np.clip(out + 0.5, 0, 255).astype(np.uint8)
        del rgb, alpha_view

    def _shader_adjust_table(self, adjust):
        """The shader's own Adjust Color maths, for 64 levels per channel."""
        import numpy as np

        tables = self.__dict__.setdefault("_shader_tables", {})
        if adjust in tables:
            return tables[adjust]
        brightness, hue, contrast, saturation = adjust
        cos, sin = math.cos(math.radians(hue)), math.sin(math.radians(hue))
        r, g, b = 0.299, 0.587, 0.114
        hue_matrix = np.array((
            (r + (1 - r) * cos - r * sin, g - g * cos - g * sin, b - b * cos + (1 - b) * sin),
            (r - r * cos + 0.143 * sin, g + (1 - g) * cos + 0.140 * sin, b - b * cos - 0.283 * sin),
            (r - r * cos - (1 - r) * sin, g - g * cos + g * sin, b + (1 - b) * cos + b * sin),
        ), np.float32)
        sat = 1 + (saturation * 3 if saturation > 0 else saturation) / 100.0
        luma = np.array((0.2126, 0.7152, 0.0722), np.float32)
        sat_matrix = (luma * (1 - sat) + np.eye(3, dtype=np.float32) * sat).astype(np.float32)
        con = 1 + contrast / 100.0
        if con > 1.0:
            con = ((0.00852259 * math.exp(4.76454 * (con - 1)) * 1.01) - 0.0086078159) * 10 + 1
        levels = np.arange(64, dtype=np.float32) / 63.0
        v = np.stack(np.meshgrid(levels, levels, levels, indexing="ij"), axis=-1).reshape(-1, 3)
        v = (v + brightness / 255.0) @ hue_matrix.T
        v = np.clip((v - 0.25) * con + 0.25, 0.0, 1.0)
        v = v @ sat_matrix.T
        tables[adjust] = (v * 255.0).astype(np.float32)
        return tables[adjust]

    def _graded(self, part, adjust):
        """Colour grading is per-pixel maths, far too slow to redo every frame.
        Characters repeat the same poses, so keep each graded pose."""
        cache = self.__dict__.setdefault("_graded_cache", {})
        key = (adjust, part.get_size(), hash(pygame.image.tobytes(part, "RGBA")))
        graded = cache.get(key)
        if graded is None:
            graded = part.copy()
            try:
                self._apply_adjust_table(graded, adjust)
            except ImportError:
                if not AssetRenderer._adjust_warned:
                    print("[AssetRenderer] numpy missing: Erect colour grading disabled (pip install numpy)")
                    AssetRenderer._adjust_warned = True
            _evict_oldest(cache, 4096, CACHE_SHARE_ANIMATE)
            cache[key] = graded
        return graded

    _adjust_warned = False
    _budget_announced = False

    def _apply_adjust_table(self, surface, adjust) -> None:
        """AdjustColorShader on a surface, using the same maths as the rim-light
        path (_shader_adjust_table): brightness is /255, contrast pivots on 0.25
        and grows exponentially above 0."""
        import numpy as np

        rgb = pygame.surfarray.pixels3d(surface)
        q = (rgb >> 2).astype(np.int32)
        out = self._shader_adjust_table(adjust).take(
            (q[..., 0] << 12) | (q[..., 1] << 6) | q[..., 2], axis=0
        )
        rgb[:] = np.clip(out + 0.5, 0, 255).astype(np.uint8)
        del rgb

    def _adjust_color(self, layer, brightness, hue, contrast, saturation) -> None:
        """AdjustColorShader (Animate "Adjust Color"): hue, saturation, contrast, brightness."""
        try:
            import numpy as np
        except ImportError:
            if not AssetRenderer._adjust_warned:
                print("[AssetRenderer] numpy missing: Erect colour grading disabled (pip install numpy)")
                AssetRenderer._adjust_warned = True
            return
        rect = layer.get_bounding_rect()
        if rect.width == 0 or rect.height == 0:
            return
        # The grade depends only on a pixel's own colour, so work it out once
        # for 64 levels per channel and look pixels up (about 10x faster).
        tables = self.__dict__.setdefault("_grade_tables", {})
        key = (brightness, hue, contrast, saturation)
        table = tables.get(key)
        if table is None:
            levels = np.arange(64, dtype=np.float32) * (255.0 / 63.0) / 255.0
            c = np.stack(np.meshgrid(levels, levels, levels, indexing="ij"), axis=-1)
            c = c.reshape(-1, 1, 3)
            if hue:
                a = math.radians(hue)
                cos, sin = math.cos(a), math.sin(a)
                k = np.float32(0.57735)
                dot = k * c.sum(axis=2, keepdims=True)
                cross = np.stack(
                    (k * (c[..., 2] - c[..., 1]), k * (c[..., 0] - c[..., 2]), k * (c[..., 1] - c[..., 0])),
                    axis=2,
                )
                c = c * cos + cross * sin + k * dot * (1.0 - cos)
            if saturation:
                lum = (c * np.array((0.3086, 0.6094, 0.0820), np.float32)).sum(axis=2, keepdims=True)
                c = lum + (c - lum) * (1.0 + saturation / 100.0)
            if contrast:
                c = (c - 0.5) * (1.0 + contrast / 100.0) + 0.5
            if brightness:
                c = c + brightness / 100.0
            table = (np.clip(c, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8).reshape(-1, 3)
            tables[key] = table
        px = pygame.surfarray.pixels3d(layer.subsurface(rect))
        q = (px >> 2).astype(np.int32)
        index = (q[..., 0] << 12) | (q[..., 1] << 6) | q[..., 2]
        px[:] = table.take(index, axis=0)
        del px

    def _draw_animate_stage_character(
        self,
        screen: pygame.Surface,
        character_id: str,
        animation_name: str,
        frame_index: int,
        scale: float = 1.0,
        *,
        stage_id: str = "mainStage",
        position_id: str | None = None,
        camera_reference: tuple[float, float] | None = None,
        camera_position: tuple[float, float] | None = None,
        camera_zoom: float = 1.0,
        debug: bool = False,
    ) -> bool:
        """Draw a character at its stage position.

        Positioning model (mirrors Bopper/BaseCharacter):
          * stage position == the feet point == bottom-center of the IDLE box.
          * every animation is drawn relative to that fixed idle box, never
            re-anchored on its own bounds.
          * draw offset = (definition.offsets - animation.offsets) * sprite scale.
        """
        stage = self._load_stage_data(stage_id)
        if stage is None:
            return False
        role_id = position_id or character_id
        self._last_pixel_scale = 1.0
        character_id = self._resolve_gameplay_character_id(character_id)
        character = stage.get("characters", {}).get(role_id)
        if character is None or "position" not in character:
            return False

        has_camera = camera_reference is not None and camera_position is not None
        stage_scale, offset_x, offset_y = self._stage_transform(
            screen, stage, not has_camera
        )
        center_x = screen.get_width() / 2
        center_y = screen.get_height() / 2
        camera_shift_x = 0.0
        camera_shift_y = 0.0
        if has_camera:
            camera_shift_x = (
                camera_reference[0] - camera_position[0]
            ) * stage_scale * camera_zoom
            camera_shift_y = (
                camera_reference[1] - camera_position[1]
            ) * stage_scale * camera_zoom
        scroll = self._vector2(character.get("scroll", [1.0, 1.0]))
        position = character["position"]
        anchor_x = float(position[0]) * stage_scale + offset_x
        anchor_y = float(position[1]) * stage_scale + offset_y
        if has_camera:
            anchor_x = (
                center_x
                + (anchor_x - center_x) * camera_zoom
                + camera_shift_x * scroll[0]
            )
            anchor_y = (
                center_y
                + (anchor_y - center_y) * camera_zoom
                + camera_shift_y * scroll[1]
            )
        feet = (anchor_x, anchor_y)

        definition = self._load_character_definition(character_id)
        if definition is None:
            return False
        animation = self._find_character_animation(definition, animation_name)
        override = self._character_override(stage_id, role_id)
        if override is not None:
            hair_animation = self._find_character_animation(definition, override[0])
            if hair_animation is not None:
                animation_name, animation = override[0], hair_animation
                frame_index = self.animation_frame(
                    override[1], float(hair_animation.get("frameRate", 24) or 24)
                )
        if animation is None and animation_name in self.ANIMATION_FALLBACKS:
            # e.g. a character without an "ugh" animation sings instead of
            # vanishing.
            animation_name = self.ANIMATION_FALLBACKS[animation_name]
            animation = self._find_character_animation(definition, animation_name)
        if animation is None:
            return False

        render_type = animation.get("renderType") or definition.get("renderType")
        character_scale = float(definition.get("scale", 1.0))
        # Screen pixels per source pixel for the sprite as a whole
        # (Flixel's sprite.scale * camera zoom * stage scaling).
        pixel_scale = stage_scale * scale * camera_zoom
        render_scale = pixel_scale * character_scale
        self._last_pixel_scale = render_scale  # screen px per sprite-sheet px

        definition_offsets = self._vector2(definition.get("offsets", [0, 0]))
        animation_offsets = self._vector2(animation.get("offsets", [0, 0]))
        offset_dx = (definition_offsets[0] - animation_offsets[0]) * render_scale
        offset_dy = (definition_offsets[1] - animation_offsets[1]) * render_scale

        base_flip = bool(definition.get("flipX", False))
        flip = (not base_flip) if role_id == "bf" else base_flip
        smooth = not bool(definition.get("isPixel", False))
        if smooth and self._scale_moving(("char", character_id), render_scale):
            smooth = False  # zoom is tweening: skip the expensive smoothscale

        # Make sure the idle box (size + bounds) is known before drawing.
        idle_w, idle_h = self._character_idle_size(character_id, definition)

        if debug:
            pygame.draw.line(
                screen, (255, 0, 0), (feet[0] - 12, feet[1]), (feet[0] + 12, feet[1])
            )
            pygame.draw.line(
                screen, (255, 0, 0), (feet[0], feet[1] - 12), (feet[0], feet[1] + 12)
            )
            pygame.draw.rect(
                screen,
                (0, 255, 0),
                pygame.Rect(
                    round(feet[0] - idle_w * pixel_scale / 2),
                    round(feet[1] - idle_h * pixel_scale),
                    max(1, round(idle_w * pixel_scale)),
                    max(1, round(idle_h * pixel_scale)),
                ),
                1,
            )

        if render_type in ("animateatlas", "multianimateatlas"):
            anchor = (feet[0] + offset_dx, feet[1] + offset_dy)

            main_asset = definition.get("assetPath")
            animation_asset = animation.get("assetPath", main_asset)
            if animation_asset and animation_asset != main_asset:
                # Separate atlas (pico misses/hey/cheer, deaths, ...). Like Haxe's
                # MultiAnimateAtlasCharacter, every atlas shares the character's
                # timeline origin, so place it against the MAIN idle box (not
                # its own frame) and the per-animation offsets line up.
                loaded_asset = self._load_animate_asset(animation_asset)
                if loaded_asset is None:
                    return False
                animation_data, symbols, sprites = loaded_asset
                shared_bounds = None
                idle_box = self._character_idle_bounds.get(character_id)
                main_loaded = self._load_animate_character(character_id)
                if SHARED_ATLAS_ORIGIN and idle_box is not None and main_loaded is not None:
                    # Haxe positions every atlas by the top-left of its WHOLE
                    # timeline; the per-animation offsets (pico's [138, 168]) exist
                    # to cancel the difference between two atlases' top-lefts.
                    main_tl = self._animate_union_topleft(
                        "char:" + character_id, main_loaded[1], main_loaded[2], main_loaded[3]
                    )
                    sub_tl = self._animate_union_topleft(
                        "asset:" + animation_asset, animation_data, symbols, sprites
                    )
                    if main_tl is not None and sub_tl is not None:
                        shared_bounds = (
                            idle_box[0] + (sub_tl[0] - main_tl[0]),
                            idle_box[1] + (sub_tl[1] - main_tl[1]),
                            idle_box[2],
                            idle_box[3],
                        )
                return self._draw_animate_definition(
                    screen,
                    "asset:" + animation_asset,
                    definition,
                    animation_data,
                    symbols,
                    sprites,
                    animation["name"],
                    frame_index,
                    anchor,
                    render_scale,
                    shared_bounds is None,  # bottom-center only as a fallback
                    flip,
                    False,
                    shared_bounds,
                )

            return self.draw_animate_character(
                screen,
                character_id,
                animation["name"],
                frame_index,
                anchor,
                render_scale,
                flip_x=flip,
                idle_bounds=self._character_idle_bounds.get(character_id),
            )

        # Sparrow / packer: every frame is drawn as a full frame box whose
        # top-left sits at feet - (idleW/2, idleH) + offsets.
        asset_path = animation.get("assetPath", definition.get("assetPath"))
        prefix = animation.get("prefix")
        if not asset_path or not prefix:
            return False
        origin_x = idle_w * pixel_scale / 2
        origin_y = idle_h * pixel_scale
        top_left_pos = (
            feet[0] - origin_x + offset_dx,
            feet[1] - origin_y + offset_dy,
        )
        frame_indices = animation.get("frameIndices") or None
        looped = bool(
            animation.get("looped")
            or animation_name in ("idle", "hairBlow")
            or animation_name.startswith("dance")
        )
        draw = (
            self.draw_packer_animation
            if render_type == "packer"
            else self.draw_atlas_animation
        )
        return draw(
            screen,
            asset_path,
            prefix,
            top_left_pos,
            frame_index,
            render_scale,
            flip_x=flip,
            top_left=True,
            frame_indices=frame_indices,
            looped=looped,
            smooth=smooth,
        )

    def _resolve_gameplay_character_id(self, character_id: str) -> str:
        if character_id == "bf" and not self._has_gameplay_animations(
            character_id, ("idle", "singLEFT", "singDOWN", "singUP", "singRIGHT")
        ):
            return "bf-dark"
        return character_id

    def _has_gameplay_animations(
        self, character_id: str, animation_names: tuple[str, ...]
    ) -> bool:
        definition = self._load_character_definition(character_id)
        if definition is None:
            return False
        render_type = definition.get("renderType")
        for animation_name in animation_names:
            animation = self._find_character_animation(definition, animation_name)
            if animation is None:
                return False
            prefix = animation.get("prefix")
            asset_path = animation.get("assetPath", definition.get("assetPath"))
            if not isinstance(prefix, str) or not isinstance(asset_path, str):
                return False
            if render_type in ("animateatlas", "multianimateatlas"):
                loaded = self._load_animate_asset(asset_path)
                if loaded is None:
                    return False
                animation_data, _, _ = loaded
                layers = animation_data.get("AN", {}).get("TL", {}).get("L", [])
                if not any(
                    str(frame.get("N", "")).strip().casefold() == prefix.strip().casefold()
                    for layer in layers
                    for frame in layer.get("FR", [])
                ):
                    return False
            else:
                atlas = (
                    self._load_packer_atlas(asset_path)
                    if render_type == "packer"
                    else self._load_atlas(asset_path)
                )
                if atlas is None or not self._find_frames(atlas[1], prefix):
                    return False
        return True

    # ------------------------------------------------------------------
    # Animate-atlas drawing
    # ------------------------------------------------------------------

    def draw_animate_character(
        self,
        screen: pygame.Surface,
        character_id: str,
        animation_name: str,
        frame_index: int,
        center: tuple[int, int],
        scale: float = 1.0,
        bottom_center: bool = False,
        flip_x: bool | None = None,
        idle_bounds: IdleBounds | None = None,
    ) -> bool:
        character = self._load_animate_character(character_id)
        if character is None:
            return False
        definition, animation_data, symbols, sprites = character
        return self._draw_animate_definition(
            screen,
            character_id,
            definition,
            animation_data,
            symbols,
            sprites,
            animation_name,
            frame_index,
            center,
            scale,
            bottom_center,
            flip_x,
            idle_bounds=idle_bounds,
        )

    def _animate_union_topleft(
        self, key: str, animation_data: dict, symbols: dict, sprites: dict
    ) -> tuple[float, float] | None:
        """Top-left of the bounding box of EVERY frame of an Animate atlas
        (timeline space, scale 1). Cheap: matrix math only, no image work."""
        cache = self.__dict__.setdefault("_animate_union_cache", {})
        if key in cache:
            return cache[key]

        def mul(p, c):
            a, b, cc, d, tx, ty = p
            A, B, C, D, TX, TY = c
            return (
                A * a + B * cc, A * b + B * d, C * a + D * cc, C * b + D * d,
                TX * a + TY * cc + tx, TX * b + TY * d + ty,
            )

        best = [None, None]

        def walk(layers: list, frame: int, matrix: tuple, depth: int) -> None:
            if depth > 12:
                return
            for layer in layers:
                for fr in layer.get("FR", []):
                    start = int(fr.get("I", 0))
                    if not start <= frame < start + int(fr.get("DU", 1)):
                        continue
                    for element in fr.get("E", []):
                        instance = element.get("SI")
                        if instance is not None:
                            symbol = symbols.get(instance.get("SN", ""))
                            if symbol is None:
                                continue
                            child_layers = symbol.get("TL", {}).get("L", [])
                            duration = max(
                                (int(f.get("I", 0)) + int(f.get("DU", 1))
                                 for l in child_layers for f in l.get("FR", [])),
                                default=0,
                            )
                            first = int(instance.get("FF", 0))
                            mode = instance.get("LP", "LP")
                            offset = frame - start
                            if mode == "SF" or not duration:
                                child_frame = first
                            elif mode == "LP":
                                child_frame = (first + offset) % duration
                            else:
                                child_frame = min(first + offset, duration - 1)
                            walk(
                                child_layers, child_frame,
                                mul(matrix, instance.get("MX", (1, 0, 0, 1, 0, 0))),
                                depth + 1,
                            )
                        atlas = element.get("ASI")
                        if atlas is not None:
                            sprite = sprites.get(str(atlas.get("N", "")))
                            if sprite is None:
                                continue
                            w, h = (
                                (sprite.rect.height, sprite.rect.width)
                                if sprite.rotated
                                else (sprite.rect.width, sprite.rect.height)
                            )
                            m = mul(matrix, atlas.get("MX", (1, 0, 0, 1, 0, 0)))
                            for x, y in ((0, 0), (w, 0), (0, h), (w, h)):
                                px = m[0] * x + m[2] * y + m[4]
                                py = m[1] * x + m[3] * y + m[5]
                                best[0] = px if best[0] is None else min(best[0], px)
                                best[1] = py if best[1] is None else min(best[1], py)

        layers = animation_data["AN"]["TL"]["L"]
        total = max(
            (int(f.get("I", 0)) + int(f.get("DU", 1)) for l in layers for f in l.get("FR", [])),
            default=0,
        )
        for frame in range(total):
            walk(layers, frame, (1, 0, 0, 1, 0, 0), 0)
        result = (best[0], best[1]) if best[0] is not None else None
        cache[key] = result
        return result

    def character_animation_frames(self, character_id: str, animation_name: str) -> int | None:
        """Frame count of a character animation (None if it can't be told)."""
        definition = self._load_character_definition(
            self._resolve_gameplay_character_id(character_id)
        )
        animation = (
            self._find_character_animation(definition, animation_name)
            if definition is not None
            else None
        )
        if animation is None:
            return None
        indices = animation.get("frameIndices")
        if indices:
            return len(indices)
        render_type = animation.get("renderType") or definition.get("renderType")
        asset_path = animation.get("assetPath", definition.get("assetPath"))
        if render_type in ("animateatlas", "multianimateatlas") and asset_path:
            loaded = self._load_animate_asset(asset_path)
            tag = self._find_animate_tag(loaded[0], animation.get("prefix", "")) if loaded else None
            return int(tag["DU"]) if tag else None
        prefix = animation.get("prefix")
        if asset_path and prefix:
            atlas = (
                self._load_packer_atlas(asset_path)
                if render_type == "packer"
                else self._load_atlas(asset_path)
            )
            if atlas is not None:
                frames = self._find_frames(atlas[1], prefix)
                if frames:
                    return len(frames)
        return None

    def death_camera_target(
        self, stage_id: str, role_id: str, character_id: str, character_scale: float
    ) -> tuple[tuple[float, float], float]:
        """GameOverSubState.setCameraTarget: the character's focus point WITHOUT its
        and the stage's cameraOffsets, plus its death cameraOffsets. Returns
        (camera position, target zoom relative to the stage zoom)."""
        reference, focus, _ = self.stage_camera_data(
            stage_id, role_id, character_id, character_scale
        )
        if focus is None:
            return reference, 1.0
        stage = self._load_stage_data(stage_id) or {}
        role = stage.get("characters", {}).get(role_id, {})
        definition = self._load_character_definition(
            self._resolve_gameplay_character_id(character_id)
        ) or {}
        role_offsets = self._vector2(role.get("cameraOffsets", [0.0, 0.0]))
        char_offsets = self._vector2(definition.get("cameraOffsets", [0.0, 0.0]))
        death = definition.get("death") if isinstance(definition.get("death"), dict) else {}
        death_offsets = self._vector2(death.get("cameraOffsets", [0.0, 0.0]))
        return (
            (
                focus[0] - role_offsets[0] - char_offsets[0] + death_offsets[0],
                focus[1] - role_offsets[1] - char_offsets[1] + death_offsets[1],
            ),
            float(death.get("cameraZoom", 1.0)),
        )

    def character_death_data(self, character_id: str) -> dict:
        """The character's `death` block (cameraOffsets / cameraZoom / ...)."""
        definition = self._load_character_definition(
            self._resolve_gameplay_character_id(character_id)
        )
        death = definition.get("death") if definition else None
        return death if isinstance(death, dict) else {}

    def draw_abot_speaker(
        self,
        screen: pygame.Surface,
        character_id: str,
        *,
        stage_id: str,
        position_id: str,
        scale: float = 1.0,
        camera_reference: tuple[float, float] | None = None,
        camera_position: tuple[float, float] | None = None,
        camera_zoom: float = 1.0,
        beat_ms: float = 0.0,
        pupil_frame: int = 16,
        viz_levels: list[float] | None = None,
    ) -> bool:
        """Nene's A-Bot speaker (nene.hxc setupAbot): eye whites, stereo
        backdrop, pupils, visualizer bars and the speaker, all placed relative
        to Nene's sprite. Draw this just BEFORE Nene so she stands on top."""
        stage = self._load_stage_data(stage_id)
        resolved = self._resolve_gameplay_character_id(character_id)
        definition = self._load_character_definition(resolved)
        character = (stage or {}).get("characters", {}).get(position_id)
        if stage is None or definition is None or character is None or "position" not in character:
            return False

        has_camera = camera_reference is not None and camera_position is not None
        stage_scale, offset_x, offset_y = self._stage_transform(screen, stage, not has_camera)
        anchor_x = float(character["position"][0]) * stage_scale + offset_x
        anchor_y = float(character["position"][1]) * stage_scale + offset_y
        if has_camera:
            scroll = self._vector2(character.get("scroll", [1.0, 1.0]))
            center_x, center_y = screen.get_width() / 2, screen.get_height() / 2
            shift_x = (camera_reference[0] - camera_position[0]) * stage_scale * camera_zoom
            shift_y = (camera_reference[1] - camera_position[1]) * stage_scale * camera_zoom
            anchor_x = center_x + (anchor_x - center_x) * camera_zoom + shift_x * scroll[0]
            anchor_y = center_y + (anchor_y - center_y) * camera_zoom + shift_y * scroll[1]

        idle_w, idle_h = self._character_idle_size(resolved, definition)
        char_scale = float(definition.get("scale", 1.0)) * scale
        pixel_scale = stage_scale * scale * camera_zoom
        world = stage_scale * camera_zoom  # Flixel world px -> screen px
        gx, gy = self._vector2(definition.get("offsets", [0, 0]))
        # Nene's Flixel x/y (top-left of her idle box), then nene.hxc setupAbot:
        #   abot.x = x - 95 + globalOffsets[0] * scale ; abot.y = y + 384 + ...
        this_x = anchor_x - idle_w * pixel_scale / 2 + gx * pixel_scale
        this_y = anchor_y - idle_h * pixel_scale + gy * pixel_scale
        ax = this_x + (-95 + ABOT_NUDGE[0] + gx * char_scale) * world
        ay = this_y + (384 + ABOT_NUDGE[1] + gy * char_scale) * world

        def at(dx: float, dy: float) -> tuple[int, int]:
            return round(ax + dx * world), round(ay + dy * world)

        previous = self.animate_props_use_timeline_origin
        self.animate_props_use_timeline_origin = True  # Flixel x/y = timeline origin
        try:
            # eyeWhites (160x60 white), then stereoBG, pupils, viz bars, speaker
            x, y = at(40, 250)
            screen.fill(
                (255, 255, 255),
                pygame.Rect(x, y, max(1, round(160 * world)), max(1, round(60 * world))),
            )
            stereo_key = "shared:characters/abot/stereoBG"
            stereo = self.load_image(stereo_key)
            if stereo is not None:
                size = (
                    max(1, round(stereo.get_width() * world)),
                    max(1, round(stereo.get_height() * world)),
                )
                scaled = self.scaled_image(stereo_key, size)
                if scaled is not None:
                    screen.blit(scaled, at(150, 30))
            self.draw_animate_asset(
                screen,
                "shared:characters/abot/systemEyes",
                [{"name": "eyes", "prefix": "@timeline", "looped": False}],
                "eyes",
                pupil_frame,
                at(50, 238),
                scale=world,
            )
            if viz_levels is not None:
                bar_x, bar_y = 207.0, 84.0
                for index, level in enumerate(viz_levels[:7]):
                    bar_x += ABOT_VIZ_STEP_X[index]
                    bar_y += ABOT_VIZ_STEP_Y[index]
                    # level 1 -> tallest frame (viz?0000), level 0 -> viz?0005
                    frame = 5 - round(max(0.0, min(1.0, level)) * 5)
                    self.draw_atlas_animation(
                        screen,
                        "shared:characters/abot/aBotViz",
                        "viz{}".format(index + 1),
                        at(bar_x, bar_y),
                        frame,
                        scale=world,
                        top_left=True,
                    )
            bump_frame = min(15, 1 + int(max(0.0, beat_ms) * 24 / 1000))
            self.draw_animate_asset(
                screen,
                "shared:characters/abot/abotSystem",
                [{"name": "bump", "prefix": "@timeline", "looped": False}],
                "bump",
                bump_frame,
                at(0, 0),
                scale=world,
            )
        finally:
            self.animate_props_use_timeline_origin = previous
        return True

    @staticmethod
    def _blit_visible(dest, image, x, y, width, height) -> bool:
        """While zooming, resize only the part of a big image that is on screen.
        Returns False when the whole image is visible anyway."""
        screen_w, screen_h = dest.get_size()
        src_w, src_h = image.get_size()
        kx, ky = width / src_w, height / src_h
        if kx <= 0 or ky <= 0:
            return False
        left = max(0, int(-x / kx))
        top = max(0, int(-y / ky))
        right = min(src_w, math.ceil((screen_w - x) / kx))
        bottom = min(src_h, math.ceil((screen_h - y) / ky))
        if right <= left or bottom <= top:
            return True  # completely off screen
        if (right - left) * (bottom - top) > 0.85 * src_w * src_h:
            return False
        out_x, out_y = round(x + left * kx), round(y + top * ky)
        size = (
            max(1, round(x + right * kx) - out_x),
            max(1, round(y + bottom * ky) - out_y),
        )
        part = image.subsurface((left, top, right - left, bottom - top))
        dest.blit(pygame.transform.scale(part, size), (out_x, out_y))
        return True

    def draw_animate_asset(
        self,
        screen: pygame.Surface,
        asset_path: str,
        animations: list[dict],
        animation_name: str,
        frame_index: int,
        center: tuple[int, int],
        scale: float = 1.0,
        top_left: bool = False,
        timeline_origin: bool = False,
    ) -> bool:
        asset = self._load_animate_asset(asset_path)
        if asset is None:
            return False
        animation_data, symbols, sprites = asset
        return self._draw_animate_definition(
            screen,
            "asset:" + asset_path,
            {"animations": animations},
            animation_data,
            symbols,
            sprites,
            animation_name,
            frame_index,
            center,
            scale,
            False,
            None,
            top_left,
            timeline_origin=timeline_origin or self.animate_props_use_timeline_origin,
        )

    def _draw_animate_definition(
        self,
        screen: pygame.Surface,
        cache_id: str,
        definition: dict,
        animation_data: dict,
        symbols: dict,
        sprites: dict,
        animation_name: str,
        frame_index: int,
        center: tuple[int, int],
        scale: float,
        bottom_center: bool,
        flip_x_override: bool | None,
        top_left: bool = False,
        idle_bounds: IdleBounds | None = None,
        timeline_origin: bool = False,
    ) -> bool:
        animation = next(
            (
                item
                for item in definition.get("animations", [])
                if item.get("name") == animation_name
            ),
            None,
        )
        if animation is None and animation_name.endswith("-hold"):
            base_name = animation_name[:-5]
            animation = next(
                (
                    item
                    for item in definition.get("animations", [])
                    if item.get("name") == base_name
                ),
                None,
            )
        if animation is None:
            return False

        prefix = animation.get("prefix")
        if not prefix:
            return False
        tag = self._find_animate_tag(animation_data, prefix)
        if tag is None:
            return False

        duration = max(1, int(tag.get("DU", 1)))
        frame_indices = animation.get("frameIndices")
        if frame_indices:
            chosen_frame = frame_indices[
                frame_index % len(frame_indices)
                if animation.get("looped")
                else min(frame_index, len(frame_indices) - 1)
            ]
            timeline_frame = int(tag.get("I", 0)) + int(chosen_frame)
        else:
            relative_frame = (
                frame_index % duration
                if animation_name == "idle" or animation.get("looped")
                else min(frame_index, duration - 1)
            )
            timeline_frame = int(tag.get("I", 0)) + relative_frame

        flip_x = (
            bool(definition.get("flipX"))
            if flip_x_override is None
            else flip_x_override
        )
        smooth = not bool(definition.get("isPixel", False))
        scale_key = round(float(scale), 4)
        compose_scale = 1.0
        residual = scale_key
        # Sprites a character script put inside this atlas; they restart with each animation (dance()).
        attached = self._character_attachments(cache_id)
        attach_frames = tuple(
            min(frame_index, max(0, self._symbol_duration(data["AN"]) - 1)) for _, data, *_ in attached
        )
        cache_key = (cache_id, animation_name, timeline_frame, compose_scale, smooth, attach_frames)
        frames = self._animate_frames
        if cache_key in frames:
            frames[cache_key] = frames.pop(cache_key)  # LRU: mark as just used
        else:
            started = time.perf_counter()
            self._attached = [(*item, f) for item, f in zip(attached, attach_frames)]
            try:
                frames[cache_key] = self._compose_animate_frame(
                    animation_data,
                    symbols,
                    sprites,
                    timeline_frame,
                    compose_scale,
                    smooth,
                )
            finally:
                self._attached = []  # never affects idle bounds or other atlases
            self.compose_stats[0] += 1
            self.compose_stats[1] += (time.perf_counter() - started) * 1000.0
            if frames[cache_key] is not None:
                self._animate_frame_bytes += _surface_bytes(frames[cache_key][0])
            # Evict least-recently-used frames by memory, not by a fixed count:
            # a 512-frame cap thrashed on songs with several big atlases
            # (Blazin: Pico + Darnell + GF + speaker), recomposing every frame.
            budget = int(CACHE_BUDGET_BYTES * CACHE_SHARE_ANIMATE)
            while self._animate_frame_bytes > budget and len(frames) > 1:
                old_key = next(iter(frames))
                old = frames.pop(old_key)
                if old is not None:
                    self._animate_frame_bytes -= _surface_bytes(old[0])
                flipped = self._flipped_animate_frames.pop(old_key, None)
                if flipped is not None:
                    self._animate_frame_bytes -= _surface_bytes(flipped)
        composed = frames[cache_key]
        if composed is None:
            return False
        image, left, top = composed  # left/top: integer screen px, timeline-relative
        if flip_x:
            flipped = self._flipped_animate_frames.get(cache_key)
            if flipped is None:
                flipped = pygame.transform.flip(image, True, False)
                self._flipped_animate_frames[cache_key] = flipped
                self._animate_frame_bytes += _surface_bytes(flipped)
            image = flipped
        if residual != 1.0:
            target_sz = (
                max(1, round(image.get_width() * residual)),
                max(1, round(image.get_height() * residual)),
            )
            image = (
                pygame.transform.smoothscale(image, target_sz)
                if smooth and image.get_bitsize() in (24, 32)
                else pygame.transform.scale(image, target_sz)
            )
            left = round(left * residual)
            top = round(top * residual)
        destination = image.get_rect()

        if idle_bounds is not None:
            # Draw relative to the idle box so the placement baked into the
            # timeline (Up/Down/Cheer etc.) is preserved. `center` is the
            # feet point.
            idle_left, idle_top, idle_w, idle_h = idle_bounds
            ref_x = (idle_left + idle_w / 2) * scale_key
            ref_y = (idle_top + idle_h) * scale_key
            if flip_x:
                # Mirror around the idle centerline, not this frame's crop.
                rel_x = ref_x - left - image.get_width()
            else:
                rel_x = left - ref_x
            destination.topleft = (
                round(center[0] + rel_x),
                round(center[1] + top - ref_y),
            )
        elif timeline_origin:
            destination.topleft = (
                round(center[0] + left),
                round(center[1] + top),
            )
        elif top_left:
            destination.topleft = (round(center[0]), round(center[1]))
        elif bottom_center:
            destination.midbottom = (round(center[0]), round(center[1]))
        else:
            destination.center = (round(center[0]), round(center[1]))
        screen.blit(image, destination)
        self._last_blit_rect = destination.clip(screen.get_rect())
        self._last_char_rect = self._last_blit_rect
        return True

    # ------------------------------------------------------------------
    # Sparrow / packer drawing
    # ------------------------------------------------------------------

    def draw_atlas_frame(
        self,
        screen: pygame.Surface,
        atlas_path: str,
        prefix: str,
        center: tuple[int, int],
        scale: float = 1.0,
        smooth: bool = True,
    ) -> bool:
        return self.draw_atlas_animation(
            screen, atlas_path, prefix, center, frame_index=0, scale=scale, smooth=smooth
        )

    def atlas_frame_sprite(
        self, atlas_path: str, prefix: str, scale: float, smooth: bool = True
    ) -> pygame.Surface | None:
        """Scaled surface draw_atlas_frame() would blit (frame 0), or None.

        Lets hot loops (notes) blit a ready surface instead of re-running the whole
        atlas lookup every call. Centre it with ``rect.center`` semantics:
        x - width // 2, y - height // 2.
        """
        atlas = self._load_atlas(atlas_path)
        if atlas is None:
            return None
        matching = self._find_frames(atlas[1], prefix)
        if not matching:
            return None
        frame = matching[0]
        image_path = self._resolve_path(atlas_path, ".png")
        for attempt in (0, 1):
            source = self._frame_surfaces.get((image_path, frame.name))
            if source is not None:
                width = max(1, round(source.get_width() * scale))
                height = max(1, round(source.get_height() * scale))
                sprite = self._scaled_frame_surfaces.get(
                    (image_path, frame.name, width, height, False, smooth)
                )
                if sprite is not None:
                    return sprite
            if attempt == 0:
                # Populate the caches through the normal path, drawing to a scratch pixel.
                self._draw_atlas_animation(
                    pygame.Surface((1, 1), pygame.SRCALPHA),
                    atlas_path,
                    atlas,
                    prefix,
                    (0, 0),
                    frame_index=0,
                    scale=scale,
                    flip_x=False,
                    bottom_center=False,
                    top_left=False,
                    frame_indices=None,
                    looped=True,
                    smooth=smooth,
                )
        return None

    def draw_atlas_text(
        self,
        screen: pygame.Surface,
        atlas_path: str,
        text: str,
        position: tuple[int, int],
        frame_index: int = 0,
        scale: float = 1.0,
        centered: bool = False,
    ) -> bool:
        atlas = self._load_atlas(atlas_path)
        if atlas is None:
            return False
        _, frames = atlas
        contains_upper = any(re.fullmatch(r"[A-Z]\d+", name) for name in frames)
        contains_lower = any(re.fullmatch(r"[a-z]\d+", name) for name in frames)
        if contains_upper != contains_lower:
            text = text.upper() if contains_upper else text.lower()

        max_height = max((frame.height for frame in frames.values()), default=0)
        glyph_frames: dict[str, AtlasFrame | None] = {}
        glyph_prefixes: dict[str, str] = {}

        def glyph_frame(char: str) -> AtlasFrame | None:
            if char not in glyph_frames:
                prefix = ATLAS_TEXT_SPECIAL_PREFIXES.get(char, char)
                glyph_prefixes[char] = prefix
                matches = self._find_frames(frames, prefix)
                glyph_frames[char] = matches[0] if matches else None
            return glyph_frames[char]

        for line_index, line in enumerate(text.split("\n")):
            line_width = 0
            for char in line:
                if char == " ":
                    line_width += 40
                    continue
                frame = glyph_frame(char)
                if frame is not None:
                    line_width += frame.width
            x = position[0] - line_width * scale / 2 if centered else position[0]
            y = position[1] + line_index * max_height * scale
            for char in line:
                if char == " ":
                    x += 40 * scale
                    continue
                frame = glyph_frame(char)
                if frame is None:
                    continue
                char_height = frame.height
                prefix = glyph_prefixes[char]
                self.draw_atlas_animation(
                    screen,
                    atlas_path,
                    prefix,
                    (round(x), round(y + (max_height - char_height) * scale)),
                    frame_index=frame_index,
                    scale=scale,
                    top_left=True,
                )
                x += frame.width * scale
        return True

    def draw_atlas_animation(
        self,
        screen: pygame.Surface,
        atlas_path: str,
        prefix: str,
        center: tuple[int, int],
        frame_index: int = 0,
        scale: float = 1.0,
        flip_x: bool = False,
        bottom_center: bool = False,
        top_left: bool = False,
        frame_indices: list[int] | None = None,
        looped: bool = True,
        smooth: bool = True,
        angle: float = 0.0,
        align_visible: bool = False,
    ) -> bool:
        atlas = self._load_atlas(atlas_path)
        if atlas is None:
            return False
        return self._draw_atlas_animation(
            screen,
            atlas_path,
            atlas,
            prefix,
            center,
            frame_index,
            scale,
            flip_x,
            bottom_center,
            top_left,
            frame_indices,
            looped,
            smooth,
            angle,
            align_visible,
        )

    def draw_packer_animation(
        self,
        screen: pygame.Surface,
        atlas_path: str,
        prefix: str,
        center: tuple[int, int],
        frame_index: int = 0,
        scale: float = 1.0,
        flip_x: bool = False,
        bottom_center: bool = False,
        top_left: bool = False,
        frame_indices: list[int] | None = None,
        looped: bool = True,
        smooth: bool = True,
        angle: float = 0.0,
    ) -> bool:
        atlas = self._load_packer_atlas(atlas_path)
        if atlas is None:
            return False
        return self._draw_atlas_animation(
            screen,
            atlas_path,
            atlas,
            prefix,
            center,
            frame_index,
            scale,
            flip_x,
            bottom_center,
            top_left,
            frame_indices,
            looped,
            smooth,
            angle,
        )

    def _draw_atlas_animation(
        self,
        screen: pygame.Surface,
        atlas_path: str,
        atlas: tuple[pygame.Surface, dict[str, AtlasFrame]],
        prefix: str,
        center: tuple[int, int],
        frame_index: int,
        scale: float,
        flip_x: bool,
        bottom_center: bool,
        top_left: bool,
        frame_indices: list[int] | None,
        looped: bool,
        smooth: bool = True,
        angle: float = 0.0,
        align_visible: bool = False,
    ) -> bool:
        sheet, frames = atlas
        matching = self._find_frames(frames, prefix)
        if not matching:
            return False
        if frame_indices:
            chosen_index = (
                frame_index % len(frame_indices)
                if looped
                else min(frame_index, len(frame_indices) - 1)
            )
            frame = matching[frame_indices[chosen_index] % len(matching)]
        else:
            chosen_index = (
                frame_index % len(matching)
                if looped
                else min(frame_index, len(matching) - 1)
            )
            frame = matching[chosen_index]

        if align_visible and not top_left and not bottom_center:
            # Some sheets (pixelNoteHoldCover: art 36x32 inside a 200x59 box) keep the art
            # far from the box centre. Centre the visible art on `center` instead.
            box_w, box_h = frame.box_size
            center = (
                center[0] - (-frame.frame_x + frame.width / 2 - box_w / 2) * scale,
                center[1] - (-frame.frame_y + frame.height / 2 - box_h / 2) * scale,
            )
        image_path = self._resolve_path(atlas_path, ".png")
        key = (image_path, frame.name)
        source_image = self._frame_surfaces.get(key)
        if source_image is None:
            # Sparrow/Starling (and Flixel) width/height are always the region
            # as stored on the sheet; a rotated frame is turned a quarter turn
            # when shown, so its displayed size is (height, width). Cropping a
            # swapped rect here grabbed neighbouring sprites / empty space and
            # shifted every hold-cover and splash frame.
            crop_w, crop_h = frame.width, frame.height
            crop_rect = pygame.Rect(frame.x, frame.y, crop_w, crop_h)
            sheet_rect = sheet.get_rect()
            if not sheet_rect.contains(crop_rect):
                # The atlas data disagrees with the PNG (bad export, resized
                # sheet, wrong XML). Clip instead of crashing, and report it
                # once per frame so the asset can be fixed.
                warned = self.__dict__.setdefault("_atlas_clip_warned", set())
                if key not in warned:
                    warned.add(key)
                    print(
                        "AssetRenderer: atlas frame outside sheet: {} '{}' "
                        "rect={} sheet={}".format(
                            image_path.name,
                            frame.name,
                            tuple(crop_rect),
                            sheet.get_size(),
                        ),
                        file=sys.stderr,
                    )
                crop_rect = crop_rect.clip(sheet_rect)
                if crop_rect.width <= 0 or crop_rect.height <= 0:
                    return False
            region = sheet.subsurface(crop_rect).copy()
            if frame.rotated:
                # If rotated frames come out sideways, try -90.
                region = pygame.transform.rotate(region, 90)
            box_w, box_h = frame.box_size
            if (
                (box_w, box_h) != region.get_size()
                or frame.frame_x
                or frame.frame_y
            ):
                # Starling trim: crop is drawn at (-frameX, -frameY) inside
                # the full frameWidth x frameHeight box.
                canvas = pygame.Surface((box_w, box_h), pygame.SRCALPHA)
                canvas.blit(region, (-frame.frame_x, -frame.frame_y))
                region = canvas
            source_image = region
            self._frame_surfaces[key] = source_image

        width = max(1, round(source_image.get_width() * scale))
        height = max(1, round(source_image.get_height() * scale))
        rendered_key = (image_path, frame.name, width, height, flip_x, smooth)
        crop_draw = False
        if not angle and not flip_x and rendered_key not in self._scaled_frame_surfaces:
            area = width * height
            if area > HUGE_SPRITE_PIXELS:
                crop_draw = True
            elif area > LARGE_SPRITE_PIXELS:
                # A size seen for the first time is probably a zoom tween step that will
                # never repeat: draw it cropped and uncached. A size requested again has
                # settled, so it gets cached normally.
                seen = self.__dict__.setdefault("_atlas_sizes_seen", set())
                if rendered_key not in seen:
                    if len(seen) > 4000:
                        seen.clear()
                    seen.add(rendered_key)
                    crop_draw = True
        if crop_draw:
            # Huge sprites (the 6x week 6 tree sheet is ~3000x3000): scaling the whole
            # frame per zoom step allocated ~37 MB each and filled the cache until the
            # game crawled / ran out of memory. Scale only the part that is on screen.
            cx0, cy0 = round(center[0]), round(center[1])
            if top_left:
                left, top = cx0, cy0
            elif bottom_center:
                left, top = cx0 - width // 2, cy0 - height
            else:
                left, top = cx0 - width // 2, cy0 - height // 2
            visible = screen.get_clip().clip(pygame.Rect(left, top, width, height))
            if visible.width <= 0 or visible.height <= 0:
                return True
            src_w, src_h = source_image.get_size()
            fx, fy = width / src_w, height / src_h
            sx0 = max(0, int((visible.x - left) / fx))
            sy0 = max(0, int((visible.y - top) / fy))
            sx1 = min(src_w, int(math.ceil((visible.right - left) / fx)))
            sy1 = min(src_h, int(math.ceil((visible.bottom - top) / fy)))
            if sx1 <= sx0 or sy1 <= sy0:
                return True
            part = source_image.subsurface(pygame.Rect(sx0, sy0, sx1 - sx0, sy1 - sy0))
            out_w = max(1, round((sx1 - sx0) * fx))
            out_h = max(1, round((sy1 - sy0) * fy))
            part = self._scale_surface(part, (out_w, out_h), smooth)
            screen.blit(part, (left + round(sx0 * fx), top + round(sy0 * fy)))
            return True
        image = self._scaled_frame_surfaces.get(rendered_key)
        if image is None:
            image = source_image
            if image.get_size() != (width, height):
                image = self._scale_surface(image, (width, height), smooth)
            if flip_x:
                image = pygame.transform.flip(image, True, False)
            _evict_oldest(self._scaled_frame_surfaces, 512, CACHE_SHARE_FRAMES)
            self._scaled_frame_surfaces[rendered_key] = image
        center = (round(center[0]), round(center[1]))
        destination = image.get_rect()
        if top_left:
            destination.topleft = center
        elif bottom_center:
            destination.midbottom = center
        else:
            destination.center = center
        if angle:
            # Flixel rotates about the frame-box centre.
            image = pygame.transform.rotate(image, -angle)
            destination = image.get_rect(center=destination.center)
        screen.blit(image, destination)
        self._last_blit_rect = destination.clip(screen.get_rect())
        return True

    # ------------------------------------------------------------------
    # Images, sustains, icons, fonts
    # ------------------------------------------------------------------

    def load_image(
        self, asset_path: str, library: str = "shared"
    ) -> pygame.Surface | None:
        path = self._resolve_path(asset_path, ".png", library)
        if path in self._images:
            return self._images[path]
        if path in self._missing_images:
            return None
        if not path.is_file():
            self._missing_images.add(path)
            return None
        image = pygame.image.load(str(path))
        if pygame.display.get_surface() is not None:
            image = image.convert_alpha()
        self._images[path] = image
        return image

    def scaled_image(
        self,
        asset_path: str,
        size: tuple[int, int],
        library: str = "shared",
        smooth: bool = True,
    ) -> pygame.Surface | None:
        image_path = self._resolve_path(asset_path, ".png", library)
        image = self.load_image(asset_path, library)
        if image is None:
            return None
        target_size = (max(1, int(size[0])), max(1, int(size[1])))
        cache_key = (image_path, target_size, smooth)
        scaled = self._scaled_images.get(cache_key)
        if scaled is None:
            scaled = self._scale_surface(image, target_size, smooth)
            self._scaled_images[cache_key] = scaled
        return scaled

    def draw_sustain_trail(
        self,
        screen: pygame.Surface,
        direction: int,
        center_x: int,
        start_y: float,
        end_y: float,
        scale: float,
        pixel: bool = False,
    ) -> bool:
        direction %= 4
        scale_key = round(max(scale, 0.01), 4)
        cache_key = (direction, scale_key, pixel)
        requested_key = cache_key
        frames = self._sustain_frames.get(cache_key)
        if frames is None:
            image = None
            if pixel:  # week 6 arrowEndsNew (same 8-cell layout as NOTE_hold_assets)
                image = self.load_image("week6:weeb/pixelUI/arrowEndsNew")
                if image is not None and image.get_width() % 8 != 0:
                    image = None
                pixel = image is not None
            if image is None:
                image = self.load_image("preload:NOTE_hold_assets")
            if image is None or image.get_width() < 8:
                return False
            cache_key = (direction, scale_key, pixel)
            cell_width = image.get_width() // 8
            cell_height = image.get_height()
            if cell_width <= 0 or cell_height <= 0:
                return False
            width = max(1, round(cell_width * scale_key))
            height = max(1, round(cell_height * scale_key))
            body = image.subsurface(
                pygame.Rect(direction * 2 * cell_width, 0, cell_width, cell_height)
            )
            cap = image.subsurface(
                pygame.Rect(
                    (direction * 2 + 1) * cell_width,
                    0,
                    cell_width,
                    cell_height,
                )
            )
            if body.get_size() != (width, height):
                body = self._scale_surface(body, (width, height), smooth=not pixel)
            cap_height = max(1, round(height * 0.4))
            cap = self._scale_surface(cap, (width, cap_height), smooth=not pixel)
            frames = (body, cap)
            self._sustain_frames[cache_key] = frames
            self._sustain_frames[requested_key] = frames  # alias when pixel art fell back
            cache_key = requested_key

        body, cap = frames
        raw_top = round(min(start_y, end_y))
        raw_bottom = round(max(start_y, end_y))
        total_height = raw_bottom - raw_top
        screen_h = screen.get_height()
        if total_height <= 0 or raw_top >= screen_h or raw_bottom <= 0:
            return True

        cap_height = min(cap.get_height(), total_height)
        body_end = raw_bottom - cap_height
        body_x = round(center_x - body.get_width() / 2)

        vis_top = max(0, raw_top)
        vis_body_end = min(screen_h, body_end)
        vis_body_h = vis_body_end - vis_top
        if vis_body_h > 0:
            strip = self._sustain_strips.get(cache_key)
            if strip is None or strip.get_height() < screen_h:
                strip_h = max(screen_h, 1024)
                strip = pygame.Surface((body.get_width(), strip_h), pygame.SRCALPHA)
                tile_h = body.get_height()
                for y in range(0, strip_h, tile_h):
                    strip.blit(body, (0, y))
                self._sustain_strips[cache_key] = strip
            screen.blit(strip, (body_x, vis_top), (0, 0, body.get_width(), vis_body_h))

        if body_end < screen_h and raw_bottom > 0:
            screen.blit(
                cap,
                (round(center_x - cap.get_width() / 2), body_end),
                (0, 0, cap.get_width(), cap_height),
            )
        return True

    def health_icon_data(self, character_id: str) -> dict:
        """Resolve HealthIconData from the character JSON, mirroring
        HealthIcon.configure() (HealthIcon.hx:189-224) and
        BaseCharacter.initHealthIcon() (which passes _data.healthIcon).

        Defaults mirror HealthIconData in CharacterData.hx:
        id -> the character's own id, scale 1.0, flipX false,
        isPixel false, shouldBop true, offsets [0, 0].
        """
        definition = self._load_character_definition(character_id) or {}
        data = definition.get("healthIcon")
        if not isinstance(data, dict):
            data = {}
        return {
            "id": data.get("id", character_id),
            "scale": data.get("scale", 1.0),
            "flipX": data.get("flipX", False),
            "isPixel": data.get("isPixel", False),
            "shouldBop": data.get("shouldBop", True),
            "offsets": self._vector2(data.get("offsets", [0.0, 0.0])),
        }

    def draw_health_icon(
        self,
        screen: pygame.Surface,
        character_id: str,
        position: tuple[int, int],
        state: str = "idle",
        scale: float | None = None,
        flip_x: bool | None = None,
    ) -> bool:
        """Draw a health icon, driven entirely by the character JSON.

        Mirrors HealthIcon.loadCharacter() (HealthIcon.hx:425-452):
        - icon image: icons/icon-<id> where <id> comes from the JSON's
          healthIcon.id (defaults to the character's own id).
        - new-spritesheet style: Sparrow XML with idle/winning/losing anims
          if icons/icon-<id>.xml exists; legacy 2-3 frame strip otherwise.
        - size: HEALTH_ICON_SIZE (150) on the larger dimension, or
          PIXEL_ICON_SIZE (32) base for isPixel icons, scaled by the
          JSON's healthIcon.scale (data.scale).
        - flipX from the JSON (data.flipX) unless explicitly overridden.
        - iconOffset from the JSON applied after sizing (updateHitbox,
          HealthIcon.hx:260-264).
        """
        icon_data = self.health_icon_data(character_id)
        icon_id = icon_data["id"]
        image = self.load_image("preload:icons/icon-{}".format(icon_id))
        if image is None:
            # Fallback to the placeholder face, mirroring loadCharacter().
            image = self.load_image("preload:icons/icon-face")
            if image is None:
                return False
            icon_id = "face"

        icon_asset = "preload:icons/icon-{}".format(icon_id)
        xml_cache = self.__dict__.setdefault("_icon_xml_exists", {})
        if icon_id not in xml_cache:
            xml_path = self._resolve_path(
                "icons/icon-{}".format(icon_id), ".xml", "preload"
            )
            xml_cache[icon_id] = xml_path.is_file()
        use_sparrow = xml_cache[icon_id]

        if use_sparrow:
            # Modern style: named animations from the XML.
            prefix_by_state = {
                "idle": "idle",
                "winning": "winning",
                "losing": "losing",
            }
            prefix = prefix_by_state.get(state, "idle")
            atlas = self._load_atlas(icon_asset)
            frame = None
            icon_base_size = 0
            if atlas is not None:
                sheet, frames = atlas
                frame_names = sorted(
                    name for name in frames if name.lower().startswith(prefix.lower())
                )
                if frame_names:
                    atlas_frame = frames[frame_names[0]]
                    frame = sheet.subsurface(
                        pygame.Rect(
                            atlas_frame.x,
                            atlas_frame.y,
                            atlas_frame.width,
                            atlas_frame.height,
                        )
                    ).copy()
                    icon_base_size = max(atlas_frame.width, atlas_frame.height)
            if frame is None:
                return False
        else:
            # Legacy style: fixed-size frames (HealthIcon.hx:446).
            base_size = 32 if icon_data["isPixel"] else 150
            frame_size = (
                min(base_size, image.get_width())
                if image.get_width() <= base_size * 2
                else base_size
            )
            if image.get_height() <= 64:
                frame_size = 32
            elif image.get_height() <= 160:
                frame_size = 150
            frame_count = max(1, image.get_width() // frame_size)
            frame_index = 0
            if state == "losing" and frame_count >= 2:
                frame_index = 1
            elif state == "winning" and frame_count >= 3:
                frame_index = 2
            frame = image.subsurface(
                pygame.Rect(
                    frame_index * frame_size,
                    0,
                    frame_size,
                    min(frame_size, image.get_height()),
                )
            )
            icon_base_size = frame_size

        # snapToTargetSize(): scale HEALTH_ICON_SIZE by data.scale on the
        # larger dimension, preserving aspect ratio (HealthIcon.hx:244-256).
        target_scale = icon_data["scale"] if scale is None else scale
        if icon_data["isPixel"]:
            icon_base_size = 150  # pixel icons (32px art) are drawn as big as normal ones
        base_dimension = icon_base_size * target_scale
        if use_sparrow:
            larger = max(frame.get_width(), frame.get_height())
            ratio = base_dimension / max(1, larger)
            size = (
                max(1, round(frame.get_width() * ratio)),
                max(1, round(frame.get_height() * ratio)),
            )
        else:
            # Legacy icons are square: HEALTH_ICON_SIZE * scale.
            size = (max(1, round(base_dimension)),) * 2
        if frame.get_size() != size:
            frame = self._scale_surface(
                frame, size, smooth=not icon_data["isPixel"]
            )

        should_flip = (
            icon_data["flipX"] if flip_x is None else flip_x
        )
        if should_flip:
            frame = pygame.transform.flip(frame, True, False)

        # updateHitbox() (HealthIcon.hx:260-264): apply iconOffset after sizing.
        offsets = icon_data["offsets"]
        screen.blit(
            frame,
            (round(position[0] + offsets[0]), round(position[1] + offsets[1])),
        )
        return True

    def font(self, size: int) -> pygame.font.Font:
        font = self._fonts.get(size)
        if font is None:
            path = self.asset_root / "fonts" / "vcr.ttf"
            font = (
                pygame.font.Font(str(path), size)
                if path.is_file()
                else pygame.font.Font(None, size)
            )
            font = self._fonts[size] = _CachedFont(font)
        return font

    # ------------------------------------------------------------------
    # Atlas loading
    # ------------------------------------------------------------------

    def _load_atlas(
        self, atlas_path: str
    ) -> tuple[pygame.Surface, dict[str, AtlasFrame]] | None:
        by_name = self.__dict__.setdefault("_atlases_by_name", {})
        if atlas_path in by_name:
            return by_name[atlas_path]
        image_path = self._resolve_path(atlas_path, ".png")
        cached = self._atlases.get(image_path)
        if cached is not None or image_path in self._atlases:
            by_name[atlas_path] = cached
            return cached

        xml_path = self._resolve_path(atlas_path, ".xml")  # a mod's .xml wins, like its .png
        if not xml_path.is_file():
            xml_path = image_path.with_suffix(".xml")
        json_sheet = None
        if not image_path.is_file() or not xml_path.is_file():
            # A Sparrow .xml or a TexturePacker-style .json anywhere in the mods, found by content.
            from funkin.modding.PolymodHandler import PolymodHandler
            hit = PolymodHandler.find_sheet_atlas(atlas_path, bases=[self.asset_root / "shared", self.asset_root / "preload"])
            if hit is not None and hit.kind == "sparrow":
                image_path, xml_path = Path(hit.image), Path(hit.data)
            elif hit is not None:
                image_path, json_sheet = Path(hit.image), Path(hit.data)
        if json_sheet is not None:
            res = self._load_json_atlas(image_path, json_sheet)
            by_name[atlas_path] = res
            return res
        if not image_path.is_file() or not xml_path.is_file():
            self._atlases[image_path] = None
            by_name[atlas_path] = None
            return None

        try:
            root = ET.parse(xml_path).getroot()
            sheet = pygame.image.load(str(image_path))
        except (ET.ParseError, OSError, pygame.error) as error:
            print("[AssetRenderer] bad atlas {}: {!r}".format(xml_path, error))
            self._atlases[image_path] = None
            by_name[atlas_path] = None
            return None
        if pygame.display.get_surface() is not None:
            sheet = sheet.convert_alpha()
        frames = {}
        for element in root.iter("SubTexture"):
            name = element.get("name")
            if not name:
                continue
            frames[name] = AtlasFrame(
                name=name,
                x=int(float(element.get("x", "0"))),
                y=int(float(element.get("y", "0"))),
                width=int(float(element.get("width", "0"))),
                height=int(float(element.get("height", "0"))),
                rotated=element.get("rotated", "false").lower() == "true",
                frame_x=int(float(element.get("frameX", "0"))),
                frame_y=int(float(element.get("frameY", "0"))),
                frame_width=int(float(element.get("frameWidth", "0"))),
                frame_height=int(float(element.get("frameHeight", "0"))),
            )

        atlas = (sheet, frames)
        self._atlases[image_path] = atlas
        return atlas

    def _load_json_atlas(self, image_path: Path, json_path: Path):
        """TexturePacker / Aseprite JSON frames, as the same AtlasFrame table a Sparrow .xml gives."""
        from funkin.modding.AssetScanner import load_json_sheet_frames
        try:
            data = json.loads(json_path.read_text(encoding="utf-8-sig"))
            sheet = pygame.image.load(str(image_path))
        except (OSError, ValueError, pygame.error) as error:
            print("[AssetRenderer] bad json atlas {}: {!r}".format(json_path, error))
            self._atlases[image_path] = None
            return None
        if pygame.display.get_surface() is not None:
            sheet = sheet.convert_alpha()
        frames = {
            f["name"]: AtlasFrame(name=f["name"], x=f["x"], y=f["y"], width=f["w"], height=f["h"],
                                  rotated=f["rotated"], frame_x=f["fx"], frame_y=f["fy"],
                                  frame_width=f["fw"], frame_height=f["fh"])
            for f in load_json_sheet_frames(data)
        }
        self._atlases[image_path] = (sheet, frames)
        return self._atlases[image_path]

    def add_script_prop(self, stage_id: str, prop: dict) -> None:
        """Add (or replace) a script-only stage prop at run time, e.g. an atlas cutscene sprite."""
        if self._load_stage_data(stage_id) is None:
            return
        prop = dict(prop)
        for key, default in (("position", [0.0, 0.0]), ("scale", [1.0, 1.0]), ("scroll", [1.0, 1.0])):
            prop.setdefault(key, list(default))
        props = [p for p in self._stage_props.get(stage_id, ()) if p.get("name") != prop.get("name")]
        props.append(prop)
        self._stage_props[stage_id] = tuple(sorted(props, key=lambda v: float(v.get("zIndex", 0) or 0)))

    def remove_script_prop(self, stage_id: str, name: str) -> None:
        self.prop_state.pop(name, None)
        self._stage_props[stage_id] = tuple(p for p in self._stage_props.get(stage_id, ()) if p.get("name") != name)

    def _load_packer_atlas(
        self, atlas_path: str
    ) -> tuple[pygame.Surface, dict[str, AtlasFrame]] | None:
        image_path = self._resolve_path(atlas_path, ".png")
        if image_path in self._packer_atlases:
            return self._packer_atlases[image_path]

        text_path = self._resolve_path(atlas_path, ".txt")  # a mod's .txt wins, like its .png
        if not text_path.is_file():
            text_path = image_path.with_suffix(".txt")
        if not image_path.is_file() or not text_path.is_file():
            self._packer_atlases[image_path] = None
            return None

        sheet = self._images.get(image_path)
        if sheet is None:
            sheet = pygame.image.load(str(image_path))
            if pygame.display.get_surface() is not None:
                sheet = sheet.convert_alpha()
            self._images[image_path] = sheet
        frames = {}
        for line in text_path.read_text(encoding="utf-8-sig").splitlines():
            match = PACKER_FRAME.match(line.strip())
            if match is None:
                continue
            name, x, y, width, height = match.groups()
            frames[name] = AtlasFrame(
                name,
                int(x),
                int(y),
                int(width),
                int(height),
            )

        atlas = (sheet, frames)
        self._packer_atlases[image_path] = atlas
        return atlas

    def _load_character_definition(self, character_id: str) -> dict | None:
        if character_id in self._character_definitions:
            return self._character_definitions[character_id]
        from funkin.modding.PolymodHandler import PolymodHandler
        definition_path = (
            self.asset_root
            / "preload"
            / "data"
            / "characters"
            / "{}.json".format(character_id)
        )
        mod_file = PolymodHandler.override_for(definition_path)  # a mod's data/characters wins
        if mod_file:
            definition_path = Path(mod_file)
        if not definition_path.is_file():
            self._character_definitions[character_id] = None
            return None
        try:
            definition = json.loads(definition_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as error:
            print("[AssetRenderer] bad character data {}: {!r}".format(definition_path, error))
            self._character_definitions[character_id] = None
            return None
        self._character_definitions[character_id] = definition
        return definition

    @staticmethod
    def _find_character_animation(
        definition: dict, animation_name: str
    ) -> dict | None:
        animations = definition.get("animations", [])
        animation = next(
            (item for item in animations if item.get("name") == animation_name),
            None,
        )
        if animation is None and animation_name.endswith("-hold"):
            animation = next(
                (
                    item
                    for item in animations
                    if item.get("name") == animation_name[:-5]
                ),
                None,
            )
        if animation is None and animation_name == "idle":
            starting_animation = definition.get("startingAnimation")
            animation = next(
                (
                    item
                    for item in animations
                    if item.get("name") == starting_animation
                ),
                None,
            )
        return animation

    def _load_animate_character(
        self, character_id: str
    ) -> tuple[dict, dict, dict, dict] | None:
        if character_id in self._animate_characters:
            return self._animate_characters[character_id]

        definition = self._load_character_definition(character_id)
        if definition is None:
            return None
        asset_path = definition.get("assetPath")
        if not asset_path:
            return None
        assets = self._load_animate_asset(asset_path)
        if assets is None:
            return None
        animation_data, symbols, sprites = assets

        loaded = (definition, animation_data, symbols, sprites)
        self._animate_characters[character_id] = loaded
        return loaded

    def _load_animate_asset(
        self, asset_path: str
    ) -> tuple[dict, dict, dict] | None:
        if asset_path in self._animate_assets:
            return self._animate_assets[asset_path]
        library, _, relative_path = asset_path.partition(":")
        if not relative_path:
            library, relative_path = "shared", library
        relative = Path(relative_path)
        if relative.parts and relative.parts[0] == "images":
            relative = Path(*relative.parts[1:])
        atlas_dir = self.asset_root / library / "images" / relative
        from funkin.modding.PolymodHandler import PolymodHandler
        mod_anim = PolymodHandler.override_for(atlas_dir / "Animation.json")
        if mod_anim:  # the whole atlas folder (Animation.json + spritemaps) comes from the mod
            atlas_dir = Path(mod_anim).parent
        animation_path = atlas_dir / "Animation.json"
        # Every Animate atlas is found by content (AssetScanner): the Animation json and the spritemap
        # json/png pairs may be named anything, and several atlases may share one folder.
        rel_key = relative.as_posix()
        found = PolymodHandler.asset_index().find_animate(rel_key, strict=True)
        if found is None and not animation_path.is_file():
            found = PolymodHandler.find_animate_atlas(rel_key, bases=[self.asset_root / library])
        map_pairs = None
        if found is not None:
            animation_path = Path(found.animation)
            map_pairs = [(Path(j), Path(p)) for j, p in found.spritemaps]
        if not animation_path.is_file():
            self._animate_assets[asset_path] = None
            return None
        try:
            animation_data = json.loads(animation_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as error:
            print("[AssetRenderer] bad Animation.json {}: {!r}".format(animation_path, error))
            self._animate_assets[asset_path] = None
            return None
        if "ANIMATION" in animation_data:  # long-key Adobe Animate export (abot, ...)
            animation_data = self._animate_long_to_short(animation_data)
        self._m3d_to_mx(animation_data)
        symbols = {
            symbol["SN"]: symbol
            for symbol in animation_data.get("SD", {}).get("S", [])
            if "SN" in symbol
        }

        sprites: dict[str, AnimateSprite] = {}
        if map_pairs is None:
            map_pairs = [(m, m.with_suffix(".png")) for m in atlas_dir.glob("spritemap*.json")]
        for map_path, image_path in map_pairs:
            try:
                map_data = json.loads(map_path.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                continue
            if not image_path.is_file():
                continue
            sheet = self._images.get(image_path)
            if sheet is None:
                sheet = pygame.image.load(str(image_path))
                if pygame.display.get_surface() is not None:
                    sheet = sheet.convert_alpha()
                self._images[image_path] = sheet
            for entry in map_data.get("ATLAS", {}).get("SPRITES", []):
                sprite = entry.get("SPRITE", {})
                name = str(sprite.get("name", ""))
                if not name:
                    continue
                rect = pygame.Rect(
                    int(sprite.get("x", 0)),
                    int(sprite.get("y", 0)),
                    int(sprite.get("w", 0)),
                    int(sprite.get("h", 0)),
                )
                sprites[name] = AnimateSprite(
                    sheet, rect, bool(sprite.get("rotated", False))
                )

        loaded = (animation_data, symbols, sprites)
        self._animate_assets[asset_path] = loaded
        return loaded

    def _frame_parts(
        self,
        animation_data: dict,
        symbols: dict,
        sprites: dict,
        timeline_frame: int,
        scale: float,
        smooth: bool = True,
    ) -> list[tuple[pygame.Surface, float, float]]:
        self._compose_smooth = smooth
        parts: list[tuple[pygame.Surface, float, float]] = []
        base = (scale, 0.0, 0.0, scale, 0.0, 0.0)
        self._collect_layers(animation_data["AN"]["TL"]["L"], timeline_frame, base, symbols, sprites, parts, set())
        return parts

    def _animate_frame_bounds(
        self,
        animation_data: dict,
        symbols: dict,
        sprites: dict,
        timeline_frame: int,
    ) -> IdleBounds | None:
        """Exact (left, top, width, height) in timeline space at scale 1."""
        parts = self._frame_parts(
            animation_data, symbols, sprites, timeline_frame, 1.0
        )
        if not parts:
            return None
        left = min(x for _, x, _ in parts)
        top = min(y for _, _, y in parts)
        right = max(x + image.get_width() for image, x, _ in parts)
        bottom = max(y + image.get_height() for image, _, y in parts)
        return (left, top, right - left, bottom - top)

    def _compose_animate_frame(
        self,
        animation_data: dict,
        symbols: dict,
        sprites: dict,
        timeline_frame: int,
        scale: float = 1.0,
        smooth: bool = True,
    ) -> tuple[pygame.Surface, int, int] | None:
        """Compose one timeline frame directly at screen scale.

        Returns (surface, left, top); left/top are integer pixels relative to
        the timeline origin at that scale. Each part is scaled by its own
        matrix * scale and rounded once, so there is no second rescale of an
        already-rounded composite (the main source of shimmer).
        """
        parts = self._frame_parts(
            animation_data, symbols, sprites, timeline_frame, scale, smooth
        )
        if not parts:
            return None
        placed = [(image, round(x), round(y)) for image, x, y in parts]
        left = min(x for _, x, _ in placed)
        top = min(y for _, _, y in placed)
        right = max(x + image.get_width() for image, x, _ in placed)
        bottom = max(y + image.get_height() for image, _, y in placed)
        composed = pygame.Surface(
            (max(1, right - left), max(1, bottom - top)), pygame.SRCALPHA
        )
        for image, x, y in placed:
            composed.blit(image, (x - left, y - top))
        return composed, left, top

    def _collect_animate_parts(
        self,
        events: list[dict],
        frame_offset: int,
        parent_matrix: tuple[float, float, float, float, float, float],
        symbols: dict,
        sprites: dict,
        parts: list[tuple[pygame.Surface, float, float]],
        ancestors: set[str],
    ) -> None:
        for event in events:
            symbol_instance = event.get("SI")
            if symbol_instance is not None:
                name = symbol_instance.get("SN", "")
                symbol = symbols.get(name)
                if symbol is None or name in ancestors:
                    continue
                child_matrix = self._multiply_animate_matrices(
                    parent_matrix, symbol_instance.get("MX", [1, 0, 0, 1, 0, 0])
                )
                first_frame = int(symbol_instance.get("FF", 0))
                loop_mode = symbol_instance.get("LP", "LP")
                duration = self._symbol_duration(symbol)
                if loop_mode == "SF":
                    # Single frame: show FF forever, never advance.
                    child_frame = first_frame
                    if duration:
                        child_frame = min(child_frame, duration - 1)
                else:
                    child_frame = first_frame + frame_offset
                    if duration:
                        if loop_mode == "LP":
                            child_frame %= duration
                        else:  # "PO": play once, hold the last frame
                            child_frame = min(child_frame, duration - 1)
                outer_fx = self._cfx
                self._cfx = self._compose_fx(outer_fx, self._fx_of(symbol_instance))
                try:
                    self._collect_symbol_parts(
                        symbol,
                        child_frame,
                        child_matrix,
                        symbols,
                        sprites,
                        parts,
                        ancestors | {name},
                    )
                finally:
                    self._cfx = outer_fx
                continue

            atlas_instance = event.get("ASI")
            if atlas_instance is None:
                continue
            sprite = sprites.get(str(atlas_instance.get("N", "")))
            if sprite is None or sprite.rect.width <= 0 or sprite.rect.height <= 0:
                continue
            a, b, c, d, tx, ty = self._multiply_animate_matrices(
                parent_matrix, atlas_instance.get("MX", [1, 0, 0, 1, 0, 0])
            )
            fx = self._compose_fx(self._cfx, self._fx_of(atlas_instance))
            if fx is not None and fx[3] <= 0.0 and fx[7] <= 0.0:
                continue  # fully transparent
            # Scaling/rotating is the expensive step, and most parts keep the
            # same shape from frame to frame and only move: cache by shape.
            cache = self.__dict__.setdefault("_part_cache", {})
            key = (
                sprite.image, tuple(sprite.rect), sprite.rotated,
                round(a, 3), round(b, 3), round(c, 3), round(d, 3),
                self._compose_smooth,
            )
            if key not in cache:
                image = sprite.image.subsurface(sprite.rect).copy()
                if sprite.rotated:
                    image = pygame.transform.rotate(image, 90)
                _evict_oldest(cache, 1500)
                cache[key] = self._transform_part(
                    image, (a, b, c, d, 0.0, 0.0), self._compose_smooth
                )
                if cache[key] is not None and self._compose_smooth:
                    # Smoothed (non-pixel) parts only: blend the soft edges so
                    # neighbouring parts overlap instead of leaving seam lines.
                    self._bleed_part_edges(cache[key][0])
            if cache[key] is not None:
                image, left, top = cache[key]
                if fx is not None and fx != (1.0, 1.0, 1.0, 1.0, 0.0, 0.0, 0.0, 0.0):
                    image = self._apply_fx(image, key, fx)
                parts.append((image, left + tx, top + ty))

    @staticmethod
    def _bleed_part_edges(image: pygame.Surface) -> None:
        """Firm up semi-transparent edge pixels that touch solid pixels.

        Two anti-aliased edges that meet each at ~50% alpha composite to ~75%,
        which shows up as a thin line. Doubling the alpha of those edge pixels
        (only next to opaque ones, so glows/soft shadows are untouched) makes
        adjoining parts overlap cleanly. Pixel-art (week 6) is never smoothed,
        so it never comes through here.
        """
        if image.get_bitsize() != 32:
            return
        try:
            import numpy as np

            alpha = pygame.surfarray.pixels_alpha(image)
        except Exception:
            return
        opaque = alpha >= 250
        near = np.zeros_like(opaque)
        near[1:] |= opaque[:-1]
        near[:-1] |= opaque[1:]
        near[:, 1:] |= opaque[:, :-1]
        near[:, :-1] |= opaque[:, 1:]
        edge = (alpha > 0) & (alpha < 250) & near
        alpha[edge] = np.minimum(255, alpha[edge].astype(np.uint16) * 2).astype(np.uint8)
        del alpha

    @staticmethod
    def _transform_part(
        image: pygame.Surface,
        matrix: tuple[float, float, float, float, float, float],
        smooth: bool,
    ) -> tuple[pygame.Surface, float, float] | None:
        """Apply an Animate matrix (x' = a*x + c*y + tx, y' = b*x + d*y + ty).

        Handles mirroring (negative determinant), skew and rotation. The old
        hypot/atan2 version turned a horizontal mirror into a 180 degree
        rotation (upside-down parts) and dropped skew entirely, which broke
        every flipped character such as tankman.

        Decomposition: M = R(theta) * [[sx, kx], [0, ky]] * diag(+-1, 1)
        applied as flip -> scale -> horizontal shear -> rotate.
        Returns (surface, left, top) with the sprite's centre kept on the
        matrix-transformed centre.
        """
        a, b, c, d, tx, ty = matrix
        src_w, src_h = image.get_size()
        center_x = a * src_w / 2 + c * src_h / 2 + tx
        center_y = b * src_w / 2 + d * src_h / 2 + ty
        det = a * d - b * c
        if abs(det) < 1e-9:
            return None
        if det < 0:
            image = pygame.transform.flip(image, True, False)
            a, b = -a, -b
            det = -det
        sx = math.hypot(a, b)
        cos_t, sin_t = a / sx, b / sx
        kx = cos_t * c + sin_t * d
        ky = det / sx
        shear = kx / ky
        # pygame rotates counter-clockwise; Animate's y-down angle is clockwise.
        angle = -math.degrees(math.atan2(b, a))
        can_smooth = smooth and image.get_bitsize() in (24, 32)

        width = max(1, round(src_w * sx))
        height = max(1, round(src_h * ky))
        has_shear = abs(shear) * height > 0.75
        has_angle = abs(angle) > 0.01
        uniform = abs(sx - ky) <= 0.002 * max(sx, ky)
        quarter_turn = abs(((angle + 45.0) % 90.0) - 45.0) < 0.01

        if not has_shear and has_angle and uniform and can_smooth and not quarter_turn:
            # Single smoothed pass: scale + rotate together.
            out = pygame.transform.rotozoom(image, angle, sx)
        else:
            if (width, height) != (src_w, src_h):
                out = (
                    pygame.transform.smoothscale(image, (width, height))
                    if can_smooth
                    else pygame.transform.scale(image, (width, height))
                )
            else:
                out = image
            if has_shear:
                extra = int(math.ceil(abs(shear) * height / 2)) + 1
                sheared = pygame.Surface((width + 2 * extra, height), pygame.SRCALPHA)
                for row in range(height):
                    dx = round(shear * (row + 0.5 - height / 2))
                    sheared.blit(out, (extra + dx, row), pygame.Rect(0, row, width, 1))
                out = sheared
            if has_angle:
                if quarter_turn or not can_smooth:
                    out = pygame.transform.rotate(out, angle)
                else:
                    out = pygame.transform.rotozoom(out, angle, 1.0)
        return (
            out,
            center_x - out.get_width() / 2,
            center_y - out.get_height() / 2,
        )

    def _collect_symbol_parts(
        self,
        symbol: dict,
        frame_index: int,
        parent_matrix: tuple[float, float, float, float, float, float],
        symbols: dict,
        sprites: dict,
        parts: list[tuple[pygame.Surface, float, float]],
        ancestors: set[str],
    ) -> None:
        duration = self._symbol_duration(symbol)
        if duration:
            frame_index %= duration
        self._collect_layers(symbol.get("TL", {}).get("L", []), frame_index, parent_matrix, symbols, sprites,
                             parts, ancestors)

    def _collect_layers(self, layers, frame_index, matrix, symbols, sprites, parts, ancestors) -> None:
        """Bottom layer first. A mask layer (LT "Clp") is never drawn; the layers that name it (Clpb) are clipped to it."""
        masks = {layer.get("LN"): layer for layer in layers if layer.get("LT") == "Clp"}
        for layer in reversed(layers):
            if layer.get("LT") == "Clp":
                continue
            frame = self._active_animate_frame(layer, frame_index)
            if frame is None:
                continue
            mask = masks.get(layer.get("Clpb"))
            target = [] if mask is not None else parts
            events = frame.get("E", [])
            hits = []
            for item in getattr(self, "_attached", ()):
                keyword = item[0].lower()
                named = [e for e in events if keyword in str(
                    (e.get("SI") or e.get("ASI") or {}).get("SN", "")).lower()]
                if keyword in str(layer.get("LN", "")).lower():
                    events = []          # the whole layer is the placeholder art
                elif named:
                    events = [e for e in events if e not in named]
                elif keyword not in str(frame.get("N", "")).lower():
                    continue
                hits.append(item)
            self._collect_animate_parts(events, frame_index - int(frame.get("I", 0)), matrix, symbols,
                                        sprites, target, ancestors)
            for hit in hits:
                self._collect_attached(hit, matrix, target)
            if mask is not None and target:
                mask_parts: list = []
                mask_frame = self._active_animate_frame(mask, frame_index)
                if mask_frame is not None:
                    self._collect_animate_parts(mask_frame.get("E", []), frame_index - int(mask_frame.get("I", 0)),
                                                matrix, symbols, sprites, mask_parts, ancestors)
                parts.extend(self._clip_parts(target, mask_parts))

    def _character_attachments(self, character_id: str) -> list:
        """[(keyword, animation_data, symbols, sprites, apply_stage_matrix, key)]."""
        from funkin.modding.PolymodHandler import PolymodHandler
        from funkin.modding.hscript.SpriteScript import character_attachments
        out = []
        for keyword, spec in character_attachments(PolymodHandler.asset_index(), character_id):
            asset = f"{spec.library}:{spec.asset_path}"
            loaded = self._load_animate_asset(asset)
            if loaded is not None:
                out.append((keyword, *loaded, spec.applyStageMatrix, "asset:" + asset))
        return out

    def _collect_attached(self, item, matrix, parts) -> None:
        _, data, symbols, sprites, stage_matrix, key, frame = item
        if not stage_matrix:
            # flixel-animate then puts the atlas's top-left (not its timeline origin) at x/y
            saved, self._attached = self._attached, []
            top_left = self._animate_union_topleft(key, data, symbols, sprites)
            self._attached = saved
            if top_left is not None:
                matrix = self._multiply_animate_matrices(matrix, [1, 0, 0, 1, -top_left[0], -top_left[1]])
        saved, self._attached = self._attached, []
        try:
            self._collect_layers(data["AN"]["TL"]["L"], frame, matrix, symbols, sprites, parts, set())
        finally:
            self._attached = saved

    @staticmethod
    def _clip_parts(parts: list, mask_parts: list) -> list:
        """Parts drawn only where the mask layer has pixels."""
        if not mask_parts:
            return []  # nothing under the mask: nothing shows
        boxes = [(x, y, x + im.get_width(), y + im.get_height()) for im, x, y in parts]
        left, top = int(min(b[0] for b in boxes)), int(min(b[1] for b in boxes))
        right, bottom = int(max(b[2] for b in boxes)) + 1, int(max(b[3] for b in boxes)) + 1
        size = (max(1, right - left), max(1, bottom - top))
        canvas = pygame.Surface(size, pygame.SRCALPHA)
        for im, x, y in parts:
            canvas.blit(im, (round(x) - left, round(y) - top))
        cover = pygame.Surface(size, pygame.SRCALPHA)
        for im, x, y in mask_parts:
            cover.blit(im, (round(x) - left, round(y) - top))
        cover.fill((255, 255, 255, 255), special_flags=pygame.BLEND_RGB_MAX)  # keep only the mask's alpha
        canvas.blit(cover, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
        return [(canvas, float(left), float(top))]

    # Animate colour effects (instance "C": T tint, AD advanced, CA alpha, CBRT brightness), inherited by children.
    _cfx = None

    @staticmethod
    def _fx_of(instance: dict):
        c = instance.get("C")
        if not isinstance(c, dict):
            return None
        mode = c.get("M")
        if mode == "T":
            hexa = str(c.get("TC", "#000000")).lstrip("#").ljust(6, "0")
            r, g, b = (int(hexa[i:i + 2], 16) for i in (0, 2, 4))
            t = float(c.get("TM", 1.0))
            return (1 - t, 1 - t, 1 - t, 1.0, r * t, g * t, b * t, 0.0)
        if mode == "AD":
            f = lambda k, d: float(c.get(k, d))  # noqa: E731
            return (f("RM", 1), f("GM", 1), f("BM", 1), f("AM", 1), f("RO", 0), f("GO", 0), f("BO", 0), f("AO", 0))
        if mode == "CA":
            return (1.0, 1.0, 1.0, float(c.get("AM", 1.0)), 0.0, 0.0, 0.0, 0.0)
        if mode == "CBRT":
            b = float(c.get("BRT", 0.0))
            o = 255.0 * b if b > 0 else 0.0
            return (1 - abs(b), 1 - abs(b), 1 - abs(b), 1.0, o, o, o, 0.0)
        return None

    @staticmethod
    def _compose_fx(parent, child):
        if child is None:
            return parent
        if parent is None:
            return child
        return tuple(parent[i] * child[i] for i in range(4)) + tuple(
            parent[i] * child[4 + i] + parent[4 + i] for i in range(4))

    def _apply_fx(self, image: pygame.Surface, key, fx) -> pygame.Surface:
        cache = self.__dict__.setdefault("_fx_cache", {})
        k = (key, tuple(round(v, 3) for v in fx))
        out = cache.get(k)
        if out is None:
            import numpy as np
            out = image.copy()
            rgb, alpha = pygame.surfarray.pixels3d(out), pygame.surfarray.pixels_alpha(out)
            rgb[:] = np.clip(rgb.astype(np.float32) * np.array(fx[:3], np.float32) + np.array(fx[4:7], np.float32),
                             0, 255).astype(np.uint8)
            alpha[:] = np.clip(alpha.astype(np.float32) * fx[3] + fx[7], 0, 255).astype(np.uint8)
            del rgb, alpha
            _evict_oldest(cache, 1500)
            cache[k] = out
        return out

    @staticmethod
    def _active_animate_frame(layer: dict, frame_index: int) -> dict | None:
        index = layer.get("_index")
        if index is None:  # built once per layer; some have 1700+ keyframes
            frames = sorted(layer.get("FR", []), key=lambda f: int(f.get("I", 0)))
            index = layer["_index"] = ([int(f.get("I", 0)) for f in frames], frames)
        position = bisect.bisect_right(index[0], frame_index)
        return index[1][position - 1] if position else None

    @staticmethod
    def _symbol_duration(symbol: dict) -> int:
        duration = symbol.get("_duration")
        if duration is not None:
            return duration
        duration = symbol["_duration"] = max(
            (
                int(frame.get("I", 0)) + int(frame.get("DU", 1))
                for layer in symbol.get("TL", {}).get("L", [])
                for frame in layer.get("FR", [])
            ),
            default=0,
        )
        return duration

    @staticmethod
    def _multiply_animate_matrices(
        parent: tuple[float, float, float, float, float, float],
        child: list[float],
    ) -> tuple[float, float, float, float, float, float]:
        pa, pb, pc, pd, px, py = parent
        ca, cb, cc, cd, cx, cy = (float(value) for value in child)
        return (
            pa * ca + pc * cb,
            pb * ca + pd * cb,
            pa * cc + pc * cd,
            pb * cc + pd * cd,
            pa * cx + pc * cy + px,
            pb * cx + pd * cy + py,
        )

    # ------------------------------------------------------------------
    # Stage data / helpers
    # ------------------------------------------------------------------

    def _load_stage_data(self, stage_id: str) -> dict | None:
        if stage_id in self._stage_data:
            return self._stage_data[stage_id]
        stage_file = self._find_stage_file(stage_id)
        if stage_file is None:
            self._stage_data[stage_id] = None
            return None
        try:
            stage = json.loads(stage_file.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            self._stage_data[stage_id] = None
            return None
        if not isinstance(stage, dict):
            self._stage_data[stage_id] = None
            return None
        # A mod's stage .hxc (run through the HScript interpreter) may move characters/props
        # and add sprites; its results are written straight into this stage dict.
        from funkin.modding.hscript.StageScript import apply_stage_script
        apply_stage_script(self, stage_id, stage)
        self._normalize_atlas_props(stage)
        props = [p for p in stage.get("props", []) if isinstance(p, dict)]
        props += [dict(p) for p in self.STAGE_SCRIPT_PROPS.get(stage_id, ())]
        props += [dict(p) for p in self.STAGE_SCRIPT_PROPS_EXTRA.get(stage_id, ())]
        for prop in props:
            # One malformed vector must not abort the whole stage.
            for key, default in (
                ("position", [0.0, 0.0]),
                ("scale", [1.0, 1.0]),
                ("scroll", [0.0, 0.0]),
            ):
                try:
                    self._vector2(prop.get(key, default))
                except (ValueError, TypeError):
                    prop[key] = list(default)
        self._stage_data[stage_id] = stage
        self._stage_props[stage_id] = tuple(
            sorted(props, key=lambda value: float(value.get("zIndex", 0) or 0))
        )
        return stage

    @staticmethod
    def _prop_blend(prop: dict):
        mode = str(prop.get("blend") or "").lower()
        return "add" if mode in ("add", "additive") else "mult" if mode in ("multiply", "mult") else None

    def _normalize_atlas_props(self, stage: dict) -> None:
        """A prop whose assetPath is an Adobe Animate atlas (found by AssetScanner) is drawn as one, whatever
        animType the stage JSON gives (it defaults to sparrow), and an atlas prop with no `animations` gets
        one per timeline label, so startingAnimation / scripts can play them (cutscene/lightFocus "static")."""
        from funkin.modding.PolymodHandler import PolymodHandler
        index = PolymodHandler.asset_index()
        for prop in stage.get("props", []):
            path = prop.get("assetPath") if isinstance(prop, dict) else None
            if not isinstance(path, str) or not path or path.startswith("#"):
                continue
            found = index.find_animate(path, strict=True)
            if found is None:
                continue
            if prop.get("animType") in (None, "sparrow", "packer") and index.find_sheet(path, strict=True) is not None:
                continue  # the same path also has a Sparrow sheet: keep what the stage asked for
            prop["animType"] = "animateatlas"
            if not prop.get("animations"):
                start = prop.get("startingAnimation")
                labels = sorted(found.labels, key=lambda name: found.labels[name][0])
                prop["animations"] = [
                    {"name": label, "prefix": label, "frameRate": found.fps, "looped": label == start,
                     "offsets": [0, 0]}
                    for label in labels
                ] or [{"name": start or "main", "prefix": "@timeline", "frameRate": found.fps,
                       "looped": True, "offsets": [0, 0]}]

    # ------------------------------------------------------------------
    # Script-driven prop motion
    # ------------------------------------------------------------------
    # Stage JSON has no motion data: the game's stage scripts move these
    # props. These defaults reproduce the Week 7 behaviour (reconstructed
    # from the original Week 7 source, not the current .hxc script), keyed by
    # prop name. Override or extend per instance via `renderer.prop_motion`.
    # Props the stage .hxc scripts add on top of the stage JSON.
    # tankmanBattlefield.hxc: FlxTiledSprite(tankClouds, 3200, 235) at (-1100, 20),
    # scrollFactor 0.25, zIndex 12, velocity.x = 8.
    STAGE_SCRIPT_PROPS = {
        "phillyBlazin": (
            {
                "name": "scriptSky", "assetPath": "phillyBlazin/skyBlur",
                "position": [-700, -120], "scale": [1, 1], "scroll": [0, 0],
                "zIndex": 10, "tile": [4000, 495], "velocity": [35, 0],
            },
        ),
        "tankmanBattlefield": (
            {
                "name": "scriptClouds", "assetPath": "tankClouds",
                "position": [-1100, 20], "scale": [1, 1], "scroll": [0.25, 0.25],
                "zIndex": 12, "tile": [3200, 235], "velocity": [8, 0],
            },
        ),
    }
    STAGE_SCRIPT_PROPS_EXTRA = {
        "phillyTrainErect": tuple(
            {
                "name": name, "assetPath": "philly/erect/pico_doppleganger",
                "animType": "animateatlas", "position": [0, 0], "scale": [1, 1],
                "scroll": [1, 1],
                "zIndex": 300, "scriptOnly": True, "timelineOrigin": True,
                "animations": [
                    {"name": n, "prefix": n, "looped": n.startswith("loop")}
                    for n in (
                        "shootPlayer", "shootOpponent", "cigarettePlayer",
                        "cigaretteOpponent", "explodePlayer", "explodeOpponent",
                        "loopPlayer", "loopOpponent",
                    )
                ],
            }
            for name in ("cutPicoPlayer", "cutPicoOpponent")
        )
        + (
            {
                "name": "cutBloodPool", "assetPath": "philly/erect/bloodPool",
                "animType": "animateatlas", "position": [0, 0], "scale": [1, 1],
                "scroll": [1, 1],
                "zIndex": 299, "scriptOnly": True, "timelineOrigin": True,
                "animations": [{"name": "pool", "prefix": "poolAnim"}],
            },
            {
                "name": "cutCigarette", "assetPath": "philly/erect/cigarette",
                "position": [0, 0], "scale": [1, 1], "scroll": [1, 1],
                "zIndex": 199, "scriptOnly": True,
                "animations": [{"name": "spit", "prefix": "cigarette spit", "frameRate": 24}],
            },
        ),
    }
    # schoolEvil.hxc WiggleEffectRuntime(speed, frequency, amplitude, DREAMY) per prop.
    STAGE_WIGGLE = {
        "schoolEvil": {
            "backTrees": (2 * 0.8, 4 * 0.4, 0.011),
            "school": (2.0, 4.0, 0.017),
            "street": (2.0, 4.0, 0.007),
            "trees": (2.0, 4.0, 0.007),
        },
    }
    # schoolEvilErect.hxc: different props (backspikes/backspike/evilstreet), no trees.
    STAGE_WIGGLE["schoolEvilErect"] = {
        "school": (2.0, 4.0, 0.017),
        "evilstreet": (2.0, 4.0, 0.007),
        "backspikes": (2 * 0.8, 4 * 0.4, 0.011),
        "backspike": (2.0, 4.0, 0.01),
    }
    # tankmanBattlefieldErect.hxc addCharacter(): tankBricks.setPosition(445, 774)
    STAGE_PROP_POSITIONS = {"tankmanBattlefieldErect": {"tankBricks": (445.0, 774.0)}}
    # school.hxc: roses -> getNamedProp('freaks').idleSuffix = '-scared'
    # Erect stage colour grading (AdjustColorShader): role -> (brightness, hue, contrast, saturation)
    _ALL = lambda v: {"bf": v, "dad": v, "gf": v}  # noqa: E731
    STAGE_CHARACTER_ADJUST = {
        "mainStageErect": {"bf": (-23, 12, 7, 0), "gf": (-30, -9, -4, 0), "dad": (-33, -32, -23, 0)},
        "limoRideErect": _ALL((-30, -30, 0, -20)),
        "phillyTrainErect": _ALL((-5, -26, 0, -16)),
        # phillyStreetsErect.hxc: colorShader hue -5, saturation -40, contrast -25, brightness -20
        "phillyStreetsErect": _ALL((-20, -5, -25, -40)),
        "mallXmasErect": _ALL((0, 5, 0, 20)),
        "tankmanBattlefieldErect": _ALL((-46, -38, -25, -20)),
        "schoolErect": {"bf": (-66, -10, 24, -23), "dad": (-66, -10, 24, -23), "gf": (-42, -10, 5, -25)},
    }
    hidden_roles: set = set()  # roles skipped while a cutscene replaces them
    prop_idle_suffix: dict = {}
    current_song_id: str = ""  # set by PlayState (spookeez gets a beat-4 strike)

    def character_alpha(self, stage_id: str) -> float:
        controller = self._stage_controllers.get(stage_id)
        return getattr(controller, "char_alpha", 1.0) if controller is not None else 1.0

    def pop_stage_scared(self, stage_id: str) -> bool:
        controller = self._stage_controllers.get(stage_id)
        pop = getattr(controller, "pop_scared", None)
        return bool(pop()) if pop is not None else False

    PROP_MOTION = {
        # Tank driving along an arc just over the horizon.
        "tankRolling": {
            "type": "orbit",
            "center": (400.0, 1300.0),
            "radius": (1500.0, 1100.0),
            "speed": 6.0,  # degrees / second (game picks 5-7)
            "start_range": (-90.0, 45.0),
            "angle_offset": -75.0,  # sprite angle = orbit angle - 90 + 15
        },
        # Cloud layers drift sideways (game picks 5-15 px/s).
        "clouds2": {"type": "drift", "velocity": (10.0, 0.0)},
        "tankClouds": {"type": "drift", "velocity": (10.0, 0.0)},
    }

    @property
    def prop_motion(self) -> dict:
        if "prop_motion" not in self.__dict__:
            self.__dict__["prop_motion"] = dict(self.PROP_MOTION)
        return self.__dict__["prop_motion"]

    def _apply_prop_motion(
        self,
        stage_id: str,
        prop: dict,
        position: tuple[float, float],
        song_position_ms: float,
    ) -> tuple[tuple[float, float], float]:
        motion = self.prop_motion.get(prop.get("name"))
        if not isinstance(motion, dict):
            return position, 0.0
        seconds = max(0.0, song_position_ms) / 1000.0
        kind = motion.get("type")
        if kind == "drift":
            vx, vy = motion.get("velocity", (0.0, 0.0))
            return (position[0] + vx * seconds, position[1] + vy * seconds), 0.0
        if kind == "orbit":
            lo, hi = motion.get("start_range", (0.0, 0.0))
            seed = zlib.crc32("{}:{}".format(stage_id, prop.get("name")).encode())
            start = random.Random(seed).uniform(lo, hi)
            angle = start + float(motion.get("speed", 6.0)) * seconds
            theta = math.radians(angle + 180.0)
            cx, cy = motion.get("center", (0.0, 0.0))
            rx, ry = motion.get("radius", (0.0, 0.0))
            return (
                (cx + rx * math.cos(theta), cy + ry * math.sin(theta)),
                angle + float(motion.get("angle_offset", 0.0)),
            )
        return position, 0.0

    def _draw_tiled_prop(self, dest, image, x, y, k, prop, position_ms) -> None:
        """FlxTiledSprite: `image` repeated horizontally over tile[0] x tile[1]."""
        tile_w, tile_h = prop["tile"]
        vx = float(prop.get("velocity", (0, 0))[0])
        w = max(1, round(image.get_width() * k))
        h = max(1, round(image.get_height() * k))
        # Scaling the sky every frame was the biggest cost on Blazin: cache it.
        cache = self.__dict__.setdefault("_tile_scaled", {})
        key = (id(image), w, h)
        hit = cache.get(key)
        if hit is not None and hit[0] is image:
            scaled = hit[1]
        else:
            scaled = self._scale_surface(image, (w, h), True)
            if len(cache) >= 8:
                cache.pop(next(iter(cache)))
            cache[key] = (image, scaled)
        offset = (vx * max(0.0, position_ms) / 1000.0 * k) % w
        region = pygame.Rect(round(x), round(y), round(tile_w * k), round(tile_h * k))
        old_clip = dest.get_clip()
        dest.set_clip(region.clip(old_clip))
        px = region.x + offset - w
        while px < region.right:
            dest.blit(scaled, (round(px), region.y))
            px += w
        dest.set_clip(old_clip)

    def prop_animation_duration_ms(self, stage_id: str, prop_name: str, anim_name: str):
        """Length of a stage prop animation from its atlas, or None if unknown."""
        stage = self._load_stage_data(stage_id)
        if not stage:
            return None
        # _stage_props also holds the script-added props (the cutscene sprites).
        props = self._stage_props.get(stage_id, ())
        prop = next((p for p in props if p.get("name") == prop_name), None)
        anim = next((a for a in (prop or {}).get("animations", []) if a.get("name") == anim_name), None)
        if not prop or not anim or not isinstance(prop.get("assetPath"), str):
            return None
        rate = float(anim.get("frameRate", 24) or 24)
        if isinstance(anim.get("frameIndices"), list) and anim["frameIndices"]:
            return len(anim["frameIndices"]) / rate * 1000.0
        asset = prop["assetPath"]
        path = asset if ":" in asset else "{}:{}".format(stage.get("directory", "shared"), asset)
        prefix = str(anim.get("prefix", "")).strip().casefold()
        if prop.get("animType") == "animateatlas":
            loaded = self._load_animate_asset(path)
            if loaded is None:
                return None
            layers = loaded[0].get("AN", {}).get("TL", {}).get("L", [])
            for layer in layers:
                for frame in layer.get("FR", []):
                    if str(frame.get("N", "")).strip().casefold() == prefix:
                        return float(frame.get("DU", 1)) / rate * 1000.0
            return None
        atlas = self._load_atlas(path)
        count = len(self._find_frames(atlas[1], anim.get("prefix", ""))) if atlas else 0
        return count / rate * 1000.0 if count else None

    @staticmethod
    def _blit_wiggle(dest, src, pos, params, position_ms) -> None:
        """WiggleEffect DREAMY: pt.x += sin(pt.y * frequency + time * speed) * amplitude."""
        speed, frequency, amplitude = params
        t = position_ms / 1000.0
        w, h = src.get_size()
        strip = 4
        y0 = max(0, -pos[1])
        y1 = min(h, dest.get_height() - pos[1])
        for sy in range(y0 - y0 % strip, y1, strip):
            dx = math.sin(sy / h * frequency + t * speed) * amplitude * w
            dest.blit(
                src, (pos[0] + round(dx), pos[1] + sy),
                pygame.Rect(0, sy, w, min(strip, h - sy)),
            )

    @staticmethod
    def _prop_key(prop: dict) -> str:
        return str(prop.get("name") or prop.get("assetPath") or id(prop))

    def _find_sound(self, name: str) -> Path | None:
        if name in self._sound_paths:
            return self._sound_paths[name]
        found = None
        if self.asset_root.is_dir():
            for ext in (".ogg", ".wav", ".mp3"):
                found = next(self.asset_root.rglob(name + ext), None)
                if found is not None:
                    break
        self._sound_paths[name] = found
        return found

    def stage_controller(self, stage_id: str):
        """Per-stage behaviour controller (currently: Philly train stage)."""
        if stage_id in self._stage_controllers:
            return self._stage_controllers[stage_id]
        controller = None
        stage = self._load_stage_data(stage_id)
        if stage is not None:
            names = {
                str(p.get("assetPath", "")).replace("\\", "/").rsplit("/", 1)[-1].lower()
                for p in self._stage_props.get(stage_id, ())
            }
            if "train" in names and names & {"behindtrain", "street"}:
                controller = PhillyStageController(self, stage_id)
            elif stage_id == "phillyBlazin":
                controller = BlazinStageController(self, stage_id)
            elif stage_id in ("spookyMansion", "spookyMansionErect"):
                controller = SpookyStageController(self, stage_id)
        self._stage_controllers[stage_id] = controller
        return controller

    def character_animation_duration_ms(
        self, character_id: str, animation_name: str
    ) -> float | None:
        """Length of a character animation, so special animations like
        Tankman's "ugh" can be held until they finish. None if unknown."""
        definition = self._load_character_definition(
            self._resolve_gameplay_character_id(character_id)
        )
        if not definition:
            return None
        animation = self._find_character_animation(definition, animation_name)
        if animation is None:
            return None
        rate = float(animation.get("frameRate", 24) or 24)
        indices = animation.get("frameIndices")
        if indices:
            count = len(indices)
        else:
            asset = animation.get("assetPath", definition.get("assetPath"))
            prefix = animation.get("prefix")
            if not asset or not prefix or definition.get("renderType") == "animateatlas":
                return None
            atlas = (
                self._load_packer_atlas(asset)
                if definition.get("renderType") == "packer"
                else self._load_atlas(asset)
            )
            count = len(self._find_frames(atlas[1], prefix)) if atlas else 0
        return count / rate * 1000.0 if count else None

    def _character_override(self, stage_id: str, role_id: str):
        if role_id != "gf":
            return None
        controller = self._stage_controllers.get(stage_id)
        return controller.gf_animation() if controller is not None else None

    def _prop_atlas_exists(self, anim_type: str, atlas_path: str) -> bool:
        if anim_type == "animateatlas":
            return self._load_animate_asset(atlas_path) is not None
        if anim_type == "packer":
            return self._load_packer_atlas(atlas_path) is not None
        return self._load_atlas(atlas_path) is not None

    def _find_stage_file(self, stage_id: str) -> Path | None:
        name = "{}.json".format(stage_id)
        preferred = self.asset_root / "preload" / "data" / "stages" / name
        from funkin.modding.PolymodHandler import PolymodHandler
        mod_file = PolymodHandler.override_for(preferred)  # a mod's data/stages wins
        if mod_file:
            return Path(mod_file)
        if preferred.is_file():
            return preferred
        if self.asset_root.is_dir():
            for library in sorted(self.asset_root.iterdir()):
                candidate = library / "data" / "stages" / name
                if candidate.is_file():
                    return candidate
        return None

    _HANDLED_PROP_KEYS = frozenset(
        {
            "name", "assetPath", "position", "scale", "scroll", "zIndex",
            "alpha", "angle", "flipX", "flipY", "isPixel", "animType",
            "animations", "startingAnimation", "danceEvery", "blend",
        }
    )

    def audit_stage(self, stage_id: str) -> list[str]:
        """List everything in a stage that will NOT render, and why.

        Run this on the stage that looks wrong; each line names a prop.
        """
        stage = self._load_stage_data(stage_id)
        if stage is None:
            return ["stage data for {!r} not found in any library".format(stage_id)]
        directory = stage.get("directory", "shared")
        report: list[str] = []
        for prop in self._stage_props.get(stage_id, ()):
            label = prop.get("name") or prop.get("assetPath")
            path = prop.get("assetPath")
            if not isinstance(path, str):
                report.append("{}: no assetPath".format(label))
                continue
            for key in prop:
                if key not in self._HANDLED_PROP_KEYS:
                    report.append("{}: key {!r} is ignored".format(label, key))
            if path.startswith("#"):
                continue
            atlas_path = path if ":" in path else "{}:{}".format(directory, path)
            anim_type = prop.get("animType", "sparrow")
            if prop.get("animations"):
                if anim_type == "animateatlas":
                    ok = self._load_animate_asset(atlas_path) is not None
                elif anim_type == "packer":
                    ok = self._load_packer_atlas(atlas_path) is not None
                else:
                    ok = self._load_atlas(atlas_path) is not None
                if ok and anim_type != "animateatlas":
                    atlas = (
                        self._load_packer_atlas(atlas_path)
                        if anim_type == "packer"
                        else self._load_atlas(atlas_path)
                    )
                    for anim in prop.get("animations", []):
                        pre = anim.get("prefix")
                        if isinstance(pre, str) and not self._find_frames(
                            atlas[1], pre
                        ):
                            report.append(
                                "{}: prefix {!r} matches no frames".format(label, pre)
                            )
                if not ok:
                    report.append(
                        "{}: {} atlas {!r} missing (will fall back to static image)".format(
                            label, anim_type, atlas_path
                        )
                    )
                    if self.load_image(path, directory) is None:
                        report.append("{}: static image also missing".format(label))
            elif self.load_image(path, directory) is None:
                report.append("{}: image {!r} missing".format(label, path))
        return report

    @staticmethod
    def _vector2(value: object) -> tuple[float, float]:
        if isinstance(value, (int, float)):
            return float(value), float(value)
        if isinstance(value, (list, tuple)) and len(value) >= 2:
            return float(value[0]), float(value[1])
        raise ValueError("Stage vector must be a scalar or a two-number sequence.")

    @staticmethod
    def _stage_transform(
        screen: pygame.Surface, stage: dict, apply_stage_zoom: bool = True
    ) -> tuple[float, float, float]:
        """World -> screen base transform.

        With an explicit camera the caller's camera_zoom is the zoom, so the
        stage's own cameraZoom must NOT also be baked in (that applied the zoom
        twice). Without a camera, the stage default zoom is used.
        """
        scale = min(screen.get_width() / GAME_WIDTH, screen.get_height() / GAME_HEIGHT)
        if apply_stage_zoom:
            scale *= float(stage.get("cameraZoom", 1.0))
        characters = stage.get("characters", {})
        character_x = [
            float(character["position"][0])
            for character in characters.values()
            if "position" in character
        ]
        camera_x = sum(character_x) / len(character_x) if character_x else 640.0
        camera_y = next(
            (
                float(prop["position"][1])
                for prop in stage.get("props", [])
                if prop.get("name") == "stageFront"
            ),
            600.0,
        )
        offset_x = screen.get_width() / 2 - camera_x * scale
        offset_y = screen.get_height() / 2 - camera_y * scale
        return scale, offset_x, offset_y

    @staticmethod
    def _find_frames(
        frames: dict[str, AtlasFrame], prefix: str
    ) -> list[AtlasFrame]:
        key = (id(frames), prefix)
        hit = _FRAME_MATCH_CACHE.get(key)
        if hit is not None and hit[0] is frames:
            return hit[1]
        result = AssetRenderer._find_frames_uncached(frames, prefix)
        if len(_FRAME_MATCH_CACHE) > 4096:
            _FRAME_MATCH_CACHE.clear()
        _FRAME_MATCH_CACHE[key] = (frames, result)
        return result

    @staticmethod
    def _find_frames_uncached(
        frames: dict[str, AtlasFrame], prefix: str
    ) -> list[AtlasFrame]:
        matching = [
            frame
            for name, frame in frames.items()
            if name.startswith(prefix)
            and name[len(prefix) :].isdigit()
        ]
        if not matching:
            # Flixel's addByPrefix is a plain startsWith: JSON prefix
            # "SmokeBlurLeft" must match "SmokeBlurLeft instance 10000".
            matching = [
                frame
                for name, frame in frames.items()
                if name.startswith(prefix) and ATLAS_FRAME_NUMBER.search(name)
            ]
        if not matching:
            # Tolerate stray/doubled spaces in atlas names, e.g. the splash
            # sheet's "note impact 1  blue0000" vs prefix "note impact 1 blue".
            normalized = " ".join(prefix.split())
            matching = [
                frame
                for name, frame in frames.items()
                if " ".join(name.split()).startswith(normalized)
                and ATLAS_FRAME_NUMBER.search(name)
            ]

        def frame_order(frame: AtlasFrame) -> tuple[int, str]:
            match = ATLAS_FRAME_NUMBER.search(frame.name)
            return (int(match.group(1)) if match else -1, frame.name)

        return sorted(matching, key=frame_order)

    def _resolve_path(
        self, asset_path: str, extension: str, library: str = "shared"
    ) -> Path:
        cache_key = (asset_path, extension, library)
        if cache_key in self._resolved_paths:
            return self._resolved_paths[cache_key]
        path = asset_path.replace("\\", "/").strip("/")
        if ":" in path:
            library, path = path.split(":", 1)
        asset = Path(path)
        if asset.suffix:
            extension = asset.suffix
            asset = asset.with_suffix("")

        from funkin.modding.PolymodHandler import PolymodHandler
        mod_file = PolymodHandler.override_for(self.asset_root / "images" / asset, (extension,))
        if mod_file:  # a loaded mod's images/ wins over the base game
            self._resolved_paths[cache_key] = Path(mod_file)
            return Path(mod_file)

        libraries = (library, "shared", "preload", "week1")
        for candidate_library in dict.fromkeys(libraries):
            candidate = (
                self.asset_root
                / candidate_library
                / "images"
                / asset
            ).with_suffix(extension)
            if candidate.is_file():
                self._resolved_paths[cache_key] = candidate
                return candidate

        resolved = (self.asset_root / library / "images" / asset).with_suffix(extension)
        self._resolved_paths[cache_key] = resolved
        return resolved

    def _scale_moving(self, key: object, scale: float) -> bool:
        """True while ``scale`` for ``key`` is changing (or just stopped)."""
        if not FAST_SCALE_WHILE_ZOOMING:
            return False
        now = pygame.time.get_ticks()
        state = self._scale_state.get(key)
        if state is None:
            self._scale_state[key] = (scale, now - SCALE_SETTLE_MS * 4)
            return False
        last_scale, changed_at = state
        if abs(scale - last_scale) > 1e-5:
            self._scale_state[key] = (scale, now)
            return True
        return now - changed_at < SCALE_SETTLE_MS

    @staticmethod
    def _scale_surface(
        image: pygame.Surface, size: tuple[int, int], smooth: bool = True
    ) -> pygame.Surface:
        if smooth and image.get_bitsize() in (24, 32):
            return pygame.transform.smoothscale(image, size)
        return pygame.transform.scale(image, size)