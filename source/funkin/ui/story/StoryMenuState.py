"""Story week selection, ported 1:1 from source/funkin/ui/story/StoryMenuState.hx.

Mirrors the original layout, animation, audio and score behavior exactly:
- Black overlay band behind the background (create() line 161-163).
- Background color fade between simple backgrounds (updateBackground()).
- Level titles repositioned with smoothLerpPrecision(0.451) and the same
  targetY math from repositionTitles() (line 732-759).
- Difficulty sprite slide-in tween (buildDifficultySprite, 0.07s).
- Arrow idle/press animation frames, positions x=410/y=35 from right.
- LEVEL SCORE text with the money-format lerp (0.307) from update() line 316.
- Level title flashing on confirm (LevelTitle.hx), 20fps alternation.
- Props positioned at 0.25-width intervals with danceEvery beat animations.
- SFX: scrollMenu 0.4 vol on change, confirmMenu on select, cancelMenu on back.
"""

from __future__ import annotations

import json
import re
import sys
import traceback
from pathlib import Path

import pygame

from funkin.data.song.SongRegistry import LoadedSong, SongRegistry
from funkin.util.AssetRenderer import AssetRenderer, DEFAULT_ASSET_ROOT
from funkin.util.MathUtil import smooth_lerp_precision


LEVEL_DATA_ROOT = DEFAULT_ASSET_ROOT / "preload" / "data" / "levels"
SONG_DATA_ROOT = DEFAULT_ASSET_ROOT / "preload" / "data" / "songs"
DIFFICULTY_ORDER = ("easy", "normal", "hard")
HEX_COLOR = re.compile(r"^#([0-9a-fA-F]{6})$")

# StoryMenuState.hx create() layout constants.
BG_Y = 56
BG_HEIGHT = 400
TRACKS_RGB = (0xE5, 0x57, 0x77)
SCORE_TEXT_SIZE = 32
SFX_SCROLL_VOLUME = 0.4
SCORE_LERP_RATE = 0.307
TITLE_SPACING_MIN = 125
TITLE_SPACING_PAD = 20
DIFFICULTY_TWEEN_MS = 70
CONFIRM_DELAY_MS = 1000
SCORE_SNAP_DISTANCE = 10
# Posted when the confirm hold ends and ``pending_song`` is ready, so a game
# loop that only checks the menu when an event arrives still wakes up.
try:
    WEEK_READY_EVENT = pygame.event.custom_type()
except AttributeError:  # pygame < 2.0.1
    WEEK_READY_EVENT = pygame.USEREVENT + 1
MENU_BPM = 102.0  # freakyMenu tempo, drives prop dance timing
TITLE_CLIP_TOP = BG_Y + BG_HEIGHT  # level titles are scissored below the banner


class StoryMenuState:
    """Select a bundled week and difficulty, then play the whole week.

    Selecting a week builds a playlist from the level's ``songs`` list. The
    first song is handed over through ``pending_song``; when a song ends the
    play state should call ``next_song_in_week()`` until it returns ``None``
    (week finished), then return to this menu.
    """

    def __init__(
        self,
        assets: AssetRenderer | None = None,
        level_data_root: Path = LEVEL_DATA_ROOT,
        song_data_root: Path = SONG_DATA_ROOT,
        audio_manager=None,
    ) -> None:
        self.assets = assets or AssetRenderer()
        self.audio_manager = audio_manager
        self.level_data_root = Path(level_data_root)
        self.song_data_root = Path(song_data_root)
        self.levels = self.discover_levels(self.level_data_root)
        self.selected_index = next(
            (
                index
                for index, level in enumerate(self.levels)
                if level["id"] == "tutorial"
            ),
            0,
        )
        self._difficulty_cache: dict[str, list[str]] = {}
        self.difficulties = (
            self._difficulties_for(self.levels[self.selected_index])
            if self.levels
            else ["normal"]
        )
        self.difficulty_index = (
            self.difficulties.index("normal")
            if "normal" in self.difficulties
            else 0
        )
        self.return_to_menu = False
        self.error_message: str | None = None
        self._level_rects: list[tuple[int, pygame.Rect]] = []
        self._left_arrow = pygame.Rect(870, 480, 48, 85)
        self._right_arrow = pygame.Rect(1245, 480, 47, 85)
        self._level_title_positions: list[float] | None = None
        self._last_title_tick: int | None = None
        self._high_score = 0
        self._high_score_lerp = 0
        self._difficulty_tween: tuple[float, float, int] | None = None
        self._difficulty_sprites: dict[str, tuple[pygame.Surface, tuple[int, int]]] = {}
        self._confirm_at: int | None = None
        self._bg_fade: tuple[float, float, float, float, int] | None = None
        self._level_props: list[dict] = []
        self._selected_at: int | None = None
        self._pending_song: LoadedSong | None = None
        self._last_score_tick: int | None = None
        self._held_arrows: set[str] = set()
        self._reported_errors: set[str] = set()
        # Week playlist state (set by _begin_week, cleared by end_week).
        self._week_songs: list[str] = []
        self._week_index = -1
        self._week_difficulty = "normal"
        self._refresh_level_score()

    @staticmethod
    def discover_levels(level_data_root: Path) -> list[dict]:
        levels = []
        from funkin.modding.PolymodHandler import PolymodHandler
        # base game weeks first, then each loaded mod's data/levels (same id = mod replaces it)
        paths = list(Path(level_data_root).glob("*.json"))
        for mod_dir in PolymodHandler.find_dirs("data/levels"):
            paths += list(Path(mod_dir).glob("*.json"))
        seen_ids = {}
        for path in paths:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            if not isinstance(data, dict):
                raise ValueError("level data root must be an object: {}".format(path))
            if data.get("visible", True) is False:
                continue
            songs = data.get("songs", [])
            if not isinstance(songs, list) or not songs:
                continue
            data["id"] = path.stem
            data["songs"] = [song for song in songs if isinstance(song, str)]
            if data["songs"]:
                if path.stem in seen_ids:
                    levels[seen_ids[path.stem]] = data
                else:
                    seen_ids[path.stem] = len(levels)
                    levels.append(data)

        def sort_key(level: dict) -> tuple[int, int, str]:
            level_id = level["id"]
            if level_id == "tutorial":
                return (0, 0, level_id)
            match = re.fullmatch(r"week(\d+)", level_id)
            if match:
                return (1, int(match.group(1)), level_id)
            if level_id == "weekend1":
                return (2, 1, level_id)
            return (3, 0, level_id.casefold())

        return sorted(levels, key=sort_key)

    @property
    def selected_level(self) -> dict | None:
        if not self.levels:
            return None
        return self.levels[self.selected_index]

    @property
    def selected_difficulty(self) -> str:
        return self.difficulties[self.difficulty_index]

    @property
    def pending_song(self) -> LoadedSong | None:
        """First song of the week, available once the confirm transition ends.

        Reading it consumes it and unlocks the menu, so coming back to this
        state later (after the week) works normally.
        """
        song = self._pending_song
        if song is not None:
            self._pending_song = None
            self._selected_at = None
            self._confirm_at = None
        return song

    @property
    def week_active(self) -> bool:
        return bool(self._week_songs)

    @property
    def has_next_song_in_week(self) -> bool:
        return self.week_active and self._week_index + 1 < len(self._week_songs)

    @property
    def current_week_song_id(self) -> str | None:
        if not self.week_active or self._week_index < 0:
            return None
        return self._week_songs[self._week_index]

    def end_week(self) -> None:
        """Drop the playlist (week finished, or the player quit to the menu)."""
        self._week_songs = []
        self._week_index = -1

    def next_song_in_week(self) -> LoadedSong | None:
        """Load the next song of the active week at the week's difficulty.

        Returns None when the week is over (or a chart failed to load; the
        reason is in ``error_message``). The playlist is cleared in that case.
        """
        if not self.has_next_song_in_week:
            self.end_week()
            return None
        self._week_index += 1
        song = self._load_song(
            self._week_songs[self._week_index], self._week_difficulty
        )
        if song is None:
            self.end_week()
        return song

    def handle_event(self, event: pygame.event.Event) -> LoadedSong | None:
        # Releases are tracked even while locked so no arrow stays "pressed".
        if event.type == pygame.KEYUP:
            if event.key in (pygame.K_LEFT, pygame.K_a):
                self._held_arrows.discard("left")
            elif event.key in (pygame.K_RIGHT, pygame.K_d):
                self._held_arrows.discard("right")
        elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
            self._held_arrows.clear()
        if self._selected_at is not None:
            return None
        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                self._go_back()
            elif event.key in (pygame.K_UP, pygame.K_w):
                self._change_level(-1)
            elif event.key in (pygame.K_DOWN, pygame.K_s):
                self._change_level(1)
            elif event.key in (pygame.K_LEFT, pygame.K_a):
                self._held_arrows.add("left")
                self._change_difficulty(-1)
            elif event.key in (pygame.K_RIGHT, pygame.K_d):
                self._held_arrows.add("right")
                self._change_difficulty(1)
            elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                self._select_level()
        if event.type == pygame.MOUSEWHEEL:
            self._change_level(-max(-1, min(1, event.y)))
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            if self._left_arrow.collidepoint(event.pos):
                self._held_arrows.add("left")
                self._change_difficulty(-1)
            elif self._right_arrow.collidepoint(event.pos):
                self._held_arrows.add("right")
                self._change_difficulty(1)
            else:
                for index, rect in self._level_rects:
                    if rect.collidepoint(event.pos):
                        if index == self.selected_index:
                            self._select_level()
                        else:
                            self._change_level(index - self.selected_index)
                        break
        return None

    def _go_back(self) -> None:
        if self._selected_at is not None:
            return
        if self.audio_manager is not None:
            self.audio_manager.play_sound("cancelMenu")
        self.return_to_menu = True

    def _select_level(self) -> None:
        level = self.selected_level
        if level is None:
            return
        self._selected_at = pygame.time.get_ticks()
        if self.audio_manager is not None:
            self.audio_manager.play_sound("confirmMenu")
        self._confirm_at = self._selected_at

    def _change_level(self, amount: int) -> None:
        if not self.levels:
            return
        previous_id = self.levels[self.selected_index]["id"]
        self.selected_index = (self.selected_index + amount) % len(self.levels)
        current_id = self.levels[self.selected_index]["id"]
        if current_id != previous_id and self.audio_manager is not None:
            self.audio_manager.play_sound("scrollMenu", SFX_SCROLL_VOLUME)
        # Each week has its own set of charted difficulties.
        previous_difficulty = self.selected_difficulty
        self.difficulties = self._difficulties_for(self.levels[self.selected_index])
        if previous_difficulty in self.difficulties:
            self.difficulty_index = self.difficulties.index(previous_difficulty)
        elif "normal" in self.difficulties:
            self.difficulty_index = self.difficulties.index("normal")
        else:
            self.difficulty_index = 0
        self._refresh_level_score()
        self.error_message = None

    def _change_difficulty(self, amount: int) -> None:
        if not self.difficulties:
            return
        if amount != 0:
            previous = self.selected_difficulty
            self.difficulty_index = (self.difficulty_index + amount) % len(
                self.difficulties
            )
            if self.selected_difficulty != previous:
                if self.audio_manager is not None:
                    self.audio_manager.play_sound("scrollMenu", SFX_SCROLL_VOLUME)
                self._difficulty_tween = (
                    pygame.time.get_ticks(),
                    0.0,
                    1,
                )
        self._refresh_level_score()
        self.error_message = None

    def draw(
        self,
        screen: pygame.Surface,
        now_tick: int,
    ) -> None:
        # selectLevel() transition: 1s hold with flashing title, then start.
        if (
            self._selected_at is not None
            and self._pending_song is None
            and now_tick - self._selected_at >= CONFIRM_DELAY_MS
        ):
            self._begin_week()
        screen.fill((0, 0, 0))
        width, height = screen.get_size()
        level = self.selected_level
        if level is None:
            self._draw_error(screen, "NO STORY LEVELS FOUND")
            return

        self._guarded("background", self._draw_background, screen, level, now_tick)
        self._guarded("props", self._draw_props, screen, level, now_tick)
        self._guarded("titles", self._draw_level_titles, screen, now_tick)
        self._guarded("tracklist", self._draw_tracklist, screen, level)
        self._guarded("difficulty", self._draw_difficulty, screen, now_tick)
        self._guarded("score", self._draw_score_text, screen, level, now_tick)
        self._draw_error(screen)

        # Fade to black during the confirm hold (drawn last so it covers the menu).
        if self._selected_at is not None:
            progress = min(1.0, (now_tick - self._selected_at) / CONFIRM_DELAY_MS)
            alpha = max(0, min(255, round(255 * progress)))
            overlay = pygame.Surface(screen.get_size(), pygame.SRCALPHA)
            overlay.fill((0, 0, 0, alpha))
            screen.blit(overlay, (0, 0))

    def _guarded(self, label: str, draw_fn, screen, *args) -> None:
        """Run one draw section so a bad week's data can't take the game down.

        The traceback is printed once per distinct failure and the message is
        shown on screen; the clip rect is always restored.
        """
        clip = screen.get_clip()
        try:
            draw_fn(screen, *args)
        except Exception as error:  # noqa: BLE001 - keep the menu alive
            screen.set_clip(clip)
            level = self.selected_level
            key = "{}:{}:{}".format(
                level["id"] if level else "?", label, type(error).__name__
            )
            if key not in self._reported_errors:
                self._reported_errors.add(key)
                print("StoryMenuState {} failed:".format(key), file=sys.stderr)
                traceback.print_exc()
            self.error_message = "{} draw failed: {}".format(label, error)
        finally:
            screen.set_clip(clip)

    def _draw_background(
        self, screen: pygame.Surface, level: dict, now_tick: int
    ) -> None:
        width, _ = screen.get_size()
        background = level.get("background", "#F9CF51")
        match = HEX_COLOR.match(background) if isinstance(background, str) else None
        color = (
            (
                int(match.group(1)[:2], 16),
                int(match.group(1)[2:4], 16),
                int(match.group(1)[4:], 16),
            )
            if match
            else None
        )
        rect = pygame.Rect(0, BG_Y, width, BG_HEIGHT)
        if color is not None:
            if self._bg_fade is not None:
                fade = self._bg_fade
                start_color, end_color, started, duration_ms, _ = fade
                progress = min(1.0, (now_tick - started) / duration_ms)
                mixed = tuple(
                    round(a + (b - a) * progress)
                    for a, b in zip(start_color, end_color)
                )
                pygame.draw.rect(screen, mixed, rect)
                if progress >= 1.0:
                    self._bg_fade = None
            else:
                pygame.draw.rect(screen, color, rect)
        elif isinstance(background, str):
            image = self.assets.load_image("preload:" + background)
            if image is not None:
                screen.blit(image, rect.topleft)

    def _draw_props(self, screen, level, now_tick) -> None:
        width, _ = screen.get_size()
        props = level.get("props", [])
        if not isinstance(props, list):
            return
        for index, prop in enumerate(props):
            if not isinstance(prop, dict):
                continue
            asset_path = prop.get("assetPath")
            if not isinstance(asset_path, str):
                continue
            offsets = prop.get("offsets", [0, 0])
            if not isinstance(offsets, list) or len(offsets) < 2:
                offsets = [0, 0]
            x = round(float(offsets[0]) + width * 0.25 * index)
            y = round(float(offsets[1]))
            scale = float(prop.get("scale", 1.0))
            animations = prop.get("animations", [])
            if not isinstance(animations, list):
                animations = []
            dance_every = int(prop.get("danceEvery", 0) or 0)
            animation = (
                animations[0] if animations and isinstance(animations[0], dict) else {}
            )
            prefix = animation.get("prefix", "idle0")
            if not isinstance(prefix, str):
                prefix = "idle0"
            frame = now_tick * 24 // 1000
            confirming = False
            if self._selected_at is not None:
                confirm = next(
                    (
                        anim
                        for anim in animations
                        if isinstance(anim, dict)
                        and anim.get("name") == "confirm"
                        and isinstance(anim.get("prefix"), str)
                    ),
                    None,
                )
                if confirm is not None:
                    confirming = True
                    prefix = confirm["prefix"]
                    frame = (now_tick - self._selected_at) * 24 // 1000
            if dance_every > 0 and not confirming:
                # Bopper-style beat dance: alternate frames every danceEvery beats.
                beat_length = 60000.0 / MENU_BPM
                beat_index = int(now_tick / beat_length) // dance_every
                frame = beat_index % 2
            try:
                self.assets.draw_atlas_animation(
                    screen,
                    "preload:" + asset_path,
                    prefix,
                    (x, y),
                    frame,
                    scale=scale,
                    top_left=True,
                )
            except (ValueError, pygame.error) as error:
                # e.g. "subsurface rectangle outside surface area" from the
                # renderer cropping a sprite that hangs off the screen edge.
                # Skip just this prop and say exactly which one it was.
                key = "prop:{}:{}:{}".format(level["id"], asset_path, prefix)
                if key not in self._reported_errors:
                    self._reported_errors.add(key)
                    print(
                        "StoryMenuState prop failed: level={} asset={} prefix={} "
                        "pos=({}, {}) scale={} frame={} -> {}".format(
                            level["id"], asset_path, prefix, x, y, scale, frame, error
                        ),
                        file=sys.stderr,
                    )
                    traceback.print_exc()

    def _draw_level_titles(self, screen, now_tick) -> None:
        width, _ = screen.get_size()
        self._level_rects = []
        max_width = min(600, width - 80)
        title_data: list[tuple[pygame.Surface | None, tuple[int, int]]] = []
        for level in self.levels:
            title_path = level.get("titleAsset")
            image = (
                self.assets.load_image("preload:" + title_path)
                if isinstance(title_path, str)
                else None
            )
            if image is None:
                # No title art: fall back to the week name so it stays selectable.
                label = self.assets.font(48).render(
                    str(level.get("name", level["id"])).upper(),
                    True,
                    (255, 255, 255),
                )
                title_data.append((label, label.get_size()))
                continue
            scale = min(1.0, max_width / image.get_width())
            size = (
                max(1, round(image.get_width() * scale)),
                max(1, round(image.get_height() * scale)),
            )
            title_data.append(
                (self.assets.scaled_image("preload:" + title_path, size), size)
            )

        if (
            self._level_title_positions is None
            or len(self._level_title_positions) != len(title_data)
        ):
            self._level_title_positions = [466.0] * len(title_data)
        title_positions = self._level_title_positions
        assert title_positions is not None
        elapsed = (
            0.0
            if self._last_title_tick is None
            else max(0.0, (now_tick - self._last_title_tick) / 1000.0)
        )
        self._last_title_tick = now_tick

        # repositionTitles() target math (StoryMenuState.hx:732-759).
        target_positions = [0.0] * len(title_data)
        target_positions[self.selected_index] = 480.0
        for index in range(self.selected_index - 1, -1, -1):
            height = title_data[index][1][1]
            target_positions[index] = target_positions[index + 1] - max(
                height + TITLE_SPACING_PAD, TITLE_SPACING_MIN
            )
        for index in range(self.selected_index + 1, len(title_data)):
            previous_height = title_data[index - 1][1][1]
            target_positions[index] = (
                target_positions[index - 1] + previous_height + TITLE_SPACING_PAD
            )

        # Scissor: titles scroll in the area below the banner and must never
        # draw over the background band or the character props.
        previous_clip = screen.get_clip()
        screen.set_clip(
            pygame.Rect(
                0, TITLE_CLIP_TOP, width, max(0, screen.get_height() - TITLE_CLIP_TOP)
            ).clip(previous_clip)
        )

        flashing = (
            self._confirm_at is not None
            and ((now_tick - self._confirm_at) // 50) % 2 == 0
        )
        for index, (scaled, size) in enumerate(title_data):
            current_y = smooth_lerp_precision(
                title_positions[index],
                target_positions[index],
                elapsed,
                0.451,
            )
            title_positions[index] = current_y
            if scaled is None:
                continue
            is_selected = index == self.selected_index
            if is_selected and flashing:
                color_surface = scaled.copy()
                color_surface.set_alpha(255)
                flash_color = (255, 255, 255) if (now_tick // 50) % 2 == 0 else (0x33, 0xFF, 0xFF)
                color_surface.fill(
                    (*flash_color, 255),
                    special_flags=pygame.BLEND_RGBA_MULT,
                )
                screen.blit(color_surface, (width // 2 - size[0] // 2, round(current_y)))
            else:
                scaled.set_alpha(255 if is_selected else 155)
                screen.blit(
                    scaled,
                    (width // 2 - size[0] // 2, round(current_y)),
                )
                scaled.set_alpha(None)
            hit_rect = pygame.Rect(
                width // 2 - max_width // 2,
                round(current_y),
                max_width,
                size[1] + TITLE_SPACING_PAD,
            )
            # Scissored-away titles are not clickable.
            if hit_rect.clip(screen.get_clip()).height > 0:
                self._level_rects.append((index, hit_rect))
        screen.set_clip(previous_clip)

    def _draw_tracklist(self, screen, level) -> None:
        x = round(screen.get_width() * 0.16)
        y = 520
        title = self.assets.font(30).render("TRACKS", True, TRACKS_RGB)
        screen.blit(title, (x, y))
        for index, song_id in enumerate(level.get("songs", [])):
            label = song_id.replace("-", " ").upper()
            text = self.assets.font(24).render(label, True, (255, 255, 255))
            screen.blit(text, (x, y + 44 + index * 30))

    def _draw_difficulty(self, screen, now_tick) -> None:
        width = screen.get_width()
        self._left_arrow = pygame.Rect(width - 410, 480, 48, 85)
        self._right_arrow = pygame.Rect(width - 35, 480, 47, 85)
        arrows_visible = len(self.difficulties) > 1
        if arrows_visible:
            self._draw_arrow(screen, "left", self._left_arrow.center, now_tick)
            self._draw_arrow(screen, "right", self._right_arrow.center, now_tick)
        # buildDifficultySprite(): difficulty image centered between the arrows.
        image = self.assets.load_image(
            "preload:storymenu/difficulties/" + self.selected_difficulty
        )
        if image is None:
            return
        # StoryMenuState.hx buildDifficultySprite(): centered in the gap between the arrows.
        gap_start = self._left_arrow.right
        gap_end = self._right_arrow.left
        x_target = round(gap_start + (gap_end - gap_start) / 2 - image.get_width() / 2)
        y_target = 490  # left arrow y + 10 (tweens down from arrow y - 15)
        tween_y = y_target
        if self._difficulty_tween is not None:
            started, _, _ = self._difficulty_tween
            progress = min(1.0, (now_tick - started) / DIFFICULTY_TWEEN_MS)
            # Slides down from 25px above while fading in.
            tween_y = (y_target - 25) + progress * 25
            if progress < 1.0:
                image = image.copy()
                image.set_alpha(round(255 * progress))
            else:
                self._difficulty_tween = None
        screen.blit(image, (x_target, round(tween_y)))

    def _draw_arrow(self, screen, side: str, center, now_tick: int) -> None:
        """Idle loop, or the press frames while the direction is held."""
        atlas = "preload:storymenu/ui/arrows"
        if side in self._held_arrows:
            drawn = self.assets.draw_atlas_animation(
                screen, atlas, side + "Confirm", center, now_tick // 100
            )
            if drawn is not False:
                return
        self.assets.draw_atlas_animation(
            screen, atlas, side + "Idle", center, now_tick // 100
        )

    def _draw_score_text(self, screen, level, now_tick) -> None:
        # StoryMenuState.hx:316 - score text lerps toward the week's high score.
        if self._last_score_tick is None:
            self._high_score_lerp = self._high_score
        else:
            elapsed = max(0.0, (now_tick - self._last_score_tick) / 1000.0)
            self._high_score_lerp = round(
                smooth_lerp_precision(
                    float(self._high_score_lerp),
                    float(self._high_score),
                    elapsed,
                    SCORE_LERP_RATE,
                )
            )
            # Rounding can stall just short of the target; snap when close.
            if abs(self._high_score_lerp - self._high_score) <= SCORE_SNAP_DISTANCE:
                self._high_score_lerp = self._high_score
        self._last_score_tick = now_tick
        font = self.assets.font(SCORE_TEXT_SIZE)
        score_text = font.render(
            "LEVEL SCORE: {:,}".format(self._high_score_lerp),
            True,
            (255, 255, 255),
        )
        screen.blit(score_text, (10, 10))
        title = font.render(str(level.get("name", level["id"])), True, (255, 255, 255))
        screen.blit(title, (screen.get_width() - title.get_width() - 12, 10))

    def _refresh_level_score(self) -> None:
        """refreshScores() - load the week's saved high score.

        The campaign score is the sum of the saved best scores for each
        song in the week at the selected difficulty (Save.hx:398-481).
        """
        try:
            from funkin.save.Save import Save

            save = Save.instance()
            level = self.selected_level
            if level is None:
                self._high_score = 0
                return
            total = 0
            for song_id in level["songs"]:
                score_data = save.get_song_score(song_id, self.selected_difficulty)
                if score_data is not None:
                    total += score_data.get("score", 0)
            self._high_score = total
        except Exception:
            self._high_score = 0

    def _draw_error(
        self, screen: pygame.Surface, message: str | None = None
    ) -> None:
        message = message or self.error_message
        if message:
            text = self.assets.font(18).render(
                message, True, (255, 90, 110)
            )
            screen.blit(
                text,
                text.get_rect(
                    center=(screen.get_width() // 2, screen.get_height() - 52)
                ),
            )

    def _difficulties_for(self, level: dict) -> list[str]:
        """Difficulties charted for every song in the week (cached per level)."""
        level_id = level["id"]
        cached = self._difficulty_cache.get(level_id)
        if cached is None:
            try:
                cached = self._level_difficulties(level)
            except Exception:  # noqa: BLE001 - a bad chart must not break scrolling
                traceback.print_exc()
                cached = ["normal"]
            self._difficulty_cache[level_id] = cached
        return list(cached)

    def _level_difficulties(self, level: dict) -> list[str]:
        common: set[str] | None = None
        for song_id in level.get("songs", []):
            chart_path = self._chart_path(song_id)
            if chart_path is None:
                return ["normal"]
            try:
                chart_data = json.loads(chart_path.read_text(encoding="utf-8-sig"))
            except (OSError, UnicodeError, ValueError):
                return ["normal"]
            if not isinstance(chart_data, dict):
                return ["normal"]
            note_maps = chart_data.get("notes", {})
            available = set(note_maps) if isinstance(note_maps, dict) else set()
            common = available if common is None else common.intersection(available)
        ordered = [
            difficulty
            for difficulty in DIFFICULTY_ORDER
            if difficulty in (common or set())
        ]
        return ordered or ["normal"]

    def _chart_path(self, song_id: str) -> Path | None:
        from funkin.modding.PolymodHandler import PolymodHandler
        roots = [Path(d) for d in reversed(PolymodHandler.find_dirs("data/songs"))] + [self.song_data_root]
        for root in roots:  # mods first (later mod wins), then the base game
            expected = root / song_id / (song_id + "-chart.json")
            if expected.is_file():
                return expected
            found = next(
                (
                    path
                    for path in root.rglob("*-chart.json")
                    if path.name.casefold() == (song_id + "-chart.json").casefold()
                ),
                None,
            )
            if found is not None:
                return found
        return None

    def _load_song(self, song_id: str, difficulty: str) -> LoadedSong | None:
        chart_path = self._chart_path(song_id)
        if chart_path is None:
            self.error_message = "Missing chart for {}".format(song_id)
            return None
        metadata_path = chart_path.with_name(
            chart_path.name.replace("-chart.json", "-metadata.json")
        )
        try:
            song = SongRegistry.load_local_chart(
                chart_path,
                metadata_path=metadata_path if metadata_path.is_file() else None,
                difficulty=difficulty,
            )
        except (OSError, UnicodeError, ValueError, TypeError) as error:
            self.error_message = str(error)
            return None
        self.error_message = None
        return song

    def select_song(self, song_id: str) -> LoadedSong | None:
        """Load a specific song at the current difficulty (kept for callers
        that advance manually; prefer ``next_song_in_week``)."""
        difficulty = (
            self._week_difficulty if self.week_active else self.selected_difficulty
        )
        song = self._load_song(song_id, difficulty)
        if song is not None:
            self._pending_song = song
        return song

    def _begin_week(self) -> None:
        """Confirm transition finished: build the playlist, load song one."""
        level = self.selected_level
        if level is None:
            return
        self._week_songs = list(level["songs"])
        self._week_index = -1
        self._week_difficulty = self.selected_difficulty
        song = self.next_song_in_week()
        if song is None:
            # Load failed: unlock the menu so the error is visible and the
            # player can pick something else.
            self._selected_at = None
            self._confirm_at = None
            return
        self._pending_song = song
        try:
            pygame.event.post(pygame.event.Event(WEEK_READY_EVENT))
        except pygame.error:
            pass