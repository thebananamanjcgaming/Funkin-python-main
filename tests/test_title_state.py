import math
import tempfile
import unittest
from pathlib import Path

import pygame

from funkin.ui.title.TitleState import TITLE_BEAT_MS, TitleState
from funkin.util.AssetRenderer import AssetRenderer


class AudioSpy:
    def __init__(self):
        self.menu_music_ticks = []
        self.sounds = []

    def play_menu_music(self, now_tick):
        self.menu_music_ticks.append(now_tick)

    def play_sound(self, sound_name, volume=1.0):
        self.sounds.append((sound_name, volume))


class TitleAssetSpy(AssetRenderer):
    def __init__(self, asset_root):
        super().__init__(asset_root)
        self.atlas_animations = []
        self.animated_assets = []
        self.atlas_text = []
        self.draw_order = []

    def draw_atlas_animation(
        self, screen, atlas_path, prefix, center, frame_index=0, **kwargs
    ):
        self.atlas_animations.append((atlas_path, prefix))
        self.draw_order.append(
            ("atlas", atlas_path, prefix, center, kwargs.get("top_left", False))
        )
        return True

    def draw_atlas_text(
        self,
        screen,
        atlas_path,
        text,
        position,
        frame_index=0,
        scale=1.0,
        centered=False,
    ):
        self.atlas_text.append((atlas_path, text, position, centered))
        return True

    def draw_animate_asset(
        self,
        screen,
        asset_path,
        animations,
        animation_name,
        frame_index,
        center,
        scale=1.0,
        top_left=False,
    ):
        self.animated_assets.append((asset_path, animation_name))
        self.draw_order.append(
            ("animate", asset_path, animation_name, center, top_left)
        )
        return True

    def load_image(self, asset_path, library="shared"):
        return None


class TitleStateTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.asset_root = Path(self.temp_dir.name)
        intro_path = self.asset_root / "preload" / "data" / "introText.txt"
        intro_path.parent.mkdir(parents=True)
        intro_path.write_text("first--second\nthird--fourth\n", encoding="utf-8")
        TitleState.initialized = False
        self.audio = AudioSpy()
        self.state = TitleState(
            self.audio,
            assets=AssetRenderer(self.asset_root),
        )

    def tearDown(self):
        TitleState.initialized = False
        self.temp_dir.cleanup()

    def test_title_intro_music_and_beat_synchronized_text(self):
        self.state.start(0)

        self.assertIsNone(self.state.update(999))
        self.assertEqual(self.audio.menu_music_ticks, [])
        self.state.update(1000)
        self.assertEqual(self.audio.menu_music_ticks, [1000])

        self.state.update(1000 + math.ceil(TITLE_BEAT_MS))
        self.assertEqual(self.state.intro_text, ("The", "Funkin Crew Inc"))
        self.state.update(1000 + math.ceil(4 * TITLE_BEAT_MS))
        self.assertIsNone(self.state.intro_text)
        self.state.update(1000 + math.ceil(16 * TITLE_BEAT_MS))
        self.assertTrue(self.state.intro_complete)
        self.assertTrue(TitleState.initialized)

    def test_enter_skips_intro_then_confirms_and_transitions(self):
        self.state.start(0)
        self.state.update(1000)
        enter = pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN)

        self.state.handle_event(enter, 1001)
        self.assertTrue(self.state.intro_complete)
        self.assertIsNone(self.state.confirm_started_at)

        self.state.handle_event(enter, 1002)
        self.assertEqual(self.audio.sounds, [("confirmMenu", 0.7)])
        self.assertEqual(self.state.update(3002), "main_menu")

    def test_enter_during_confirm_skips_transition_wait(self):
        self.state.start(0)
        self.state.update(1000)
        enter = pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN)
        self.state.handle_event(enter, 1001)
        self.state.handle_event(enter, 1002)
        self.state.handle_event(enter, 1003)

        self.assertEqual(self.state.update(1003), "main_menu")

    def test_intro_layer_hides_title_art_until_intro_finishes(self):
        pygame.font.init()
        try:
            assets = TitleAssetSpy(self.asset_root)
            self.state.assets = assets
            screen = pygame.Surface((1280, 720))

            self.state._on_beat(15)
            self.state.draw(screen, 1000)

            self.assertEqual(assets.atlas_animations, [])
            self.assertEqual(assets.animated_assets, [])
            self.assertEqual(
                assets.atlas_text,
                [
                    ("preload:fonts/bold", "Funkin", (640, 200), True),
                ],
            )

            self.state._on_beat(16)
            self.state.draw(screen, 1100)

            self.assertEqual(
                assets.atlas_animations,
                [
                    ("preload:logoBumpin", "logo bumpin"),
                    ("preload:gfDanceTitle", "gfDance"),
                ],
            )
            self.assertEqual(
                assets.animated_assets,
                [("preload:title-screen-text", "idle")],
            )
        finally:
            pygame.font.quit()

    def test_intro_text_uses_haxe_atlas_font_and_line_positions(self):
        assets = TitleAssetSpy(self.asset_root)
        self.state.assets = assets
        self.state.intro_music_started_at = 1000
        self.state._create_cool_text(("The", "Funkin Crew Inc"), 1)
        self.state._add_more_text("presents", 3)

        self.state.draw(pygame.Surface((1280, 720)), 2000)

        self.assertEqual(
            assets.atlas_text,
            [
                ("preload:fonts/bold", "The", (640, 200), True),
                ("preload:fonts/bold", "Funkin Crew Inc", (640, 260), True),
                ("preload:fonts/bold", "presents", (640, 320), True),
            ],
        )

    def test_wacky_pair_is_appended_and_trending_uses_source_spelling(self):
        self.state.wacky_intro = ("trending", "only on x")
        self.state._on_beat(9)
        self.state._on_beat(11)
        self.assertEqual(self.state.intro_text, ("trending", "only on x"))

        self.state._on_beat(12)
        self.state._on_beat(13)
        self.state._on_beat(14)
        self.assertEqual(self.state.intro_text, ("Friday", "Nigth"))

    def test_returning_title_skips_intro_immediately(self):
        TitleState.initialized = True
        state = TitleState(self.audio, assets=AssetRenderer(self.asset_root))

        state.start(500)

        self.assertTrue(state.intro_complete)
        self.assertTrue(state.skipped_intro)
        self.assertEqual(state.intro_music_started_at, 500)
        self.assertEqual(self.audio.menu_music_ticks, [])
        self.assertEqual(state.flash_started_at, 500)

    def test_title_art_matches_source_positions_and_layer_order(self):
        assets = TitleAssetSpy(self.asset_root)
        self.state.assets = assets
        self.state.started_at = 0
        self.state.intro_music_started_at = 0
        self.state.intro_complete = True

        self.state.draw(pygame.Surface((1280, 720)), 0)

        self.assertEqual(
            assets.draw_order,
            [
                ("atlas", "preload:logoBumpin", "logo bumpin", (-150, -100), True),
                ("atlas", "preload:gfDanceTitle", "gfDance", (512, 50), True),
                (
                    "animate",
                    "preload:title-screen-text",
                    "idle",
                    (100, 576),
                    True,
                ),
            ],
        )

    def test_missing_title_text_asset_shows_prompt_at_source_position(self):
        pygame.font.init()
        try:
            self.state.started_at = 0
            self.state.intro_music_started_at = 0
            self.state.intro_complete = True
            screen = pygame.Surface((1280, 720))

            self.state.draw(screen, 0)

            prompt_area = pygame.Rect(100, 576, 500, 80)
            self.assertTrue(
                any(
                    screen.get_at((x, y))[:3] != (0, 0, 0)
                    for x in range(prompt_area.left, prompt_area.right)
                    for y in range(prompt_area.top, prompt_area.bottom)
                )
            )
        finally:
            pygame.font.quit()


if __name__ == "__main__":
    unittest.main()
