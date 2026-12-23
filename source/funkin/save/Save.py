"""Save system ported 1:1 from source/funkin/save/Save.hx.

Persists to JSON at the same location as the Haxe build's save data,
mirroring the exact API surface:
- getLevelScore / setLevelScore / isLevelHighScore / hasBeatenLevel
- getSongScore / setSongScore / applySongRank / isSongHighScore / isSongHighRank / getSongRank
- hasBeatenSong / favoriteSong / unfavoriteSong / isSongFavorited
"""

from __future__ import annotations

import json
import os
from pathlib import Path

SAVE_DIR = Path(os.environ.get("APPDATA", Path.home())) / "FunkinPython" / "saves"
SAVE_FILE = SAVE_DIR / "funkin.json"
DEFAULT_DIFFICULTY_LIST = ("easy", "normal", "hard")


class SaveScoreData(dict):
    """{score:int, tallies:{sick,good,bad,shit,missed,combo,maxCombo,totalNotesHit,totalNotes}}"""


class Save:
    """Persistent save data, mirroring funkin.save.Save."""

    _instance: "Save | None" = None

    def __init__(self) -> None:
        self.data: dict = {}
        self._load()

    @classmethod
    def instance(cls) -> "Save":
        if cls._instance is None:
            cls._instance = Save()
        return cls._instance

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------
    def _load(self) -> None:
        try:
            self.data = json.loads(SAVE_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = self._default()
        # Defensive defaults, matching SaveDataMigrator behavior.
        self.data.setdefault("scores", {"songs": {}, "levels": {}})
        self.data["scores"].setdefault("songs", {})
        self.data["scores"].setdefault("levels", {})
        self.data.setdefault("favoriteSongs", [])

    def flush(self) -> None:
        try:
            SAVE_DIR.mkdir(parents=True, exist_ok=True)
            SAVE_FILE.write_text(
                json.dumps(self.data, indent=1), encoding="utf-8"
            )
        except OSError:
            pass

    def clear_data(self) -> None:
        """Save.clearData(): wipe scores, favourites and options."""
        self.data.clear()
        self.data.update(self._default())
        self.flush()

    @staticmethod
    def _default() -> dict:
        return {"scores": {"songs": {}, "levels": {}}, "favoriteSongs": []}

    # ------------------------------------------------------------------
    # Level (week) scores - Save.hx:398-481
    # ------------------------------------------------------------------
    def get_level_score(self, level_id: str, difficulty_id: str = "normal"):
        levels = self.data["scores"]["levels"]
        level = levels.get(level_id, {})
        return level.get(difficulty_id)

    def set_level_score(self, level_id: str, difficulty_id: str, score: dict) -> None:
        levels = self.data["scores"]["levels"]
        level = levels.setdefault(level_id, {})
        level[difficulty_id] = score
        self.flush()

    def is_level_high_score(self, level_id: str, difficulty_id: str, score: dict) -> bool:
        current = self.get_level_score(level_id, difficulty_id)
        if current is None:
            return True
        return score["score"] > current["score"]

    def has_beaten_level(
        self, level_id: str, difficulty_list=None
    ) -> bool:
        if difficulty_list is None:
            difficulty_list = DEFAULT_DIFFICULTY_LIST
        for difficulty in difficulty_list:
            score = self.get_level_score(level_id, difficulty)
            if score is not None and score["score"] > 0:
                return True
        return False

    # ------------------------------------------------------------------
    # Song scores - Save.hx:491-659
    # ------------------------------------------------------------------
    def get_song_score(self, song_id: str, difficulty_id: str = "normal", variation: str | None = None):
        if variation not in (None, "", "default", "erect"):
            difficulty_id = "{}-{}".format(difficulty_id, variation)
        songs = self.data["scores"]["songs"]
        song = songs.get(song_id, {})
        return song.get(difficulty_id)

    def set_song_score(self, song_id: str, difficulty_id: str, score: dict) -> None:
        songs = self.data["scores"]["songs"]
        song = songs.setdefault(song_id, {})
        song[difficulty_id] = score
        self.flush()

    def apply_song_rank(self, song_id: str, difficulty_id: str, new_score_data: dict) -> None:
        """Only replace the ranking data if the new rank/score is better.

        Mirrors Save.hx:533-559.
        """
        if not new_score_data:
            return
        songs = self.data["scores"]["songs"]
        song = songs.setdefault(song_id, {})
        previous = song.get(difficulty_id)
        if previous is None:
            song[difficulty_id] = new_score_data
            self.flush()
            return
        previous_score = previous.get("score", 0)
        new_score = new_score_data.get("score", 0)
        previous_tallies = previous.get("tallies", {})
        new_tallies = new_score_data.get("tallies", {})
        previous_accuracy = _tally_completion(previous_tallies)
        new_accuracy = _tally_completion(new_tallies)
        song[difficulty_id] = {
            "score": max(previous_score, new_score),
            "tallies": (
                new_tallies
                if (new_score > previous_score or new_accuracy > previous_accuracy)
                else previous_tallies
            ),
        }
        self.flush()

    def is_song_high_score(self, song_id: str, difficulty_id: str, score: dict) -> bool:
        current = self.get_song_score(song_id, difficulty_id)
        if current is None:
            return True
        return score["score"] > current["score"]

    def is_song_high_rank(self, song_id: str, difficulty_id: str, score: dict) -> bool:
        from funkin.play.scoring.Scoring import Scoring
        from funkin.play.scoring.Scoring import SaveScoreData, ScoreTallies

        new_rank = Scoring.calculate_rank(_to_save_score_data(score))
        if new_rank is None:
            return False
        current = self.get_song_score(song_id, difficulty_id)
        current_rank = Scoring.calculate_rank(_to_save_score_data(current))
        if current_rank is None:
            return True
        return new_rank > current_rank

    def get_song_rank(self, song_id: str, difficulty_id: str = "normal", variation: str | None = None):
        from funkin.play.scoring.Scoring import Scoring

        return Scoring.calculate_rank(
            _to_save_score_data(self.get_song_score(song_id, difficulty_id, variation))
        )

    def has_beaten_song(self, song_id: str, difficulty_list=None, variation: str | None = None) -> bool:
        if difficulty_list is None:
            difficulty_list = DEFAULT_DIFFICULTY_LIST
        if variation is None:
            variation = ""
        for difficulty in difficulty_list:
            if variation:
                difficulty = "{}-{}".format(difficulty, variation)
            score = self.get_song_score(song_id, difficulty)
            if score is not None and score.get("score", 0) > 0:
                return True
        return False

    # ------------------------------------------------------------------
    # Favorites - Save.hx:661-687
    # ------------------------------------------------------------------
    def is_song_favorited(self, song_id: str) -> bool:
        return song_id in self.data["favoriteSongs"]

    def favorite_song(self, song_id: str) -> None:
        if not self.is_song_favorited(song_id):
            self.data["favoriteSongs"].append(song_id)
            self.flush()

    def unfavorite_song(self, song_id: str) -> None:
        if self.is_song_favorited(song_id):
            self.data["favoriteSongs"].remove(song_id)
            self.flush()


def _to_save_score_data(score: dict):
    """Convert a persisted score dict to the SaveScoreData dataclass that
    Scoring.calculate_rank expects."""
    if not score:
        return None
    from funkin.play.scoring.Scoring import SaveScoreData, ScoreTallies

    tallies = score.get("tallies") or {}
    return SaveScoreData(
        tallies=ScoreTallies(
            total_notes=tallies.get("totalNotes", 0),
            sick=tallies.get("sick", 0),
            good=tallies.get("good", 0),
            missed=tallies.get("missed", 0),
        )
    )


def _tally_completion(tallies: dict) -> float:
    """Mirror of Scoring.tallyCompletion for score-comparison purposes."""
    total_notes = tallies.get("totalNotes", 0)
    if total_notes <= 0:
        return 0.0
    hits = (
        tallies.get("sick", 0)
        + tallies.get("good", 0)
        + tallies.get("bad", 0)
        + tallies.get("shit", 0)
    )
    return hits / total_notes
