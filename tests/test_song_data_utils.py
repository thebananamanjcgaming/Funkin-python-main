import unittest

from funkin.data.song.SongData import SongEventData, SongNoteData, SongTimeChange
from funkin.data.song.SongDataUtils import SongClipboardItems, SongDataUtils
from funkin.data.song.SongNoteDataUtils import SongNoteDataUtils


class SongDataUtilsTests(unittest.TestCase):
    def test_mirror_flips_lane_and_reflects_timing_without_mutating_input(self):
        notes = [SongNoteData(100, 0), SongNoteData(300, 5, 50, "alt")]

        mirrored = SongDataUtils.mirror_notes(notes)

        self.assertEqual([(note.time, note.data) for note in mirrored], [(300, 3), (100, 6)])
        self.assertEqual([(note.time, note.data) for note in notes], [(100, 0), (300, 5)])

    def test_clipboard_build_sorts_and_rebases_notes(self):
        notes = [SongNoteData(300, 2), SongNoteData(100, 1)]

        result = SongDataUtils.build_note_clipboard(notes)

        self.assertEqual(
            [(note.time, note.data) for note in result],
            [(-200, 1), (0, 2)],
        )
        self.assertEqual([note.time for note in notes], [100, 300])

    def test_stacked_notes_tracks_overlapped_and_holds_overwrite_by_length(self):
        first = SongNoteData(100, 0, 100)
        aligned = SongNoteData(100.5, 0, 0)
        later = SongNoteData(100.75, 0, 200)
        overlapped = []

        stacked = SongNoteDataUtils.list_stacked_notes(
            [first, aligned], 0, overlapped=overlapped
        )
        replaced = []
        result = SongNoteDataUtils.concat_overwrite(
            [first], [later], overwritten_notes=replaced
        )

        self.assertEqual(stacked, [first, aligned])
        self.assertEqual(overlapped, [first])
        self.assertIs(result[0], later)
        self.assertEqual(replaced, [first])

    def test_filters_and_sorts_event_and_time_change_models(self):
        events = [SongEventData(20, "B"), SongEventData(10, "A")]
        changes = [SongTimeChange(20, 120), SongTimeChange(0, 100)]

        self.assertEqual(
            [event.event_kind for event in SongDataUtils.sort_events(events)],
            ["A", "B"],
        )
        self.assertEqual(
            [change.time_stamp for change in SongDataUtils.sort_time_changes(changes)],
            [0, 20],
        )
        self.assertEqual(
            [event.time for event in SongDataUtils.get_events_with_kind(events, ["B"])],
            [20],
        )

    def test_subtraction_and_clipboard_data_round_trip_use_value_semantics(self):
        note = SongNoteData(100, 2, 50, "alt")
        event = SongEventData(200, "FocusCamera", {"char": 1})
        clipboard = SongClipboardItems([note], [event])
        parsed = SongClipboardItems.from_dict(clipboard.to_dict())

        self.assertEqual(SongDataUtils.subtract_notes([note], [note.clone()]), [])
        self.assertEqual(SongDataUtils.subtract_events([event], [event.clone()]), [])
        self.assertEqual(parsed.notes, [note])
        self.assertEqual(parsed.events, [event])


if __name__ == "__main__":
    unittest.main()
