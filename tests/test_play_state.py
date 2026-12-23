import unittest
from pathlib import Path

import pygame

from funkin.data.song.SongData import (
    SongChartData,
    SongEventData,
    SongMetadata,
    SongNoteData,
    SongOffsets,
)
from funkin.data.song.SongRegistry import LoadedSong
from funkin.play.PlayState import (
    FIELD_LEFT,
    LANE_WIDTH,
    PlayState,
    RECEPTOR_Y,
    SCREEN_HEIGHT,
    SCREEN_WIDTH,
    STAGE_CHARACTER_SCALES,
)
from funkin.util.AssetRenderer import AssetRenderer


class RecordingAssetRenderer(AssetRenderer):
    def __init__(self):
        super().__init__(Path("missing-test-assets"))
        self.atlas_draws = []
        self.character_draws = []
        self.health_icon_draws = []
        self.stage_draws = []
        self.draw_events = []
        self.sustain_draws = []
        self.image_loads = []

    def load_image(self, asset_path, library="shared"):
        self.image_loads.append(asset_path)
        if asset_path == "shared:healthBar":
            image = pygame.Surface((601, 19))
            image.fill((64, 64, 64))
            return image
        if asset_path.startswith("default:ui/popup/funkin/"):
            image = pygame.Surface((100, 40), pygame.SRCALPHA)
            image.fill((240, 20, 40, 255))
            return image
        return None

    def draw_sustain_trail(
        self, screen, direction, center_x, start_y, end_y, scale
    ):
        self.sustain_draws.append(
            (direction, center_x, start_y, end_y, scale)
        )
        return True

    def draw_health_icon(
        self,
        screen,
        character_id,
        position,
        state="idle",
        scale=1.0,
        flip_x=False,
    ):
        self.health_icon_draws.append(
            (character_id, position, state, scale, flip_x)
        )
        return True

    def draw_main_stage(self, screen):
        return True

    def draw_stage(self, screen, stage_id, background_color=None, **kwargs):
        z_index_range = kwargs.get("z_index_range")
        self.stage_draws.append((stage_id, z_index_range))
        self.draw_events.append(("stage", z_index_range))
        return True

    def stage_has_data(self, stage_id):
        return True

    def stage_character_z_index(self, stage_id, role_id, default):
        if stage_id == "tankmanBattlefield":
            return {"gf": 100.0, "dad": 102.0, "bf": 102.0}[role_id]
        return default

    def draw_animate_stage_character(
        self,
        screen,
        character_id,
        animation_name,
        frame_index,
        scale=1.0,
        **kwargs
    ):
        role_id = kwargs.get("position_id")
        self.character_draws.append((character_id, role_id))
        self.draw_events.append(("character", character_id, role_id))
        return True

    def draw_atlas_frame(self, screen, atlas_path, prefix, center, scale=1.0):
        self.atlas_draws.append((prefix, center))
        return False

    def draw_atlas_animation(
        self,
        screen,
        atlas_path,
        prefix,
        center,
        frame_index=0,
        scale=1.0,
        flip_x=False,
        bottom_center=False,
        looped=True,
    ):
        self.atlas_draws.append((prefix, center, frame_index))
        return False


class PlayStateTests(unittest.TestCase):
    def setUp(self):
        metadata = SongMetadata("Test Song", "Test Artist")
        chart = SongChartData(
            {"normal": 1.0},
            [],
            {"normal": [SongNoteData(1800, 0)]},
        )
        self.song = LoadedSong(metadata, chart, "normal")
        self.state = PlayState(self.song)
        self.state.start(1000)

    def test_correct_press_uses_source_judgement_and_score(self):
        judgement = self.state.press_lane(0, 2800)
        self.assertEqual(judgement, "sick")
        self.assertEqual(self.state.score, 500)
        self.assertEqual(self.state.combo, 1)
        self.assertEqual(self.state.tallies.sick, 1)
        self.assertEqual(self.state.player_animation[0], "singLEFT")
        self.assertEqual(self.state.judgement_popups[0].rating, "sick")

    def test_alternate_instrumental_offset_drives_the_conductor(self):
        metadata = SongMetadata("Pico Mix", "Test Artist")
        metadata.play_data.characters.instrumental = "pico"
        metadata.offsets = SongOffsets(
            alt_instrumentals={"pico": -4000.0}
        )
        state = PlayState(
            LoadedSong(metadata, self.song.chart, "normal")
        )

        self.assertEqual(state.conductor.instrumental_offset, -4000.0)

    def test_audio_start_tick_anchors_the_gameplay_clock(self):
        class AudioStartStub:
            def play_song(self, song, now_tick):
                return 1234

        state = PlayState(self.song, audio_manager=AudioStartStub())
        state.start(1000)

        self.assertEqual(state.start_tick, 1234)

    def test_camera_events_focus_characters_and_set_bop_strength(self):
        chart = SongChartData(
            {"normal": 1.0},
            [
                SongEventData(
                    0, "FocusCamera", {"char": 0, "ease": "INSTANT"}
                ),
                SongEventData(
                    0, "SetCameraBop", {"intensity": 2.0, "rate": 1}
                ),
                SongEventData(
                    0,
                    "ZoomCamera",
                    {"zoom": 1.3, "mode": "stage", "ease": "INSTANT"},
                ),
            ],
            {"normal": [SongNoteData(1800, 0)]},
        )
        state = PlayState(LoadedSong(self.song.metadata, chart, "normal"))
        _, player_focus, stage_zoom = state.assets.stage_camera_data(
            state.stage_id, "bf", state.player_character_id, 0.7
        )
        state.start(1000)

        state.update(1000)

        self.assertEqual(state._camera_target, player_focus)
        self.assertEqual(state._camera_position, player_focus)
        self.assertAlmostEqual(state._camera_bop_intensity, 1.03)
        self.assertEqual(state._camera_zoom_rate, 1.0)
        self.assertAlmostEqual(state._current_camera_zoom, stage_zoom * 1.3)

    def test_classic_camera_focus_eases_between_characters(self):
        chart = SongChartData(
            {"normal": 1.0},
            [SongEventData(0, "FocusCamera", {"char": 0})],
            {"normal": [SongNoteData(1800, 0)]},
        )
        state = PlayState(LoadedSong(self.song.metadata, chart, "normal"))
        starting_focus = state._camera_position
        _, player_focus, _ = state.assets.stage_camera_data(
            state.stage_id, "bf", state.player_character_id, 0.7
        )
        state.start(1000)

        state.update(1000)
        state.update(1016)

        self.assertEqual(state._camera_target, player_focus)
        self.assertGreater(state._camera_position[0], starting_focus[0])
        self.assertLess(state._camera_position[0], player_focus[0])

    def test_tankman_stage_camera_starts_at_tankman_focus_point(self):
        metadata = SongMetadata("Ugh", "Test Artist")
        metadata.play_data.stage = "tankmanBattlefield"
        metadata.play_data.characters.opponent = "tankman"
        chart = SongChartData(
            {"normal": 1.0},
            [],
            {"normal": [SongNoteData(1800, 0)]},
        )
        state = PlayState(LoadedSong(metadata, chart, "normal"))
        definition = state.assets._load_character_definition("tankman")
        self.assertIsNotNone(definition)
        _, character_height = state.assets._character_idle_size(
            "tankman", definition
        )

        self.assertEqual(state._camera_reference, (660.5, 600.0))
        self.assertEqual(state._camera_target[0], 477.5)
        self.assertAlmostEqual(
            state._camera_target[1],
            996.0
            - character_height * STAGE_CHARACTER_SCALES["dad"] / 2
            - 100
            + 32,
        )
        self.assertEqual(state._stage_camera_zoom, 0.9)

    def test_zoom_camera_event_uses_chart_step_duration(self):
        chart = SongChartData(
            {"normal": 1.0},
            [
                SongEventData(
                    0,
                    "ZoomCamera",
                    {
                        "zoom": 1.3,
                        "mode": "stage",
                        "ease": "linear",
                        "duration": 4,
                    },
                )
            ],
            {"normal": [SongNoteData(1800, 0)]},
        )
        state = PlayState(LoadedSong(self.song.metadata, chart, "normal"))
        stage_zoom = state._stage_camera_zoom
        state.start(1000)

        state.update(1000)
        self.assertAlmostEqual(state._current_camera_zoom, stage_zoom)

        state.update(1300)
        self.assertAlmostEqual(state._current_camera_zoom, stage_zoom * 1.15)

        state.update(1600)
        self.assertAlmostEqual(state._current_camera_zoom, stage_zoom * 1.3)

    def test_hold_note_scores_while_held_and_penalizes_a_drop(self):
        chart = SongChartData(
            {"normal": 1.0},
            [],
            {"normal": [SongNoteData(1800, 0, length=1000)]},
        )
        state = PlayState(LoadedSong(self.song.metadata, chart, "normal"))
        state.start(1000)
        state.handle_keydown(pygame.K_LEFT, 2800)

        self.assertEqual(len(state.active_holds), 1)
        state.update(3300)
        self.assertEqual(state.score, 625)
        self.assertGreater(state.health, 1.0)
        state.combo = 12

        state.handle_keyup(pygame.K_LEFT, 3300)
        state.update(3310)

        self.assertFalse(state.active_holds)
        self.assertLess(state.score, 627)
        self.assertEqual(state.combo, 0)
        self.assertEqual(state.combo_popup_value, 0)

    def test_hold_trail_remains_drawn_after_note_head_is_hit(self):
        chart = SongChartData(
            {"normal": 1.0},
            [],
            {"normal": [SongNoteData(1800, 0, length=1000)]},
        )
        state = PlayState(LoadedSong(self.song.metadata, chart, "normal"))
        state.start(1000)
        renderer = RecordingAssetRenderer()
        state.assets = renderer
        state.handle_keydown(pygame.K_LEFT, 2800)

        state._draw_notes(
            pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT)),
            current_position=1800,
        )

        self.assertEqual(len(renderer.sustain_draws), 1)
        self.assertEqual(renderer.sustain_draws[0][0], 0)

    def test_hit_rating_uses_judgement_image(self):
        renderer = RecordingAssetRenderer()
        self.state.assets = renderer
        self.state.press_lane(0, 2800)
        screen = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT))
        pygame.font.init()
        try:
            self.state._draw_hud(screen, 2800)
        finally:
            pygame.font.quit()

        self.assertIn(
            "default:ui/popup/funkin/sick",
            renderer.image_loads,
        )
        popup_pixel = screen.get_at((607, 264))
        self.assertGreater(popup_pixel.r, 200)
        self.assertLess(popup_pixel.g, 50)
        self.assertLess(popup_pixel.b, 50)

    def test_combo_popup_appears_at_source_threshold_and_breaks_to_zero(self):
        self.state.combo = 9

        self.state.press_lane(0, 2800)

        self.assertEqual(self.state.combo_popup_value, 10)
        self.assertEqual(self.state.combo_popup_at, 2800)

        self.state.press_lane(1, 2810)

        self.assertEqual(self.state.combo_popup_value, 0)
        self.assertEqual(self.state.combo_popup_at, 2810)

    def test_expired_note_applies_miss_score_and_penalty(self):
        self.state.update(2961)
        self.assertEqual(self.state.score, -100)
        self.assertEqual(self.state.tallies.missed, 1)
        self.assertEqual(self.state.combo, 0)

    def test_wrong_lane_press_is_a_ghost_miss(self):
        self.state.press_lane(1, 2800)
        self.assertEqual(self.state.ghost_misses, 1)
        self.assertEqual(self.state.score, -10)

    def test_draws_active_and_paused_gameplay(self):
        pygame.font.init()
        try:
            screen = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT))
            self.state.draw(screen, 1200)
            self.state.handle_keydown(pygame.K_ESCAPE, 1200)
            self.state.draw(screen, 1250)
        finally:
            pygame.font.quit()

    def test_pause_menu_resumes_and_preserves_song_position(self):
        self.state.handle_keydown(pygame.K_ESCAPE, 1200)
        self.assertEqual(self.state.phase, "paused")

        self.state.handle_keydown(pygame.K_RETURN, 1250)

        self.assertEqual(self.state.phase, "playing")
        self.assertEqual(self.state.paused_duration, 50)
        self.assertIsNone(self.state.pause_tick)

    def test_pause_menu_can_exit_to_main_menu(self):
        self.state.handle_keydown(pygame.K_ESCAPE, 1200)
        for _ in range(4):
            self.state.handle_keydown(pygame.K_DOWN, 1210)

        self.state.handle_keydown(pygame.K_RETURN, 1220)

        self.assertTrue(self.state.return_to_menu_requested)
        self.assertFalse(self.state.quit_requested)

    def test_pause_menu_changes_difficulty_and_restarts(self):
        chart = SongChartData(
            {"normal": 1.0, "hard": 1.0},
            [],
            {
                "normal": [SongNoteData(1800, 0)],
                "hard": [SongNoteData(1800, 1)],
            },
        )
        state = PlayState(LoadedSong(self.song.metadata, chart, "normal"))
        state.start(1000)
        state.handle_keydown(pygame.K_ESCAPE, 1200)
        state.handle_keydown(pygame.K_DOWN, 1210)
        state.handle_keydown(pygame.K_DOWN, 1220)
        state.handle_keydown(pygame.K_RETURN, 1230)
        state.handle_keydown(pygame.K_DOWN, 1240)
        state.handle_keydown(pygame.K_RETURN, 1250)

        self.assertEqual(state.song.difficulty, "hard")
        self.assertEqual(state.phase, "playing")
        self.assertEqual(state.notes[0].get_direction(), 1)
        self.assertEqual(state.start_tick, 1250)

    def test_results_accept_returns_to_main_menu(self):
        self.state.phase = "results"

        self.state.handle_keydown(pygame.K_RETURN, 5000)

        self.assertTrue(self.state.return_to_menu_requested)

    def test_practice_mode_prevents_death(self):
        self.state.practice_mode = True
        self.state.health = 0.01

        self.state.press_lane(1, 1000)

        self.assertEqual(self.state.health, 0)
        self.assertEqual(self.state.phase, "playing")

    def test_draws_animated_opponent_and_boyfriend(self):
        renderer = RecordingAssetRenderer()
        self.state.assets = renderer
        pygame.font.init()
        try:
            self.state.draw(pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT)), 1000)
        finally:
            pygame.font.quit()

        self.assertEqual(
            renderer.character_draws,
            [("gf", "gf"), ("dad", "dad"), ("bf", "bf")],
        )

    def test_background_uses_song_stage_and_character_ids(self):
        metadata = SongMetadata("Test Song", "Test Artist")
        metadata.play_data.stage = "phillyStreets"
        metadata.play_data.characters.player = "pico"
        metadata.play_data.characters.girlfriend = ""
        chart = SongChartData(
            {"normal": 1.0},
            [],
            {"normal": [SongNoteData(1800, 0)]},
        )
        state = PlayState(LoadedSong(metadata, chart, "normal"))
        renderer = RecordingAssetRenderer()
        state.assets = renderer

        state._draw_background(
            pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT)), 0.0, 1000
        )

        self.assertEqual(
            renderer.stage_draws,
            [
                ("phillyStreets", (None, 200.0)),
                ("phillyStreets", (200.0, 300.0)),
                ("phillyStreets", (300.0, None)),
            ],
        )
        self.assertEqual(
            renderer.character_draws,
            [("dad", "dad"), ("pico", "bf")],
        )

    def test_tankman_stage_layers_characters_between_props_by_z_index(self):
        renderer = RecordingAssetRenderer()
        self.state.stage_id = "tankmanBattlefield"
        self.state.girlfriend_character_id = "gf"
        self.state.opponent_character_id = "tankman"
        self.state.player_character_id = "pico"
        self.state.assets = renderer

        self.state._draw_background(
            pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT)), 0.0, 1000
        )

        self.assertEqual(
            renderer.draw_events,
            [
                ("stage", (None, 100.0)),
                ("character", "gf", "gf"),
                ("stage", (100.0, 102.0)),
                ("character", "tankman", "dad"),
                ("stage", (102.0, 102.0)),
                ("character", "pico", "bf"),
                ("stage", (102.0, None)),
            ],
        )

    def test_strumlines_use_source_desktop_positions(self):
        renderer = RecordingAssetRenderer()
        self.state.assets = renderer
        pygame.font.init()
        try:
            self.state._draw_lanes(
                pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT)), 1000
            )
        finally:
            pygame.font.quit()

        static_centers = [
            center
            for prefix, center, *_ in renderer.atlas_draws
            if prefix.startswith("static")
        ]
        self.assertEqual(
            static_centers,
            [
                (72, RECEPTOR_Y),
                (184, RECEPTOR_Y),
                (296, RECEPTOR_Y),
                (408, RECEPTOR_Y),
                (712, RECEPTOR_Y),
                (824, RECEPTOR_Y),
                (936, RECEPTOR_Y),
                (1048, RECEPTOR_Y),
            ],
        )

    def test_mobile_layout_scales_and_hits_player_strumline(self):
        state = PlayState(self.song, mobile_layout=True)
        centers, center_y, scale = state._strumline_geometry(is_player=True)

        expected_scale = 0.7 * (SCREEN_HEIGHT / SCREEN_WIDTH) * 1.95
        self.assertAlmostEqual(scale, expected_scale)
        self.assertEqual(
            state._lane_at_position(centers[0], center_y),
            0,
        )

    def test_health_hud_uses_source_positions_and_colors(self):
        renderer = RecordingAssetRenderer()
        self.state.assets = renderer
        self.state.health = 0.5
        screen = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT))
        pygame.font.init()
        try:
            self.state._draw_hud(screen, 1000)
        finally:
            pygame.font.quit()

        self.assertEqual(
            renderer.health_icon_draws,
            [
                ("dad", (664, 577), "idle", 1.0, False),
                ("bf", (762, 577), "idle", 1.0, True),
            ],
        )
        self.assertEqual(screen.get_at((343, 652))[:3], (255, 0, 0))
        self.assertEqual(screen.get_at((788, 652))[:3], (102, 255, 51))

    def test_draws_opponent_notes_on_left_strumline(self):
        chart = SongChartData(
            {"normal": 1.0},
            [],
            {
                "normal": [
                    SongNoteData(1800, 0),
                    SongNoteData(1800, 4),
                ]
            },
        )
        state = PlayState(
            LoadedSong(SongMetadata("Both Sides", "Artist"), chart, "normal")
        )
        renderer = RecordingAssetRenderer()
        state.assets = renderer
        state._draw_notes(
            pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT)), current_position=0
        )

        note_centers = [
            center
            for prefix, center, *_ in renderer.atlas_draws
            if prefix.startswith("note")
        ]
        self.assertCountEqual(note_centers, [(72, 581), (712, 581)])

    def test_key_release_stops_pressing_receptor(self):
        self.state.handle_keydown(pygame.K_UP, 1000)
        self.assertEqual(self.state.receptor_animations[2][0], "press")

        self.state.handle_keyup(pygame.K_UP, 1050)

        self.assertNotIn(2, self.state.receptor_animations)

    def test_held_key_draws_press_receptor_animation(self):
        renderer = RecordingAssetRenderer()
        self.state.assets = renderer
        self.state.handle_keydown(pygame.K_UP, 1100)

        pygame.font.init()
        try:
            self.state.draw(
                pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT)), 1100
            )
        finally:
            pygame.font.quit()

        self.assertTrue(
            any(prefix == "pressUp" for prefix, _, *_ in renderer.atlas_draws)
        )

    def test_successful_hit_draws_confirm_receptor_animation(self):
        renderer = RecordingAssetRenderer()
        self.state.assets = renderer
        self.state.handle_keydown(pygame.K_LEFT, 2800)
        self.state.handle_keyup(pygame.K_LEFT, 2810)

        pygame.font.init()
        try:
            self.state.draw(
                pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT)), 2810
            )
        finally:
            pygame.font.quit()

        self.assertTrue(
            any(prefix == "confirmLeft" for prefix, _, *_ in renderer.atlas_draws)
        )

    def test_tapping_receptor_hits_player_note(self):
        pointer = ("finger", 1, 7)
        x = FIELD_LEFT + LANE_WIDTH / 2
        self.state.handle_pointer_down(pointer, x, RECEPTOR_Y, 2800)

        self.assertEqual(self.state.score, 500)
        self.assertEqual(self.state.tallies.sick, 1)
        self.assertEqual(
            self.state.receptor_animations[0][0],
            "confirm",
        )

        self.state.handle_pointer_up(pointer)

        self.assertNotIn(pointer, self.state.touch_lanes)
        self.assertEqual(self.state.receptor_animations[0][0], "confirm")

    def test_touch_lane_stays_pressed_until_all_fingers_release(self):
        first = ("finger", 1, 7)
        second = ("finger", 1, 8)
        x = FIELD_LEFT + LANE_WIDTH / 2
        self.state.handle_pointer_down(first, x, RECEPTOR_Y, 1000)
        self.state.handle_pointer_down(second, x, RECEPTOR_Y, 1001)

        self.state.handle_pointer_up(first)

        self.assertEqual(len(self.state.touch_lanes), 1)
        self.assertEqual(self.state.receptor_animations[0][0], "press")

        self.state.handle_pointer_up(second)

        self.assertFalse(self.state.touch_lanes)
        self.assertNotIn(0, self.state.receptor_animations)

    def test_tap_outside_receptors_is_ignored(self):
        self.state.handle_pointer_down(("finger", 1, 7), 20, 20, 1000)

        self.assertEqual(self.state.ghost_misses, 0)
        self.assertFalse(self.state.touch_lanes)

    def test_opponent_note_starts_dad_directional_sing(self):
        chart = SongChartData(
            {"normal": 1.0},
            [],
            {"normal": [SongNoteData(100, 4), SongNoteData(1800, 0)]},
        )
        state = PlayState(
            LoadedSong(SongMetadata("Opponent", "Artist"), chart, "normal")
        )
        state.start(1000)

        state.update(1100)

        self.assertIsNotNone(state.dad_animation)
        self.assertEqual(state.dad_animation[0], "singLEFT")

    def test_future_notes_scroll_up_toward_top_receptors(self):
        renderer = RecordingAssetRenderer()
        self.state.assets = renderer
        screen = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT))

        pygame.font.init()
        try:
            self.state.draw(screen, 1000)
            early_note_y = next(
                center[1]
                for prefix, center, *_ in renderer.atlas_draws
                if prefix.startswith("note")
            )
            receptor_y = next(
                center[1]
                for prefix, center, *_ in renderer.atlas_draws
                if prefix.startswith("static")
            )

            renderer.atlas_draws.clear()
            self.state.draw(screen, 1500)
            later_note_y = next(
                center[1]
                for prefix, center, *_ in renderer.atlas_draws
                if prefix.startswith("note")
            )
        finally:
            pygame.font.quit()

        self.assertEqual(receptor_y, RECEPTOR_Y)
        self.assertGreater(early_note_y, receptor_y)
        self.assertLess(later_note_y, early_note_y)


if __name__ == "__main__":
    unittest.main()
