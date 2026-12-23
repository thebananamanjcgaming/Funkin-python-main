import json
import tempfile
import unittest
from pathlib import Path

from funkin.data.song.SongRegistry import SongRegistry
from funkin.data.song.importer.FNFLegacyData import FNFLegacyData
from funkin.data.song.importer.FNFLegacyImporter import FNFLegacyImporter


class FNFLegacyImporterTests(unittest.TestCase):
    def setUp(self):
        self.data = FNFLegacyData.from_dict(
            {
                "song": {
                    "song": "Test Song",
                    "bpm": 120,
                    "speed": {"easy": 0.8, "normal": 1.0, "hard": 1.2},
                    "player1": "bf",
                    "player2": "dad",
                    "stageDefault": "mainStage",
                    "notes": [
                        {
                            "mustHitSection": True,
                            "sectionNotes": [[100, 0, 0, False], [125, -1, 0]],
                        },
                        {
                            "mustHitSection": False,
                            "changeBPM": True,
                            "bpm": 150,
                            "sectionNotes": [[500, 4, 250, True], [510, 12, 0]],
                        },
                    ],
                }
            }
        )

    def test_migrates_metadata_tempo_and_camera_changes(self):
        metadata = FNFLegacyImporter.migrate_metadata(self.data)
        chart = FNFLegacyImporter.migrate_chart_data(self.data)

        self.assertEqual(metadata.song_name, "Test Song")
        self.assertEqual(metadata.play_data.difficulties, ["normal"])
        self.assertEqual(metadata.time_changes[1].time_stamp, 500)
        self.assertEqual(metadata.time_changes[1].bpm, 150)
        self.assertEqual(
            [(event.time, event.value) for event in chart.events],
            [(100, {"char": 0}), (500, {"char": 1})],
        )

    def test_remaps_player_lanes_skips_events_and_preserves_alt_holds(self):
        chart = FNFLegacyImporter.migrate_chart_data(self.data)
        notes = chart.get_notes("normal")

        self.assertEqual(
            [(note.time, note.data, note.length, note.kind) for note in notes],
            [(100, 0, 0, None), (500, 0, 250, "alt"), (510, 0, 0, None)],
        )
        self.assertEqual(chart.get_scroll_speed("hard"), 1.2)

    def test_loads_legacy_json_through_song_registry(self):
        payload = {
            "song": {
                "song": "Legacy Song",
                "bpm": 100,
                "speed": 1,
                "notes": [
                    {"mustHitSection": True, "sectionNotes": [[10, 1, 0]]}
                ],
            }
        }
        with tempfile.TemporaryDirectory() as directory:
            chart_path = Path(directory) / "legacy.json"
            chart_path.write_text(json.dumps(payload), encoding="utf-8")
            song = SongRegistry.load_local_chart(chart_path)

        self.assertEqual(song.metadata.song_name, "Legacy Song")
        self.assertEqual([(note.time, note.data) for note in song.notes], [(10, 1)])

    def test_rejects_malformed_legacy_note_tuples(self):
        with self.assertRaisesRegex(ValueError, "at least time and direction"):
            FNFLegacyImporter.parse_legacy_data_raw(
                json.dumps({"song": {"notes": [{"sectionNotes": [[10]]}]}})
            )

    def test_loads_osu_mania_file_and_maps_tempo_and_holds(self):
        osu_content = """osu file format v14

[Metadata]
Title:Import Test
TitleUnicode:Import Test Unicode
Artist:Test Artist
Creator:Chart Author
Version:Hard

[Difficulty]
CircleSize:4
OverallDifficulty:8

[TimingPoints]
0,500,4,0,0,100,1,0
1000,400,4,0,0,100,1,0
500,-100,4,0,0,100,0,0

[HitObjects]
64,192,1000,1,0,0:0:0:0:
192,192,2000,128,0,3000:0:0:0:0
"""
        with tempfile.TemporaryDirectory() as directory:
            chart_path = Path(directory) / "mania.osu"
            chart_path.write_text(osu_content, encoding="utf-8")
            song = SongRegistry.load_local_chart(chart_path)

        self.assertEqual(song.metadata.song_name, "Import Test Unicode")
        self.assertEqual(song.metadata.artist, "Test Artist")
        self.assertEqual(
            [(change.time_stamp, change.bpm) for change in song.metadata.time_changes],
            [(0, 120), (1000, 150)],
        )
        self.assertEqual(
            [(note.time, note.data, note.length) for note in song.notes],
            [(1000, 0, 0), (2000, 1, 1000)],
        )

    def test_loads_stepmania_file_and_converts_hold_mine_and_fake_notes(self):
        step_content = """#TITLE:Step Test;
#ARTIST:Composer;
#CREDIT:Mapper;
#OFFSET:0.5;
#BPMS:0=120,4=240;
#NOTES:
 dance-single:
 :
 Hard:
 8:
 0.000,0.000,0.000,0.000,0.000:
2000
0000
0000
0000
,
3000
0M00
0000
F000
;
"""
        with tempfile.TemporaryDirectory() as directory:
            chart_path = Path(directory) / "step.sm"
            chart_path.write_text(step_content, encoding="utf-8")
            song = SongRegistry.load_local_chart(chart_path)

        self.assertEqual(song.metadata.song_name, "Step Test")
        self.assertEqual(song.metadata.charter, "Mapper")
        self.assertEqual(song.difficulty, "Hard")
        self.assertEqual(
            [(change.time_stamp, change.bpm) for change in song.metadata.time_changes],
            [(0, 120), (2000, 240)],
        )
        self.assertEqual(
            [(note.time, note.data, note.length, note.kind) for note in song.notes],
            [(-500, 0, 2000, None), (1750, 1, 0, "mine"), (2250, 0, 0, "fake")],
        )


if __name__ == "__main__":
    unittest.main()
