"""Beat-timed title intro and start prompt based on the Haxe TitleState."""

from __future__ import annotations

import math
import random

import pygame

from funkin.util.AssetRenderer import AssetRenderer
from funkin.util.AudioManager import AudioManager


try:  # optional: needed for the hue-shift (ColorSwap) effect
    import numpy as _np
except ImportError:  # pragma: no cover
    _np = None

# Konami-style code from TitleState.hx cheatArray: L R L R U D U D
CHEAT_CODE = ("left", "right", "left", "right", "up", "down", "up", "down")
DIRECTION_KEYS = {
    pygame.K_LEFT: "left", pygame.K_a: "left",
    pygame.K_RIGHT: "right", pygame.K_d: "right",
    pygame.K_UP: "up", pygame.K_w: "up",
    pygame.K_DOWN: "down", pygame.K_s: "down",
}
GAMEPAD_ACCEPT_BUTTONS = (0, 7)  # A and Start on common (Xbox-style) pads
TITLE_INTRO_DELAY_MS = 1000
TITLE_BEAT_MS = 60000.0 / 102.0
# Haxe switches state 2s after Enter. Main.py's 400 ms fade-out runs first,
# so signal 400 ms early to land the actual switch at 2s.
TITLE_CONFIRM_DURATION_MS = 2000 - 400
TITLE_FLASH_DURATION_MS = 1000


class TitleState:
    initialized = False

    def __init__(
        self,
        audio: AudioManager,
        assets: AssetRenderer | None = None,
        rng: random.Random | None = None,
    ) -> None:
        self.audio = audio
        self.assets = assets or AssetRenderer()
        self.rng = rng or random.Random()
        intro_path = self.assets.asset_root / "preload" / "data" / "introText.txt"
        if not intro_path.is_file():
            raise FileNotFoundError("Title intro text not found: {!s}".format(intro_path))
        self.intro_pairs = self._read_intro_pairs(
            intro_path.read_text(encoding="utf-8-sig")
        )
        if not self.intro_pairs:
            raise ValueError("Title intro text contains no valid intro pairs.")
        self.wacky_intro = self.rng.choice(self.intro_pairs)
        # StartTitleMenu.hxc: on only while the mod that ships these images is loaded
        self.nonsense = self.assets._resolve_path("preload:nonsenseLogo", ".png").is_file()

        self.started_at: int | None = None
        self.intro_music_started_at: int | None = None
        self.current_tick = 0
        self.last_beat = 0
        self.dance_left = False
        self.intro_complete = type(self).initialized
        self.skipped_intro = type(self).initialized
        self.intro_text: tuple[str, ...] | None = None
        self.intro_line_started_at: list[int] = []
        self.show_newgrounds = False
        self.newgrounds_logo_kind = "normal"
        self.flash_started_at: int | None = None
        self.confirm_started_at: int | None = None
        self.confirm_pending = False
        self.transition_complete = False
        self.menu_requested = False
        self.cheat_pos = 0
        self.cheat_active = False
        self.hue_shift = 0.0  # ColorSwap hue, in turns
        self._held: set[str] = set()
        pygame.joystick.init()  # JOY* events only arrive for opened joysticks
        self._joysticks = []
        for index in range(pygame.joystick.get_count()):
            joystick = pygame.joystick.Joystick(index)
            joystick.init()
            self._joysticks.append(joystick)

    def start(self, now_tick: int) -> None:
        self.started_at = now_tick
        self.current_tick = now_tick
        if type(self).initialized:
            self._start_intro(now_tick)

    def handle_event(self, event: pygame.event.Event, now_tick: int) -> str | None:
        if event.type == pygame.KEYDOWN:
            if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                self._press_enter(now_tick)
            elif event.key == pygame.K_ESCAPE:
                return "quit"
            direction = DIRECTION_KEYS.get(event.key)
            if direction is not None:
                self._held.add(direction)
                self._code_press(direction, now_tick)
        elif event.type == pygame.KEYUP:
            direction = DIRECTION_KEYS.get(event.key)
            if direction is not None:
                self._held.discard(direction)
        elif event.type == pygame.JOYBUTTONDOWN:
            # gamepad.justPressed.START || ACCEPT
            if event.button in GAMEPAD_ACCEPT_BUTTONS:
                self._press_enter(now_tick)
        elif event.type == pygame.JOYHATMOTION:
            x, y = event.value
            for name, active in (("left", x < 0), ("right", x > 0), ("up", y > 0), ("down", y < 0)):
                if active and name not in self._held:
                    self._code_press(name, now_tick)
                (self._held.add if active else self._held.discard)(name)
        return None

    def _code_press(self, direction: str, now_tick: int) -> None:
        """TitleState.codePress: a wrong press resets the code."""
        if not self.skipped_intro or self.cheat_active:
            return
        if direction == CHEAT_CODE[self.cheat_pos]:
            self.cheat_pos += 1
            if self.cheat_pos >= len(CHEAT_CODE):
                self._start_cheat(now_tick)
        else:
            self.cheat_pos = 0

    def _start_cheat(self, now_tick: int) -> None:
        self.cheat_active = True
        self.audio.play_cheat_music(now_tick)
        # restartTrack: the beat counter follows the new track from its start
        self.intro_music_started_at = now_tick
        self.last_beat = 0
        self.flash_started_at = now_tick  # camera.flash(WHITE, 1)
        self.audio.play_sound("confirmMenu", 0.7)

    def update(self, now_tick: int) -> str | None:
        elapsed_s = max(0.0, (now_tick - self.current_tick) / 1000.0) if self.current_tick else 0.0
        self.current_tick = now_tick
        if type(self).initialized:  # Haxe: volume < 0.8 && initialized -> += 0.5 * elapsed
            self.audio.nudge_music_volume(min(elapsed_s, 0.1))
        hue_direction = ("right" in self._held) - ("left" in self._held)
        if hue_direction:  # swagShader.update(+-elapsed * 0.1)
            self.hue_shift += hue_direction * min(elapsed_s, 0.1) * 0.1
        if self.confirm_pending:
            # Start the confirm sequence on update()'s own clock (the same one
            # the 2s transition timer is measured against).
            self.confirm_pending = False
            self.confirm_started_at = now_tick
            self.flash_started_at = now_tick
            self.audio.play_sound("confirmMenu", 0.7)
        if self.started_at is None:
            return None
        if (
            self.intro_music_started_at is None
            and now_tick - self.started_at >= TITLE_INTRO_DELAY_MS
        ):
            self._start_intro(now_tick)

        if self.intro_music_started_at is not None:
            beat = int((now_tick - self.intro_music_started_at) / TITLE_BEAT_MS)
            while self.last_beat < beat:
                self.last_beat += 1
                if self.skipped_intro:
                    self._on_title_beat()
                else:
                    self._on_beat(self.last_beat)
                    if self.skipped_intro:
                        self._on_title_beat()

        if (
            self.confirm_started_at is not None
            and (
                self.transition_complete
                or now_tick - self.confirm_started_at >= TITLE_CONFIRM_DURATION_MS
            )
            and not self.menu_requested
        ):
            self.transition_complete = True
            self.menu_requested = True
            return "main_menu"
        return None

    def draw(self, screen: pygame.Surface, now_tick: int) -> None:
        screen.fill((0, 0, 0))
        center_x = screen.get_width() // 2
        started_at = self.started_at if self.started_at is not None else now_tick
        layout_scale = min(screen.get_width() / 1280, screen.get_height() / 720)
        music_started_at = (
            self.intro_music_started_at
            if self.intro_music_started_at is not None
            else started_at
        )
        music_elapsed = max(0, now_tick - music_started_at)
        beat_frame = int((music_elapsed % TITLE_BEAT_MS) * 24 / 1000)
        logo_position = (
            round(-150 * layout_scale),
            round(-100 * layout_scale),
        )
        girlfriend_position = (
            round(screen.get_width() * 0.4),
            round(screen.get_height() * 0.07),
        )
        title_text_position = (
            round(100 * layout_scale),
            round(screen.get_height() * 0.8),
        )

        if not self.intro_complete:
            if self.show_newgrounds:
                self._draw_newgrounds_logo(screen, now_tick)
            self._draw_intro_text(screen, now_tick)
        else:
            turns = self.hue_shift % 1.0
            canvas = (
                pygame.Surface(screen.get_size(), pygame.SRCALPHA)
                if _np is not None and turns > 1e-4
                else screen
            )
            if self.nonsense:
                self._draw_nonsense_title(canvas, logo_position, music_elapsed, layout_scale)
            elif not self.assets.draw_atlas_animation(
                canvas,
                "preload:logoBumpin",
                "logo bumpin",
                logo_position,
                beat_frame,
                scale=layout_scale,
                top_left=True,
            ):
                self._draw_title_name(canvas, logo_position, layout_scale)
            girlfriend_frames = (
                list(range(15, 30))
                if self.dance_left
                else [30, *range(0, 15)]
            )
            if not self.nonsense:
                self.assets.draw_atlas_animation(
                  canvas,
                  "preload:gfDanceTitle",
                  "gfDance",
                  girlfriend_position,
                  beat_frame,
                  scale=layout_scale,
                  top_left=True,
                  frame_indices=girlfriend_frames,
                  looped=False,
              )
            animation = "confirm" if self.confirm_started_at is not None else "idle"
            frame = (
                max(0, now_tick - self.confirm_started_at) * 24 // 1000
                if self.confirm_started_at is not None
                else int(music_elapsed * 24 / 1000)
            )
            rendered_title_text = self.assets.draw_animate_asset(
                canvas,
                "preload:title-screen-text",
                [
                    {"name": "idle", "prefix": "Idle", "looped": True},
                    {"name": "confirm", "prefix": "Confirm"},
                ],
                animation,
                frame,
                title_text_position,
                scale=layout_scale,
                top_left=True,
            )
            if not rendered_title_text:
                self._draw_start_prompt(canvas, title_text_position, layout_scale)

            if canvas is not screen:
                self._hue_rotate(canvas, turns)
                screen.blit(canvas, (0, 0))

        self._draw_flash(screen, now_tick)

    @staticmethod
    def _hue_rotate(layer: pygame.Surface, turns: float) -> None:
        """ColorSwap hue shift: rotate RGB around the grey axis (alpha untouched)."""
        area = layer.get_bounding_rect()
        if _np is None or not area.width or not area.height:
            return
        angle = 2 * math.pi * turns
        c, s = math.cos(angle), math.sin(angle)
        matrix = _np.array(
            [
                [0.213 + 0.787 * c - 0.213 * s, 0.715 - 0.715 * c - 0.715 * s, 0.072 - 0.072 * c + 0.928 * s],
                [0.213 - 0.213 * c + 0.143 * s, 0.715 + 0.285 * c + 0.140 * s, 0.072 - 0.072 * c - 0.283 * s],
                [0.213 - 0.213 * c - 0.787 * s, 0.715 - 0.715 * c + 0.715 * s, 0.072 + 0.928 * c + 0.072 * s],
            ],
            dtype=_np.float32,
        )
        pixels = pygame.surfarray.pixels3d(layer.subsurface(area))
        shifted = pixels.astype(_np.float32) @ matrix.T
        pixels[...] = _np.clip(shifted, 0, 255).astype(_np.uint8)
        del pixels  # release the surface lock

    def _draw_newgrounds_logo(self, screen: pygame.Surface, now_tick: int) -> None:
        asset_name = {
            "classic": "newgrounds_logo_classic",
            "animated": "newgrounds_logo_animated",
            "normal": "newgrounds_logo",
        }[self.newgrounds_logo_kind]
        logo = self.assets.load_image("preload:{}".format(asset_name))
        if logo is None:
            return

        scale = 1.0
        if self.newgrounds_logo_kind == "animated":
            frame_width = min(600, logo.get_width())
            started_at = (
                self.intro_music_started_at
                if self.intro_music_started_at is not None
                else now_tick
            )
            frame = int(max(0, now_tick - started_at) * 4 / 1000)
            frame_count = max(1, logo.get_width() // frame_width)
            logo = logo.subsurface(
                pygame.Rect(
                    (frame % frame_count) * frame_width,
                    0,
                    frame_width,
                    logo.get_height(),
                )
            ).copy()
            scale = 0.55
        elif self.newgrounds_logo_kind == "normal":
            scale = 0.8

        target_size = (
            max(1, round(logo.get_width() * scale)),
            max(1, round(logo.get_height() * scale)),
        )
        if logo.get_size() != target_size:
            logo = pygame.transform.smoothscale(logo, target_size)
        x = (screen.get_width() - logo.get_width()) // 2
        y = round(screen.get_height() * 0.52)
        if self.newgrounds_logo_kind == "animated":
            y += 25
        screen.blit(logo, (x, y))

    def _draw_nonsense_title(self, canvas, logo_position, elapsed_ms: int, scale: float) -> None:
        frame = elapsed_ms * 24 // 1000
        atlas = self.assets._load_atlas("preload:nonsenseDanceTitle")
        dancer_height = 0
        if atlas:
            first = next(value for name, value in sorted(atlas[1].items()) if name.startswith("gfDance"))
            dancer_height = first.frame_height or first.height
        dancer_y = 720 - dancer_height + 132
        path = self.assets._resolve_path("preload:titleBackground", ".png")
        if path.is_file():
            strip = pygame.image.load(str(path))
            # (y, width factor): the right strip goes under the left one, as by zIndex
            for y, factor in ((dancer_y - 16, 1300), (dancer_y - 45, 530)):
                width = min(strip.get_width() * factor, 1290)
                size = (round(width * scale), round(strip.get_height() * scale))
                canvas.blit(pygame.transform.scale(strip, size), (round(-10 * scale), round(y * scale)))
        self.assets.draw_atlas_animation(
            canvas, "preload:nonsenseDanceTitle", "gfDance", (round(510 * scale), round(dancer_y * scale)),
            frame, scale=scale, top_left=True,
        )
        self.assets.draw_atlas_animation(
            canvas, "preload:nonsenseLogo", "logo bumpin", logo_position,
            frame, scale=scale, top_left=True,
        )

    def _draw_intro_text(self, screen: pygame.Surface, now_tick: int) -> None:
        if self.intro_text is None:
            return
        center_x = screen.get_width() // 2
        for index, line in enumerate(self.intro_text):
            started_at = (
                self.intro_line_started_at[index]
                if index < len(self.intro_line_started_at)
                else now_tick
            )
            frame = max(0, now_tick - started_at) * 24 // 1000
            self.assets.draw_atlas_text(
                screen,
                "preload:fonts/bold",
                line,
                (center_x, index * 60 + 200),
                frame_index=frame,
                centered=True,
            )

    def _draw_flash(self, screen: pygame.Surface, now_tick: int) -> None:
        if self.flash_started_at is None:
            return
        elapsed = now_tick - self.flash_started_at
        if elapsed < 0 or elapsed >= TITLE_FLASH_DURATION_MS:
            return
        alpha = round(255 * (1 - elapsed / TITLE_FLASH_DURATION_MS))
        flash = pygame.Surface(screen.get_size())
        flash.fill((255, 255, 255))
        flash.set_alpha(alpha)
        screen.blit(flash, (0, 0))

    def _press_enter(self, now_tick: int) -> None:
        if self.confirm_started_at is not None or self.confirm_pending:
            # Haxe: pressing Enter while transitioning goes to the menu now.
            if self.confirm_started_at is not None:
                self.transition_complete = True
                self.menu_requested = False  # let update() signal it again
            return
        if not self.intro_complete:
            if type(self).initialized:
                self._skip_intro(self.current_tick)
            return
        self.confirm_pending = True

    def _start_intro(self, now_tick: int) -> None:
        was_initialized = type(self).initialized
        self.intro_music_started_at = now_tick
        if not was_initialized:
            self.audio.play_menu_music(now_tick, title=True)
        if self.rng.random() < 0.01:
            self.newgrounds_logo_kind = "classic"
        elif self.rng.random() < 0.30:
            self.newgrounds_logo_kind = "animated"
        else:
            self.newgrounds_logo_kind = "normal"

        if was_initialized:
            self.intro_complete = True
            self.skipped_intro = True
            self.flash_started_at = now_tick
        else:
            type(self).initialized = True

    def _create_cool_text(self, lines: tuple[str, ...], beat: int) -> None:
        self.intro_text = lines
        started_at = self._intro_beat_tick(beat)
        self.intro_line_started_at = [started_at for _ in lines]

    def _add_more_text(self, text: str, beat: int) -> None:
        lines = self.intro_text or ()
        self.intro_text = (*lines, text.strip())
        self.intro_line_started_at.append(self._intro_beat_tick(beat))

    def _delete_cool_text(self) -> None:
        self.intro_text = None
        self.intro_line_started_at.clear()

    def _on_beat(self, beat: int) -> None:
        if self.nonsense:
            texts = {
                1: ("GabriGameYT",),
                3: ("GabriGameYT", "Presents"),
                5: ("OG Mod", "Made By"),
                7: ("OG Mod", "Made By", "This Cool Dude"),
                13: ("Vs",),
                14: ("Vs", "Nonsense"),
                15: ("Vs", "Nonsense", "VSlice Port Thingy"),
            }
            if beat in texts:
                self._create_cool_text(texts[beat], beat)
                self.show_newgrounds = self.show_newgrounds or beat == 7
                return
        if beat == 1:
            self._create_cool_text(("The", "Funkin Crew Inc"), beat)
        elif beat == 3:
            self._add_more_text("presents", beat)
        elif beat == 4:
            self._delete_cool_text()
        elif beat == 5:
            self._create_cool_text(("In association", "with"), beat)
        elif beat == 7:
            self._add_more_text("newgrounds", beat)
            self.show_newgrounds = True
        elif beat == 8:
            self._delete_cool_text()
            self.show_newgrounds = False
        elif beat == 9:
            self._create_cool_text((self.wacky_intro[0],), beat)
        elif beat == 11:
            self._add_more_text(self.wacky_intro[1], beat)
        elif beat == 12:
            self._delete_cool_text()
        elif beat == 13:
            self._add_more_text("Friday", beat)
        elif beat == 14:
            self._add_more_text(
                "Nigth" if self.wacky_intro[0] == "trending" else "Night",
                beat,
            )
        elif beat == 15:
            self._add_more_text("Funkin", beat)
        elif beat == 16:
            self._skip_intro(self.current_tick)

    def _skip_intro(self, now_tick: int) -> None:
        if self.skipped_intro:
            return
        self.intro_complete = True
        self.skipped_intro = True
        self._delete_cool_text()
        self.show_newgrounds = False
        self.flash_started_at = now_tick

    def _on_title_beat(self) -> None:
        self.dance_left = not self.dance_left
        if self.cheat_active and self.last_beat % 2 == 0:
            self.hue_shift += 0.125  # swagShader.update(0.125) on even beats

    def _intro_beat_tick(self, beat: int) -> int:
        started_at = self.intro_music_started_at
        if started_at is None:
            started_at = self.started_at or 0
        return started_at + math.ceil(beat * TITLE_BEAT_MS)

    def _draw_title_name(
        self,
        screen: pygame.Surface,
        position: tuple[int, int],
        scale: float,
    ) -> None:
        font = self.assets.font(max(24, round(100 * scale)))
        title = font.render("Friday Night Funkin'", True, (255, 255, 255))
        screen.blit(title, position)

    def _draw_start_prompt(
        self,
        screen: pygame.Surface,
        position: tuple[int, int],
        scale: float,
    ) -> None:
        font = self.assets.font(max(20, round(42 * scale)))
        prompt = font.render("Press Enter to Start", True, (255, 255, 255))
        screen.blit(prompt, position)

    @staticmethod
    def _read_intro_pairs(text: str) -> list[tuple[str, ...]]:
        pairs = [
            tuple(line.split("--"))
            for line in text.splitlines()
            if line != ""
        ]
        if any(len(pair) < 2 for pair in pairs):
            raise ValueError("Title intro text lines must contain '--'.")
        return pairs