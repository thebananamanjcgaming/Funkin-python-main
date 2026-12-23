"""Port of funkin.play.cutscene.dialogue.Conversation (+ Speaker / DialogueBox / FunkinTypeText).

Data comes from data/dialogue/{conversations,speakers,boxes}/*.json. Sprites are Sparrow
atlases (png + xml) found under the asset roots; missing art falls back to a drawn box so
the text still shows.

Layout (matches the v0.8 data files):
  * every box / speaker is placed at  screen_center + "offsets"  (+ the animation's own
    offsets); that point is the top-left of the *scaled* sprite,
  * the frame's trim offset (frameX / frameY) is applied at scale,
  * text sits at  box_top_left + text.offsets  and wraps at text.width.

Behaviour follows roses.hxc / thorns.hxc (the DialogueBox scripts):
  enter -> (typing) -> sentenceEnd -> idle(loop) -> [click] -> speaking -> (typing) ...
  and a final 'exit'. Conversation states: opening / speaking / idle / ending.
"""
from __future__ import annotations

import json
import math
import os
import re
import xml.etree.ElementTree as ET

import pygame

# (song_id, is_pico_variation) -> conversation id   (week 6 = story-mode only, pico mixes always)
CONVERSATIONS = {
    ("senpai", False): "senpai", ("senpai", True): "senpai-pico",
    ("roses", False): "roses", ("roses", True): "roses-pico",
    ("thorns", False): "thorns",
}

# Preferences.naughtyness: False plays roses-censored / roses-pico-censored.
# ---- mod auto-detection -------------------------------------------------------------------
# Nothing here names a mod or a song. A mod's song gets dialogue simply by shipping
# data/dialogue/conversations/<song id>.json (also tried without a "<mod>_" prefix, and with a
# "-pico" suffix first for Pico mixes). Erect plays dialogue only from an explicit "<id>-erect.json".
# Typing voice: see Conversation._voice_name (speaker json "voice", else sounds/**/dialogue/*).
VOICES: dict = {}      # optional code override: speaker_id -> fn(speaker_sprite) -> sound name


def register_voice(speaker_id, fn):
    VOICES[speaker_id] = fn


def mod_conversation_id(song_id, variation):
    """Conversation json shipped by a loaded mod for this song / variation, or None."""
    from funkin.modding.PolymodHandler import PolymodHandler
    bases = [song_id] + ([song_id.split("_", 1)[1]] if "_" in song_id else [])
    suffixes = {"pico": ["-pico", ""], "erect": ["-erect"]}.get(variation, [""])
    for s in suffixes:
        for b in bases:
            if PolymodHandler.find_asset(f"data/dialogue/conversations/{b}{s}.json"):
                return b + s
    return None


_DIALOGUE_SOUNDS: dict = {}


def _mod_dialogue_sounds():
    """stem -> sound name for every mod sound inside a 'dialogue' folder (cached per mod set)."""
    from funkin.modding.PolymodHandler import PolymodHandler
    key = tuple(PolymodHandler.loaded_mod_dirs)
    if _DIALOGUE_SOUNDS.get("key") != key:
        found = {}
        for d in key:
            for root, _dirs, files in os.walk(d):
                parts = root.replace("\\", "/").split("/")
                if "sounds" not in parts or "dialogue" not in [x.lower() for x in parts]:
                    continue
                rel = "/".join(parts[parts.index("sounds") + 1:])
                for f in files:
                    stem, ext = os.path.splitext(f)
                    if ext.lower() in (".ogg", ".wav", ".mp3"):
                        found[stem.lower()] = (rel + "/" + stem) if rel else stem
        _DIALOGUE_SOUNDS.clear()
        _DIALOGUE_SOUNDS.update(found, key=key)
    return _DIALOGUE_SOUNDS


# Preferences.naughtyness: False plays roses-censored / roses-pico-censored.
NAUGHTYNESS = True
CENSORABLE = ("roses", "roses-pico")

TYPE_DELAY = 0.04          # seconds per character at speed 1.0 (FlxTypeText delay)
TEXT_SIZE = 32
MUSIC_VOLUME = 0.8
# Senpai: 0.25s of black, then RetroCameraFade.fadeBlack(camGame, 12 steps, 2s), then dialogue.
INTRO = {"senpai": (250, 2000, 12), "senpai-pico": (250, 2000, 12)}
START_SFX = {"roses": "ANGRY_TEXT_BOX", "roses-pico": "ANGRY_TEXT_BOX"}


# ---------------------------------------------------------------------------- asset lookup
def _find_data_root(hint="data"):
    """Find the folder containing dialogue/ whatever the working directory is."""
    here = os.path.dirname(os.path.abspath(__file__))
    cands = [hint, os.path.join(hint, "..", "data")]
    d = here
    for _ in range(8):
        cands += [os.path.join(d, "data"), os.path.join(d, "assets", "data"),
                  os.path.join(d, "assets", "preload", "data"), os.path.join(d, "preload", "data")]
        d = os.path.dirname(d)
    for c in cands:
        if os.path.isdir(os.path.join(c, "dialogue", "conversations")):
            return c
    return hint


def _find_asset_roots():
    here = os.path.dirname(os.path.abspath(__file__))
    out, d = [], here
    for _ in range(8):
        for sub in ("assets/shared/images", "assets/preload/images", "assets/images", "assets"):
            p = os.path.join(d, *sub.split("/"))
            if os.path.isdir(p):
                out.append(p)
        assets = os.path.join(d, "assets")
        if os.path.isdir(assets):
            for name in sorted(os.listdir(assets)):          # assets/week6/images etc.
                p = os.path.join(assets, name, "images")
                if os.path.isdir(p):
                    out.append(p)
        d = os.path.dirname(d)
    return out + ["assets/shared/images", "assets/preload/images", "assets/images", "assets"]


_INDEX = None


def _asset_index():
    """One walk of every assets/ folder: sound name -> path, plus pixel font files."""
    global _INDEX
    if _INDEX is not None:
        return _INDEX
    sounds, fonts, seen = {}, [], set()
    starts = [os.getcwd(), os.path.dirname(os.path.abspath(__file__))]
    for start in starts:
        d = start
        for _ in range(8):
            a = os.path.abspath(os.path.join(d, "assets"))
            if os.path.isdir(a) and a not in seen:
                seen.add(a)
                for root, _dirs, files in os.walk(a):
                    parts = [p.lower() for p in root.split(os.sep)]
                    for f in files:
                        stem, ext = os.path.splitext(f)
                        ext = ext.lower()
                        if ext in (".ogg", ".wav", ".mp3") and "sounds" in parts:
                            sounds.setdefault(stem.lower(), os.path.join(root, f))
                        elif ext in (".otf", ".ttf") and "pixel" in stem.lower():
                            fonts.append(os.path.join(root, f))
            d = os.path.dirname(d)
    _INDEX = {"sounds": sounds, "fonts": fonts}
    return _INDEX


_SOUNDS: dict = {}


def load_sound(name):
    """pygame Sound for assets/**/sounds/<name>.* or None (never raises)."""
    key = name.lower()
    if key not in _SOUNDS:
        snd = None
        path = None
        try:
            from funkin.modding.PolymodHandler import PolymodHandler
            path = PolymodHandler.find_sound(name)
        except Exception:
            path = None
        path = path or _asset_index()["sounds"].get(key)
        if path and pygame.mixer.get_init():
            try:
                snd = pygame.mixer.Sound(path)
            except pygame.error:
                snd = None
        _SOUNDS[key] = snd
    return _SOUNDS[key]


def play_sound(name, volume=1.0):
    snd = load_sound(name)
    if snd is None:
        return None
    snd.set_volume(volume)
    return snd.play()


# ---------------------------------------------------------------------------- sprites
class Sparrow:
    """Sparrow atlas. Animations are the frames whose name starts with the prefix."""

    def __init__(self, base: str):
        self.sheet = pygame.image.load(base + ".png").convert_alpha()
        sheet_rect = self.sheet.get_rect()
        self.frames = []
        for st in ET.parse(base + ".xml").getroot().iter("SubTexture"):
            a = lambda k, d=0: int(float(st.get(k, d)))
            rect = pygame.Rect(a("x"), a("y"), a("width"), a("height")).clip(sheet_rect)
            if rect.width <= 0 or rect.height <= 0:
                continue
            fw, fh = a("frameWidth", rect.width) or rect.width, a("frameHeight", rect.height) or rect.height
            self.frames.append((st.get("name"), self.sheet.subsurface(rect).copy(),
                                -a("frameX"), -a("frameY"), fw, fh))
        self.frames.sort(key=lambda f: f[0])
        self._cache: dict = {}

    def anim(self, prefix: str, indices=None):
        key = (prefix, tuple(indices) if indices else None)
        if key not in self._cache:
            fr = [f for f in self.frames if f[0].startswith(prefix)]
            if not fr:                      # tolerate a prefix without its trailing 0
                fr = [f for f in self.frames if f[0].startswith(prefix.rstrip("0"))]
            if indices:
                fr = [fr[i] for i in indices if 0 <= i < len(fr)]
            self._cache[key] = fr
        return self._cache[key]


class _Sprite:
    """Speaker / box sprite. Flixel-style: the sprite's scaled top-left is `anchor + offsets`."""

    def __init__(self, data: dict, roots):
        self.d, self.atlas = data, None
        self.anims = {a["name"]: a for a in data.get("animations", [])}
        for r in roots:
            base = os.path.join(r, data.get("assetPath", ""))
            if data.get("assetPath") and os.path.exists(base + ".xml") and os.path.exists(base + ".png"):
                try:
                    self.atlas = Sparrow(base)
                except (OSError, ET.ParseError, pygame.error):
                    self.atlas = None
                break
        self.off = data.get("offsets", [0, 0]) or [0, 0]
        self.scale = float(data.get("scale", 1.0) or 1.0)
        self.flip = bool(data.get("flipX", False))
        self.name, self.cur, self.t0 = None, [], 0
        self.fps, self.loop, self.anim_off, self.fired = 24, False, (0, 0), True
        self._scaled: dict = {}

    def has(self, name):
        return name in self.anims

    def play(self, name, now):
        a = self.anims.get(name)
        self.name, self.t0, self.fired, self.cur = name, now, False, []
        if not a or not self.atlas:
            return False
        self.cur = self.atlas.anim(a.get("prefix", ""), a.get("frameIndices"))
        self.fps = a.get("frameRate", 24) or 24
        self.loop = bool(a.get("looped", False))
        self.anim_off = a.get("offsets", [0, 0]) or [0, 0]
        return bool(self.cur)

    def poll_finished(self, now):
        """Name of the animation that just finished (once), else None."""
        if self.fired or self.loop:
            return None
        if self.cur and (now - self.t0) * self.fps / 1000 < len(self.cur):
            return None
        self.fired = True
        return self.name

    def top_left(self, anchor):
        return anchor[0] + self.off[0], anchor[1] + self.off[1]

    def draw(self, target, now, anchor, alpha=1.0):
        if not self.cur or alpha <= 0:
            return
        i = max(0, int((now - self.t0) * self.fps / 1000))
        if i >= len(self.cur):
            i = i % len(self.cur) if self.loop else len(self.cur) - 1
        frame = self.cur[i]
        _, surf, fx, fy, fw, fh = frame
        s = self.scale
        img = self._scaled.get(id(frame))
        if img is None:
            img = pygame.transform.scale(
                surf, (max(1, round(surf.get_width() * s)), max(1, round(surf.get_height() * s))))
            if self.flip:
                img = pygame.transform.flip(img, True, False)
            self._scaled[id(frame)] = img
        bx = anchor[0] + self.off[0] + self.anim_off[0]
        by = anchor[1] + self.off[1] + self.anim_off[1]
        x = bx + ((fw - fx - surf.get_width()) if self.flip else fx) * s
        y = by + fy * s
        if alpha < 1.0:
            img.set_alpha(int(255 * alpha))
            target.blit(img, (round(x), round(y)))
            img.set_alpha(255)
        else:
            target.blit(img, (round(x), round(y)))


def _hex(c: str, default=(255, 255, 255, 255)):
    c = (c or "").lstrip("#")
    try:
        if len(c) == 8:   # AARRGGBB (FlxColor)
            return (int(c[2:4], 16), int(c[4:6], 16), int(c[6:8], 16), int(c[0:2], 16))
        return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), 255)
    except ValueError:
        return default


def stepped(p, steps):
    return min(1.0, math.floor(max(0.0, min(1.0, p)) * steps) / steps)


# ---------------------------------------------------------------------------- conversation
class Conversation:
    overlay = True  # PlayState draws the stage behind it

    def __init__(self, conv_id: str, now: int, data_root="data", asset_roots=None,
                 audio_manager=None, size=(1280, 720), **_):
        self.size, self.audio = size, audio_manager
        self.root = _find_data_root(data_root)
        self.roots = list(asset_roots or []) or _find_asset_roots()
        try:                                    # a mod's images win over the base game
            from funkin.modding.PolymodHandler import PolymodHandler
            self.roots = PolymodHandler.find_dirs("images")[::-1] + self.roots
        except Exception:
            pass
        if not NAUGHTYNESS and conv_id in CENSORABLE and os.path.exists(
                os.path.join(self.root, "dialogue", "conversations", conv_id + "-censored.json")):
            conv_id += "-censored"
        self.speaker_id = None
        self.conv_id = conv_id
        self.base_id = conv_id.replace("-censored", "")
        self.data = self._json("conversations", conv_id)
        self.entries = self.data.get("dialogue", [])
        self._cache: dict = {}
        self.idx = self.line = 0
        self.state = "intro"              # intro | opening | speaking | idle | ending | done
        self.created = now
        self.begin_at = now
        self.box = self.speaker = None
        self.box_visible = True
        self._opening_anim = None
        self._text = ""
        self._type_t0 = now
        self._last_n = 0
        self._type_channel = None
        self._font = None
        self.music_on = False
        self.music_t0 = now
        self.backdrop_t0 = now
        self.end_t = now
        self._backdrop = None
        if not self.entries:
            print(f"[Conversation] no dialogue found for '{conv_id}' (data root: {self.root})")
            self.state = "done"
            return
        intro = INTRO.get(self.base_id)
        if intro:
            self.begin_at = now + intro[0] + intro[1]
        if self.base_id in START_SFX:
            play_sound(START_SFX[self.base_id], 1.0)
        if self.begin_at <= now:
            self._begin(now)

    # ---- data ------------------------------------------------------------
    def _json(self, kind, name):
        paths = []
        try:
            from funkin.modding.PolymodHandler import PolymodHandler
            paths.append(PolymodHandler.find_asset(f"data/dialogue/{kind}/{name}.json"))
        except Exception:
            pass
        paths.append(os.path.join(self.root, "dialogue", kind, name + ".json"))
        for path in paths:
            if not path:
                continue
            try:
                with open(path, encoding="utf-8") as f:
                    return json.load(f)
            except (OSError, ValueError):
                continue
        return {}

    def _sprite(self, kind, name):
        key = (kind, name)
        if key not in self._cache:
            self._cache[key] = _Sprite(self._json(kind, name), self.roots)
        return self._cache[key]

    # ---- music -----------------------------------------------------------
    def _start_music(self, now):
        m = self.data.get("music") or {}
        name = m.get("asset")
        if not name:
            return
        for pat in ("assets/shared/music/{n}/{n}.ogg", "assets/preload/music/{n}/{n}.ogg",
                    "assets/shared/music/{n}.ogg", "assets/music/{n}/{n}.ogg"):
            p = pat.format(n=name)
            if os.path.exists(p) and pygame.mixer.get_init():
                try:
                    pygame.mixer.music.load(p)
                    pygame.mixer.music.set_volume(0.0)
                    pygame.mixer.music.play(-1 if m.get("looped", True) else 0)
                    self.music_on, self.music_t0 = True, now
                except pygame.error:
                    pass
                return

    def _stop_music(self):
        if self.music_on:
            try:
                pygame.mixer.music.stop()
            except pygame.error:
                pass
        self.music_on = False

    def _music_fade(self):
        return max((self.data.get("music") or {}).get("fadeTime", 1.0), 0.01)

    def _outro_fade(self):
        return max((self.data.get("outro") or {}).get("fadeTime", 1.0), 0.01)

    # ---- flow ------------------------------------------------------------
    @property
    def done(self):
        return self.state == "done"

    def _begin(self, now):
        self.backdrop_t0 = now
        self._start_music(now)
        self._show_line(now, first=True)

    def _entry(self):
        return self.entries[self.idx] if self.idx < len(self.entries) else {}

    def _entry_text(self):
        t = self._entry().get("text", [])
        return t[self.line] if self.line < len(t) else ""

    def _show_line(self, now, first=False):
        e = self._entry()
        if not e:
            return
        spk = e.get("speaker")
        self.speaker_id = spk
        self.speaker = self._sprite("speakers", spk) if spk else None
        if self.speaker:
            self.speaker.play(e.get("speakerAnimation", "talk"), now)
        if self.base_id == "senpai-pico":       # senpai-pico.hxc: silence for the 'bwuh' beat
            if spk == "senpai-bwuh":
                self._stop_music()
            elif spk == "senpai" and not self.music_on:
                self._start_music(now)
        box = self._sprite("boxes", e.get("box", "default"))
        self.box = box
        self.box_visible = True
        scripted = box.has("click") and box.has("sentenceEnd")      # roses / thorns boxes
        if e.get("box") == "roses":
            play_sound("textboxClick", 0.6)                       # RosesDialogueBox.onDialogueLine
        anim = e.get("boxAnimation") or "speaking"
        if first and box.has("enter"):
            anim = "enter"
        elif scripted and anim == "idle":
            anim = "click"                                        # idle -> click -> speaking
        if not box.has(anim):
            anim = "speaking" if box.has("speaking") else anim
        box.play(anim, now)
        self._opening_anim = anim
        self._text = self._entry_text()
        self._last_n = 0
        self.state = "opening"

    def _start_typing(self, now):
        self.state = "speaking"
        self._type_t0 = now
        if self.box and self.box.has("speaking") and self.box.name != "speaking":
            self.box.play("speaking", now)

    def _voice_name(self):
        """Per-character typing sound: code override, speaker json "voice", then a mod sound in a
        dialogue folder named after the speaker's current animation / id (prefix stripped)."""
        fn = VOICES.get(self.speaker_id)
        if fn and fn(self.speaker):
            return fn(self.speaker)
        sid, sp = self.speaker_id or "", self.speaker
        if sp is not None and sp.d.get("voice"):
            return sp.d["voice"]
        sounds = _mod_dialogue_sounds()
        for cand in (getattr(sp, "name", None), sid, sid.split("_", 1)[-1]):
            if cand and cand.lower() in sounds:
                return sounds[cand.lower()]
        return "pixelText"

    def _typed(self, now):
        speed = self._entry().get("speed", 1.0) or 1.0
        return int((now - self._type_t0) / 1000.0 / (TYPE_DELAY / speed))

    def _typing_done(self, now):
        self.state = "idle"
        self._type_t0 = -10 ** 9
        if self.box:
            if self.box.has("sentenceEnd"):
                self.box.play("sentenceEnd", now)             # onTypingComplete
            elif self.box.has("idle"):
                self.box.play("idle", now)

    def advance(self, now):
        """Conversation.advanceConversation()."""
        if self.state in ("intro", "done"):
            return
        if self.state == "opening":                # skip the opening animation
            self._start_typing(now)
            self._typing_done(now)
        elif self.state == "speaking":             # finish the line
            self._typing_done(now)
        elif self.state == "idle":                 # next line
            e = self._entry()
            self.line += 1
            if self.line < len(e.get("text", [])):
                self._show_line(now)
                return
            self.line, self.idx = 0, self.idx + 1
            if self.idx >= len(self.entries):
                self._end(now)
            else:
                self._show_line(now)
        elif self.state == "ending":               # skip the outro
            self._finish()

    def skip(self, now):
        if self.state in ("intro", "ending", "done"):
            return
        self._end(now)

    def _end(self, now):
        self.state, self.end_t = "ending", now
        if self.box:
            self.box.play("exit", now) if self.box.has("exit") else setattr(self, "box_visible", False)

    def _finish(self):
        self.state = "done"
        self._stop_music()

    def update(self, now):
        if self.state in ("done",):
            return
        if self.state == "intro":
            if now >= self.begin_at:
                self._begin(now)
            return
        if self.music_on:
            if self.state == "ending":
                vol = MUSIC_VOLUME * (1.0 - min((now - self.end_t) / 1000 / self._outro_fade(), 1.0))
            else:
                vol = MUSIC_VOLUME * min((now - self.music_t0) / 1000 / self._music_fade(), 1.0)
            pygame.mixer.music.set_volume(max(0.0, vol))
        if self.speaker:
            self.speaker.poll_finished(now)
        finished = self.box.poll_finished(now) if self.box else None
        if self.state == "opening" and (finished == self._opening_anim or self.box is None):
            self._start_typing(now)
        elif finished == "sentenceEnd" and self.box.has("idle"):
            self.box.play("idle", now)                           # RosesDialogueBox.onAnimationFinished
        elif finished == "exit":
            self.box_visible = False
        if self.state == "speaking":
            n = self._typed(now)
            if n > self._last_n:
                self._last_n = n
                name = self._voice_name()
                self._type_channel = play_sound(name, 0.6)         # FunkinTypeText.sounds
            if n >= len(self._text):
                self._typing_done(now)
        if self.state == "ending" and (now - self.end_t) / 1000 >= self._outro_fade():
            self._finish()

    # ---- input -----------------------------------------------------------
    def handle_keydown(self, key, now):
        if key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE, pygame.K_z):
            self.advance(now)
        elif key == pygame.K_ESCAPE:
            self.skip(now)

    def handle_pointer_down(self, x, y, now):
        self.advance(now)

    # ---- draw ------------------------------------------------------------
    def draw(self, screen, now):
        w, h = screen.get_size()
        if self.state == "intro":
            self._draw_intro(screen, now)
            return
        if self.state == "done":
            return
        anchor = (w // 2, h // 2)
        out = 1.0
        if self.state == "ending":
            out = 1.0 - min((now - self.end_t) / 1000 / self._outro_fade(), 1.0)
        b = self.data.get("backdrop") or {}
        if b.get("type") == "solid":
            r, g, bl, a = _hex(b.get("color"), (179, 223, 216, 191))
            ft = max(b.get("fadeTime", 0.0), 0.0)
            fa = 1.0 if ft <= 0 else stepped((now - self.backdrop_t0) / 1000 / ft, 10)   # EaseUtil.stepped(10)
            if self._backdrop is None or self._backdrop.get_size() != (w, h):
                self._backdrop = pygame.Surface((w, h), pygame.SRCALPHA)
                self._backdrop.fill((r, g, bl, a))
            self._backdrop.set_alpha(int(255 * fa * out))
            screen.blit(self._backdrop, (0, 0))
        if self.speaker:
            self.speaker.draw(screen, now, anchor, out)
        if self.box and self.box_visible:
            self.box.draw(screen, now, anchor)
            if not self.box.atlas:
                pygame.draw.rect(screen, (216, 148, 148), (60, h - 230, w - 120, 190), border_radius=8)
            if self.state in ("speaking", "idle"):
                self._draw_text(screen, now, anchor)

    def _draw_intro(self, screen, now):
        black_ms, fade_ms, steps = INTRO.get(self.base_id, (0, 0, 1))
        t = now - self.created
        if t < black_ms:
            alpha = 1.0
        else:
            alpha = 1.0 - stepped((t - black_ms) / max(fade_ms, 1), steps)   # RetroCameraFade.fadeBlack
        if alpha > 0:
            veil = pygame.Surface(screen.get_size())
            veil.set_alpha(int(255 * alpha))
            screen.blit(veil, (0, 0))

    def _font_obj(self):
        if self._font is None:
            for p in _asset_index()["fonts"]:
                try:
                    self._font = pygame.font.Font(p, TEXT_SIZE)
                    break
                except (OSError, pygame.error):
                    continue
            if self._font is None:
                self._font = pygame.font.SysFont("arial", TEXT_SIZE, bold=True)
        return self._font

    def _draw_text(self, screen, now, anchor):
        td = self.box.d.get("text", {})
        font = self._font_obj()
        n = self._typed(now) if self.state == "speaking" else len(self._text)
        text = self._text[:max(0, n)]
        if not text:
            return
        bx, by = self.box.top_left(anchor)
        ox, oy = td.get("offsets", [225, 450])
        x0, y0 = bx + ox, by + oy
        width = td.get("width", 800)
        col, sh = _hex(td.get("color", "#3F2021")), _hex(td.get("shadowColor", "#D89494"))
        sw = td.get("shadowWidth", 2)
        lines, cur = [], ""
        for word in text.split(" "):
            t = (cur + " " + word) if cur else word
            if font.size(t)[0] > width and cur:
                lines.append(cur)
                cur = word
            else:
                cur = t
        lines.append(cur)
        step = font.get_linesize()
        for i, ln in enumerate(lines):
            y = y0 + i * step
            if sh[3] > 0 and sw:
                screen.blit(font.render(ln, False, sh[:3]), (x0 + sw, y + sw))
            screen.blit(font.render(ln, False, col[:3]), (x0, y))
