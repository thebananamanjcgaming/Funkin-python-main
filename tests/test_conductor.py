import unittest

from funkin.Conductor import Conductor
from funkin.data.song.SongData import SongTimeChange


class ConductorTests(unittest.TestCase):
    def test_constant_tempo_conversions(self):
        conductor = Conductor()
        conductor.map_time_changes([SongTimeChange(0, 120)])
        self.assertAlmostEqual(conductor.get_time_in_steps(500), 4.0)
        self.assertAlmostEqual(conductor.get_step_time_in_ms(4), 500.0)
        self.assertAlmostEqual(conductor.get_beat_time_in_ms(1), 500.0)
        self.assertAlmostEqual(conductor.get_time_in_measures(2000), 1.0)
        self.assertAlmostEqual(conductor.get_measure_time_in_ms(1), 2000.0)

    def test_bpm_change_preserves_continuous_step_timeline(self):
        conductor = Conductor()
        conductor.map_time_changes(
            [SongTimeChange(0, 120), SongTimeChange(1000, 60)]
        )
        self.assertEqual(conductor.time_changes[1].beat_time, 2.0)
        self.assertAlmostEqual(conductor.get_time_in_steps(500), 4.0)
        self.assertAlmostEqual(conductor.get_time_in_steps(1500), 10.0)
        self.assertAlmostEqual(conductor.get_step_time_in_ms(10), 1500.0)

    def test_map_sorts_and_clamps_negative_time_changes(self):
        conductor = Conductor()
        conductor.map_time_changes(
            [SongTimeChange(1000, 120), SongTimeChange(-20, 120)]
        )
        self.assertEqual([change.time_stamp for change in conductor.time_changes], [0, 1000])

    def test_update_dispatches_only_changed_beat_units(self):
        conductor = Conductor()
        conductor.map_time_changes([SongTimeChange(0, 120)])
        events = []
        conductor.on_step_hit.add(lambda: events.append("step"))
        conductor.on_beat_hit.add(lambda: events.append("beat"))
        conductor.on_measure_hit.add(lambda: events.append("measure"))
        conductor.update(125, apply_offsets=False)
        self.assertEqual(events, ["step"])
        conductor.update(500, apply_offsets=False)
        self.assertEqual(events, ["step", "step", "beat"])

    def test_time_signature_controls_measure_length(self):
        conductor = Conductor()
        conductor.map_time_changes([SongTimeChange(0, 120, 3, 4)])
        self.assertAlmostEqual(conductor.measure_length_ms, 1500.0)
        self.assertAlmostEqual(conductor.get_time_in_measures(1500), 1.0)

    def test_singleton_forwards_instance_signals(self):
        Conductor.reset()
        conductor = Conductor.instance()
        events = []
        callback = lambda: events.append("step")
        Conductor.step_hit.add(callback)
        conductor.map_time_changes([SongTimeChange(0, 120)])
        conductor.update(125, apply_offsets=False)
        self.assertEqual(events, ["step"])
        Conductor.step_hit.remove(callback)


if __name__ == "__main__":
    unittest.main()
