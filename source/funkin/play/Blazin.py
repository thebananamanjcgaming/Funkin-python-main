"""Weekend 1 "Blazin'": port of phillyBlazin.hxc, pico-blazin.hxc,
darnell-blazin.hxc and blazin.hxc.

It hooks into PlayState / AssetRenderer at runtime (see install() at the bottom),
and only changes behaviour on the phillyBlazin stage.
"""

from __future__ import annotations

import functools
import os
import random
import time

import pygame

from funkin.util.AssetRenderer import AssetRenderer

STAGE = "phillyBlazin"
PREFIX = "weekend-1-"
BRIGHT, DIM, FLASH_DARK = 0xDE, 0x88, 0x60
LOW_HEALTH = 0.30 * 2.0

# Fighter placement. Both atlases share one coordinate space (Pico is drawn to
# the right of Darnell inside it), so they are placed from a single origin, in
# pixels on a 1280x720 screen. Tune these if the framing needs adjusting.
FIGHTER_SCALE = 1.75 * 0.75   # stage character scale * stage camera zoom
FIGHTER_X = 640 - 69 * FIGHTER_SCALE   # centres the pair between their idle poses
FIGHTER_Y = 645               # the atlases' origin; larger moves both down

# note kind -> animation, per fighter and per outcome. "punchHigh"/"punchLow"
# alternate between 1 and 2. None = keep the current animation.
_LANES = ("punchlow", "punchlowblocked", "punchlowdodged", "punchlowspin",
          "punchhigh", "punchhighblocked", "punchhighdodged", "punchhighspin",
          "blockhigh", "blocklow", "blockspin", "dodgehigh", "dodgelow",
          "dodgespin", "hithigh", "hitlow", "hitspin", "picouppercutprep",
          "picouppercut", "darnelluppercutprep", "darnelluppercut", "idle",
          "fakeout", "taunt", "tauntforce", "reversefakeout")


def _table(*names):
    return dict(zip(_LANES, names))


PL, PH, HH, HL, HS, BL, DG, ID = (
    "punchLow", "punchHigh", "hitHigh", "hitLow", "hitSpin", "block", "dodge", "idle")

PICO_HIT = _table(
    PL, PL, PL, PL, PH, PH, PH, PH, BL, BL, BL, DG, DG, DG, HH, HL, HS,
    "uppercutPrep", "uppercut", ID, "uppercutHit", ID, "fakeout", "?taunt", "taunt", ID)
PICO_MISS = _table(
    HL, HL, HL, HS, HH, HH, HH, HS, HH, HL, HS, HH, HL, HS, HH, HL, HS,
    PH, "uppercut", ID, "uppercutHit", ID, HH, "?taunt", "taunt", ID)
DARNELL_HIT = _table(
    HL, BL, DG, HS, HH, BL, DG, HS, PH, PL, PH, PH, PL, PH, PH, PL, PH,
    None, "uppercutHit", "uppercutPrep", "uppercut", ID, "cringe", "?pissed",
    "pissed", "fakeout")
DARNELL_MISS = _table(
    PL, PL, PL, PL, PH, PH, PH, PH, PH, PL, PH, PH, PL, PH, PH, PL, PH,
    HH, DG, "uppercutPrep", "uppercut", ID, "cringe", "?pissed", "pissed", "fakeout")

LOOPED = {"idle", "hitSpin", "uppercut-hold", "taunt-hold"}
SHAKES = {"block": (0.002, 0.1), "hitHigh": (0.0025, 0.15), "hitLow": (0.0025, 0.15),
          "hitSpin": (0.0025, 0.15), "uppercutHit": (0.005, 0.25)}
FRONT = ("punch", "uppercutPrep", "uppercut")


class Fighter:
    def __init__(self, level, z):
        self.level = level
        self.anim, self.started, self.z = "idle", 0.0, z
        self.alternate = False
        self.cant_uppercut = False

    def play(self, name, now, shake=True):
        if name is None:
            return
        if name in (PH, PL):
            self.alternate = not self.alternate
            name += "1" if self.alternate else "2"
        if not (name == "idle" and self.anim == "idle"):
            self.anim, self.started = name, now
        front = name.startswith(FRONT) and name != "uppercutHit"
        self.z = 3000 if front else 2000
        if shake and name in SHAKES:
            self.level.shake(now, *SHAKES[name])

    def conditional(self, name, now):
        """'?taunt' only follows a fakeout, '?pissed' only follows a cringe."""
        if name == "?taunt":
            name = "taunt" if self.anim == "fakeout" else "idle"
        elif name == "?pissed":
            name = "pissed" if self.anim == "cringe" else "idle"
        return name


class BlazinLevel:
    """State for one playthrough. Deliberately NOT an AssetRenderer stage
    controller, so renderer code written for controllers never calls into it."""

    def __init__(self, state):
        self.state = state
        self.assets = state.assets
        self.pico = Fighter(self, 2000)
        self.darnell = Fighter(self, 3000)
        self.now = 0.0
        self.last = None
        self.created_tick = None
        self.lightning_timer = 3.0
        self.lightning_at = None
        self.alphas = {}
        self.tint = {"bf": BRIGHT, "dad": BRIGHT, "gf": DIM}
        self.shake_until = 0.0
        self.shake_amount = 0.0
        self.rain_scale = 1.0
        self.rain_offset = 0.0
        self._rain_tile = None
        self._setup_props()
        self.assets._stage_controllers[STAGE] = None

    # ----- setup -----
    def _setup_props(self):
        a = self.assets
        if a._load_stage_data(STAGE) is None:
            return
        props = [p for p in a._stage_props.get(STAGE, ())
                 if p.get("name") not in ("scriptSky", "scrollingSky")]
        props.append({
            "name": "scrollingSky", "zIndex": 10, "assetPath": "phillyBlazin/skyBlur",
            "position": [-700, -120], "scroll": [0, 0], "scale": [1, 1],
            "tile": [4000, 495], "velocity": [-35, 0],
        })
        props.sort(key=lambda p: float(p.get("zIndex", 0)))
        a._stage_props[STAGE] = tuple(props)
        self.props = {p.get("name"): p for p in props}
        for name in ("skyAdditive", "lightning", "foregroundMultiply", "additionalLighten"):
            self._set(name, visible=False)

    def _set(self, name, **values):
        prop = self.props.get(name) if hasattr(self, "props") else None
        if prop is not None:
            self.assets.prop_state.setdefault(self.assets._prop_key(prop), {}).update(values)

    # ----- note events (Darnell is dispatched first, like the game) -----
    def note(self, note, outcome, judgement=None):
        kind = str(getattr(note, "kind", "") or "")
        now = self.state.conductor.song_position
        if outcome == "hit":
            self.rain_scale += 0.7
        if not kind.startswith(PREFIX):
            return
        kind = kind[len(PREFIX):]
        d, p = self.darnell, self.pico
        health = self.state.health
        low, lethal = health <= LOW_HEALTH, health <= 0.0
        poor = judgement in ("bad", "shit")
        if outcome == "hit":
            if poor and low and random.random() < 0.3:
                d.play("uppercutPrep", now)
            elif d.cant_uppercut:
                d.play(PH, now)
            else:
                d.play(d.conditional(DARNELL_HIT.get(kind), now), now)
                d.cant_uppercut = False
            if poor and low and d.anim == "uppercutPrep":
                p.play(PH, now)
            elif p.cant_uppercut:
                p.play(BL, now)
                p.cant_uppercut = False
            else:
                name = p.conditional(PICO_HIT.get(kind), now)
                p.play(name, now)
                if kind == "picouppercut":
                    self.shake(now, 0.005, 0.25)
            return
        # miss
        if d.anim == "uppercutPrep":
            d.play("uppercut", now)
        elif lethal:
            d.play(PL, now)
        elif d.cant_uppercut:
            d.play(PH, now)
        else:
            d.play(d.conditional(DARNELL_MISS.get(kind), now), now)
            d.cant_uppercut = False  # the script clears it right after the switch
        if d.anim in ("uppercut", "uppercut-hold"):
            p.play("uppercutHit", now)
        elif lethal:
            p.play(HL, now)
        elif p.cant_uppercut:
            p.play(HH, now)
        else:
            p.play(p.conditional(PICO_MISS.get(kind), now), now)
            if kind == "picouppercutprep":
                p.cant_uppercut = True

    def ghost_miss(self):
        now = self.state.conductor.song_position
        if self.state.health <= 0.0:
            self.darnell.play(PL, now)
            self.pico.play(HL, now)
        else:
            self.darnell.play(random.choice((DG, BL)), now)
            self.pico.play(PH, now)

    def animation(self, fighter, character_id):
        """(name, frame) to draw. Chains into "<name>-hold" when one exists."""
        name = fighter.anim
        frame = int(max(0.0, self.now - fighter.started) * 24 / 1000)
        if name in ("uppercut", "taunt"):
            length = self.assets.character_animation_frames(character_id, name)
            if length and frame >= length and self.state._has_animation(character_id, name + "-hold"):
                name, frame = name + "-hold", frame - length
        if name in LOOPED and name != "idle":
            length = self.assets.character_animation_frames(character_id, name)
            if length:
                frame %= length
        if fighter is self.pico and name == "hitSpin":  # played reversed
            length = self.assets.character_animation_frames(character_id, name) or 1
            frame = length - 1 - frame % length
        return name, frame

    # ----- per frame -----
    def tick(self, position, now_tick):
        dt = 0.0 if self.last is None else max(0.0, min(0.1, (position - self.last) / 1000.0))
        self.last = self.now = position
        if self.created_tick is None:
            self.created_tick = now_tick
        self.rain_offset += dt * self.rain_scale
        self.rain_scale = 0.02 + (self.rain_scale - 0.02) * 0.01 ** (dt / 1.535)
        if position >= 0:
            self.lightning_timer -= dt
        if self.lightning_timer <= 0:
            self.strike(position)
            self.lightning_timer = random.uniform(7, 15)
        self._update_lightning(position)

    def strike(self, position):
        self.lightning_at = position
        x = random.randint(-250, 280) if random.random() < 0.65 else random.randint(780, 900)
        self._set("lightning", visible=True, anim="strike", anim_time=0.0, x=x)
        number = random.randint(1, 3)
        path = self.assets._find_sound("Lightning{}".format(number))
        if path is not None and pygame.mixer.get_init():
            pygame.mixer.Sound(str(path)).play()

    def _update_lightning(self, position):
        if self.lightning_at is None:
            return
        t = (position - self.lightning_at) / 1000.0
        if t >= 1.5:
            self.lightning_at = None
            for name in ("skyAdditive", "lightning", "foregroundMultiply", "additionalLighten"):
                self._set(name, visible=False)
            self.tint.update(bf=BRIGHT, dad=BRIGHT, gf=DIM)
            return
        fade = max(0.0, 1.0 - t / 1.5)
        flash = max(0.0, 1.0 - t / 0.3)
        self._set("lightning", anim_time=t * 1000.0)
        self.alphas = {"skyAdditive": 0.7 * fade, "foregroundMultiply": 0.64 * fade,
                       "additionalLighten": 0.3 * flash}
        for role, base in (("bf", BRIGHT), ("dad", BRIGHT), ("gf", DIM)):
            self.tint[role] = round(base + (FLASH_DARK - base) * flash)

    def shake(self, position, intensity, seconds):
        self.shake_until = position + seconds * 1000.0
        self.shake_amount = intensity

    def post_process(self, screen, position, now_tick):
        width, height = screen.get_size()
        if position < self.shake_until:
            x = self.shake_amount * width
            y = self.shake_amount * height
            screen.scroll(round(random.uniform(-x, x)), round(random.uniform(-y, y)))
        self._draw_rain(screen)
        fade = 1.0 - (now_tick - self.created_tick) / 1500.0
        if fade > 0:
            veil = pygame.Surface(screen.get_size())
            veil.set_alpha(round(255 * min(1.0, fade)))
            screen.blit(veil, (0, 0))

    def _draw_rain(self, screen):
        """Stand-in for the rain fragment shader: scrolling slanted streaks."""
        width, height = screen.get_size()
        if self._rain_tile is None or self._rain_tile.get_size() != (width, height):
            self._rain_tile = pygame.Surface((width, height), pygame.SRCALPHA)
            rng = random.Random(7)
            for _ in range(220):
                x, y, length = rng.randrange(width), rng.randrange(height), rng.randint(14, 34)
                pygame.draw.line(self._rain_tile, (170, 190, 230, rng.randint(35, 80)),
                                 (x, y), (x - length // 4, y + length), 1)
            if pygame.display.get_surface() is not None:
                self._rain_tile = self._rain_tile.convert_alpha()
        dy = int(self.rain_offset * 900) % height
        dx = -(dy // 4)
        for ox in (dx, dx + width):
            screen.blit(self._rain_tile, (ox, dy))
            screen.blit(self._rain_tile, (ox, dy - height))


def _level(state):
    return getattr(state, "_blazin", None)


def _draw_fighter(renderer, target, character_id, animation, frame, zoom):
    """Draw at the shared atlas origin, not each character's own idle box."""
    loaded = renderer._load_animate_character(character_id)
    if loaded is None:
        return False
    definition, data, symbols, sprites = loaded
    width, height = target.get_size()
    fit = min(width / 1280, height / 720)
    origin = (width / 2 + (FIGHTER_X - 640) * fit * zoom,
              height / 2 + (FIGHTER_Y - 360) * fit * zoom)
    return renderer._draw_animate_definition(
        target, character_id, definition, data, symbols, sprites, animation, frame,
        origin, FIGHTER_SCALE * fit * zoom, False, False, timeline_origin=True)


_TINT_BUFFER = {"surface": None, "busy": False}
_TINT_REGION = {}   # key -> area that sprite covered last frame
_MARGIN = 240


def _tinted(screen, value, draw, key=None):
    """Draw into a reusable transparent buffer, darken it, blit it.

    The buffer is reused (no per-call allocation) and only the area that was
    drawn on is cleared. The expensive part, finding what was drawn, only scans
    the region this sprite covered last frame (grown by a margin); if the sprite
    reaches the edge of that region it is redrawn with a full scan, so nothing
    is ever clipped."""
    size = screen.get_size()
    full = pygame.Rect(0, 0, *size)
    layer = _TINT_BUFFER["surface"]
    if _TINT_BUFFER["busy"] or layer is None or layer.get_size() != size:
        layer = pygame.Surface(size, pygame.SRCALPHA)
        if not _TINT_BUFFER["busy"]:
            _TINT_BUFFER["surface"] = layer
    reuse = layer is _TINT_BUFFER["surface"]
    _TINT_BUFFER["busy"] = _TINT_BUFFER["busy"] or reuse
    try:
        region = _TINT_REGION.get((key, size))
        result = rect = None
        if region is not None:
            layer.set_clip(region)
            result = draw(layer)
            layer.set_clip(None)
            found = layer.subsurface(region).get_bounding_rect()
            found.move_ip(region.topleft)
            touches = ((found.left <= region.left and region.left > 0)
                       or (found.top <= region.top and region.top > 0)
                       or (found.right >= region.right and region.right < full.right)
                       or (found.bottom >= region.bottom and region.bottom < full.bottom))
            if touches:
                layer.fill((0, 0, 0, 0), region)
                region = None
            else:
                rect = found
        if region is None:
            result = draw(layer)
            rect = layer.get_bounding_rect()
        if rect.width and rect.height:
            sub = layer.subsurface(rect)
            if value < 255:
                sub.fill((value, value, value, 255), special_flags=pygame.BLEND_RGBA_MULT)
            screen.blit(sub, rect.topleft)
            if reuse:
                layer.fill((0, 0, 0, 0), rect)
            _TINT_REGION[(key, size)] = rect.inflate(_MARGIN, _MARGIN).clip(full)
        else:
            _TINT_REGION.pop((key, size), None)
        return result
    finally:
        layer.set_clip(None)
        if reuse:
            _TINT_BUFFER["busy"] = False


def _install_renderer():
    original_stage = AssetRenderer.draw_stage
    original_character = AssetRenderer.draw_animate_stage_character
    original_abot = AssetRenderer.draw_abot_speaker
    original_z = AssetRenderer.stage_character_z_index
    original_controller = AssetRenderer.stage_controller

    def level_of(renderer, stage_id):
        level = getattr(renderer, "_blazin", None)
        return level if stage_id == STAGE else None

    def stage_controller(self, stage_id):
        if level_of(self, stage_id) is not None:
            return None  # this module drives the stage itself
        return original_controller(self, stage_id)

    def stage_character_z_index(self, stage_id, role, *args, **kwargs):
        level = level_of(self, stage_id)
        if level is not None and role in ("bf", "dad"):
            return float((level.pico if role == "bf" else level.darnell).z)
        return original_z(self, stage_id, role, *args, **kwargs)

    def draw_stage(self, screen, stage_id, *args, **kwargs):
        level = level_of(self, stage_id)
        if level is None or level.lightning_at is None:
            return original_stage(self, screen, stage_id, *args, **kwargs)
        lower, upper = kwargs.get("z_index_range") or (None, None)
        drew = False

        def segment(low, high):
            return original_stage(self, screen, stage_id, *args,
                                  **dict(kwargs, z_index_range=(low, high)))

        # skyAdditive (ADD), foregroundMultiply (MULTIPLY), additionalLighten (ADD).
        # draw_stage already blends these three props with ADD / MULTIPLY straight
        # onto the screen using the prop's alpha, so each flash layer is just
        # "make that prop visible with its alpha for one ranged draw". (Drawing it
        # into a transparent layer first doesn't work: BLEND_RGB_ADD / MULT leave
        # that layer's per-pixel alpha at 0, so the flash was never visible.)
        for name, default_z in (("skyAdditive", 11), ("foregroundMultiply", 31),
                                ("additionalLighten", 40)):
            prop = level.props.get(name) if hasattr(level, "props") else None
            z = float(prop.get("zIndex", default_z)) if prop else float(default_z)
            if (lower is not None and z <= lower) or (upper is not None and z > upper):
                continue
            drew = segment(lower, z - 0.5) or drew
            alpha = level.alphas.get(name, 0.0)
            if alpha > 0:
                level._set(name, visible=True, alpha=alpha)
                drew = segment(z - 0.5, z) or drew
                level._set(name, visible=False)
            lower = z
        return segment(lower, upper) or drew

    def draw_animate_stage_character(self, screen, *args, **kwargs):
        level = level_of(self, kwargs.get("stage_id"))
        role = kwargs.get("position_id")
        if level is None or level.state.phase == "game_over" or role not in level.tint:
            return original_character(self, screen, *args, **kwargs)
        if role != "gf":
            fighter = level.pico if role == "bf" else level.darnell
            character_id = self._resolve_gameplay_character_id(args[0])
            animation, frame = level.animation(fighter, character_id)
            zoom = kwargs.get("camera_zoom", 1.0)
            return _tinted(screen, level.tint[role], lambda layer: _draw_fighter(
                self, layer, character_id, animation, frame, zoom), key=role)
        return _tinted(screen, level.tint[role],
                       lambda layer: original_character(self, layer, *args, **kwargs),
                       key="gf")

    def draw_abot_speaker(self, screen, *args, **kwargs):
        level = level_of(self, kwargs.get("stage_id"))
        if level is None:
            return original_abot(self, screen, *args, **kwargs)
        return _tinted(screen, level.tint["gf"],
                       lambda layer: original_abot(self, layer, *args, **kwargs), key="abot")

    AssetRenderer.stage_controller = stage_controller
    AssetRenderer.stage_character_z_index = stage_character_z_index
    AssetRenderer.draw_stage = draw_stage
    AssetRenderer.draw_animate_stage_character = draw_animate_stage_character
    AssetRenderer.draw_abot_speaker = draw_abot_speaker


def install(PlayState):
    if getattr(PlayState, "_blazin_installed", False):
        return
    PlayState._blazin_installed = True
    _install_renderer()

    def hook(name):
        def decorate(function):
            original = getattr(PlayState, name)

            @functools.wraps(original)
            def wrapper(self, *args, **kwargs):
                return function(original, self, *args, **kwargs)

            setattr(PlayState, name, wrapper)
            return wrapper
        return decorate

    @hook("__init__")
    def init(original, self, *args, **kwargs):
        original(self, *args, **kwargs)
        self._blazin = None
        if self.stage_id != STAGE:
            return
        self._blazin = self.assets._blazin = BlazinLevel(self)
        self._death_suffix = "-pico"
        # phillyBlazin.hxc initializeCamera(): girlfriend focus + (50, -90)
        focus = self.assets.stage_camera_data(
            STAGE, "gf", self.girlfriend_character_id,
            self.assets.stage_character_scale(STAGE, "gf"))[1]
        if focus is not None:
            self._camera_target = self._camera_position = (focus[0] + 50, focus[1] - 90)

    @hook("press_lane")
    def press_lane(original, self, direction, now_tick):
        level = _level(self)
        if level is None:
            return original(self, direction, now_tick)
        pending, ghosts = set(self.pending_notes), self.ghost_misses
        judgement = original(self, direction, now_tick)
        for index in pending - self.pending_notes:
            level.note(self.notes[index], "hit", judgement)
        if self.ghost_misses > ghosts:
            level.ghost_miss()
        return judgement

    @hook("update")
    def update(original, self, now_tick):
        level = _level(self)
        if level is None or self.phase != "playing":
            return original(self, now_tick)
        # blazin.hxc: the ending video replaces the normal end, story mode only
        if (self.playlist_songs and self.next_song_id is None and self.start_tick is not None
                and not self.pending_notes
                and self._song_position(now_tick) > self.notes[-1].time + 1200):
            from funkin.play.cutscene.VideoCutscene import VideoCutscene

            if self.audio_manager is not None:
                self.audio_manager.stop()
            self._cutscene = VideoCutscene("blazinCutscene", now_tick)
            self._cutscene.end_song = True
            self.phase = "cutscene"
            return None
        pending, opponent = set(self.pending_notes), self.next_opponent_note
        result = original(self, now_tick)
        for note in self.opponent_notes[opponent:self.next_opponent_note]:
            level.note(note, "hit")
        for index in sorted(pending - self.pending_notes):
            level.note(self.notes[index], "miss")
        return result

    @hook("_start_player_animation")
    def start_player(original, self, *args, **kwargs):
        if _level(self) is None:
            return original(self, *args, **kwargs)

    @hook("_start_dad_animation")
    def start_dad(original, self, *args, **kwargs):
        if _level(self) is None:
            return original(self, *args, **kwargs)

    @hook("_draw_background")
    def draw_background(original, self, screen, current_position, now_tick, **kwargs):
        level = _level(self)
        if level is None:
            return original(self, screen, current_position, now_tick, **kwargs)
        level.tick(current_position, now_tick)
        original(self, screen, current_position, now_tick, **kwargs)
        level.post_process(screen, current_position, now_tick)

    if os.environ.get("BLAZIN_PROFILE"):
        # BLAZIN_PROFILE=1: print frame timings every 120 frames.
        stats = {"n": 0, "draw": 0.0, "worst": 0.0, "update": 0.0, "c0": 0, "c1": 0.0}

        @hook("draw")
        def timed_draw(original, self, *args, **kwargs):
            started = time.perf_counter()
            result = original(self, *args, **kwargs)
            ms = (time.perf_counter() - started) * 1000.0
            stats["n"] += 1
            stats["draw"] += ms
            stats["worst"] = max(stats["worst"], ms)
            if stats["n"] >= 120 and _level(self) is not None:
                composed, spent = self.assets.compose_stats
                print("[blazin] draw avg {:.1f} ms, worst {:.1f} ms | composed {} frames "
                      "({:.0f} ms) | cache {} frames / {:.0f} MB".format(
                          stats["draw"] / stats["n"], stats["worst"],
                          composed - stats["c0"], spent - stats["c1"],
                          len(self.assets._animate_frames),
                          self.assets._animate_frame_bytes / 1048576))
                stats.update(n=0, draw=0.0, worst=0.0, c0=composed, c1=spent)
            return result

    @hook("_death_first_ms")
    def death_first(original, self):
        return 1250.0 if _level(self) is not None else original(self)

    @hook("_update_game_over")
    def game_over(original, self, now_tick):
        audio = self.audio_manager
        if _level(self) is not None and self._death_started_at is None and audio is not None:
            self._death_started_at = now_tick
            audio.stop()
            if not audio.play_sound("gameplay/gameover/fnf_loss_sfx-pico-gutpunch"):
                audio.play_sound("gameplay/gameover/fnf_loss_sfx")
            return None
        return original(self, now_tick)

    @hook("_strumline_geometry")
    def geometry(original, self, is_player, *args, **kwargs):
        centers, y, scale = original(self, is_player, *args, **kwargs)
        mobile = args[0] if args else kwargs.get("mobile_layout")
        if mobile is None:
            mobile = self.mobile_layout
        if _level(self) is not None and is_player and not mobile:
            screen = pygame.display.get_surface()
            middle = (screen.get_width() if screen else 1280) / 2
            shift = middle - (centers[0] + centers[-1]) / 2
            centers = [c + shift for c in centers]
        return centers, y, scale

    @hook("_draw_receptor_group")
    def receptors(original, self, screen, now_tick, is_player, *args, **kwargs):
        if _level(self) is None or is_player:
            return original(self, screen, now_tick, is_player, *args, **kwargs)

    @hook("_draw_note_group")
    def note_group(original, self, screen, notes, indices, current_position, is_player):
        if _level(self) is None or is_player:
            return original(self, screen, notes, indices, current_position, is_player)
