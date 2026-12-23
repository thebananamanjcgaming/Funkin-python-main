"""Week 7 Ugh / Guns intro cutscenes: the sound sequence over the stage.

Your assets lack the tankTalk sprite sheets, so this plays the voice lines in order
(durations read from the files) while the stage is drawn behind. ENTER/SPACE/ESC skips.
"""
from __future__ import annotations

import os

import pygame

SOUND_CUTSCENES = {
    "ugh": ["wellWellWell", "bfBeep", "killYou"],
    "guns": ["tankSong2"],
}
GAP_MS = 350


def _find_sound(name):
    try:
        from funkin.modding.PolymodHandler import PolymodHandler
        mod = PolymodHandler.find_sound(name)
        if mod:
            return mod
    except Exception:
        pass
    d = os.path.dirname(os.path.abspath(__file__))
    for _ in range(8):
        for sub in ("assets/week7/sounds", "assets/shared/sounds", "assets/preload/sounds", "assets/sounds"):
            for ext in (".ogg", ".mp3", ".wav"):
                p = os.path.join(d, *sub.split("/"), name + ext)
                if os.path.exists(p):
                    return p
        d = os.path.dirname(d)
    return None


class SoundCutscene:
    overlay = True  # PlayState draws the stage behind it

    def __init__(self, song_id: str, now: int, **_):
        self.t0, self.finished = now, False
        self.steps = []        # (start_ms, Sound)
        t = 500.0
        for name in SOUND_CUTSCENES.get(song_id, []):
            p = _find_sound(name)
            if not p or not pygame.mixer.get_init():
                print(f"[SoundCutscene] sound '{name}' not found or mixer off")
                continue
            try:
                snd = pygame.mixer.Sound(p)
            except pygame.error:
                continue
            self.steps.append((t, snd))
            t += snd.get_length() * 1000 + GAP_MS
        self.end_ms = t
        self.played = 0
        if not self.steps:
            self.finished = True

    @property
    def done(self):
        return self.finished

    def _finish(self):
        self.finished = True
        for _, s in self.steps:
            s.stop()

    def update(self, now):
        if self.finished:
            return
        t = now - self.t0
        while self.played < len(self.steps) and t >= self.steps[self.played][0]:
            self.steps[self.played][1].play()
            self.played += 1
        if t >= self.end_ms:
            self._finish()

    def handle_keydown(self, key, now):
        if key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE, pygame.K_ESCAPE):
            self._finish()

    def handle_pointer_down(self, x, y, now):
        self._finish()

    def draw(self, screen, now):
        pass