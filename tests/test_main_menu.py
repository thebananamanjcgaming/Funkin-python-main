import json
import tempfile
import unittest
from pathlib import Path

import pygame

from funkin.ui.freeplay.FreeplayState import FreeplayState, SONG_ROW_HEIGHT
from funkin.ui.credits.CreditsState import CreditsState
from funkin.ui.mainmenu.MainMenuState import MainMenuState
from funkin.ui.options.OptionsState import OptionsState
from funkin.ui.story.StoryMenuState import StoryMenuState
from funkin.util.AssetRenderer import AssetRenderer


class MainMenuTests(unittest.TestCase):
    def setUp(self):
        pygame.font.init()
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        MainMenuState.remembered_selected_index = 0
        OptionsState.fullscreen = False
        OptionsState.frame_limit = 120

    def tearDown(self):
        self.temp_dir.cleanup()
        pygame.font.quit()

    def test_main_menu_source_items_are_keyboard_selectable(self):
        menu = MainMenuState(AssetRenderer(self.root))

        self.assertEqual(
            menu.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN)),
            "storymode",
        )
        menu.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN))
        self.assertEqual(
            menu.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN)),
            "freeplay",
        )
        menu.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN))
        self.assertEqual(
            menu.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN)),
            "options",
        )
        menu.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN))
        self.assertEqual(
            menu.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN)),
            "credits",
        )
        self.assertEqual(
            menu.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_F2)),
            "open_chart",
        )
        self.assertEqual(
            menu.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE)),
            "quit",
        )

    def test_main_menu_uses_source_spacing_and_center(self):
        menu = MainMenuState(AssetRenderer(self.root))

        self.assertEqual(
            menu.menu_positions((1280, 720)),
            [(640, 120), (640, 280), (640, 440), (640, 600)],
        )

    def test_main_menu_camera_eases_at_source_follow_rate(self):
        menu = MainMenuState(AssetRenderer(self.root))
        screen = pygame.Surface((1280, 720))
        menu.draw(screen, now_tick=0)
        starting_y = menu._camera_y

        menu.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN))
        menu.draw(screen, now_tick=16)

        self.assertGreater(menu._camera_y, starting_y)
        target_y = menu.menu_positions(screen.get_size())[1][1] - 360
        self.assertLess(menu._camera_y, target_y)

        menu.draw(screen, now_tick=3000)
        self.assertAlmostEqual(menu._camera_y, target_y, places=2)

    def test_main_menu_draws_without_optional_assets(self):
        menu = MainMenuState(AssetRenderer(self.root))

        menu.draw(pygame.Surface((1280, 720)), now_tick=0)

    def test_freeplay_lists_and_loads_bundled_chart_difficulties(self):
        song_dir = self.root / "songs" / "test-song"
        song_dir.mkdir(parents=True)
        chart_path = song_dir / "test-song-chart.json"
        metadata_path = song_dir / "test-song-metadata.json"
        chart_path.write_text(
            json.dumps(
                {
                    "version": "2.0.0",
                    "scrollSpeed": {"easy": 1.0, "normal": 1.0},
                    "events": [],
                    "notes": {
                        "easy": [{"t": 100, "d": 0}],
                        "normal": [{"t": 200, "d": 1}],
                    },
                }
            ),
            encoding="utf-8",
        )
        metadata_path.write_text(
            json.dumps(
                {
                    "version": "2.2.4",
                    "songName": "Test Song",
                    "artist": "Test Artist",
                    "timeFormat": "ms",
                    "timeChanges": [{"t": 0, "bpm": 120}],
                    "playData": {"difficulties": ["easy", "normal"]},
                }
            ),
            encoding="utf-8",
        )
        earlier_alphabetically = song_dir.parent / "a-song"
        earlier_alphabetically.mkdir()
        (earlier_alphabetically / "a-song-chart.json").write_text(
            chart_path.read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        (earlier_alphabetically / "a-song-metadata.json").write_text(
            json.dumps(
                {
                    "version": "2.2.4",
                    "songName": "A Song",
                    "artist": "Test Artist",
                    "timeFormat": "ms",
                    "timeChanges": [{"t": 0, "bpm": 120}],
                    "playData": {"difficulties": ["easy", "normal"]},
                }
            ),
            encoding="utf-8",
        )
        level_dir = self.root / "levels"
        level_dir.mkdir()
        (level_dir / "week1.json").write_text(
            json.dumps({"songs": ["test-song", "a-song"]}),
            encoding="utf-8",
        )
        freeplay = FreeplayState(
            assets=AssetRenderer(self.root),
            song_data_root=self.root / "songs",
        )

        self.assertEqual(freeplay.selected_difficulty, "normal")
        freeplay.handle_event(
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RIGHT)
        )
        loaded_song = freeplay.handle_event(
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN)
        )

        self.assertEqual(loaded_song.metadata.song_name, "Test Song")
        self.assertEqual(loaded_song.difficulty, "easy")
        self.assertEqual(len(loaded_song.notes), 1)
        screen = pygame.Surface((1280, 720))
        freeplay.draw(screen, now_tick=0)
        initial_y = freeplay._row_positions[0][1]

        freeplay.handle_event(
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN)
        )
        freeplay.draw(screen, now_tick=16)

        target_y = 120 - SONG_ROW_HEIGHT
        self.assertLess(freeplay._row_positions[0][1], initial_y)
        self.assertGreater(freeplay._row_positions[0][1], target_y)

        freeplay.draw(screen, now_tick=3000)
        self.assertAlmostEqual(freeplay._row_positions[0][1], target_y, places=2)

    def test_story_menu_uses_level_data_and_loads_first_song(self):
        song_dir = self.root / "songs" / "tutorial"
        song_dir.mkdir(parents=True)
        chart_path = song_dir / "tutorial-chart.json"
        metadata_path = song_dir / "tutorial-metadata.json"
        chart_path.write_text(
            json.dumps(
                {
                    "version": "2.0.0",
                    "scrollSpeed": {"normal": 1.0},
                    "events": [],
                    "notes": {"normal": [{"t": 100, "d": 0}]},
                }
            ),
            encoding="utf-8",
        )
        metadata_path.write_text(
            json.dumps(
                {
                    "version": "2.2.4",
                    "songName": "Tutorial",
                    "artist": "Test",
                    "timeFormat": "ms",
                    "timeChanges": [{"t": 0, "bpm": 120}],
                    "playData": {"difficulties": ["normal"]},
                }
            ),
            encoding="utf-8",
        )
        level_dir = self.root / "levels"
        level_dir.mkdir()
        (level_dir / "tutorial.json").write_text(
            json.dumps(
                {
                    "name": "TEACHING TIME",
                    "songs": ["tutorial"],
                    "background": "#F9CF51",
                    "props": [],
                }
            ),
            encoding="utf-8",
        )
        (level_dir / "week1.json").write_text(
            json.dumps({"songs": ["week1-song"]}),
            encoding="utf-8",
        )
        story = StoryMenuState(
            assets=AssetRenderer(self.root),
            level_data_root=level_dir,
            song_data_root=self.root / "songs",
        )

        loaded_song = story.handle_event(
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN)
        )

        self.assertEqual(loaded_song.metadata.song_name, "Tutorial")
        self.assertEqual(loaded_song.difficulty, "normal")
        screen = pygame.Surface((1280, 720))
        story.draw(screen, now_tick=0)
        initial_above_y = story._level_title_positions[0]

        story.handle_event(
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN)
        )
        story.draw(screen, now_tick=16)

        self.assertLess(story._level_title_positions[0], initial_above_y)
        self.assertGreater(story._level_title_positions[0], 355)
        self.assertGreater(story._level_title_positions[1], 466)

        story.draw(screen, now_tick=3000)
        self.assertAlmostEqual(story._level_title_positions[0], 355, places=2)
        self.assertAlmostEqual(story._level_title_positions[1], 480, places=2)

    def test_options_menu_eases_selected_row(self):
        options = OptionsState(AssetRenderer(self.root))
        screen = pygame.Surface((1280, 720))
        options.draw(screen, now_tick=0)

        options.handle_event(
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN)
        )
        options.draw(screen, now_tick=16)

        self.assertGreater(options._scroll_position, 0)
        self.assertLess(options._scroll_position, 1)
        options.draw(screen, now_tick=3000)
        self.assertAlmostEqual(options._scroll_position, 1, places=2)

    def test_options_preferences_change_live_app_settings(self):
        options = OptionsState(AssetRenderer(self.root))

        options.handle_event(
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN)
        )
        self.assertEqual(options.page, "preferences")
        self.assertEqual(
            options.handle_event(
                pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN)
            ),
            "toggle_fullscreen",
        )
        self.assertTrue(OptionsState.fullscreen)
        options.handle_event(
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN)
        )
        options.handle_event(
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN)
        )
        self.assertEqual(OptionsState.frame_limit, 0)
        options.draw(pygame.Surface((1280, 720)), now_tick=0)

    def test_credits_scroll_source_data_and_escape(self):
        credits_path = self.root / "credits.json"
        credits_path.write_text(
            json.dumps(
                {
                    "entries": [
                        {
                            "header": "Friday Night Funkin'",
                            "body": [{"line": "The Funkin' Crew Inc."}],
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        credits = CreditsState(
            assets=AssetRenderer(self.root),
            credits_data_path=credits_path,
        )
        credits.draw(pygame.Surface((1280, 720)), now_tick=0)
        credits.update(1000)
        credits.update(2000)
        self.assertEqual(credits.scroll_offset, 100)
        credits.handle_event(
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE)
        )
        self.assertTrue(credits.return_to_menu)

    def test_escape_returns_from_freeplay_to_main_menu(self):
        freeplay = FreeplayState(
            assets=AssetRenderer(self.root),
            song_data_root=self.root / "missing-songs",
        )

        freeplay.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE))

        self.assertTrue(freeplay.return_to_menu)


if __name__ == "__main__":
    unittest.main()
