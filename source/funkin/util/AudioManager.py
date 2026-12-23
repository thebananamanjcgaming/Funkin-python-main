"""Music and sound playback for the local FNF asset tree."""

from __future__ import annotations

import logging
from pathlib import Path

import pygame

from funkin.data.song.SongRegistry import LoadedSong
from funkin.util.AssetRenderer import DEFAULT_ASSET_ROOT


# Master volume (the sound tray). All music / sound volumes are scaled by it.
_MASTER = [1.0]


def master_volume() -> float:
    return _MASTER[0]


def set_master_volume(value: float) -> None:
    value = max(0.0, min(1.0, value))
    old = _MASTER[0]
    _MASTER[0] = value
    try:  # re-scale whatever music is playing right now
        if pygame.mixer.get_init() and old > 0.0:
            pygame.mixer.music.set_volume(min(1.0, pygame.mixer.music.get_volume() / old * value))
    except pygame.error:
        pass


def _set_music_volume(value: float) -> None:
    pygame.mixer.music.set_volume(max(0.0, min(1.0, value * _MASTER[0])))


def _get_music_volume() -> float:
    return pygame.mixer.music.get_volume() / _MASTER[0] if _MASTER[0] > 0 else 1.0


def _set_object_volume(target, value: float) -> None:
    target.set_volume(max(0.0, min(1.0, value * _MASTER[0])))

logger = logging.getLogger(__name__)


class AudioManager:
    def __init__(self, asset_root: Path = DEFAULT_ASSET_ROOT) -> None:
        self.asset_root = Path(asset_root)
        self.current_music: Path | None = None
        self._sound_cache: dict[Path, pygame.mixer.Sound] = {}
        self._vocal_sounds: list[pygame.mixer.Sound] = []
        self._vocal_channels: list[pygame.mixer.Channel] = []
        self._pending_vocals: list[
            tuple[int, pygame.mixer.Channel, pygame.mixer.Sound]
        ] = []
        self._paused_at: int | None = None
        self._fade: tuple[int, int, float, float] | None = None
        self._pause_music_sound: pygame.mixer.Sound | None = None
        self._pause_music_channel: pygame.mixer.Channel | None = None
        self._pause_fade: tuple[int, int, float, float] | None = None
        self._analysis: tuple[Path, object, int] | None = None
        self._music_ever_started = False  # Haxe: FlxG.sound.music != null

    def music_levels(self, position_ms: float, bands: int = 7) -> list[float] | None:
        """0..1 spectrum levels of the playing instrumental (for the A-Bot bars).

        Returns None when numpy isn't installed or the track can't be decoded."""
        try:
            import numpy as np
        except ImportError:
            return None
        path = self.current_music
        mixer_format = pygame.mixer.get_init()
        if path is None or mixer_format is None:
            return None
        if self._analysis is None or self._analysis[0] != path:
            frequency, sample_format, channels = mixer_format
            if abs(sample_format) != 16:
                return None
            try:
                raw = pygame.mixer.Sound(str(path)).get_raw()
            except pygame.error:
                return None
            data = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
            if channels > 1:
                data = data[: len(data) // channels * channels].reshape(-1, channels).mean(axis=1)
            self._analysis = (path, data, frequency)
        _, data, frequency = self._analysis
        window = 2048
        start = int(position_ms * frequency / 1000)
        if start < 0 or start + window > len(data):
            return [0.0] * bands
        spectrum = np.abs(np.fft.rfft(data[start : start + window] * np.hanning(window)))
        decibels = 20 * np.log10(spectrum / (window / 4) + 1e-9)
        bins = np.fft.rfftfreq(window, 1 / frequency)
        edges = np.geomspace(60, 12000, bands + 1)
        levels = []
        for low, high in zip(edges[:-1], edges[1:]):
            selected = (bins >= low) & (bins < high)
            peak = float(decibels[selected].max()) if selected.any() else -100.0
            levels.append(max(0.0, min(1.0, (peak + 60.0) / 60.0)))
        return levels

    def play_menu_music(self, now_tick: int, title: bool = False) -> None:
        path = self._find_asset(
            self.asset_root / "preload" / "music" / "freakyMenu" / "freakyMenu",
            (".ogg", ".mp3"),
        )
        self._ensure_mixer()
        if self.current_music == path and pygame.mixer.music.get_busy():
            return
        if title:
            # TitleState.playMenuMusic: always start at volume 0; only the very
            # first music of the session gets the 4s fadeIn(0 -> 1). Later starts
            # are ramped by nudge_music_volume() from TitleState.update().
            first = not self._music_ever_started
            self._play_music(
                path, now_tick, loops=-1, fade_in_ms=4000 if first else 0,
                start_volume=0.0,
            )
        else:
            self._play_music(path, now_tick, loops=-1, fade_in_ms=4000)

    def play_music(
        self,
        name: str,
        now_tick: int,
        loop: bool = True,
        start_volume: float = 1.0,
        fade_in_ms: int = 0,
        fade_to: float = 1.0,
        restart: bool = True,
    ) -> bool:
        """FunkinSound.playMusic(name, {startingVolume, loop, restartTrack}) then an optional
        FlxG.sound.music.fadeIn(duration, startingVolume, fade_to). Returns False if missing."""
        path = None
        for library in ("preload", "shared"):
            for base in (
                self.asset_root / library / "music" / name / name,
                self.asset_root / library / "music" / name,
            ):
                path = self._find_optional_asset(base, (".ogg", ".mp3", ".wav"))
                if path is not None:
                    break
            if path is not None:
                break
        if path is None:
            return False
        self._ensure_mixer()
        if not restart and self.current_music == path and pygame.mixer.music.get_busy():
            return True
        self._play_music(path, now_tick, loops=-1 if loop else 0, fade_in_ms=0, start_volume=start_volume)
        if fade_in_ms:
            self._fade = (now_tick, fade_in_ms, start_volume, fade_to)
        return True

    def fade_music(self, now_tick: int, duration_ms: int, start: float, end: float) -> None:
        """FlxG.sound.music.fadeIn / fadeOut."""
        self._fade = (now_tick, max(1, duration_ms), start, end)

    def play_cheat_music(self, now_tick: int) -> None:
        """TitleState.startCheat: girlfriendsRingtone, restarted, 4s fadeIn."""
        path = self._find_optional_asset(
            self.asset_root / "preload" / "music" / "girlfriendsRingtone" / "girlfriendsRingtone",
            (".ogg", ".mp3"),
        )
        if path is not None:
            self._play_music(path, now_tick, loops=-1, fade_in_ms=4000, start_volume=0.0)

    def nudge_music_volume(self, elapsed_s: float) -> None:
        """TitleState.update: `if volume < 0.8: volume += 0.5 * elapsed`."""
        if pygame.mixer.get_init() and pygame.mixer.music.get_busy():
            volume = _get_music_volume()
            if volume < 0.8:
                _set_music_volume(min(1.0, volume + 0.5 * elapsed_s))

    def play_song(self, song: LoadedSong, now_tick: int) -> int:
        if not song.song_id:
            raise FileNotFoundError("The selected chart has no song ID for audio lookup.")

        song_dir = self.asset_root / "songs" / song.song_id
        instrumental_id = song.metadata.play_data.characters.instrumental
        candidates = []
        if instrumental_id:
            candidates.append(song_dir / ("Inst-" + instrumental_id))
        candidates.append(song_dir / "Inst")
        instrumental = None
        for candidate in candidates:
            instrumental = self._find_optional_asset(
                candidate, (".ogg", ".mp3")
            )
            if instrumental is not None:
                break
        if instrumental is None:
            raise FileNotFoundError(
                "No instrumental audio found for song {!r} in {!s}.".format(
                    song.song_id, song_dir
                )
            )

        characters = song.metadata.play_data.characters
        variation = song.metadata.variation
        if not variation or variation == "default":
            variation = instrumental_id
        offsets = song.metadata.offsets
        instrumental_offset = (
            offsets.get_instrumental_offset(instrumental_id or None)
            if offsets is not None
            else 0.0
        )
        voice_tracks: list[tuple[Path, float]] = []
        for character_id, voice_ids in (
            (characters.player, characters.player_vocals),
            (characters.opponent, characters.opponent_vocals),
        ):
            paths = self._resolve_voice_paths(
                song_dir,
                character_id,
                voice_ids,
                variation,
            )
            vocal_offset = (
                offsets.get_vocal_offset(character_id, instrumental_id or None)
                if offsets is not None
                else 0.0
            )
            voice_tracks.extend((path, vocal_offset) for path in paths)

        if not voice_tracks:
            legacy_voice = self._find_optional_asset(
                song_dir / ("Voices-" + variation)
                if variation and variation != "default"
                else song_dir / "Voices",
                (".ogg", ".mp3"),
            )
            if legacy_voice is None and variation and variation != "default":
                legacy_voice = self._find_optional_asset(
                    song_dir / "Voices", (".ogg", ".mp3")
                )
            if legacy_voice is not None:
                player_offset = (
                    offsets.get_vocal_offset(
                        characters.player, instrumental_id or None
                    )
                    if offsets is not None
                    else 0.0
                )
                voice_tracks.append((legacy_voice, player_offset))
            else:
                logger.warning(
                    "No vocal audio found for song %r in %s.",
                    song.song_id,
                    song_dir,
                )

        self._stop_vocals()
        prepared_vocals = self._prepare_vocals(
            voice_tracks, instrumental_offset
        )
        self._play_music(instrumental, now_tick, loops=0, fade_in_ms=0)
        started_at = pygame.time.get_ticks()
        self._start_vocals(prepared_vocals, started_at)
        return started_at

    def play_pause_music(self, now_tick: int, suffix: str = "") -> bool:
        self.stop_pause_music()
        for name in ("breakfast" + suffix, "breakfast"):
            path = self._find_optional_asset(
                self.asset_root / "shared" / "music" / name / name,
                (".ogg", ".mp3"),
            )
            if path is not None:
                break
        if path is None:
            return False

        self._ensure_mixer()
        sound = self._sound_cache.get(path)
        if sound is None:
            sound = pygame.mixer.Sound(str(path))
            self._sound_cache[path] = sound

        channel = pygame.mixer.Channel(2)
        channel.play(sound, loops=-1)
        channel.set_volume(0.0)
        self._pause_music_sound = sound
        self._pause_music_channel = channel
        self._pause_fade = (now_tick, 5000, 0.0, 0.75)
        return True

    def play_game_over_music(
        self, now_tick: int, suffix: str = "", kind: str = "", loops: int = -1
    ) -> float | None:
        """music/gameplay/gameover/gameOver<kind><suffix> (kind: "", "Start", "End").

        Like GameOverSubState.resolveMusicPath, a missing "-pixel" style suffix
        falls back to shorter suffixes. Returns the track length in seconds, or
        None when no such music exists (nothing is played)."""
        while True:
            for library in ("shared", "preload"):
                path = self._find_optional_asset(
                    self.asset_root / library / "music" / "gameplay" / "gameover"
                    / ("gameOver" + kind + suffix),
                    (".ogg", ".mp3"),
                )
                if path is not None:
                    self._play_music(path, now_tick, loops=loops, fade_in_ms=0)
                    try:
                        return pygame.mixer.Sound(str(path)).get_length()
                    except pygame.error:
                        return 0.0
            if not suffix:
                return None
            suffix = "-".join(suffix.split("-")[:-1])

    def song_audio_finished(self) -> bool:
        """True once the instrumental and every vocal track have played out.

        A paused song (or a vocal still waiting for its offset) is not finished."""
        if not pygame.mixer.get_init():
            return True
        if self._paused_at is not None or self._pending_vocals:
            return False
        if pygame.mixer.music.get_busy():
            return False
        return not any(channel.get_busy() for channel in self._vocal_channels)

    def music_busy(self) -> bool:
        return bool(pygame.mixer.get_init()) and pygame.mixer.music.get_busy()

    def stop_pause_music(self) -> None:
        if self._pause_music_channel is not None:
            self._pause_music_channel.stop()
        self._pause_music_sound = None
        self._pause_music_channel = None
        self._pause_fade = None

    def play_sound(self, sound_name: str, volume: float = 1.0) -> bool:
        self._ensure_mixer()
        # Menu sounds live in preload/sounds; gameplay sounds (countdown etc.)
        # live in shared/sounds, so look in both.
        path = None
        for library in ("preload", "shared"):
            path = self._find_optional_asset(
                self.asset_root / library / "sounds" / sound_name,
                (".ogg", ".mp3", ".wav"),
            )
            if path is not None:
                break
        if path is None:
            return False
        sound = self._sound_cache.get(path)
        if sound is None:
            sound = pygame.mixer.Sound(str(path))
            self._sound_cache[path] = sound
        _set_object_volume(sound, max(0.0, min(1.0, volume)))
        sound.play()
        return True

    def update(self, now_tick: int) -> None:
        if self._paused_at is None:
            pending = []
            for started_at, channel, sound in self._pending_vocals:
                if now_tick >= started_at:
                    channel.play(sound)
                else:
                    pending.append((started_at, channel, sound))
            self._pending_vocals = pending

        if self._fade is not None:
            started_at, duration, start_volume, end_volume = self._fade
            progress = max(0.0, min(1.0, (now_tick - started_at) / duration))
            _set_music_volume(
                start_volume + (end_volume - start_volume) * progress
            )
            if progress >= 1.0:
                self._fade = None

        if self._pause_fade is not None and self._pause_music_channel is not None:
            started_at, duration, start_volume, end_volume = self._pause_fade
            progress = max(0.0, min(1.0, (now_tick - started_at) / duration))
            _set_object_volume(self._pause_music_channel, 
                start_volume + (end_volume - start_volume) * progress
            )
            if progress >= 1.0:
                self._pause_fade = None

    def pause_music(self, now_tick: int | None = None) -> None:
        if pygame.mixer.get_init():
            pygame.mixer.music.pause()
            for channel in self._vocal_channels:
                channel.pause()
        self._paused_at = now_tick

    def resume_music(self, now_tick: int | None = None) -> None:
        self.stop_pause_music()
        if pygame.mixer.get_init():
            pygame.mixer.music.unpause()
            for channel in self._vocal_channels:
                channel.unpause()
        if self._paused_at is not None and now_tick is not None:
            pause_duration = max(0, now_tick - self._paused_at)
            self._pending_vocals = [
                (started_at + pause_duration, channel, sound)
                for started_at, channel, sound in self._pending_vocals
            ]
        self._paused_at = None

    def stop(self) -> None:
        if pygame.mixer.get_init():
            pygame.mixer.music.stop()
        self._stop_vocals()
        self.stop_pause_music()
        self.current_music = None
        self._fade = None

    def _play_music(
        self,
        path: Path,
        now_tick: int,
        loops: int,
        fade_in_ms: int,
        start_volume: float | None = None,
    ) -> None:
        self.stop_pause_music()
        self._ensure_mixer()
        self._stop_vocals()
        self._music_ever_started = True
        pygame.mixer.music.load(str(path))
        if start_volume is None:
            start_volume = 0.0 if fade_in_ms else 1.0
        _set_music_volume(start_volume)
        pygame.mixer.music.play(loops=loops)
        self.current_music = path
        self._fade = (
            (now_tick, fade_in_ms, 0.0, 1.0) if fade_in_ms else None
        )

    def _prepare_vocals(
        self,
        voice_tracks: list[tuple[Path, float]],
        instrumental_offset: float,
    ) -> list[tuple[int, pygame.mixer.Sound, float]]:
        self._ensure_mixer()
        pygame.mixer.set_reserved(max(3, len(voice_tracks) + 1))
        prepared = []
        for index, (path, vocal_offset) in enumerate(voice_tracks):
            sound = self._sound_cache.get(path)
            if sound is None:
                sound = pygame.mixer.Sound(str(path))
                self._sound_cache[path] = sound
            start_position = -instrumental_offset - vocal_offset
            seek_ms = max(0.0, start_position)
            if seek_ms:
                sound = self._seek_sound(sound, seek_ms)
                if sound is None:
                    continue
            channel_index = index if index < 2 else index + 1
            delay_ms = max(0.0, -start_position)
            prepared.append((channel_index, sound, delay_ms))
        return prepared

    def _start_vocals(
        self,
        prepared_vocals: list[tuple[int, pygame.mixer.Sound, float]],
        started_at: int,
    ) -> None:
        pygame.mixer.set_reserved(max(3, len(prepared_vocals) + 1))
        for channel_index, sound, delay_ms in prepared_vocals:
            channel = pygame.mixer.Channel(channel_index)
            self._vocal_sounds.append(sound)
            self._vocal_channels.append(channel)
            if delay_ms:
                self._pending_vocals.append(
                    (started_at + round(delay_ms), channel, sound)
                )
            else:
                channel.play(sound)

    def _stop_vocals(self) -> None:
        for channel in self._vocal_channels:
            channel.stop()
        self._vocal_channels.clear()
        self._vocal_sounds.clear()
        self._pending_vocals.clear()
        self._paused_at = None

    @staticmethod
    def _seek_sound(
        sound: pygame.mixer.Sound, position_ms: float
    ) -> pygame.mixer.Sound | None:
        mixer_format = pygame.mixer.get_init()
        if mixer_format is None:
            return sound
        frequency, sample_format, channels = mixer_format
        if position_ms >= sound.get_length() * 1000:
            return None
        bytes_per_frame = max(1, abs(sample_format) // 8) * channels
        sample_frame = int(position_ms * frequency / 1000)
        raw = sound.get_raw()
        byte_offset = sample_frame * bytes_per_frame
        if byte_offset <= 0:
            return sound
        return pygame.mixer.Sound(buffer=raw[byte_offset:])

    @classmethod
    def _resolve_voice_paths(
        cls,
        song_dir: Path,
        character_id: str,
        voice_ids: list[str] | None,
        variation: str,
    ) -> list[Path]:
        variation_suffix = (
            "-" + variation if variation and variation != "default" else ""
        )
        if voice_ids is not None:
            explicit_paths = [
                cls._find_optional_asset(
                    song_dir / ("Voices-" + voice_id + variation_suffix),
                    (".ogg", ".mp3"),
                )
                for voice_id in voice_ids
            ]
            if all(path is not None for path in explicit_paths):
                return [path for path in explicit_paths if path is not None]

        for suffix in (variation_suffix, ""):
            current_id = character_id
            while current_id:
                path = cls._find_optional_asset(
                    song_dir / ("Voices-" + current_id + suffix),
                    (".ogg", ".mp3"),
                )
                if path is not None:
                    return [path]
                if "-" not in current_id:
                    break
                current_id = current_id.rsplit("-", 1)[0]
        return []

    def _ensure_mixer(self) -> None:
        if not pygame.mixer.get_init():
            pygame.mixer.init()
        pygame.mixer.set_num_channels(max(16, pygame.mixer.get_num_channels()))
        pygame.mixer.set_reserved(3)

    @classmethod
    def _find_asset(cls, base_path: Path, extensions: tuple[str, ...]) -> Path:
        path = cls._find_optional_asset(base_path, extensions)
        if path is None:
            raise FileNotFoundError(
                "Audio asset not found: {}{}".format(
                    base_path, " or ".join(extensions)
                )
            )
        return path

    @staticmethod
    def _find_optional_asset(
        base_path: Path, extensions: tuple[str, ...]
    ) -> Path | None:
        from funkin.modding.PolymodHandler import PolymodHandler
        mod_file = PolymodHandler.override_for(base_path, extensions)
        if mod_file:  # a loaded mod's songs/, music/, sounds/ win over the base game
            return Path(mod_file)
        for extension in extensions:
            candidate = base_path.with_suffix(extension)
            if candidate.is_file():
                return candidate
        return None