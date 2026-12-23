import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pygame

from funkin.util.AssetRenderer import AssetRenderer


class AssetRendererTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.asset_root = Path(self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_draws_sparrow_frame_from_atlas(self):
        image_dir = self.asset_root / "shared" / "images"
        image_dir.mkdir(parents=True)
        sheet = pygame.Surface((4, 4), pygame.SRCALPHA)
        sheet.fill((240, 20, 40, 255))
        pygame.image.save(sheet, image_dir / "arrows.png")
        (image_dir / "arrows.xml").write_text(
            '<TextureAtlas><SubTexture name="noteLeft0001" '
            'x="1" y="1" width="2" height="2" /></TextureAtlas>',
            encoding="utf-8",
        )

        screen = pygame.Surface((20, 20), pygame.SRCALPHA)
        rendered = AssetRenderer(self.asset_root).draw_atlas_frame(
            screen, "shared:arrows", "noteLeft", (10, 10)
        )

        self.assertTrue(rendered)
        self.assertEqual(screen.get_at((10, 10)), (240, 20, 40, 255))

    def test_draws_intro_text_from_bold_atlas(self):
        screen = pygame.Surface((1280, 720), pygame.SRCALPHA)

        rendered = AssetRenderer().draw_atlas_text(
            screen,
            "preload:fonts/bold",
            "The",
            (640, 200),
            centered=True,
        )

        self.assertTrue(rendered)
        self.assertNotEqual(screen.get_bounding_rect().size, (0, 0))

    def test_draws_directional_sustain_trail_from_hold_sheet(self):
        image_dir = self.asset_root / "preload" / "images"
        image_dir.mkdir(parents=True)
        sheet = pygame.Surface((16, 2), pygame.SRCALPHA)
        sheet.fill((240, 20, 40, 255), pygame.Rect(0, 0, 2, 2))
        sheet.fill((20, 40, 240, 255), pygame.Rect(2, 0, 2, 2))
        pygame.image.save(sheet, image_dir / "NOTE_hold_assets.png")

        screen = pygame.Surface((20, 20), pygame.SRCALPHA)
        rendered = AssetRenderer(self.asset_root).draw_sustain_trail(
            screen, 0, 10, 2, 10, 1.0
        )

        self.assertTrue(rendered)
        self.assertEqual(screen.get_at((10, 2)), (240, 20, 40, 255))
        self.assertEqual(screen.get_at((10, 9)), (20, 40, 240, 255))

    def test_week7_foreground_audience_props_render_as_atlas_animations(self):
        screen = pygame.Surface((1280, 720), pygame.SRCALPHA)
        renderer = AssetRenderer()

        rendered = renderer.draw_stage(
            screen,
            "tankmanBattlefield",
            z_index_range=(102.0, None),
            current_position=0.0,
            beat_length_ms=500.0,
        )

        self.assertTrue(rendered)
        self.assertNotEqual(screen.get_bounding_rect().size, (0, 0))
        self.assertEqual(
            renderer.stage_character_z_index(
                "tankmanBattlefield", "bf", 300.0
            ),
            102.0,
        )

    def test_camera_pan_respects_stage_prop_scroll_factor(self):
        stage_file = (
            self.asset_root / "preload" / "data" / "stages" / "parallax.json"
        )
        stage_file.parent.mkdir(parents=True)
        stage_file.write_text(
            json.dumps(
                {
                    "directory": "shared",
                    "props": [
                        {
                            "name": "prop",
                            "assetPath": "prop",
                            "position": [100, 100],
                            "scroll": [0.5, 1.0],
                        }
                    ],
                    "characters": {},
                }
            ),
            encoding="utf-8",
        )
        image_dir = self.asset_root / "shared" / "images"
        image_dir.mkdir(parents=True)
        prop = pygame.Surface((20, 20), pygame.SRCALPHA)
        prop.fill((240, 20, 40, 255))
        pygame.image.save(prop, image_dir / "prop.png")

        screen = pygame.Surface((1280, 720), pygame.SRCALPHA)
        rendered = AssetRenderer(self.asset_root).draw_stage(
            screen,
            "parallax",
            camera_reference=(0, 0),
            camera_position=(100, 0),
            camera_zoom=1.0,
        )

        self.assertTrue(rendered)
        self.assertEqual(screen.get_at((247, 27)), (240, 20, 40, 255))

    def test_draws_flipped_legacy_health_icon_state(self):
        image_dir = self.asset_root / "preload" / "images" / "icons"
        image_dir.mkdir(parents=True)
        sheet = pygame.Surface((300, 150), pygame.SRCALPHA)
        sheet.fill((20, 200, 40, 255), pygame.Rect(0, 0, 150, 150))
        sheet.fill((20, 40, 240, 255), pygame.Rect(150, 0, 75, 150))
        sheet.fill((240, 20, 40, 255), pygame.Rect(225, 0, 75, 150))
        pygame.image.save(sheet, image_dir / "icon-bf.png")

        screen = pygame.Surface((150, 150), pygame.SRCALPHA)
        rendered = AssetRenderer(self.asset_root).draw_health_icon(
            screen, "bf", (0, 0), state="losing", flip_x=True
        )

        self.assertTrue(rendered)
        self.assertEqual(screen.get_at((10, 75)), (240, 20, 40, 255))
        self.assertEqual(screen.get_at((140, 75)), (20, 40, 240, 255))

    def test_draws_animate_atlas_character_frame(self):
        character_file = (
            self.asset_root / "preload" / "data" / "characters" / "test.json"
        )
        character_file.parent.mkdir(parents=True)
        character_file.write_text(
            json.dumps(
                {
                    "assetPath": "shared:characters/test",
                    "animations": [{"name": "idle", "prefix": "Idle"}],
                }
            ),
            encoding="utf-8",
        )
        atlas_dir = self.asset_root / "shared" / "images" / "characters" / "test"
        atlas_dir.mkdir(parents=True)
        (atlas_dir / "Animation.json").write_text(
            json.dumps(
                {
                    "AN": {
                        "TL": {
                            "L": [
                                {
                                    "LN": "Tags",
                                    "FR": [                                    {"N": "idle", "I": 0, "DU": 1, "E": []}],
                                },
                                {
                                    "LN": "Sprite",
                                    "FR": [
                                        {
                                            "I": 0,
                                            "DU": 1,
                                            "E": [
                                                {
                                                    "ASI": {
                                                        "N": "0",
                                                        "MX": [1, 0, 0, 1, 1, 2],
                                                    }
                                                }
                                            ],
                                        }
                                    ],
                                },
                            ]
                        }
                    },
                    "SD": {"S": []},
                }
            ),
            encoding="utf-8",
        )
        (atlas_dir / "spritemap1.json").write_text(
            json.dumps(
                {
                    "ATLAS": {
                        "SPRITES": [
                            {
                                "SPRITE": {
                                    "name": "0",
                                    "x": 0,
                                    "y": 0,
                                    "w": 2,
                                    "h": 2,
                                    "rotated": False,
                                }
                            }
                        ]
                    }
                }
            ),
            encoding="utf-8",
        )
        sheet = pygame.Surface((2, 2), pygame.SRCALPHA)
        sheet.fill((240, 20, 40, 255))
        pygame.image.save(sheet, atlas_dir / "spritemap1.png")

        screen = pygame.Surface((20, 20), pygame.SRCALPHA)
        rendered = AssetRenderer(self.asset_root).draw_animate_character(
            screen, "test", "idle", 0, (10, 10)
        )

        self.assertTrue(rendered)
        self.assertEqual(screen.get_at((9, 9)), (240, 20, 40, 255))

    def test_bf_uses_animated_dark_atlas_for_gameplay(self):
        screen = pygame.Surface((1280, 720), pygame.SRCALPHA)
        renderer = AssetRenderer()
        for animation in ("idle", "singLEFT"):
            self.assertTrue(
                renderer.draw_animate_stage_character(
                    screen,
                    "bf",
                    animation,
                    0,
                    scale=0.7,
                    stage_id="mainStage",
                    position_id="bf",
                )
            )
        self.assertGreater(screen.get_bounding_rect().width, 0)

    def test_bf_prefers_regular_gameplay_atlas_when_present(self):
        character_file = (
            self.asset_root / "preload" / "data" / "characters" / "bf.json"
        )
        character_file.parent.mkdir(parents=True)
        character_file.write_text(
            json.dumps(
                {
                    "renderType": "multianimateatlas",
                    "assetPath": "shared:characters/bf",
                    "animations": [
                        {"name": name, "prefix": prefix}
                        for name, prefix in (
                            ("idle", "Idle"),
                            ("singLEFT", "Left"),
                            ("singDOWN", "Down"),
                            ("singUP", "Up"),
                            ("singRIGHT", "Right"),
                        )
                    ],
                }
            ),
            encoding="utf-8",
        )
        atlas_dir = self.asset_root / "shared" / "images" / "characters" / "bf"
        atlas_dir.mkdir(parents=True)
        (atlas_dir / "Animation.json").write_text(
            json.dumps(
                {
                    "AN": {
                        "TL": {
                            "L": [
                                {
                                    "FR": [
                                        {"N": prefix, "I": index, "DU": 1}
                                        for index, prefix in enumerate(
                                            ("Idle", "Left", "Down", "Up", "Right")
                                        )
                                    ]
                                }
                            ]
                        }
                    }
                }
            ),
            encoding="utf-8",
        )

        renderer = AssetRenderer(self.asset_root)

        self.assertEqual(renderer._resolve_gameplay_character_id("bf"), "bf")

    def test_draws_animate_layers_back_to_front(self):
        character_file = (
            self.asset_root / "preload" / "data" / "characters" / "test.json"
        )
        character_file.parent.mkdir(parents=True)
        character_file.write_text(
            json.dumps(
                {
                    "assetPath": "shared:characters/test",
                    "animations": [{"name": "idle", "prefix": "Idle"}],
                }
            ),
            encoding="utf-8",
        )
        atlas_dir = self.asset_root / "shared" / "images" / "characters" / "test"
        atlas_dir.mkdir(parents=True)
        (atlas_dir / "Animation.json").write_text(
            json.dumps(
                {
                    "AN": {
                        "TL": {
                            "L": [
                                {
                                    "LN": "Tags",
                                    "FR": [{"N": "Idle", "I": 0, "DU": 1, "E": []}],
                                },
                                {
                                    "LN": "Layer 2",
                                    "FR": [
                                        {
                                            "I": 0,
                                            "DU": 1,
                                            "E": [
                                                {
                                                    "SI": {
                                                        "SN": "Layered Character",
                                                        "FF": 0,
                                                        "MX": [1, 0, 0, 1, 1, 1],
                                                    }
                                                }
                                            ],
                                        }
                                    ],
                                },
                                {
                                    "LN": "Layer 1",
                                    "FR": [
                                        {
                                            "I": 0,
                                            "DU": 1,
                                            "E": [
                                                {
                                                    "SI": {
                                                        "SN": "Background",
                                                        "FF": 0,
                                                        "MX": [1, 0, 0, 1, 1, 1],
                                                    }
                                                }
                                            ],
                                        }
                                    ],
                                },
                            ]
                        }
                    },
                    "SD": {
                        "S": [
                            {
                                "SN": "Layered Character",
                                "TL": {
                                    "L": [
                                        {
                                            "LN": "Layer 2",
                                            "FR": [
                                                {
                                                    "I": 0,
                                                    "DU": 1,
                                                    "E": [
                                                        {
                                                            "ASI": {
                                                                "N": "front",
                                                                "MX": [1, 0, 0, 1, 0, 0],
                                                            }
                                                        }
                                                    ],
                                                }
                                            ],
                                        },
                                        {
                                            "LN": "Layer 1",
                                            "FR": [
                                                {
                                                    "I": 0,
                                                    "DU": 1,
                                                    "E": [
                                                        {
                                                            "ASI": {
                                                                "N": "back",
                                                                "MX": [1, 0, 0, 1, 0, 0],
                                                            }
                                                        }
                                                    ],
                                                }
                                            ],
                                        },
                                    ]
                                },
                            },
                            {
                                "SN": "Background",
                                "TL": {
                                    "L": [
                                        {
                                            "LN": "Layer 1",
                                            "FR": [
                                                {
                                                    "I": 0,
                                                    "DU": 1,
                                                    "E": [
                                                        {
                                                            "ASI": {
                                                                "N": "background",
                                                                "MX": [1, 0, 0, 1, 0, 0],
                                                            }
                                                        }
                                                    ],
                                                }
                                            ],
                                        }
                                    ]
                                },
                            },
                        ]
                    },
                }
            ),
            encoding="utf-8",
        )
        (atlas_dir / "spritemap1.json").write_text(
            json.dumps(
                {
                    "ATLAS": {
                        "SPRITES": [
                            {
                                "SPRITE": {
                                    "name": name,
                                    "x": index * 2,
                                    "y": 0,
                                    "w": 2,
                                    "h": 2,
                                    "rotated": False,
                                }
                            }
                            for index, name in enumerate(
                                ("back", "front", "background")
                            )
                        ]
                    }
                }
            ),
            encoding="utf-8",
        )
        sheet = pygame.Surface((6, 2), pygame.SRCALPHA)
        sheet.fill((20, 40, 240, 255), pygame.Rect(0, 0, 2, 2))
        sheet.fill((240, 20, 40, 255), pygame.Rect(2, 0, 2, 2))
        sheet.fill((20, 200, 40, 255), pygame.Rect(4, 0, 2, 2))
        pygame.image.save(sheet, atlas_dir / "spritemap1.png")

        screen = pygame.Surface((20, 20), pygame.SRCALPHA)
        rendered = AssetRenderer(self.asset_root).draw_animate_character(
            screen, "test", "idle", 0, (10, 10)
        )

        self.assertTrue(rendered)
        self.assertEqual(screen.get_at((9, 9)), (240, 20, 40, 255))

    def test_atlas_prefix_does_not_match_longer_animation_name(self):
        image_dir = self.asset_root / "shared" / "images"
        image_dir.mkdir(parents=True)
        sheet = pygame.Surface((4, 2), pygame.SRCALPHA)
        sheet.fill((20, 40, 240, 255), pygame.Rect(0, 0, 2, 2))
        sheet.fill((240, 20, 40, 255), pygame.Rect(2, 0, 2, 2))
        pygame.image.save(sheet, image_dir / "character.png")
        (image_dir / "character.xml").write_text(
            '<TextureAtlas><SubTexture name="BF NOTE LEFT0001" '
            'x="0" y="0" width="2" height="2" />'
            '<SubTexture name="BF NOTE LEFT MISS0001" '
            'x="2" y="0" width="2" height="2" /></TextureAtlas>',
            encoding="utf-8",
        )

        screen = pygame.Surface((20, 20), pygame.SRCALPHA)
        rendered = AssetRenderer(self.asset_root).draw_atlas_animation(
            screen, "shared:character", "BF NOTE LEFT", (10, 10)
        )

        self.assertTrue(rendered)
        self.assertEqual(screen.get_at((10, 10)), (20, 40, 240, 255))

    def test_draws_stage_props_from_stage_data(self):
        stage_file = self.asset_root / "preload" / "data" / "stages" / "mainStage.json"
        stage_file.parent.mkdir(parents=True)
        stage_file.write_text(
            json.dumps(
                {
                    "cameraZoom": 1.0,
                    "directory": "week1",
                    "characters": {},
                    "props": [
                        {
                            "name": "stageFront",
                            "assetPath": "floor",
                            "position": [640, 540],
                            "scale": [1, 1],
                            "zIndex": 1,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        image_dir = self.asset_root / "week1" / "images"
        image_dir.mkdir(parents=True)
        floor = pygame.Surface((4, 4), pygame.SRCALPHA)
        floor.fill((20, 180, 90, 255))
        pygame.image.save(floor, image_dir / "floor.png")

        screen = pygame.Surface((1280, 720), pygame.SRCALPHA)
        renderer = AssetRenderer(self.asset_root)
        with patch.object(
            renderer, "_scale_surface", wraps=renderer._scale_surface
        ) as scale_surface:
            rendered = renderer.draw_main_stage(screen)
            renderer.draw_main_stage(screen)

        self.assertTrue(rendered)
        self.assertEqual(scale_surface.call_count, 1)
        pixel = screen.get_at((641, 361))
        self.assertGreater(pixel.g, 150)
        self.assertGreater(pixel.a, 240)

    def test_draws_color_prop_from_selected_stage(self):
        stage_file = (
            self.asset_root
            / "preload"
            / "data"
            / "stages"
            / "testStage.json"
        )
        stage_file.parent.mkdir(parents=True)
        stage_file.write_text(
            json.dumps(
                {
                    "characters": {},
                    "props": [
                        {
                            "name": "solid",
                            "assetPath": "#123456",
                            "position": [-500, -500],
                            "scale": 3000,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )

        screen = pygame.Surface((1280, 720), pygame.SRCALPHA)
        rendered = AssetRenderer(self.asset_root).draw_stage(screen, "testStage")

        self.assertTrue(rendered)
        self.assertEqual(screen.get_at((640, 360)), (18, 52, 86, 255))

    def test_camera_renders_stage_content_that_was_offscreen_before_panning(self):
        stage_file = (
            self.asset_root
            / "preload"
            / "data"
            / "stages"
            / "testStage.json"
        )
        stage_file.parent.mkdir(parents=True)
        stage_file.write_text(
            json.dumps(
                {
                    "characters": {"dad": {"position": [0, 0]}},
                    "props": [
                        {
                            "name": "stageFront",
                            "assetPath": "#ff0000",
                            "position": [1920, 0],
                            "scale": [1920, 1080],
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )

        screen = pygame.Surface((100, 100), pygame.SRCALPHA)
        rendered = AssetRenderer(self.asset_root).draw_stage(
            screen,
            "testStage",
            camera_reference=(0, 0),
            camera_position=(1920, 0),
            camera_zoom=1.5,
        )

        self.assertTrue(rendered)
        self.assertEqual(screen.get_at((75, 75)), (255, 0, 0, 255))

    def test_stage_camera_focus_uses_character_center_and_camera_offsets(self):
        stage_file = (
            self.asset_root
            / "preload"
            / "data"
            / "stages"
            / "testStage.json"
        )
        character_file = (
            self.asset_root
            / "preload"
            / "data"
            / "characters"
            / "testDad.json"
        )
        stage_file.parent.mkdir(parents=True)
        character_file.parent.mkdir(parents=True)
        stage_file.write_text(
            json.dumps(
                {
                    "cameraZoom": 1.2,
                    "characters": {
                        "dad": {
                            "position": [100, 500],
                            "cameraOffsets": [10, -30],
                            "scale": 1,
                        }
                    },
                    "props": [],
                }
            ),
            encoding="utf-8",
        )
        character_file.write_text(
            json.dumps(
                {
                    "cameraOffsets": [5, 7],
                    "animations": [{"name": "idle", "prefix": "idle"}],
                }
            ),
            encoding="utf-8",
        )

        renderer = AssetRenderer(self.asset_root)
        with patch.object(
            renderer, "_character_idle_size", return_value=(200, 400)
        ):
            reference, focus, zoom = renderer.stage_camera_data(
                "testStage", "dad", "testDad", character_scale=0.5
            )

        self.assertEqual(reference, (100.0, 600.0))
        self.assertEqual(focus, (115.0, 377.0))
        self.assertEqual(zoom, 1.2)

    def test_boyfriend_uses_stage_role_flip_direction(self):
        stage_file = (
            self.asset_root
            / "preload"
            / "data"
            / "stages"
            / "mainStage.json"
        )
        character_file = (
            self.asset_root
            / "preload"
            / "data"
            / "characters"
            / "bf-dark.json"
        )
        stage_file.parent.mkdir(parents=True)
        character_file.parent.mkdir(parents=True)
        stage_file.write_text(
            json.dumps(
                {
                    "characters": {"bf": {"position": [960, 600]}},
                    "props": [],
                }
            ),
            encoding="utf-8",
        )
        character_file.write_text(
            json.dumps(
                {
                    "renderType": "multianimateatlas",
                    "flipX": True,
                    "animations": [{"name": "idle", "prefix": "idle"}],
                }
            ),
            encoding="utf-8",
        )

        renderer = AssetRenderer(self.asset_root)
        with (
            patch.object(renderer, "_load_animate_character", return_value=({}, {}, {}, {})),
            patch.object(renderer, "draw_animate_character", return_value=True) as draw,
        ):
            rendered = renderer.draw_animate_stage_character(
                pygame.Surface((1920, 1080), pygame.SRCALPHA),
                "bf",
                "idle",
                0,
                position_id="bf",
            )

        self.assertTrue(rendered)
        self.assertFalse(draw.call_args.kwargs["flip_x"])

    def test_draws_stage_character_animation_at_stage_position(self):
        stage_file = self.asset_root / "preload" / "data" / "stages" / "mainStage.json"
        stage_file.parent.mkdir(parents=True)
        stage_file.write_text(
            json.dumps(
                {
                    "cameraZoom": 1.0,
                    "characters": {"bf": {"position": [960, 600]}},
                    "props": [],
                }
            ),
            encoding="utf-8",
        )
        image_dir = self.asset_root / "shared" / "images"
        image_dir.mkdir(parents=True)
        sheet = pygame.Surface((8, 4), pygame.SRCALPHA)
        sheet.fill((240, 20, 40, 255), pygame.Rect(0, 0, 4, 4))
        sheet.fill((20, 40, 240, 255), pygame.Rect(4, 0, 4, 4))
        pygame.image.save(sheet, image_dir / "character.png")
        (image_dir / "character.xml").write_text(
            '<TextureAtlas><SubTexture name="idle0000" '
            'x="0" y="0" width="4" height="4" />'
            '<SubTexture name="idle0001" '
            'x="4" y="0" width="4" height="4" /></TextureAtlas>',
            encoding="utf-8",
        )

        screen = pygame.Surface((1920, 1080), pygame.SRCALPHA)
        rendered = AssetRenderer(self.asset_root).draw_stage_character(
            screen, "bf", "shared:character", "idle", 1
        )

        self.assertTrue(rendered)
        self.assertEqual(screen.get_at((960, 539)), (20, 40, 240, 255))

    def test_draws_song_selected_sparrow_character(self):
        stage_file = self.asset_root / "preload" / "data" / "stages" / "mainStage.json"
        character_file = (
            self.asset_root / "preload" / "data" / "characters" / "pixel.json"
        )
        stage_file.parent.mkdir(parents=True)
        character_file.parent.mkdir(parents=True)
        stage_file.write_text(
            json.dumps(
                {
                    "characters": {"bf": {"position": [960, 600]}},
                    "props": [],
                }
            ),
            encoding="utf-8",
        )
        character_file.write_text(
            json.dumps(
                {
                    "renderType": "sparrow",
                    "assetPath": "shared:characters/pixel",
                    "animations": [{"name": "idle", "prefix": "idle"}],
                }
            ),
            encoding="utf-8",
        )
        image_dir = self.asset_root / "shared" / "images" / "characters"
        image_dir.mkdir(parents=True)
        sheet = pygame.Surface((2, 2), pygame.SRCALPHA)
        sheet.fill((240, 20, 40, 255))
        pygame.image.save(sheet, image_dir / "pixel.png")
        (image_dir / "pixel.xml").write_text(
            '<TextureAtlas><SubTexture name="idle0000" '
            'x="0" y="0" width="2" height="2" /></TextureAtlas>',
            encoding="utf-8",
        )

        screen = pygame.Surface((1920, 1080), pygame.SRCALPHA)
        rendered = AssetRenderer(self.asset_root).draw_animate_stage_character(
            screen,
            "pixel",
            "idle",
            0,
            stage_id="mainStage",
            position_id="bf",
        )

        self.assertTrue(rendered)
        self.assertEqual(screen.get_at((959, 538)), (240, 20, 40, 255))

    def test_draws_song_selected_packer_character(self):
        stage_file = self.asset_root / "preload" / "data" / "stages" / "mainStage.json"
        character_file = (
            self.asset_root / "preload" / "data" / "characters" / "packer.json"
        )
        stage_file.parent.mkdir(parents=True)
        character_file.parent.mkdir(parents=True)
        stage_file.write_text(
            json.dumps(
                {
                    "characters": {"dad": {"position": [960, 600]}},
                    "props": [],
                }
            ),
            encoding="utf-8",
        )
        character_file.write_text(
            json.dumps(
                {
                    "renderType": "packer",
                    "assetPath": "shared:characters/packer",
                    "animations": [{"name": "idle", "prefix": "idle_"}],
                }
            ),
            encoding="utf-8",
        )
        image_dir = self.asset_root / "shared" / "images" / "characters"
        image_dir.mkdir(parents=True)
        sheet = pygame.Surface((2, 2), pygame.SRCALPHA)
        sheet.fill((20, 40, 240, 255))
        pygame.image.save(sheet, image_dir / "packer.png")
        (image_dir / "packer.txt").write_text(
            "idle_0 = 0 0 2 2\n",
            encoding="utf-8",
        )

        screen = pygame.Surface((1920, 1080), pygame.SRCALPHA)
        rendered = AssetRenderer(self.asset_root).draw_animate_stage_character(
            screen,
            "packer",
            "idle",
            0,
            stage_id="mainStage",
            position_id="dad",
        )

        self.assertTrue(rendered)
        self.assertEqual(screen.get_at((959, 538)), (20, 40, 240, 255))


if __name__ == "__main__":
    unittest.main()
