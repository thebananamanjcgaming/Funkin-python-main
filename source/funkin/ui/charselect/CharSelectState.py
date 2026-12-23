"""Character select (CharSelectSubState.hx + Player/GF/Cursors/Nametag/Lock).

Standalone state driven by FreeplayState: handle_event() / draw(); when
``done`` is set, ``result`` holds the chosen character id (or None = back).
Not ported (no engine support): unlock cutscene (CharacterUnlockState),
mosaic nametag shader, GF audio visualizer, drop-shadow filters, script events.
"""

from __future__ import annotations

import math

import pygame

from funkin.util.AssetRenderer import AssetRenderer

W, H = 1280, 720
SLOTS = {3: "pico", 4: "bf"}  # CharSelectSubState position -> player id
DEFAULT_INDEX = 4
GF_PATHS = {"bf": ("gfChill",), "pico": ("neneChill", "nene")}
LOCK_COLORS = ((0x31, 0xF2, 0xA5), (0x20, 0xEC, 0xCD), (0x24, 0xD9, 0xE8),
               (0x20, 0xEC, 0xCD), (0x20, 0xC8, 0xD4), (0x20, 0x9B, 0xDD),
               (0x20, 0x9B, 0xDD), (0x23, 0x62, 0xC9), (0x24, 0x3F, 0xB9))
SPAM_DELAY, SPAM_STEP = 0.5, 0.125  # initSpam, one conductor step at ~120bpm


def expo_out(t: float) -> float:
    return 1.0 if t >= 1 else 1 - 2 ** (-10 * t)


def back_in(t: float) -> float:
    return t * t * (2.70158 * t - 1.70158)


class _Tween:
    """Offset from `start` to `end` over `dur` seconds (FlxTween value)."""

    def __init__(self, start: float, end: float, dur: float, ease, now: float) -> None:
        self.start, self.end, self.dur, self.ease, self.t0 = start, end, dur, ease, now

    def value(self, now: float) -> float:
        t = max(0.0, min(1.0, (now - self.t0) / self.dur))
        return self.start + (self.end - self.start) * self.ease(t)


class _Clip:
    """Animate-atlas sprite with FlxAnimate-style play()/onFinish."""

    def __init__(self, assets: AssetRenderer, path: str, ox: float = 0, oy: float = 0) -> None:
        self.assets, self.path, self.ox, self.oy = assets, path, ox, oy
        self.label, self.loop, self.start, self.then = "idle", True, 0.0, None
        self.finished, self.visible = False, True

    def set_path(self, path: str) -> None:
        self.path = path

    def _tag(self, label: str):
        asset = self.assets._load_animate_asset(self.path)
        return None if asset is None else self.assets._find_animate_tag(asset[0], label)

    def _stage_matrix(self) -> tuple[float, float, float]:
        """applyStageMatrix: the atlas' STI instance matrix (offset + scale)."""
        asset = self.assets._load_animate_asset(self.path)
        if asset is None:
            return 0.0, 0.0, 1.0
        mx = ((asset[0].get("AN", {}).get("STI") or {}).get("SI") or {}).get("MX")
        if not mx:
            return 0.0, 0.0, 1.0
        return float(mx[4]), float(mx[5]), float(mx[0])

    def has(self, label: str) -> bool:
        return self._tag(label) is not None

    def duration(self, label: str) -> int:
        tag = self._tag(label)
        return int(tag.get("DU", 1)) if tag else 0

    def play(self, label: str, now: float, loop: bool = False, then=None) -> None:
        self.label, self.loop, self.start, self.then, self.finished = label, loop, now, then, False

    def update(self, now: float) -> None:
        if self.loop or self.finished:
            return
        if (now - self.start) * 24 >= max(1, self.duration(self.label)):
            self.finished = True
            callback, self.then = self.then, None
            if callback:
                callback()

    def draw(self, screen, now, cam=(0.0, 0.0), factor=1.0, off=(0.0, 0.0), scale=1.0) -> bool:
        if not self.visible:
            return False
        frame = int((now - self.start) * 24)
        tx, ty, a = self._stage_matrix()
        center = (round(self.ox + off[0] + tx * scale - cam[0] * factor),
                  round(self.oy + off[1] + ty * scale - cam[1] * factor))
        scale *= a
        previous = self.assets.animate_props_use_timeline_origin
        self.assets.animate_props_use_timeline_origin = True
        try:
            return self.assets.draw_animate_asset(
                screen, self.path,
                [{"name": self.label, "prefix": self.label, "looped": self.loop}],
                self.label, frame, center, scale,
            )
        finally:
            self.assets.animate_props_use_timeline_origin = previous


class CharSelectState:
    def __init__(self, assets: AssetRenderer, audio_manager=None, character: str = "bf") -> None:
        self.assets, self.audio = assets, audio_manager
        self.result: str | None = None
        self.done = False
        self.remembered = character
        self.t0: float | None = None
        self.last = 0.0
        index = next((i for i, c in SLOTS.items() if c == character), DEFAULT_INDEX)
        self.cx, self.cy = index % 3 - 1, index // 3 - 1
        self.cur = SLOTS.get(index, "bf")
        self.cam = [0.0, 0.0]
        self.auto_follow = False
        self.allow_input = False
        self.pressed_select = False
        self.leaving = False
        self.leave_t = 0.0
        self.hold = {"up": 0.0, "down": 0.0, "left": 0.0, "right": 0.0}
        self.spam_t = 0.0
        self.deny_until = 0.0
        self.confirm_cursor = False
        self.cursor_pos = [list(self._cursor_target()) for _ in range(3)]  # main, light, dark
        self.tweens: dict[str, _Tween] = {}
        self._tint_cache: dict = {}
        self._tmp: dict = {}
        self.player = _Clip(assets, self._chill(self.cur))
        self.out = _Clip(assets, self._chill(self.cur))
        self.out.visible = False
        self.gf = _Clip(assets, "preload:charSelect/gfChill")
        self._set_gf(self.cur)
        self.player.play("idle", 0, loop=True)
        self.gf.play("idle", 0, loop=True)
        self.crowd = _Clip(assets, "preload:charSelect/crowd")
        self.stage = _Clip(assets, "preload:charSelect/charSelectStage", -2, 1)
        self.bar = _Clip(assets, "preload:charSelect/barThing")
        self.speakers = _Clip(assets, "preload:charSelect/charSelectSpeakers", -10, 0)
        for clip in (self.crowd, self.stage, self.bar, self.speakers):
            clip.play("@timeline", 0, loop=True)
        self.lock = _Clip(assets, "preload:charSelect/lock")
        self._sound("CS_unlock", 0.0)  # warms the cache like unlockSound.play()
        self._music()

    # ---- audio -----------------------------------------------------------
    def _sound(self, name: str, volume: float = 1.0) -> None:
        if self.audio is not None:
            self.audio.play_sound(name, volume)

    def _music(self) -> None:
        audio = self.audio
        if audio is None:
            return
        path = audio._find_optional_asset(
            audio.asset_root / "preload" / "music" / "stayFunky" / "stayFunky", (".ogg", ".mp3"))
        if path is not None:
            audio._play_music(path, pygame.time.get_ticks(), loops=-1, fade_in_ms=0)

    # ---- characters ------------------------------------------------------
    @staticmethod
    def _chill(char: str) -> str:
        return "preload:charSelect/{}Chill".format(char)

    def _set_gf(self, char: str) -> None:
        for name in GF_PATHS.get(char, ()):
            path = "preload:charSelect/" + name
            if self.assets._load_animate_asset(path) is not None:
                self.gf.set_path(path)
                self.gf.visible = True
                return
        self.gf.visible = False

    def _selected_index(self) -> int:
        return (self.cx + 1) + (self.cy + 1) * 3

    def _set_char(self, value: str, now: float) -> None:
        """set_curChar: slide the old player out, the new one in."""
        if value == self.cur:
            return
        previous = self.cur
        self.cur = value
        self.out.set_path(self._chill(previous))
        self.out.visible = True
        self.out.play("slideout", now, then=lambda: setattr(self.out, "visible", False))
        self.player.set_path(self._chill(value))
        self.player.play("slidein", now, then=lambda: self._after_slidein(self.last))
        if value == "locked":
            self.gf.visible = False
        else:
            self._set_gf(value)
            self.gf.play("idle", now, loop=True)

    def _after_slidein(self, now: float) -> None:
        if self.player.has("slidein idle point"):
            self.player.play("slidein idle point", now, then=lambda: self.player.play("idle", self.last, loop=True))
        else:
            self.player.play("idle", now, loop=True)

    # ---- input -----------------------------------------------------------
    def _move(self, dx: int, dy: int) -> None:
        self.cx, self.cy = (self.cx + dx + 1) % 3 - 1, (self.cy + dy + 1) % 3 - 1
        self.deny_until = 0.0
        self._sound("CS_select", 0.7)

    def _accept(self, now: float) -> None:
        if SLOTS.get(self._selected_index()) is None:
            self.player.play("cannot select Label", now, then=lambda: self.player.play("idle", self.last, loop=True))
            self._sound("CS_locked")
            self.deny_until = now + 0.6
            return
        self.confirm_cursor = True
        self._sound("CS_confirm")
        self.player.play("select", now)
        self.gf.play("confirm", now, loop=True)
        self.pressed_select = True
        self.select_at = now + 1.5
        try:
            pygame.mixer.music.fadeout(1500)
        except pygame.error:
            pass

    def _deselect(self, now: float) -> None:
        self.confirm_cursor = self.pressed_select = False
        self.select_at = None
        self.player.play("deselect", now, then=lambda: self.player.play("deselect loop start", self.last, loop=True))
        self.gf.play("deselect", now, then=lambda: self.gf.play("idle", self.last, loop=True))
        self._music()

    def _go_back(self, now: float) -> None:
        if self.leaving:
            return
        self.allow_input = self.auto_follow = False
        self.leaving, self.leave_t = True, now
        self.result = SLOTS.get(self._selected_index()) if self.pressed_select else None

    def handle_event(self, event: pygame.event.Event) -> None:
        if self.t0 is None or self.leaving:
            return
        now = self.last
        if event.type == pygame.KEYDOWN:
            if self.allow_input and self.pressed_select:
                if event.key in (pygame.K_ESCAPE, pygame.K_BACKSPACE):
                    self._deselect(now)
                return
            if not self.allow_input:
                return
            keys = {pygame.K_UP: (0, -1, "up"), pygame.K_w: (0, -1, "up"),
                    pygame.K_DOWN: (0, 1, "down"), pygame.K_s: (0, 1, "down"),
                    pygame.K_LEFT: (-1, 0, "left"), pygame.K_a: (-1, 0, "left"),
                    pygame.K_RIGHT: (1, 0, "right"), pygame.K_d: (1, 0, "right")}
            if event.key in keys:
                dx, dy, name = keys[event.key]
                self.hold[name] = 0.0
                self._move(dx, dy)
            elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                self._accept(now)
            elif event.key in (pygame.K_ESCAPE, pygame.K_BACKSPACE):
                self._sound("cancelMenu")
                self.result = None
                self._go_back(now)
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1 and self.allow_input and not self.pressed_select:
            for index in range(9):
                gx, gy = self._icon_pos(index)
                if pygame.Rect(gx + 20, gy + 20, 86, 86).collidepoint(event.pos):
                    if index == self._selected_index():
                        self._accept(now)
                    else:
                        self.cx, self.cy = index % 3 - 1, index // 3 - 1
                        self._sound("CS_select", 0.7)
                    return

    # ---- layout ----------------------------------------------------------
    @staticmethod
    def _icon_pos(index: int) -> tuple[float, float]:
        return 450 + index % 3 * 107, 120 + index // 3 * 127

    def _cursor_target(self) -> tuple[float, float]:
        size = 120  # charSelector.png is ~120px; refined once the image loads
        image = self.assets.load_image("preload:charSelect/charSelector")
        if image is not None:
            size = image.get_width(), image.get_height()
        else:
            size = (size, size)
        return (110 * self.cx + W / 2 - size[0] / 2 - 16, 110 * self.cy + H / 2 - size[1] / 2 - 48)

    # ---- drawing helpers -------------------------------------------------
    def _off(self, key: str, now: float, default: float = 0.0) -> float:
        tween = self.tweens.get(key)
        return default if tween is None else tween.value(now)

    def _image(self, screen, name, x, y, factor=1.0, mode=None, off=(0.0, 0.0)) -> pygame.Surface | None:
        image = self.assets.load_image("preload:charSelect/" + name)
        if image is None:
            return None
        pos = (round(x + off[0] - self.cam[0] * factor), round(y + off[1] - self.cam[1] * factor))
        if mode == "mult":
            flat = self._tint_cache.get(("flat", id(image)))
            if flat is None:
                flat = pygame.Surface(image.get_size())
                flat.fill((255, 255, 255))
                flat.blit(image, (0, 0))
                self._tint_cache[("flat", id(image))] = flat
            screen.blit(flat, pos, special_flags=pygame.BLEND_RGB_MULT)
        else:
            screen.blit(image, pos)
        return image

    def _layer(self, key: str, mode: str):
        """Opaque scratch layer (white for multiply, black for add) so that
        transparent pixels are neutral; BLEND_RGB_* ignores alpha entirely."""
        surface = self._tmp.get(key)
        if surface is None:
            surface = self._tmp[key] = pygame.Surface((W, H))
        surface.fill((255, 255, 255) if mode == "mult" else (0, 0, 0))
        return surface

    def _blend_layer(self, screen, surface, mode: str) -> None:
        screen.blit(surface, (0, 0), special_flags=pygame.BLEND_RGB_MULT if mode == "mult" else pygame.BLEND_RGB_ADD)

    def _tinted(self, image, color):
        key = (id(image), color)
        out = self._tint_cache.get(key)
        if out is None:
            out = self._tint_cache[key] = image.copy()
            out.fill(color + (255,), special_flags=pygame.BLEND_RGBA_MULT)
        return out

    # ---- update + draw ---------------------------------------------------
    def _update(self, now: float, dt: float) -> None:
        if self.t0 is None:
            self.t0 = now
            for key, (start, dur) in {"bar": (80, 1.3), "backing": (210, 1.1), "choose": (200, 1.0),
                                      "blur": (220, 1.2), "tag": (200, 1.0), "icons": (300, 1.0)}.items():
                self.tweens[key] = _Tween(start, 0, dur, expo_out, now)
            self.tweens["camy"] = _Tween(-150, 0, 1.5, expo_out, now)
            self.tweens["fade"] = _Tween(0, 1, 0.8, lambda t: 1 - (1 - t) ** 2, now)
            self.tweens["grad"] = _Tween(0, -720, 1.0, expo_out, now)
            self.player.play("slidein", now, then=lambda: self._after_slidein(self.last))
        self.last = now
        if not self.allow_input and not self.leaving and now - self.t0 > 1.0:
            self.allow_input = True  # checkNewChar(): music loaded -> input
        if not self.auto_follow and not self.leaving and now - self.t0 > 1.5:
            self.auto_follow = True
        selected = SLOTS.get(self._selected_index(), "locked")
        if not self.leaving:
            self._set_char(selected, now)
        # held directions spam on every step after initSpam seconds
        if self.allow_input and not self.pressed_select:
            pressed = pygame.key.get_pressed()
            groups = {"up": (pygame.K_UP, pygame.K_w, 0, -1), "down": (pygame.K_DOWN, pygame.K_s, 0, 1),
                      "left": (pygame.K_LEFT, pygame.K_a, -1, 0), "right": (pygame.K_RIGHT, pygame.K_d, 1, 0)}
            spamming = False
            for name, (k1, k2, dx, dy) in groups.items():
                if pressed[k1] or pressed[k2]:
                    self.hold[name] += dt
                    if self.hold[name] >= SPAM_DELAY:
                        spamming = True
                        if self.spam_t <= 0:
                            self._move(dx, dy)
                else:
                    self.hold[name] = 0.0
            self.spam_t = (self.spam_t - dt) if spamming and self.spam_t > 0 else (SPAM_STEP if spamming else 0.0)
        if self.pressed_select and getattr(self, "select_at", None) and now >= self.select_at:
            self.select_at = None
            self._go_back(now)
        if self.leaving and not self.tweens.get("leave"):
            self.tweens["leave"] = _Tween(0, 1, 0.8, back_in, now)
        if self.leaving and now - self.leave_t >= 0.8:
            self.done = True
        for clip in (self.player, self.out, self.gf):
            clip.update(now)
        # camera: tween in, then lerp towards the cursor-biased centre
        target = (self.cx * 10.0, self.cy * 10.0 + (self._off("camy", now) if not self.auto_follow else 0.0))
        k = 1 - 0.99 ** (dt * 60) if self.auto_follow else 1.0
        self.cam[0] += (target[0] - self.cam[0]) * k
        self.cam[1] += (target[1] - self.cam[1]) * k
        tx, ty = self._cursor_target()
        for pos, rate in zip(self.cursor_pos, (0.35, 0.2, 0.1)):
            a = 1 - (1 - rate) ** (dt * 60)
            pos[0] += (tx - pos[0]) * a
            pos[1] += (ty - pos[1]) * a

    def draw(self, screen: pygame.Surface, now_tick: int) -> None:
        now = now_tick / 1000.0
        dt = min(0.1, max(0.0, now - self.last)) if self.t0 is not None else 0.0
        self._update(now, dt)
        out_t = self.tweens["leave"].value(now) if "leave" in self.tweens else 0.0
        cam = self.cam
        screen.fill((20, 14, 48))
        self._image(screen, "charSelectBG", -153, -140, 0.1)
        self.crowd.draw(screen, now, cam, 0.3)
        self.stage.draw(screen, now, cam, 1.0)
        self._image(screen, "curtains", -212, -99, 1.4)
        mult = self._layer("bar", "mult")
        self.bar.draw(mult, now, (0, 0), 0.0, (0, self._off("bar", now) + 80 * out_t))
        self._blend_layer(screen, mult, "mult")
        self._image(screen, "charLight", 800, 250, 1.0)
        self._image(screen, "charLight", 180, 240, 1.0)
        self.gf.draw(screen, now, cam, 1.0)
        self.out.draw(screen, now, cam, 1.0)
        self.player.draw(screen, now, cam, 1.0)
        self.speakers.draw(screen, now, cam, 1.8)
        fg = self._image(screen, "foregroundBlur", -125, 170, 1.0, mode="mult")
        # CHOOSE banner (additive sparrow atlases + static title), screen-fixed
        add = self._layer("choose", "add")
        for name, prefix, x, y, key, lead in (
            ("dipshitBlur", "CHOOSE vertical offset instance 1", 419, -65, "blur", 220),
            ("dipshitBacking", "CHOOSE horizontal offset instance 1", 423, -17, "backing", 210),
        ):
            self.assets.draw_atlas_animation(
                add, "preload:charSelect/" + name, prefix,
                (round(x), round(y + self._off(key, now) + lead * out_t)),
                frame_index=int(now * 24), top_left=True)
        self._blend_layer(screen, add, "add")
        self._image(screen, "chooseDipshit", 426, -13, 0.0, off=(0, self._off("choose", now) + 200 * out_t))
        tag = SLOTS.get(self._selected_index(), "locked")
        tag_name = {"bf": "boyfriend"}.get(tag, tag)
        self._tag(screen, tag_name, now, out_t)
        self._cursors(screen, now, out_t)
        self._icons(screen, now, out_t)
        grad = -720 + 570 * out_t if self.leaving else self._off("grad", now)  # tween to y=-150
        gradient = self.assets.load_image("preload:freeplay/transitionGradient")
        if gradient is not None and grad > -720:
            flipped = pygame.transform.flip(pygame.transform.scale(gradient, (W, 720)), False, True)
            screen.blit(flipped, (0, round(grad)))
        fade = self._off("fade", now, 1.0) * (1.0 - out_t if self.leaving else 1.0)
        if fade < 1.0:
            shade = pygame.Surface((W, H))
            shade.set_alpha(round(255 * (1.0 - fade)))
            screen.blit(shade, (0, 0))

    def _tag(self, screen, name, now, out_t) -> None:
        image = self.assets.load_image("preload:charSelect/{}Nametag".format(name))
        if image is None:
            return
        image = pygame.transform.smoothscale(image, (round(image.get_width() * 0.77), round(image.get_height() * 0.77)))
        y = 100 + self._off("tag", now) + 80 * out_t
        screen.blit(image, image.get_rect(center=(1008, round(y))))

    def _cursors(self, screen, now, out_t) -> None:
        image = self.assets.load_image("preload:charSelect/charSelector")
        alpha = 1.0 - out_t
        if image is None or alpha <= 0:
            return
        main, light, dark = self.cursor_pos
        if self.confirm_cursor:
            self.assets.draw_atlas_animation(
                screen, "preload:charSelect/charSelectorConfirm", "cursor ACCEPTED instance 1",
                (round(main[0] - 2), round(main[1] - 4)), frame_index=int(now * 24), top_left=True)
            return
        pulse = 0.5 + 0.5 * math.sin(now * math.pi / 0.2)
        yellow = (255, round(255 - 51 * pulse), 0)
        for pos, color, additive in ((dark, (0x3C, 0x74, 0xF7), True), (light, (0x3E, 0xBB, 0xFF), True), (main, yellow, False)):
            tinted = self._tinted(image, color)
            flags = pygame.BLEND_RGB_ADD if additive else 0
            screen.blit(tinted, (round(pos[0]), round(pos[1])), special_flags=flags)
        if now < self.deny_until:
            self.assets.draw_atlas_animation(
                screen, "preload:charSelect/charSelectorDenied", "cursor DENIED instance 1",
                (round(main[0] - 2), round(main[1] - 4)), frame_index=int((now - (self.deny_until - 0.6)) * 24),
                top_left=True, looped=False)

    @staticmethod
    def _tint_lock(surface: pygame.Surface, color: tuple[int, int, int]) -> None:
        """Lock.hx sets the 'color' layer to the slot's tint; that layer is the
        pure-green part of the art, so recolour green-dominant pixels."""
        try:
            import numpy as np

            rgb = pygame.surfarray.pixels3d(surface)
        except Exception:
            return
        r, g, b = (rgb[..., i].astype(np.int16) for i in range(3))
        mask = (g > r + 60) & (g > b + 60)
        shade = (g[mask] / 255.0)[:, None]
        rgb[mask] = (np.array(color)[None, :] * np.clip(shade * 1.0, 0, 1) + 0.5).astype(np.uint8)
        del rgb

    def _icons(self, screen, now, out_t) -> None:
        lift = self._off("icons", now) + 300 * out_t
        for index in range(9):
            x, y = self._icon_pos(index)
            center = (round(x + 63), round(y + 63 + lift))
            selected = index == self._selected_index()
            char = SLOTS.get(index)
            if char is None:
                label = "clicked" if selected and self.pressed_select else ("selected" if selected else "idle")
                tmp = self._tmp.get("lock")
                if tmp is None:
                    tmp = self._tmp["lock"] = pygame.Surface((300, 300), pygame.SRCALPHA)
                tmp.fill((0, 0, 0, 0))
                self.assets.draw_animate_asset(
                    tmp, self.lock.path, [{"name": label, "prefix": label, "looped": True}],
                    label, int(now * 24), (150, 150), 1.0)
                self._tint_lock(tmp, LOCK_COLORS[index])
                screen.blit(tmp, (center[0] - 150, center[1] - 150))
                continue
            anim = "confirm" if selected and self.pressed_select else "idle"
            scale = 2.6 if selected else 2.0
            if not self.assets.draw_atlas_animation(
                screen, "preload:freeplay/icons/{}pixel".format(char), anim, center,
                int(now * 10) % 2, scale=scale, smooth=False,
            ):
                self.assets.draw_atlas_animation(
                    screen, "preload:freeplay/icons/{}pixel".format(char), "idle", center,
                    int(now * 10) % 2, scale=scale, smooth=False)
