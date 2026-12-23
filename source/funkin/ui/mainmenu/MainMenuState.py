"""Main menu layout and atlas animations from MainMenuState.hx."""

from __future__ import annotations

import pygame

from funkin.save.Preferences import Preferences
from funkin.util.AssetRenderer import AssetRenderer
from funkin.util.AudioManager import AudioManager


MENU_ITEMS = (
    ("storymode", "mainmenu/storymode", 796, 181, 615, 122),
    ("freeplay", "mainmenu/freeplay", 635, 174, 484, 122),
    ("options", "mainmenu/options", 610, 163, 487, 111),
    ("credits", "mainmenu/credits", 522, 172, 439, 124),
)
MENU_SPACING = 160
MENU_SCROLL_FACTOR = 0.4
BACKGROUND_SCROLL_FACTOR = 0.17
CAMERA_FOLLOW_RATE = 0.06


class MainMenuState:
    """Source-layout main menu; custom chart loading is available with F2."""

    remembered_selected_index = 0

    def __init__(
        self,
        assets: AssetRenderer | None = None,
        audio_manager: AudioManager | None = None,
    ) -> None:
        self.assets = assets or AssetRenderer()
        self.audio_manager = audio_manager
        self.selected_index = min(
            self.remembered_selected_index, len(MENU_ITEMS) - 1
        )
        self.error_message: str | None = None
        self._exit_tick: int | None = None
        self._item_rects: list[pygame.Rect] = []
        self._camera_y: float | None = None
        self._last_camera_tick: int | None = None
        self._background_scaled: pygame.Surface | None = None
        self._background_scaled_size: tuple[int, int] | None = None

    @staticmethod
    def menu_positions(
        screen_size: tuple[int, int],
    ) -> list[tuple[int, int]]:
        screen_width, screen_height = screen_size
        top = (screen_height - MENU_SPACING * (len(MENU_ITEMS) - 1)) / 2
        return [
            (screen_width // 2, round(top + MENU_SPACING * index))
            for index in range(len(MENU_ITEMS))
        ]

    def handle_event(self, event: pygame.event.Event) -> str | None:
        if event.type == pygame.KEYDOWN:
            if event.key in (pygame.K_UP, pygame.K_w):
                self._select(self.selected_index - 1)
            elif event.key in (pygame.K_DOWN, pygame.K_s):
                self._select(self.selected_index + 1)
            elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                self._play_sound("confirmMenu", 0.7)
                return MENU_ITEMS[self.selected_index][0]
            elif event.key == pygame.K_F2:
                return "open_chart"
            elif event.key in (pygame.K_ESCAPE, pygame.K_q):
                self._play_sound("cancelMenu", 0.7)
                return "quit"

        if event.type == pygame.MOUSEMOTION:
            self._select_at(event.pos)
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            index = self._index_at(event.pos)
            if index is not None:
                if index == self.selected_index:
                    self._play_sound("confirmMenu", 0.7)
                    return MENU_ITEMS[index][0]
                self._select(index)
        return None

    def start_exit(self, now_tick: int) -> None:
        """startExitState(): other items fade out (0.4s quadOut), selected hides, magenta flickers."""
        self._exit_tick = now_tick

    def draw(self, screen: pygame.Surface, now_tick: int) -> None:
        screen_width, screen_height = screen.get_size()
        positions = self.menu_positions(screen.get_size())
        target_camera_y = positions[self.selected_index][1] - screen_height / 2
        if self._camera_y is None:
            self._camera_y = target_camera_y
        else:
            elapsed = (
                0.0
                if self._last_camera_tick is None
                else max(0.0, (now_tick - self._last_camera_tick) / 1000.0)
            )
            frame_alpha = 1 - (1 - CAMERA_FOLLOW_RATE) ** (elapsed * 60)
            self._camera_y += frame_alpha * (target_camera_y - self._camera_y)
        self._last_camera_tick = now_tick
        camera_y = self._camera_y
        assert camera_y is not None
        self._draw_background(screen, camera_y)
        fade = None
        if self._exit_tick is not None:
            seconds = (now_tick - self._exit_tick) / 1000.0
            fade = (1 - min(1.0, seconds / 0.4)) ** 2
            magenta = self.assets.load_image("preload:menuBGMagenta")
            if magenta is not None and self._background_scaled is not None and Preferences.get("flashingLights") and seconds < 1.1 and int(seconds / 0.15) % 2 == 0:
                scaled = pygame.transform.smoothscale(magenta, self._background_scaled.get_size())
                screen.blit(scaled, scaled.get_rect(center=self._background_scaled.get_rect(
                    center=(screen_width // 2, round(screen_height / 2 - camera_y * BACKGROUND_SCROLL_FACTOR))).center))

        self._item_rects = []
        for index, (action, atlas_path, selected_width, selected_height, idle_width, idle_height) in enumerate(MENU_ITEMS):
            world_x, world_y = positions[index]
            center = (
                world_x,
                round(world_y - camera_y * MENU_SCROLL_FACTOR),
            )
            selected = index == self.selected_index
            width = selected_width if selected else idle_width
            height = selected_height if selected else idle_height
            rect = pygame.Rect(0, 0, width, height)
            rect.center = center
            self._item_rects.append(rect)

            if fade is not None and selected:
                continue  # item.visible = false
            animation = "selected" if selected else "idle"
            frame_count = 3 if selected else 9
            frame_index = (now_tick * 24 // 1000) % frame_count
            target = screen
            if fade is not None:
                target = pygame.Surface(screen.get_size(), pygame.SRCALPHA)
            if not self.assets.draw_atlas_animation(
                target,
                "preload:" + atlas_path,
                action + " " + animation,
                center,
                frame_index,
            ):
                label = action.replace("mode", " mode").upper()
                text = self.assets.font(44).render(label, True, (255, 255, 255))
                screen.blit(text, text.get_rect(center=center))
            if fade is not None:
                target.set_alpha(round(255 * fade))
                screen.blit(target, (0, 0))

        if self.error_message:
            error = self.assets.font(18).render(
                self.error_message, True, (255, 90, 110)
            )
            screen.blit(error, error.get_rect(center=(screen_width // 2, screen_height - 24)))

    def _draw_background(self, screen: pygame.Surface, camera_y: float) -> None:
        screen_width, screen_height = screen.get_size()
        background = self.assets.load_image("preload:menuBG")
        if background is None:
            screen.fill((14, 12, 32))
            return

        target_width = round(screen_width * 1.2)
        target_size = (
            target_width,
            round(background.get_height() * target_width / background.get_width()),
        )
        if (
            self._background_scaled is None
            or self._background_scaled_size != target_size
        ):
            self._background_scaled = pygame.transform.smoothscale(
                background, target_size
            )
            self._background_scaled_size = target_size
        center = (
            screen_width // 2,
            round(screen_height / 2 - camera_y * BACKGROUND_SCROLL_FACTOR),
        )
        screen.blit(
            self._background_scaled,
            self._background_scaled.get_rect(center=center),
        )

    def _select(self, index: int) -> None:
        next_index = index % len(MENU_ITEMS)
        if next_index != self.selected_index:
            self._play_sound("scrollMenu", 0.4)
        self.selected_index = next_index
        self.remembered_selected_index = self.selected_index
        self.error_message = None

    def _play_sound(self, sound_name: str, volume: float) -> None:
        if self.audio_manager is not None:
            self.audio_manager.play_sound(sound_name, volume)

    def _index_at(self, position: tuple[int, int]) -> int | None:
        return next(
            (
                index
                for index, rect in enumerate(self._item_rects)
                if rect.collidepoint(position)
            ),
            None,
        )

    def _select_at(self, position: tuple[int, int]) -> int | None:
        index = self._index_at(position)
        if index is not None:
            self._select(index)
        return index
