"""Volume tray (FunkinSoundTray.hx): '-' / '+' change volume, '0' mutes."""

from __future__ import annotations

import pygame

from funkin.save.Preferences import Preferences
from funkin.util import AudioManager as audio_module
from funkin.util.AssetRenderer import AssetRenderer
from funkin.util.MathUtil import smooth_lerp_precision

GRAPHIC_SCALE = 0.30
SHOW_SECONDS = 1.0
DOWN_KEYS = (pygame.K_MINUS, pygame.K_KP_MINUS)
UP_KEYS = (pygame.K_EQUALS, pygame.K_PLUS, pygame.K_KP_PLUS)
MUTE_KEYS = (pygame.K_0, pygame.K_KP0)


class VolumeTray:
    def __init__(self, audio=None, assets: AssetRenderer | None = None) -> None:
        self.audio = audio
        self.assets = assets or AssetRenderer()
        self.level = int(Preferences.get("volumeLevel"))
        self.muted = bool(Preferences.get("muted"))
        self._y = -200.0
        self._alpha = 0.0
        self._target_y = -200.0
        self._alpha_target = 0.0
        self._timer = 0.0
        self._last_tick: int | None = None
        self._apply()

    # -- input -------------------------------------------------------------
    def handle_key(self, key: int, now_tick: int) -> bool:
        if key in DOWN_KEYS:
            self.muted = False
            self.level = max(0, self.level - 1)
            self._changed(now_tick, "Voldown")
        elif key in UP_KEYS:
            self.muted = False
            self.level = min(10, self.level + 1)
            self._changed(now_tick, "VolMAX" if self.level == 10 else "Volup")
        elif key in MUTE_KEYS:
            self.muted = not self.muted
            self._changed(now_tick, None)
        else:
            return False
        return True

    def _changed(self, now_tick: int, sound: str | None) -> None:
        self._apply()
        Preferences.set("volumeLevel", self.level, flush=False)
        Preferences.set("muted", self.muted)
        self._timer = SHOW_SECONDS
        self._target_y = 10.0
        self._alpha_target = 1.0
        if sound and self.audio is not None:
            self.audio.play_sound("soundtray/" + sound)

    def _apply(self) -> None:
        audio_module.set_master_volume(0.0 if self.muted else self.level / 10.0)

    # -- drawing -----------------------------------------------------------
    def draw(self, screen: pygame.Surface, now_tick: int) -> None:
        elapsed = 0.0 if self._last_tick is None else max(0.0, (now_tick - self._last_tick) / 1000.0)
        self._last_tick = now_tick
        has_volume = not self.muted and self.level > 0
        if not has_volume:  # a muted tray stays on screen, like the original
            self._target_y, self._alpha_target = 10.0, 1.0
        elif self._timer > 0:
            self._timer -= elapsed
            if self._timer <= 0:
                self._target_y, self._alpha_target = -200.0, 0.0
        self._y = smooth_lerp_precision(self._y, self._target_y, elapsed, 0.768)
        self._alpha = smooth_lerp_precision(self._alpha, self._alpha_target, elapsed, 0.307)
        if self._alpha < 0.02:
            return
        tray = self._tray_surface()
        tray.set_alpha(int(255 * min(1.0, self._alpha)))
        screen.blit(tray, ((screen.get_width() - tray.get_width()) // 2, round(self._y)))

    def _tray_surface(self) -> pygame.Surface:
        shown = 0 if self.muted else self.level
        key = ("tray", shown)
        cache = self.__dict__.setdefault("_surfaces", {})
        surface = cache.get(key)
        if surface is not None:
            return surface
        box = self.assets.load_image("soundtray/volumebox")
        if box is not None:
            size = (round(box.get_width() * GRAPHIC_SCALE), round(box.get_height() * GRAPHIC_SCALE))
            surface = pygame.Surface(size, pygame.SRCALPHA)
            surface.blit(pygame.transform.smoothscale(box, size), (0, 0))
            for i in range(1, 11):
                bar = self.assets.load_image("soundtray/bars_{}".format(i))
                if bar is None:
                    continue
                scaled = pygame.transform.smoothscale(
                    bar, (round(bar.get_width() * GRAPHIC_SCALE), round(bar.get_height() * GRAPHIC_SCALE))
                )
                if i <= shown:
                    surface.blit(scaled, (9, 5))
        else:  # no art installed: plain bars
            surface = pygame.Surface((190, 60), pygame.SRCALPHA)
            pygame.draw.rect(surface, (0, 0, 0, 170), surface.get_rect(), border_radius=8)
            for i in range(10):
                color = (255, 255, 255) if i < shown else (90, 90, 90)
                pygame.draw.rect(surface, color, (14 + i * 16, 12 + (9 - i) * 3, 10, 18 + i * 3))
        cache[key] = surface
        return surface
