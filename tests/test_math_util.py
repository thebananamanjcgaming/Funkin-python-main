import unittest

from funkin.util.MathUtil import smooth_lerp_precision


class MathUtilTests(unittest.TestCase):
    def test_smooth_lerp_precision_matches_source_curve(self):
        self.assertEqual(smooth_lerp_precision(2.0, 8.0, 0.0, 0.451), 2.0)
        self.assertAlmostEqual(
            smooth_lerp_precision(2.0, 8.0, 0.451, 0.451),
            7.94,
        )

    def test_smooth_lerp_precision_is_frame_rate_independent(self):
        one_frame_at_60hz = smooth_lerp_precision(0.0, 100.0, 1 / 60, 0.451)
        two_frames_at_120hz = smooth_lerp_precision(
            smooth_lerp_precision(0.0, 100.0, 1 / 120, 0.451),
            100.0,
            1 / 120,
            0.451,
        )
        self.assertAlmostEqual(one_frame_at_60hz, two_frames_at_120hz)


if __name__ == "__main__":
    unittest.main()
