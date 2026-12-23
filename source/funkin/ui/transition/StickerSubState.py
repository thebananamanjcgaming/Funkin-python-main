"""Sticker transition (StickerSubState.hx): stickers pop on (regenStickers), the
state switches underneath, then they peel off in the same order (degenStickers)."""

from __future__ import annotations

import json
import random

import pygame

SPAN = 0.9        # remapToRange(ind, 0, count, 0, 0.9)
POP = 2 / 24      # the last sticker waits 2 frames, then triggers the switch


class StickerTransition:
    def __init__(self, assets, audio=None) -> None:
        self.assets, self.audio = assets, audio
        self.mode: str | None = None  # None | "in" | "out"
        self.t0 = 0.0
        self.items: list[dict] = []
        self.sounds: list[str] = []
        self.paths: list[str] = []

    # -- pack / sound discovery (StickerPack.hx / StickerRegistry) ----------
    def _find_paths(self, pack: str | None) -> list[str]:
        root = self.assets.asset_root
        names = [pack] if pack else []
        for name in names + ["default"]:
            for file in root.glob("*/data/sticker*/{}.json".format(name)):
                try:
                    stickers = json.loads(file.read_text(encoding="utf-8")).get("stickers")
                except (OSError, ValueError):
                    continue
                if stickers:
                    return list(stickers)
        found = sorted(root.glob("*/images/transitionSwag/**/*.png"))  # fallback: every sticker image
        return [p.relative_to(root / p.relative_to(root).parts[0] / "images").with_suffix("").as_posix()
                for p in found]

    def _find_sounds(self) -> list[str]:
        folders = [d for d in (self.assets.asset_root / "shared" / "sounds" / "stickersounds").glob("*") if d.is_dir()]
        if not folders:
            return []
        folder = random.choice(folders)
        return ["stickersounds/{}/{}".format(folder.name, f.stem)
                for f in sorted(folder.iterdir()) if f.suffix in (".ogg", ".mp3", ".wav")]

    @property
    def available(self) -> bool:
        return bool(self.paths)

    @property
    def active(self) -> bool:
        return self.mode is not None

    def _images(self, path: str):
        return self.assets.load_image(path)

    # -- regenStickers -------------------------------------------------------
    def cover(self, now_ms: int, pack: str | None = None, size=(1280, 720)) -> None:
        self.paths, self.sounds = self._find_paths(pack), self._find_sounds()
        self.items = []
        if not self.paths:
            self.mode = None
            return
        width, height = size
        grid, x, y = [], -100.0, -100.0
        while x <= width:
            image = self._images(random.choice(self.paths))
            if image is not None:
                grid.append((image, x, y))
            x += (image.get_width() if image is not None else 150) * 0.5
            if x >= width and y <= height:
                x, y = -100.0, y + random.uniform(70, 120)
        random.shuffle(grid)
        last = self._images(random.choice(self.paths))
        if last is not None:
            grid.append((last, (width - last.get_width()) / 2, (height - last.get_height()) / 2))
        count = len(grid)
        for ind, (image, px, py) in enumerate(grid):
            angle = 0 if ind == count - 1 else random.randint(-60, 70)
            surf = pygame.transform.rotozoom(image, -angle, random.uniform(0.97, 1.02))
            center = (px + image.get_width() / 2, py + image.get_height() / 2)
            self.items.append({"rect": surf.get_rect(center=center), "surf": surf,
                               "timing": ind / count * SPAN, "played": False})
        self.mode, self.t0 = "in", now_ms / 1000.0

    # -- degenStickers -------------------------------------------------------
    def reveal(self, now_ms: int) -> None:
        if self.items:
            self.mode, self.t0 = "out", now_ms / 1000.0
            for item in self.items:
                item["played"] = False
        else:
            self.mode = None

    @property
    def covered(self) -> bool:
        """True once the last sticker has popped on: the state may switch now."""
        return not self.items or (self.mode == "in" and self._elapsed() >= self.items[-1]["timing"] + POP)

    @property
    def done(self) -> bool:
        return self.mode != "out" or self._elapsed() >= self.items[-1]["timing"]

    def _elapsed(self) -> float:
        return pygame.time.get_ticks() / 1000.0 - self.t0

    def draw(self, screen: pygame.Surface, now_ms: int) -> None:
        if self.mode is None:
            return
        elapsed = now_ms / 1000.0 - self.t0
        for item in self.items:
            if elapsed < item["timing"]:
                continue
            if not item["played"]:
                item["played"] = True
                if self.audio is not None and self.sounds:
                    self.audio.play_sound(random.choice(self.sounds), 1.0)
            if self.mode == "in":
                screen.blit(item["surf"], item["rect"])
            # mode "out": sticker i disappears at its own timing (visible = false)
        if self.mode == "out" and elapsed >= self.items[-1]["timing"]:
            self.mode, self.items = None, []
            return
        if self.mode == "out":
            for item in self.items:
                if elapsed < item["timing"]:
                    screen.blit(item["surf"], item["rect"])
