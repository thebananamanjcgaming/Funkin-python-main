import unittest
from pathlib import Path
import json
import tempfile

from funkin.data.song.SongRegistry import SongRegistry
from funkin.data.song.SongData import SongTimeFormat


PROJECT_ROOT = Path(__file__).resolve().parents[1]

class SongRegistryTests(unittest.TestCase):
    def test_loads_song_pair_from_fnf_asset_layout(self):
        with tempfile.TemporaryDirectory() as directory:
            expected_song_id = Path(directory).name
            chart_path = Path(directory) / "unit-test-chart.json"
            metadata_path = Path(directory) / "unit-test-metadata.json"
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
                        "songName": "Registry Test",
                        "artist": "Test Artist",
                        "timeFormat": "ms",
                        "timeChanges": [{"t": 0, "bpm": 120}],
                    }
                ),
                encoding="utf-8",
            )
            song = SongRegistry.load_local_chart(chart_path)

        self.assertEqual(song.metadata.song_name, "Registry Test")
        self.assertEqual(song.metadata.time_format, SongTimeFormat.MILLISECONDS)
        self.assertEqual(song.chart.get_scroll_speed("normal"), 1.0)
        self.assertEqual(len(song.notes), 1)
        self.assertEqual(song.song_id, expected_song_id)

    def test_rejects_missing_chart_file(self):
        with self.assertRaises(FileNotFoundError):
            SongRegistry.load_local_chart(PROJECT_ROOT / "does-not-exist-chart.json")

    def test_migrates_v2_1_metadata_fields(self):
        metadata = SongRegistry._load_metadata(
            {
                "version": "2.1.0",
                "songName": "Old Song",
                "artist": "Old Artist",
                "timeFormat": "ms",
                "playData": {
                    "songVariations": ["erect"],
                    "difficulties": ["hard"],
                    "characters": {
                        "player": "bf",
                        "girlfriend": "gf",
                        "opponent": "dad",
                    },
                    "stage": "mainStage",
                    "noteSkin": "pixel",
                },
            }
        )

        self.assertEqual(metadata.play_data.note_style, "pixel")
        self.assertEqual(metadata.play_data.ratings, {"default": 1})
        self.assertEqual(metadata.charter, "Unknown")

    def test_migrates_v2_0_playable_character_map(self):
        metadata = SongRegistry._load_metadata(
            {
                "version": "2.0.0",
                "songName": "Old Song",
                "artist": "Old Artist",
                "timeFormat": "ms",
                "playData": {
                    "difficulties": ["normal"],
                    "playableChars": {
                        "bf-pixel": {"g": "gf-pixel", "o": "dad-pixel", "i": "bf-pixel"}
                    },
                    "stage": "school",
                    "noteSkin": "pixel",
                },
            }
        )

        self.assertEqual(metadata.play_data.characters.player, "bf-pixel")
        self.assertEqual(metadata.play_data.characters.girlfriend, "gf-pixel")
        self.assertEqual(metadata.play_data.characters.opponent, "dad-pixel")
        self.assertEqual(metadata.play_data.characters.instrumental, "bf-pixel")
        self.assertEqual(metadata.play_data.note_style, "pixel")

    def test_rejects_unmigratable_metadata_versions(self):
        with self.assertRaisesRegex(ValueError, "cannot be migrated"):
            SongRegistry._load_metadata(
                {"version": "1.0.0", "songName": "Unknown", "artist": "Unknown"}
            )


if __name__ == "__main__":
    unittest.main()
