"""Port of funkin.ui.credits.CreditsState: the credits scroll."""
from __future__ import annotations

import sys
from dataclasses import dataclass
from enum import Enum

import pygame

from funkin.ui.credits.CreditsData import CreditsDataRole
from funkin.ui.credits.CreditsDataHandler import CreditsDataHandler
from funkin.util.AssetRenderer import AssetRenderer

FLX_WIDTH, FLX_HEIGHT = 1280, 720      # FlxG.width / FlxG.height
GAME_NOTCH_SIZE_X = 0                  # FullScreenScaleMode.gameNotchSize.x (no notch on desktop)


class CreditsSide(Enum):
    Left = 0
    Center = 1
    Right = 2


@dataclass
class CreditsEntry:
    data: CreditsDataRole
    lineIndexToBuild: int
    backerIndexToBuild: int
    hasBuiltHeader: bool
    hasBuiltBody: bool
    hasBuiltBackers: bool


class _CreditsLine:
    """The FlxText a creditsGroup member is."""

    def __init__(self) -> None:
        self.exists = True
        self.x = self.y = 0.0
        self.field_width = 0
        self.text = ""
        self.bold = False
        self.size = 24
        self.lines: list[str] = []

    @property
    def num_lines(self) -> int:
        return len(self.lines)


class CreditsState:
    """The state used to display the credits scroll."""

    # The padding on each side of the screen.
    SCREEN_PAD = 24
    # The font to use to display the text.
    CREDITS_FONT = "Consolas" if sys.platform == "win32" else ("Menlo" if sys.platform == "darwin" else "Courier New")
    CREDITS_FONT_SIZE = 24
    CREDITS_HEADER_FONT_SIZE = 32
    CREDITS_FONT_COLOR = (255, 255, 255)
    CREDITS_FONT_STROKE_COLOR = (0, 0, 0)
    # The speed the credits scroll at, in pixels per second.
    CREDITS_SCROLL_BASE_SPEED = 100.0
    # ...while accept or spacebar is held.
    CREDITS_SCROLL_FAST_SPEED = CREDITS_SCROLL_BASE_SPEED * 4.0
    # ...while the pause keybind is held.
    CREDITS_SCROLL_PAUSE_SPEED = 0.0

    def __init__(self, assets: AssetRenderer | None = None, audio_manager=None, credits_data_path=None) -> None:
        self.assets = assets or AssetRenderer()
        self.audio = audio_manager
        self.return_to_menu = False
        self.keys_enabled = True                       # FlxG.keys.enabled
        # The height the credits should start at / the width the credits should fill.
        self.STARTING_HEIGHT = FLX_HEIGHT
        self.FULL_WIDTH = FLX_WIDTH - (self.SCREEN_PAD * 2)
        self.scrollPaused = False
        self.credits_line_y = 0.0
        self._last_tick: int | None = None
        self._fonts: dict[tuple[int, bool], pygame.font.Font] = {}
        self.create()

    # ---- create ------------------------------------------------------------
    def create(self) -> None:
        self.backersToBuild: list[str] = CreditsDataHandler.fetch_backer_entries()
        self.entriesToBuild: list[CreditsEntry] = []
        for entry in CreditsDataHandler.get_credits_data().entries:
            self.entriesToBuild.append(
                CreditsEntry(
                    data=entry,
                    lineIndexToBuild=0,
                    backerIndexToBuild=0,
                    hasBuiltHeader=(entry.header is None),
                    hasBuiltBody=(len(entry.body) == 0),
                    hasBuiltBackers=(not entry.appendBackers or len(self.backersToBuild) == 0),
                )
            )

        # Background: built but never added in the original (add(bg) is commented out).

        # TODO (as in the original): make this use a recycled pool.
        self.creditsGroup: list[_CreditsLine] = []
        self.creditsGroup_x = max(GAME_NOTCH_SIZE_X, self.SCREEN_PAD)
        self.creditsGroup_y = float(self.STARTING_HEIGHT)

        # Music: freeplayRandom, starts at 0 and fades in to 0.8 over 6 seconds.
        if self.audio is not None:
            self.audio.play_music(
                "freeplayRandom", pygame.time.get_ticks(),
                loop=True, start_volume=0.0, fade_in_ms=6000, fade_to=0.8, restart=True,
            )

    # ---- building ------------------------------------------------------------
    def _font(self, size: int, bold: bool) -> pygame.font.Font:
        key = (size, bold)
        if key not in self._fonts:
            self._fonts[key] = pygame.font.SysFont(self.CREDITS_FONT.replace(" ", "").lower(), size, bold=bold)
        return self._fonts[key]

    def _wrap(self, text: str, font: pygame.font.Font, width: float) -> list[str]:
        """textField word wrap: break at spaces, and inside words that are wider than the field."""
        out: list[str] = []
        for paragraph in text.split("\n"):
            current = ""
            for word in paragraph.split(" "):
                candidate = word if not current else current + " " + word
                if font.size(candidate)[0] <= width:
                    current = candidate
                    continue
                if current:
                    out.append(current)
                current = ""
                while font.size(word)[0] > width and len(word) > 1:      # long word: split by character
                    cut = len(word)
                    while cut > 1 and font.size(word[:cut])[0] > width:
                        cut -= 1
                    out.append(word[:cut])
                    word = word[cut:]
                current = word
            out.append(current)
        return out

    def buildCreditsEntryLine(self, entry: CreditsEntry) -> None:
        if not entry.hasBuiltHeader:
            header = self.buildCreditsLine(entry.data.header, self.credits_line_y, True, CreditsSide.Left)
            self.credits_line_y += self.CREDITS_HEADER_FONT_SIZE + (header.num_lines * self.CREDITS_HEADER_FONT_SIZE)
            entry.hasBuiltHeader = True
            return

        if not entry.hasBuiltBody:
            line_data = entry.data.body[entry.lineIndexToBuild]
            line = self.buildCreditsLine(line_data.line, self.credits_line_y, False, CreditsSide.Left)
            self.credits_line_y += self.CREDITS_FONT_SIZE * line.num_lines
            entry.lineIndexToBuild += 1
            if entry.lineIndexToBuild >= len(entry.data.body):
                entry.hasBuiltBody = True
            return

        if not entry.hasBuiltBackers:
            backer = self.backersToBuild[entry.backerIndexToBuild]
            self.buildCreditsLine(backer, self.credits_line_y, False, CreditsSide.Left)
            self.credits_line_y += self.CREDITS_FONT_SIZE
            entry.backerIndexToBuild += 1
            if entry.backerIndexToBuild >= len(self.backersToBuild):
                entry.hasBuiltBackers = True
            return

    def buildCreditsLine(self, text: str, y_pos: float, header: bool, side: CreditsSide = CreditsSide.Center) -> _CreditsLine:
        # CreditsSide.Center: Full screen width, Left: Left half of screen, Right: Right half of screen
        x_pos = (self.FULL_WIDTH / 2) if side == CreditsSide.Right else 0
        width = self.FULL_WIDTH if side == CreditsSide.Center else (self.FULL_WIDTH / 2)
        size = self.CREDITS_HEADER_FONT_SIZE if header else self.CREDITS_FONT_SIZE

        # creditsGroup.recycle(() -> new FlxText())
        credits_line = next((m for m in self.creditsGroup if not m.exists), None)
        if credits_line is None:
            credits_line = _CreditsLine()
            self.creditsGroup.append(credits_line)
        credits_line.exists = True
        credits_line.x = x_pos + self.creditsGroup_x
        credits_line.y = y_pos + self.creditsGroup_y
        credits_line.field_width = width
        credits_line.text = text
        credits_line.bold = header
        credits_line.size = size
        credits_line.lines = self._wrap(text, self._font(size, header), width)
        return credits_line

    @staticmethod
    def _height(line: _CreditsLine, font: pygame.font.Font) -> float:
        return line.num_lines * font.get_linesize() + 4        # FlxText: textHeight + gutter

    def killOffScreenLines(self) -> None:
        for credits_line in self.creditsGroup:
            if credits_line.exists:
                font = self._font(credits_line.size, credits_line.bold)
                if credits_line.y + self._height(credits_line, font) <= 0:
                    credits_line.exists = False                    # kill()

    def buildNextLine(self) -> None:
        # no more entriesToBuild
        if len(self.entriesToBuild) == 0:
            return
        # line is off-screen
        if self.creditsGroup_y + self.credits_line_y >= FLX_HEIGHT:
            return
        entry = self.entriesToBuild[0]
        self.buildCreditsEntryLine(entry)
        # check if everything has been built
        if not entry.hasBuiltHeader or not entry.hasBuiltBody or not entry.hasBuiltBackers:
            return
        self.entriesToBuild.pop(0)
        # offset that each entry has
        self.credits_line_y += self.CREDITS_FONT_SIZE * 2.5

    # ---- update --------------------------------------------------------------
    def handle_event(self, event: pygame.event.Event) -> None:
        if not self.keys_enabled:
            return
        if event.type == pygame.KEYDOWN and event.key in (pygame.K_ESCAPE, pygame.K_BACKSPACE):  # controls.BACK_P
            self.exit()

    def update(self, now_tick: int) -> None:
        elapsed = 0.0
        if self._last_tick is not None:
            elapsed = min(0.1, max(0.0, (now_tick - self._last_tick) / 1000.0))   # FlxG.maxElapsed
        self._last_tick = now_tick

        self.killOffScreenLines()
        self.buildNextLine()

        if not self.scrollPaused:
            keys = pygame.key.get_pressed() if self.keys_enabled else None
            if keys is not None and (keys[pygame.K_RETURN] or keys[pygame.K_SPACE]):
                self._scroll(self.CREDITS_SCROLL_FAST_SPEED * elapsed)
            elif keys is not None and (keys[pygame.K_LSHIFT] or keys[pygame.K_RSHIFT]):     # controls.PAUSE || SHIFT
                self._scroll(self.CREDITS_SCROLL_PAUSE_SPEED * elapsed)
            else:
                self._scroll(self.CREDITS_SCROLL_BASE_SPEED * elapsed)
        if self.hasEnded():
            self.exit()

    def _scroll(self, delta: float) -> None:
        """creditsGroup.y -= delta (the members move with the group)."""
        self.creditsGroup_y -= delta
        for credits_line in self.creditsGroup:
            credits_line.y -= delta

    def hasEnded(self) -> bool:
        return not any(m.exists for m in self.creditsGroup) and len(self.entriesToBuild) == 0

    def exit(self) -> None:
        self.keys_enabled = False                               # FlxG.keys.enabled = false
        self.return_to_menu = True                              # FlxG.switchState(() -> new MainMenuState())

    # ---- draw ----------------------------------------------------------------
    def draw(self, screen: pygame.Surface, now_tick: int) -> None:
        screen.fill((0, 0, 0))
        for credits_line in self.creditsGroup:
            if not credits_line.exists:
                continue
            font = self._font(credits_line.size, credits_line.bold)
            step = font.get_linesize()
            for i, text in enumerate(credits_line.lines):
                if not text:
                    continue
                x, y = round(credits_line.x) + 2, round(credits_line.y) + 2 + i * step
                if y > FLX_HEIGHT or y + step < 0:
                    continue
                outline = font.render(text, True, self.CREDITS_FONT_STROKE_COLOR)
                for dx in (-1, 0, 1):                           # FlxTextBorderStyle.OUTLINE, size 1
                    for dy in (-1, 0, 1):
                        if dx or dy:
                            screen.blit(outline, (x + dx, y + dy))
                screen.blit(font.render(text, True, self.CREDITS_FONT_COLOR), (x, y))
