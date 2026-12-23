import unittest

from funkin.play.notes.NoteDirection import NoteDirection


class NoteDirectionTests(unittest.TestCase):
    def test_direction_properties(self):
        self.assertEqual(NoteDirection.DOWN.name_lower, "down")
        self.assertEqual(NoteDirection.DOWN.name, "down")
        self.assertEqual(NoteDirection.UP.name_upper, "UP")
        self.assertEqual(NoteDirection.LEFT.color_name, "purple")
        self.assertEqual(NoteDirection.RIGHT.color, 0xFFCC1111)
        self.assertEqual(str(NoteDirection.RIGHT), "right")

    def test_from_integer_matches_haxe_remainder_behavior(self):
        self.assertEqual(NoteDirection.from_int(6), NoteDirection.UP)
        self.assertEqual(NoteDirection.from_int(-1), NoteDirection.LEFT)


if __name__ == "__main__":
    unittest.main()
