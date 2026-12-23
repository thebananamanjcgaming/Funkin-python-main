import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from unittest.mock import patch

from funkin.data.song.SongData import (
    SongChartData,
    SongMetadata,
    SongOffsets,
)
from funkin.data.song.SongRegistry import LoadedSong
from funkin.util.AudioManager import AudioManager


class AudioManagerTests(unittest.TestCase):
    def test_pause_music_uses_breakfast_and_fades_in(self):
        with tempfile.TemporaryDirectory() as directory:
            asset_root = Path(directory)
            pause_track = (
                asset_root / "shared" / "music" / "breakfast" / "breakfast.ogg"
            )
            pause_track.parent.mkdir(parents=True)
            pause_track.touch()
            audio = AudioManager(asset_root)
            channel = Mock()
            sound = Mock()
            sound.get_length.return_value = 60.0

            with (
                patch.object(audio, "_ensure_mixer"),
                patch("pygame.mixer.Sound", return_value=sound),
                patch("pygame.mixer.Channel", return_value=channel),
            ):
                self.assertTrue(audio.play_pause_music(100))
                audio.update(5100)
                audio.stop_pause_music()

        channel.play.assert_called_once()
        self.assertIs(channel.play.call_args.args[0], sound)
        self.assertEqual(channel.play.call_args.kwargs["loops"], -1)
        channel.set_volume.assert_any_call(0.0)
        channel.set_volume.assert_any_call(0.75)
        channel.stop.assert_called_once()

    def test_selects_song_instrumental_and_character_vocals(self):
        with tempfile.TemporaryDirectory() as directory:
            asset_root = Path(directory)
            song_dir = asset_root / "songs" / "test-song"
            song_dir.mkdir(parents=True)
            variant_path = song_dir / "Inst-alt.ogg"
            variant_path.touch()
            (song_dir / "Inst.ogg").touch()
            player_voice = song_dir / "Voices-bf.ogg"
            opponent_voice = song_dir / "Voices-dad.ogg"
            player_voice.touch()
            opponent_voice.touch()

            metadata = SongMetadata("Test Song", "Test Artist")
            characters = metadata.play_data.characters
            characters.instrumental = "alt"
            characters.player_vocals = ["bf"]
            characters.opponent_vocals = ["dad"]
            song = LoadedSong(
                metadata,
                SongChartData({}, [], {}),
                "normal",
                song_id="test-song",
            )
            audio = AudioManager(asset_root)
            playback_order = []

            with (
                patch.object(
                    audio,
                    "_play_music",
                    side_effect=lambda *args, **kwargs: playback_order.append(
                        "instrumental"
                    ),
                ) as play_music,
                patch.object(
                    audio,
                    "_prepare_vocals",
                    side_effect=lambda *args, **kwargs: (
                        playback_order.append("prepare-vocals") or []
                    ),
                ) as prepare_vocals,
                patch.object(
                    audio,
                    "_start_vocals",
                    side_effect=lambda *args, **kwargs: playback_order.append(
                        "start-vocals"
                    ),
                ) as start_vocals,
                patch("pygame.time.get_ticks", return_value=600),
            ):
                started_at = audio.play_song(song, 500)

        play_music.assert_called_once_with(
            variant_path,
            500,
            loops=0,
            fade_in_ms=0,
        )
        prepare_vocals.assert_called_once_with(
            [(player_voice, 0.0), (opponent_voice, 0.0)], 0.0
        )
        start_vocals.assert_called_once_with([], 600)
        self.assertEqual(
            playback_order,
            ["prepare-vocals", "instrumental", "start-vocals"],
        )
        self.assertEqual(started_at, 600)

    def test_selects_variation_vocals_and_applies_alternate_offsets(self):
        with tempfile.TemporaryDirectory() as directory:
            asset_root = Path(directory)
            song_dir = asset_root / "songs" / "test-song"
            song_dir.mkdir(parents=True)
            instrumental = song_dir / "Inst-pico.ogg"
            player_voice = song_dir / "Voices-pico-playable-pico.ogg"
            opponent_voice = song_dir / "Voices-dad-pico.ogg"
            instrumental.touch()
            player_voice.touch()
            opponent_voice.touch()

            metadata = SongMetadata("Test Song", "Test Artist")
            characters = metadata.play_data.characters
            characters.instrumental = "pico"
            characters.player = "pico-playable"
            characters.opponent = "dad"
            characters.player_vocals = ["pico-playable"]
            characters.opponent_vocals = ["dad"]
            metadata.offsets = SongOffsets(
                alt_instrumentals={"pico": -4000.0},
                alt_vocals={
                    "pico": {
                        "pico-playable": 4000.0,
                        "dad": 0.0,
                    }
                },
            )
            song = LoadedSong(
                metadata,
                SongChartData({}, [], {}),
                "normal",
                song_id="test-song",
            )
            audio = AudioManager(asset_root)

            with (
                patch.object(audio, "_play_music") as play_music,
                patch.object(
                    audio, "_prepare_vocals", return_value=[]
                ) as prepare_vocals,
                patch.object(audio, "_start_vocals") as start_vocals,
                patch("pygame.time.get_ticks", return_value=600),
            ):
                audio.play_song(song, 500)

        play_music.assert_called_once_with(
            instrumental,
            500,
            loops=0,
            fade_in_ms=0,
        )
        prepare_vocals.assert_called_once_with(
            [(player_voice, 4000.0), (opponent_voice, 0.0)], -4000.0
        )
        start_vocals.assert_called_once_with([], 600)

    def test_vocal_offsets_seek_or_delay_tracks_relative_to_instrumental(self):
        with tempfile.TemporaryDirectory() as directory:
            audio = AudioManager(Path(directory))
            player_path = Path(directory) / "player.ogg"
            opponent_path = Path(directory) / "opponent.ogg"
            player_sound = Mock()
            opponent_sound = Mock()
            sought_sound = Mock()
            player_channel = Mock()
            opponent_channel = Mock()
            with (
                patch.object(audio, "_ensure_mixer"),
                patch("pygame.mixer.set_reserved"),
                patch(
                    "pygame.mixer.Sound",
                    side_effect=[player_sound, opponent_sound],
                ),
                patch.object(
                    audio, "_seek_sound", return_value=sought_sound
                ) as seek_sound,
            ):
                prepared = audio._prepare_vocals(
                    [(player_path, 4000.0), (opponent_path, 0.0)],
                    instrumental_offset=-3000.0,
                )

            with (
                patch("pygame.mixer.set_reserved"),
                patch(
                    "pygame.mixer.Channel",
                    side_effect=[player_channel, opponent_channel],
                ),
            ):
                audio._start_vocals(prepared, 1000)
                player_channel.play.assert_not_called()
                opponent_channel.play.assert_called_once_with(sought_sound)
                seek_sound.assert_called_once_with(opponent_sound, 3000.0)

                audio.update(1999)
                player_channel.play.assert_not_called()
                audio.update(2000)

        player_channel.play.assert_called_once_with(player_sound)

    def test_reports_missing_song_instrumental(self):
        with tempfile.TemporaryDirectory() as directory:
            metadata = SongMetadata("Test Song", "Test Artist")
            song = LoadedSong(
                metadata,
                SongChartData({}, [], {}),
                "normal",
                song_id="missing-song",
            )

            with self.assertRaisesRegex(FileNotFoundError, "missing-song"):
                AudioManager(Path(directory)).play_song(song, 0)


if __name__ == "__main__":
    unittest.main()
