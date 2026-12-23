import unittest

from funkin.play.scoring.Scoring import (
    SaveScoreData,
    ScoreTallies,
    Scoring,
    ScoringRank,
    ScoringSystem,
)


class ScoringTests(unittest.TestCase):
    def test_pbot1_timing_scores_and_judgments(self):
        self.assertEqual(Scoring.score_note(0), Scoring.PBOT1_MAX_SCORE)
        self.assertGreater(Scoring.score_note(45), Scoring.score_note(90))
        self.assertEqual(Scoring.judge_note(-45), "sick")
        self.assertEqual(Scoring.judge_note(90), "good")
        self.assertEqual(Scoring.score_note(161), Scoring.PBOT1_MISS_SCORE)
        self.assertEqual(Scoring.judge_note(161), "miss")

    def test_legacy_and_week7_scoring_boundaries(self):
        self.assertEqual(Scoring.score_note(0, ScoringSystem.LEGACY), 350)
        self.assertEqual(Scoring.score_note(166, ScoringSystem.LEGACY), 50)
        self.assertEqual(Scoring.score_note(166, ScoringSystem.WEEK7), 50)
        self.assertEqual(Scoring.get_miss_score(ScoringSystem.LEGACY), -10)

    def test_completion_and_rank(self):
        perfect = SaveScoreData(ScoreTallies(total_notes=10, sick=10))
        excellent = SaveScoreData(ScoreTallies(total_notes=10, sick=9))
        self.assertEqual(Scoring.calculate_rank(perfect), ScoringRank.PERFECT_GOLD)
        self.assertEqual(Scoring.calculate_rank(excellent), ScoringRank.EXCELLENT)
        self.assertEqual(Scoring.tally_completion(ScoreTallies(10, sick=5, missed=2)), 0.3)
        self.assertIsNone(Scoring.calculate_rank(SaveScoreData(ScoreTallies(0))))

    def test_rank_order_and_source_assets(self):
        self.assertGreater(ScoringRank.PERFECT, ScoringRank.EXCELLENT)
        self.assertEqual(
            ScoringRank.PERFECT_GOLD.get_freeplay_rank_icon_asset(), "PERFECTSICK"
        )
        self.assertEqual(ScoringRank.SHIT.get_ver_text_asset(), "resultScreen/rankText/rankTextLOSS")


if __name__ == "__main__":
    unittest.main()
