import unittest

from funkin.Conductor import Conductor
from funkin.data.song.SongData import (
    NoteParamData,
    SongChartData,
    SongEventData,
    SongMetadata,
    SongNoteData,
    SongOffsets,
    SongTimeChange,
)


class SongDataTests(unittest.TestCase):
    def test_time_change_compact_json_round_trip(self):
        source = SongTimeChange(1000, 150, 3, 4, 2.5, [3, 3, 2])
        self.assertEqual(SongTimeChange.from_dict(source.to_dict()), source)

    def test_note_direction_and_strumline(self):
        note = SongNoteData(100, 6, 250, "alt", [NoteParamData("x", 1)])
        self.assertEqual(note.get_direction(), 2)
        self.assertEqual(note.get_direction_name(), "Up")
        self.assertEqual(note.get_strumline_index(), 1)
        self.assertFalse(note.get_must_hit_note())
        self.assertTrue(note.is_hold_note)
        self.assertEqual(SongNoteData(0, -1).get_direction_name(), "Unknown")

    def test_note_timing_cache_invalidates_when_time_changes(self):
        conductor = Conductor()
        conductor.map_time_changes([SongTimeChange(0, 120)])
        note = SongNoteData(500, 0)
        self.assertEqual(note.get_step_time(conductor=conductor), 4)
        note.time = 1000
        self.assertEqual(note.get_step_time(conductor=conductor), 8)

    def test_clone_copies_custom_parameters(self):
        note = SongNoteData(100, 1, kind="custom", params=[NoteParamData("x", 2)])
        clone = note.clone()
        self.assertEqual(note, clone)
        self.assertIsNot(note.params[0], clone.params[0])

    def test_note_alias_serialization_round_trip(self):
        note = SongNoteData(123.5, 6, 250, "alt", [NoteParamData("speed", 1.2)])
        self.assertEqual(SongNoteData.from_dict(note.to_dict()), note)

    def test_metadata_clone_and_serialization(self):
        metadata = SongMetadata("Test Song", "Test Artist", variation="pico")
        metadata.offsets.set_vocal_offset("bf", 12)
        clone = metadata.clone()
        self.assertEqual(clone.play_data.characters.player, "bf")
        self.assertIsNot(clone.offsets, metadata.offsets)
        serialized = metadata.serialize(pretty=False)
        self.assertIn('"songName":"Test Song"', serialized)
        self.assertNotIn('"variation"', serialized)
        self.assertIn("\"generatedBy\":\"Friday Night Funkin' - 0.8.7\"", serialized)

    def test_chart_fallback_and_deep_clone(self):
        event = SongEventData(500, "CameraFocus", {"target": "bf"})
        note = SongNoteData(500, 0)
        chart = SongChartData({"default": 1.2}, [event], {"normal": [note]})
        chart.set_notes([SongNoteData(250, 1)], "easy")
        self.assertEqual(chart.get_scroll_speed("hard"), 1.2)
        self.assertEqual(chart.get_notes("hard"), chart.get_notes("normal"))
        clone = chart.clone()
        self.assertIsNot(clone.events[0], event)
        self.assertIsNot(clone.notes["normal"][0], note)

    def test_event_typed_access_and_time_cache(self):
        conductor = Conductor()
        conductor.map_time_changes([SongTimeChange(0, 120)])
        event = SongEventData(500, "Test", {"count": "4", "enabled": True})
        self.assertEqual(event.get_step_time(conductor=conductor), 4)
        self.assertEqual(event.get_int("count"), 4)
        self.assertTrue(event.get_bool("enabled"))
        event.time = 1000
        self.assertEqual(event.get_step_time(conductor=conductor), 8)

    def test_song_offsets_select_instrumental_and_vocal_offsets(self):
        offsets = SongOffsets(instrumental=10, alt_instrumentals={"pico": 20})
        offsets.set_vocal_offset("bf", -5)
        self.assertEqual(offsets.get_instrumental_offset("pico"), 20)
        self.assertEqual(offsets.get_instrumental_offset("unknown"), 10)
        self.assertEqual(offsets.get_vocal_offset("bf"), -5)
        self.assertEqual(offsets.get_vocal_offset("bf", "pico"), 0)


if __name__ == "__main__":
    unittest.main()
