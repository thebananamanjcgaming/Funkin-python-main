"""Thorns story-mode intro (thorns.hxc startCutscene): Senpai's explosion, then the dialogue.

Timeline (t = 0 when the cutscene starts; the red screen is already up from Roses' outro):
  0.3s steps   Senpai fades in, +0.15 alpha every 0.3s, until he is fully visible (2.1s)
  2.1s (=S0)   his 'Pre Explosion' animation (24fps) and the Senpai_Dies sound start
  S0 + 3.2s    fade to white over 1.4s, 8 steps (RetroCameraFade.fadeWhite)
  S0 + 4.6s    the red background turns white, Senpai is removed, white -> black over 0.8s, 8 steps
  sound ends   the stage fades in from black over 1.4s, 6 steps (RetroCameraFade.fadeBlack)
  + 1.6s       the 'thorns' conversation starts
ESC / ENTER / SPACE skips straight to the dialogue.
"""
from __future__ import annotations

import os

import pygame

from funkin.play.cutscene.dialogue.Conversation import (
    Conversation, Sparrow, _find_asset_roots, load_sound, play_sound, stepped,
)

RED = (255, 27, 49)
SENPAI_STEP_MS, SENPAI_STEP_ALPHA = 300, 0.15
SCALE = 6                      # Constants.PIXEL_ART_SCALE
PREFIX = "Senpai Pre Explosion instance 1"
WHITE_AT, WHITE_MS, WHITE_STEPS = 3200, 1400, 8
BLACK_AT, BLACK_MS, BLACK_STEPS = 4600, 800, 8
REVEAL_MS, REVEAL_STEPS, DIALOGUE_DELAY = 1400, 6, 1600
_SFX_AT = 7 * SENPAI_STEP_MS    # 7 ticks of 0.15 alpha reach 1.0 -> 2.1s


class ThornsIntro:
    overlay = True  # PlayState draws the stage first; this covers it, then reveals it

    def __init__(self, now, audio_manager=None, size=(1280, 720), **_):
        self.t0, self.size = now, size
        self._kw = {"audio_manager": audio_manager, "size": size}
        self.conv = None
        self._sfx = None
        self._sfx_started = False
        self._scaled: dict = {}
        self.frames = []
        for root in _find_asset_roots():
            base = os.path.join(root, "weeb", "senpaiCrazy")
            if os.path.exists(base + ".xml") and os.path.exists(base + ".png"):
                try:
                    self.frames = Sparrow(base).anim(PREFIX)
                except Exception as error:               # missing art must not block the song
                    print(f"[ThornsIntro] could not load senpaiCrazy: {error!r}")
                break
        snd = load_sound("Senpai_Dies")
        self.length_ms = int(snd.get_length() * 1000) if snd else 6000

    # ---- flow ------------------------------------------------------------
    @property
    def done(self):
        return self.conv is not None and self.conv.done

    def _reveal_at(self):
        return max(self.length_ms, BLACK_AT + BLACK_MS)

    def _start_dialogue(self, now):
        if self._sfx is not None:
            self._sfx.stop()
        self.conv = Conversation("thorns", now, **self._kw)

    def update(self, now):
        if self.conv is not None:
            self.conv.update(now)
            return
        t = now - self.t0
        if not self._sfx_started and t >= _SFX_AT:
            self._sfx_started = True
            self._sfx = play_sound("Senpai_Dies", 1.0)
        if t - _SFX_AT >= self._reveal_at() + DIALOGUE_DELAY:
            self._start_dialogue(now)

    # ---- input -----------------------------------------------------------
    def handle_keydown(self, key, now):
        if self.conv is not None:
            self.conv.handle_keydown(key, now)
        elif key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE, pygame.K_ESCAPE):
            self._start_dialogue(now)

    def handle_pointer_down(self, x, y, now):
        if self.conv is not None:
            self.conv.handle_pointer_down(x, y, now)

    # ---- draw ------------------------------------------------------------
    @staticmethod
    def _veil(screen, color, alpha):
        if alpha <= 0:
            return
        v = pygame.Surface(screen.get_size())
        v.fill(color)
        v.set_alpha(int(255 * min(alpha, 1.0)))
        screen.blit(v, (0, 0))

    def _draw_senpai(self, screen, t):
        if not self.frames:
            return
        ticks = t // SENPAI_STEP_MS
        alpha = min(1.0, SENPAI_STEP_ALPHA * ticks)
        if alpha <= 0:
            return
        s_ms = t - _SFX_AT
        index = 0 if s_ms < 0 else min(int(s_ms * 24 / 1000), len(self.frames) - 1)
        frame = self.frames[index]
        fw, fh = self.frames[0][4], self.frames[0][5]        # the sprite's box = first frame's source size
        _, surf, fx, fy, _, _ = frame
        w, h = screen.get_size()
        sw, sh = fw * SCALE, fh * SCALE                     # sprite box of the first frame, scaled
        left = (w - sw) / 2 + sw / 5                        # screenCenter(); x += width / 5
        top = (h - sh) / 2
        img = self._scaled.get(id(frame))
        if img is None:
            img = pygame.transform.scale(surf, (surf.get_width() * SCALE, surf.get_height() * SCALE))
            self._scaled[id(frame)] = img
        if alpha < 1.0:
            img.set_alpha(int(255 * alpha))
        else:
            img.set_alpha(255)
        screen.blit(img, (round(left + fx * SCALE), round(top + fy * SCALE)))

    def draw(self, screen, now):
        if self.conv is not None:
            self.conv.draw(screen, now)
            return
        t = now - self.t0
        s = t - _SFX_AT
        reveal = self._reveal_at()
        if s < BLACK_AT:                                   # red room with Senpai, then the white flash
            screen.fill(RED)
            self._draw_senpai(screen, t)
            if s >= WHITE_AT:
                self._veil(screen, (255, 255, 255), stepped((s - WHITE_AT) / WHITE_MS, WHITE_STEPS))
        elif s < reveal:                                   # white background fading to black, then black
            screen.fill((255, 255, 255))
            self._veil(screen, (0, 0, 0), stepped((s - BLACK_AT) / BLACK_MS, BLACK_STEPS))
        else:                                              # the stage appears out of black
            self._veil(screen, (0, 0, 0), 1.0 - stepped((s - reveal) / REVEAL_MS, REVEAL_STEPS))
