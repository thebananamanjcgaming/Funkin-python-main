"""Playable gameplay-state slice based on source/funkin/play/PlayState.hx."""

from __future__ import annotations

import bisect
import math
import random
from dataclasses import dataclass

import pygame

from funkin.Conductor import Conductor
from funkin.data.song.SongData import SongNoteData
from funkin.data.song.SongRegistry import LoadedSong
from funkin.play.notes.NoteDirection import NoteDirection
from funkin.ui.results.ResultState import ResultState
from funkin.play.scoring.Scoring import (
    SaveScoreData,
    ScoreTallies,
    Scoring,
    ScoringRank,
    ScoringSystem,
)
from funkin.util.AssetRenderer import AssetRenderer, TankmanRunner
from funkin.util.AudioManager import AudioManager
from funkin.play.cutscene import make_cutscene, freeplay_intro
from funkin.play.cutscene.log import log as cutscene_log
from funkin.play import Subtitles
from funkin.modding.ScriptEventType import ScriptEventType
from funkin.modding.ScriptEvent import ScriptEvent, CutsceneScriptEvent, CountdownScriptEvent
from funkin.modding.module import ModuleHandler
from funkin.modding.hscript.VSlice import Event as VEvent, NS as VNS, Runtime
from funkin.data.song.SongNoteDataUtils import SongNoteDataUtils
from funkin.util.Constants import (
    HEALTH_BAD_BONUS,
    HEALTH_GHOST_MISS_PENALTY,
    HEALTH_GOOD_BONUS,
    HEALTH_HOLD_BONUS_PER_SECOND,
    HEALTH_HOLD_DROP_PENALTY_MAX,
    HEALTH_HOLD_DROP_PENALTY_PER_SECOND,
    HEALTH_MAX,
    HEALTH_MISS_PENALTY,
    HEALTH_SHIT_BONUS,
    HEALTH_SICK_BONUS,
    HEALTH_STARTING,
    HOLD_DROP_PENALTY_THRESHOLD_MS,
    SCORE_GHOST_MISS_PENALTY,
    SCORE_HOLD_BONUS_PER_SECOND,
    SCORE_HOLD_DROP_PENALTY_PER_SECOND,
)


SCREEN_WIDTH = 1280
SCREEN_HEIGHT = 720
STRUMLINE_SIZE = 104
NOTE_SPACING = STRUMLINE_SIZE + 8
STRUMLINE_X_OFFSET = 48
STRUMLINE_Y_OFFSET = 24
STRUMLINE_INITIAL_OFFSET = -0.275 * STRUMLINE_SIZE
NOTE_FRAME_SIZE = 150
NOTE_STYLE_SCALE = 0.7
LANE_WIDTH = round(NOTE_FRAME_SIZE * NOTE_STYLE_SCALE)
LANE_GAP = NOTE_SPACING - LANE_WIDTH
PLAYER_STRUMLINE_X = SCREEN_WIDTH / 2 + STRUMLINE_X_OFFSET
OPPONENT_STRUMLINE_X = STRUMLINE_X_OFFSET
FIELD_WIDTH = 4 * NOTE_SPACING
FIELD_LEFT = round(PLAYER_STRUMLINE_X + STRUMLINE_INITIAL_OFFSET)
OPPONENT_FIELD_LEFT = round(
    OPPONENT_STRUMLINE_X + STRUMLINE_INITIAL_OFFSET
)
RECEPTOR_Y = int(
    STRUMLINE_Y_OFFSET + NOTE_FRAME_SIZE * NOTE_STYLE_SCALE / 2 + 0.5
)
TANKMAN_RUN_Y = 200  # TankmanSpriteGroup.hxc: base stage y = 200 + random(50, 100); erect = 350
TANKMAN_GROUP_Z = 30  # TankmanSpriteGroup zIndex
NOTE_SCROLL_PIXELS_PER_MS = 0.45  # Constants.hx PIXELS_PER_MS (was 0.28)

# data/notestyles/*.json: atlas ids, art scale, strumline "pressed" prefix
NOTE_STYLES = {
    "funkin": {"note": "shared:notes", "strum": "shared:noteStrumline", "scale": 0.7, "press": "press"},
    "pixel": {
        "note": "week6:weeb/pixelUI/arrows-pixels",
        "strum": "week6:weeb/pixelUI/arrows-pixels",
        "scale": 6.0,
        "press": "pressed",
    },
}


def _ease(name: str, t: float) -> float:
    """FlxEase by name (e.g. 'expoIn', 'cubeInOut'); unknown -> linear."""
    t = min(max(t, 0.0), 1.0)
    for suffix in ("InOut", "In", "Out"):
        if name.endswith(suffix):
            base, mode = name[: -len(suffix)], suffix
            break
    else:
        return t
    f = {
        "quad": lambda x: x * x, "cube": lambda x: x**3, "quart": lambda x: x**4,
        "quint": lambda x: x**5,
        "sine": lambda x: 1 - math.cos(x * math.pi / 2),
        "expo": lambda x: 0.0 if x == 0 else 2 ** (10 * (x - 1)),
        "circ": lambda x: 1 - math.sqrt(1 - x * x),
    }.get(base)
    if f is None:
        return t
    if mode == "In":
        return f(t)
    if mode == "Out":
        return 1 - f(1 - t)
    return f(t * 2) / 2 if t < 0.5 else 1 - f((1 - t) * 2) / 2
NOTE_RENDER_WINDOW_MS = 2100
RECEPTOR_CONFIRM_DURATION_MS = 180
# Vanilla BaseCharacter.singTimeSteps: a character keeps its sing pose for this
# many steps after the last note (hold notes keep resetting it until they end).
CHARACTER_SING_TIME_STEPS = 8
# Intro countdown: one lead-in beat, then "3, 2, 1, GO" on four beats (the song
# starts on the beat after GO), like vanilla Conductor starting at -5 beats.
COUNTDOWN_LEAD_BEATS = 1
# roses.hxc onBeatHit: in Story Mode, at beat 180 the screen fades to red (2.0s, linear) and the
# HUD fades out (1.5s, linear), leading straight into Thorns' red intro.
ROSES_OUTRO_BEAT = 180
# Safety net: if the audio still reports playing this long after the last note, end anyway.
SONG_AUDIO_END_WAIT_CAP_MS = 120_000
ROSES_OUTRO_RED_S = 2.0
ROSES_OUTRO_HUD_S = 1.5
ROSES_OUTRO_RED = (255, 27, 49)
COUNTDOWN_BEATS = 4
COUNTDOWN_SOUNDS = ("introTHREE", "introTWO", "introONE", "introGO")
COUNTDOWN_SPRITES = {1: "ready", 2: "set", 3: "go"}
COUNTDOWN_FALLBACK_TEXT = {1: "READY?", 2: "SET", 3: "GO!"}
COUNTDOWN_IMAGE_PATHS = (
    "shared:ui/countdown/funkin/{name}",
    "shared:countdown/funkin/{name}",
    "shared:{name}",
)
# Tried in order until one plays.
COUNTDOWN_SOUND_PATHS = (
    "gameplay/countdown/funkin/{name}",
    "countdown/funkin/{name}",
    "{name}",
)
CHARACTER_SING_DURATION_MS = 300
CHARACTER_SING_HOLD_DELAY_MS = 180
# Splash / hold-cover tuning. Nudge these if the effects sit off the receptor.
EFFECT_OFFSET_X = 0
EFFECT_OFFSET_Y = 0
NOTE_SPLASH_ATLAS = "shared:noteSplashes"
# Tried in order; first prefix that exists in the atlas XML wins.
# noteSplashes.xml: "note impact {1|2} {color}" (the blue one has a double space).
NOTE_SPLASH_PREFIXES = (
    "note impact {variant} {lower}",
    "note impact {variant}  {lower}",
)
# Hold cover frames are 300x400 boxes whose glow is centred ~50px above the
# box centre, so the draw point is shifted down to put the glow on the receptor.
HOLD_COVER_ANCHOR_Y = 50
CHARACTER_SING_RELEASE_MS = 100
CAMERA_FOLLOW_RATE = 0.04
CAMERA_BOP_INTENSITY = 1.015
CAMERA_BOP_RATE = 4.0
CAMERA_HUD_BOP_INTENSITY = 0.03
STAGE_ROLE_IDS = {"dad": "dad", "bf": "bf", "gf": "gf"}

LANE_KEYS = {
    pygame.K_LEFT: NoteDirection.LEFT,
    pygame.K_a: NoteDirection.LEFT,
    pygame.K_DOWN: NoteDirection.DOWN,
    pygame.K_s: NoteDirection.DOWN,
    pygame.K_UP: NoteDirection.UP,
    pygame.K_w: NoteDirection.UP,
    pygame.K_RIGHT: NoteDirection.RIGHT,
    pygame.K_d: NoteDirection.RIGHT,
}


def reload_lane_keys() -> None:
    """Rebuild LANE_KEYS from the bindings saved by the Controls menu."""
    from funkin.save.Preferences import Preferences

    LANE_KEYS.clear()
    for lane, keys in Preferences.get("noteKeys").items():
        for key in keys:
            if key:
                LANE_KEYS[key] = getattr(NoteDirection, lane)


reload_lane_keys()


@dataclass
class ActiveHold:
    note: SongNoteData
    direction: NoteDirection
    is_player: bool
    last_scored_position: float
    score_fraction: float = 0.0


@dataclass
class JudgementPopup:
    rating: str
    created_at: int
    velocity_x: float
    velocity_y: float


def VTallies():
    return VNS(totalNotes=0)


class PlayState:
    """Runs scoring and note windows against the ported Conductor and chart models."""

    global_offset = float(__import__("funkin.save.Preferences", fromlist=["Preferences"]).Preferences.get("globalOffset"))  # Preferences.globalOffset (ms)

    shared_assets: AssetRenderer | None = None

    def __init__(
        self,
        song: LoadedSong,
        mobile_layout: bool = False,
        audio_manager: AudioManager | None = None,
        playlist_songs: list[str] | None = None,
        campaign_score: int = 0,
        variation: str | None = None,
    ) -> None:
        self.song = song
        # "default", "erect", "pico", ... (PlayState.hx currentVariation).
        self.variation = variation or getattr(song.metadata, "variation", None) or "default"
        # Story mode playlist (StoryMenuState -> PlayState.hx isStoryMode).
        # The first entry is the song being played now; the rest play in order.
        self.playlist_songs = list(playlist_songs or [])
        self.campaign_score = campaign_score
        self.assets = PlayState.shared_assets if PlayState.shared_assets is not None else AssetRenderer()
        self.mobile_layout = mobile_layout
        self.audio_manager = audio_manager
        self.stage_id = song.metadata.play_data.stage or "mainStage"
        for line in self.assets.audit_stage(self.stage_id):
            print("[stage]", line)
        print(
            "[stage] id={!r} wiggle={} rim={} (week6 patch v5)".format(
                self.stage_id,
                sorted(self.assets.STAGE_WIGGLE.get(self.stage_id, {})) or None,
                sorted(self.assets.STAGE_RIM.get(self.stage_id, {})) or None,
            )
        )
        characters = song.metadata.play_data.characters
        self.player_character_id = characters.player
        self.girlfriend_character_id = characters.girlfriend
        self.opponent_character_id = characters.opponent
        # Tutorial: the opponent IS girlfriend. Like vanilla, she takes the
        # girlfriend spot (on the speakers), sings from there, and the separate
        # background girlfriend is not drawn.
        self._opponent_is_gf = self.opponent_character_id == "gf"
        self._opponent_stage_role = "gf" if self._opponent_is_gf else "dad"
        (
            self._camera_reference,
            initial_camera_focus,
            self._stage_camera_zoom,
        ) = self.assets.stage_camera_data(
            self.stage_id,
            self._opponent_stage_role,
            self.opponent_character_id,
            self.assets.stage_character_scale(
                self.stage_id, self._opponent_stage_role
            ),
        )
        self._camera_target = initial_camera_focus or self._camera_reference
        self._camera_position = self._camera_target
        self._camera_tween: tuple[
            tuple[float, float],
            tuple[float, float],
            float,
            float,
            str,
            str,
        ] | None = None
        self._current_camera_zoom = self._stage_camera_zoom
        self._camera_zoom_tween: (
            tuple[float, float, float, float, str, str] | None
        ) = None
        self._camera_bop_multiplier = 1.0
        self._camera_bop_intensity = CAMERA_BOP_INTENSITY
        self._camera_zoom_rate = CAMERA_BOP_RATE
        self._camera_zoom_rate_offset = 0.0
        self._hud_camera_zoom = 1.0
        self._hud_camera_zoom_intensity = CAMERA_HUD_BOP_INTENSITY
        self._last_camera_tick: int | None = None
        self._last_camera_step = -1
        self._camera_events = sorted(song.chart.events, key=lambda event: event.time)
        self.script_alpha = {}
        self._next_camera_event = 0
        # Mod events (BlackSquare / FlashCam / ShakeCam .hxc), timed in song ms.
        self._black_tween = (0.0, 0.0, 0.0, 0.0)  # from, to, start, duration
        self._flash = None  # (start, duration)
        self._shake = None  # (start, duration, intensity, ending intensity)
        self._hud_surface: pygame.Surface | None = None
        self._camera_surface_size: tuple[int, int] | None = None
        self.notes = [
            note
            for note in song.notes
            if note.get_must_hit_note()
        ]
        self.opponent_notes = sorted(
            (
                note
                for note in song.notes
                if not note.get_must_hit_note()
            ),
            key=lambda note: note.time,
        )
        if not self.notes:
            raise ValueError("the selected chart has no player notes")
        self.notes.sort(key=lambda note: note.time)
        self.next_opponent_note = 0

        self.conductor = Conductor()
        self.conductor.map_time_changes(
            [change.clone() for change in song.metadata.time_changes]
        )
        if song.metadata.offsets is not None:
            self.conductor.instrumental_offset = (
                song.metadata.offsets.get_instrumental_offset(
                    characters.instrumental or None
                )
            )

        self._song_offset = self.conductor.instrumental_offset
        self._apply_global_offset()
        self._offset_hold = 0.0
        self._offset_tick: int | None = None
        self.death_counter = 0

        self.scroll_speed = song.chart.get_scroll_speed(song.difficulty)
        # Pico speaker: shoot animations come from the "picospeaker" difficulty notes
        self._speaker_shots = []
        if str(characters.girlfriend).endswith("-speaker"):
            rng = random.Random(1)
            for n in sorted(song.chart.notes.get("picospeaker", []), key=lambda n: n.time):
                lane = n.get_direction() % 4
                self._speaker_shots.append(
                    (n.time, "shoot{}".format((3 if lane >= 2 else 1) + rng.randint(0, 1)))
                )
        self._speaker_shot_times = [t for t, _ in self._speaker_shots]
        # TankmanSpriteGroup.hxc: 1 in 16 picospeaker notes gets a running tankman
        self._tankmen: list[TankmanRunner] = []
        erect = self.stage_id.endswith("Erect")
        self._tankman_scale = 1.10 if erect else 1.0
        if self.stage_id.startswith("tankmanBattlefield"):
            rng = random.Random(16)
            for n in sorted(song.chart.notes.get("picospeaker", []), key=lambda n: n.time):
                if rng.random() < 1 / 16:
                    # script goingRight (lanes 0-1) = comes from the right, moving left;
                    # the renderer's going_right is the opposite (comes from the left).
                    self._tankmen.append(
                        TankmanRunner.spawn(
                            n.time,
                            350.0 if erect else TANKMAN_RUN_Y + rng.randint(50, 100),
                            n.get_direction() % 4 >= 2,
                            seed=rng.randint(0, 20),
                        )
                    )
        self._dad_bloody = False
        self.assets.current_song_id = str(getattr(song, "song_id", "")).lower()
        # school.hxc: the BG girls are scared during Roses
        self.assets.prop_idle_suffix = (
            {"freaks": "-scared"} if str(getattr(song, "song_id", "")).lower() == "roses" else {}
        )
        # ScrollSpeed song events tween per strumline: [from, to, start_ms, duration_ms]
        self._scroll_tween = {
            True: [self.scroll_speed, self.scroll_speed, 0.0, 0.0],
            False: [self.scroll_speed, self.scroll_speed, 0.0, 0.0],
        }
        self._note_style = NOTE_STYLES.get(
            str(getattr(song.metadata.play_data, "note_style", "funkin")), NOTE_STYLES["funkin"]
        )
        self._pixel = self._note_style is NOTE_STYLES["pixel"]
        self.pending_notes = set(range(len(self.notes)))
        self.active_holds: dict[tuple[bool, int], ActiveHold] = {}
        self.hold_covers: dict[NoteDirection, tuple[str, int]] = {}
        self.note_splashes: dict[NoteDirection, tuple[int, int]] = {}
        self.pressed_keys: set[int] = set()
        self.touch_lanes: dict[tuple[str, int, int], NoteDirection] = {}
        self.receptor_animations: dict[NoteDirection, tuple[str, int]] = {}
        self.opponent_receptor_animations: dict[
            NoteDirection, tuple[str, int]
        ] = {}
        self.player_animation: tuple[str, int, int, int | None] | None = None
        self.dad_animation: tuple[str, int, int, int | None] | None = None
        self.girlfriend_animation: tuple[str, int, int, int | None] | None = None
        # Nene's A-Bot: pupils (start_position_ms, first_frame, last_frame) and smoothed viz bars.
        self._abot_pupil: tuple[float, int, int] = (-1e9, 0, 16)
        self._abot_smooth: list[float] = [0.0] * 7
        # Blue Balls screen (GameOverSubState): death start / confirm ticks.
        self._death_started_at: int | None = None
        self._death_confirmed_at: int | None = None
        self._death_music_started = False
        self._death_intro_music = False  # gameOverStart playing, loop follows
        self._death_fade_delay_ms = 0.0
        self._death_camera: list[float] | None = None  # [x, y, zoom, last_tick]
        # blueBallSuffix / musicSuffix: pixel characters use the "-pixel" variants.
        self._death_suffix = "-pixel" if self.player_character_id.endswith("pixel") else ""
        self.score = 0
        self.combo = 0
        self.max_combo = 0
        self.result_state = None
        self.combo_popup_value: int | None = None
        self.combo_popup_at = 0
        self.combo_popup_velocities: list[tuple[float, float]] = [(
            0.0,
            0.0,
        )] * 3
        self.ghost_misses = 0
        self.health = HEALTH_STARTING
        self.practice_mode = False
        self.tallies = ScoreTallies(total_notes=len(self.notes))
        self.judgements = {"sick": 0, "good": 0, "bad": 0, "shit": 0, "miss": 0}
        self.judgement_popups: list[JudgementPopup] = []
        self.last_judgement = "READY"
        self.last_judgement_at = 0
        self.phase = "playing"
        self.start_tick: int | None = None
        self._audio_pending = False
        self._countdown_beat_ms = 600.0
        self._countdown_last = -1
        self._countdown_images: dict[str, pygame.Surface | None] = {}
        self.pause_tick: int | None = None
        self.paused_duration = 0
        self.pause_menu_mode = "standard"
        self.pause_selection = 0
        self.pause_menu_started_at: int | None = None
        self._pause_entry_rects: list[pygame.Rect] = []
        # PauseSubState tween state: per entry [start_x, start_y, target_x, target_y, start_tick]
        self._pause_anim: list[list[float]] = []
        self._pause_anim_key: tuple | None = None
        self._pause_anim_selection = 0
        self._pause_label_cache: dict[str, pygame.Surface] = {}
        self.return_to_menu_requested = False
        self.quit_requested = False
        self._cutscene = None  # week 6 Conversation / week 7 VideoCutscene
        self._outro_checked = False  # an atlas outro (AtlasCutscene) is looked for once per song
        self._song_audio_started = False  # set once the instrumental/vocals actually begin
        self._sound_subtitles = None  # (track, start tick) from a script's assignSubtitles(key, sound)
        self._subtitles = Subtitles.SubtitleTrack.for_song(
            self.assets.asset_root, str(getattr(song, "song_id", "") or ""), self.variation
        )
        self._roses_outro_tick = None  # set when Roses' story-mode red fade starts
        self._init_scripts()

    def _init_scripts(self) -> None:
        self.script_alpha: dict = {}
        self.script_tallies = VTallies()
        self.vslice = Runtime(self)
        over = self.vslice.game_over
        self._death_sfx_suffix = over.blueBallSuffix or self._death_suffix
        self._death_suffix = over.musicSuffix or self._death_suffix
        notes = self.notes
        self.vslice.music_length = max((n.time + n.length for n in notes), default=0) + 2000

    def _preload_song_assets(self) -> None:
        """Pre-load, pre-compose, and pre-shade every asset used in this song so gameplay & cutscenes never hitch."""
        scratch = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT))
        # 1. Pre-warm the stage at default zoom
        self.assets.draw_stage(
            scratch,
            self.stage_id,
            camera_reference=self._camera_reference,
            camera_position=self._camera_position,
            camera_zoom=self._stage_camera_zoom,
            current_position=0.0,
            beat_length_ms=self.conductor.beat_length_ms,
        )
        # 2. Pre-compose and pre-shade EVERY animation frame for BF, Dad, and GF
        roles = [
            ("bf", self.player_character_id),
            (self._opponent_stage_role, self.opponent_character_id),
        ]
        if self.girlfriend_character_id and not self._opponent_is_gf:
            roles.append(("gf", self.girlfriend_character_id))
        for role, char_id in roles:
            if not char_id:
                continue
            resolved = self.assets._resolve_gameplay_character_id(char_id)
            defn = self.assets._load_character_definition(resolved)
            if not defn:
                continue
            char_scale = self.assets.stage_character_scale(self.stage_id, role)
            for anim in defn.get("animations", []):
                anim_name = anim.get("name")
                if not isinstance(anim_name, str) or not anim_name:
                    continue
                count = self.assets.character_animation_frames(resolved, anim_name) or 1
                for f in range(count):
                    self.assets.draw_animate_stage_character(
                        scratch,
                        resolved,
                        anim_name,
                        f,
                        scale=char_scale,
                        stage_id=self.stage_id,
                        position_id=role,
                        camera_reference=self._camera_reference,
                        camera_position=self._camera_position,
                        camera_zoom=self._stage_camera_zoom,
                    )
        # 3. Pre-load notes, sustains, strums, splashes, hold covers, and countdown
        _, _, strum_scale = self._strumline_geometry(True)
        note_scale = strum_scale * self._note_style["scale"] / NOTE_STYLE_SCALE
        self._note_head_sprites(note_scale, not self._pixel)
        for lane in range(4):
            self.assets.draw_sustain_trail(scratch, lane, 0, 0, 100, note_scale, pixel=self._pixel)
            direction = NoteDirection(lane)
            color = ("Purple", "Blue", "Green", "Red")[lane]
            for prefix in ("static", "press", "confirm"):
                self.assets.draw_atlas_animation(
                    scratch, self._note_style["strum"], prefix + direction.name.capitalize(),
                    (0, 0), 0, note_scale, smooth=not self._pixel
                )
            if not self._pixel:
                for phase_prefix in ("holdCoverStart", "holdCover", "holdCoverEnd"):
                    self.assets.draw_atlas_animation(
                        scratch, "shared:holdCover" + color, phase_prefix + color,
                        (0, 0), 0, strum_scale
                    )
                for variant in (1, 2):
                    for fmt in NOTE_SPLASH_PREFIXES:
                        if self.assets.draw_atlas_animation(
                            scratch, NOTE_SPLASH_ATLAS, fmt.format(variant=variant, lower=color.lower()),
                            (0, 0), 0, strum_scale
                        ):
                            break
        for name in COUNTDOWN_SPRITES.values():
            self._countdown_image(name)
        self._roses_outro_tick = None  # set when Roses' story-mode red fade starts

    def _is_story_roses(self) -> bool:
        """RosesSong (the BF version) in Story Mode; the Pico mix has no outro."""
        return (
            bool(self.playlist_songs)
            and self._current_song_id() == "roses"
            and self.variation != "pico"
            and self.player_character_id != "pico-playable"
        )

    def _current_song_id(self) -> str:
        if self.playlist_songs:
            return self.playlist_songs[0]
        md = self.song.metadata
        return str(
            getattr(self.song, "song_id", "") or getattr(md, "song_name", "")
        ).lower().replace(" ", "-")

    def start(self, now_tick: int, skip_cutscene: bool = False) -> None:
        """Play the song's dialogue / video cutscene (story mode, or Pico songs in
        freeplay), then count down. Retries skip it."""
        self._cutscene = None
        self._outro_checked = False
        self._idle_state, self._idle_pending = {}, []  # mod character scripts' idleSuffix / shouldAlternate / danceEvery
        cutscene_log(f"--- start song={self._current_song_id()!r} variation={self.variation!r} "
                     f"opponent={self.opponent_character_id!r} player={self.player_character_id!r} "
                     f"stage={self.stage_id!r} story={bool(self.playlist_songs)} skip_cutscene={skip_cutscene}")
        if (
            not skip_cutscene
            and self.stage_id == "phillyTrainErect"
            and self.player_character_id == "pico-playable"
        ):  # phillyTrainErect.hxc: Pico doppelganger cutscene
            from funkin.play.cutscene.Doppleganger import DopplegangerCutscene

            self._cutscene = DopplegangerCutscene(
                now_tick, self.assets, self.stage_id, self._cutscene_focus
            )
        elif not skip_cutscene and (self.playlist_songs or self.variation == "pico"):
            # A Pico mix is anything with Pico as the player, even if the
            # variation id is something else (erect etc.).
            cutscene_variation = (
                "pico" if self.player_character_id == "pico-playable" else self.variation
            )
            story_mode = bool(self.playlist_songs)
            # CUTSCENE_START: a mod may cancel the cutscene or swap its video (video_override).
            hook = ModuleHandler.call_event(CutsceneScriptEvent(
                ScriptEventType.CUTSCENE_START, self._current_song_id(),
                cutscene_variation, story_mode,
            ))
            if hook.event_canceled:
                cutscene_log("a mod cancelled the cutscene in CUTSCENE_START")
            else:
                self._cutscene = make_cutscene(
                    self._current_song_id(), cutscene_variation, now_tick,
                    story_mode=story_mode, video_override=hook.video_override,
                    audio_manager=self.audio_manager, play_state=self,
                )
        elif not skip_cutscene:
            # A mod's texture-atlas intro (onCountdownStart / onSongStart scripts) is not story-only:
            # it plays in freeplay too, before the countdown.
            from funkin.play.cutscene.AtlasCutscene import make_atlas_cutscene
            self._cutscene = make_atlas_cutscene(
                self._current_song_id(), self.variation, now_tick, end=False, story_mode=False,
                play_state=self, audio_manager=self.audio_manager,
            )
            if self._cutscene is None:  # data/cutscenes/<song>.json with "freeplay": true
                self._cutscene = freeplay_intro(
                    self._current_song_id(), self.variation, now_tick,
                    play_state=self, audio_manager=self.audio_manager,
                )
        cutscene_log(f"selected: {type(self._cutscene).__name__ if self._cutscene is not None else 'NONE (straight to countdown)'}")
        if self._cutscene is not None and not self._cutscene.done:
            self._stop_menu_music()
            self.phase = "cutscene"
            return
        self._cutscene = None
        self._begin_countdown(now_tick)

    def _draw_background_for_cutscene(self, screen: pygame.Surface, now_tick: int) -> None:
        """Dialogue draws over the stage (like the game); videos cover the screen."""
        if getattr(self._cutscene, "overlay", False):
            screen.fill((10, 12, 24))
            position = -self._countdown_beat_ms * 8 if hasattr(self, "_countdown_beat_ms") else -4000.0
            if self._camera_reference is not None:
                camera_zoom = self._current_camera_zoom * self._camera_bop_multiplier
                self._draw_background(
                    screen,
                    position,
                    now_tick,
                    camera_reference=self._camera_reference,
                    camera_position=self._camera_position,
                    camera_zoom=camera_zoom,
                )
            else:
                self._draw_background(screen, position, now_tick)
        if self._cutscene is not None:
            self._cutscene.draw(screen, now_tick)

    def _atlas_outro(self, now_tick: int):
        """The mod's texture-atlas outro for this song (found from its scripts), or None."""
        from funkin.play.cutscene.AtlasCutscene import make_atlas_cutscene
        variation = "pico" if self.player_character_id == "pico-playable" else self.variation
        cutscene = make_atlas_cutscene(
            self._current_song_id(), variation, now_tick, end=True, story_mode=bool(self.playlist_songs),
            play_state=self, audio_manager=self.audio_manager,
        )
        if cutscene is not None and self.audio_manager is not None:
            self.audio_manager.stop()
        return cutscene

    def _cutscene_focus(self, role: str):
        player = role == "bf"
        return self.assets.stage_camera_data(
            self.stage_id,
            role,
            self.player_character_id if player else self.opponent_character_id,
            self.assets.stage_character_scale(self.stage_id, role),
        )[1]

    def _update_cutscene(self, now_tick: int) -> None:
        self._cutscene.update(now_tick)
        focus = getattr(self._cutscene, "camera_focus", None)
        if focus is not None:  # the cutscene steers the camera
            last = getattr(self, "_cut_tick", None)
            dt = min(0.1, max(0.0, (now_tick - (now_tick if last is None else last)) / 1000.0))
            self._cut_tick = now_tick
            alpha = 1.0 - (1.0 - CAMERA_FOLLOW_RATE) ** (dt * 60)
            self._camera_target = focus
            self._camera_position = (
                self._camera_position[0] + (focus[0] - self._camera_position[0]) * alpha,
                self._camera_position[1] + (focus[1] - self._camera_position[1]) * alpha,
            )
        if self._cutscene.done:  # PlayState.hx startCountdown() after the cutscene
            ModuleHandler.call_event(CutsceneScriptEvent(
                ScriptEventType.CUTSCENE_END, self._current_song_id(),
                self.variation, bool(self.playlist_songs),
                name=getattr(self._cutscene, "name", None),
            ))
            ends_song = getattr(self._cutscene, "end_song", False)
            wants_results = getattr(self._cutscene, "make_results", False)
            self._cutscene = None
            self._cut_tick = None
            self._sound_subtitles = None
            if ends_song and wants_results and self.result_state is None:  # atlas outro replaced the normal end
                self.result_state = ResultState(self, now_tick)
                ModuleHandler.call_event(ScriptEvent(ScriptEventType.SONG_END))
                self.vslice.call("onSongEnd", VEvent())
            if ends_song:  # explode ending: PlayState.endSong(true)
                self.phase = "results"
                self._save_song_score()
                if self.next_song_id is not None:
                    self._request_return_to_menu()
                return
            self.phase = "playing"
            self._begin_countdown(now_tick)

    # -- hooks used by funkin/modding/hscript/VSlice.py
    def script_start_countdown(self) -> None:
        if not self.vslice.hold:
            return
        self.vslice.hold = False
        self._begin_countdown(self.vslice.now or self._script_lead_tick)

    def script_shake(self, intensity: float, duration: float) -> None:
        self._script_shake = (float(intensity), (self.vslice.now or 0) + int(duration * 1000))

    def _script_camera(self):
        """world (x, y, scroll) -> (screen_x, screen_y, scale)."""
        stage = self.assets._load_stage_data(self.stage_id) or {}
        ref = self._camera_reference
        scale, ox, oy = self.assets._stage_transform(
            self._script_screen, stage, ref is None)
        zoom = self._current_camera_zoom * self._camera_bop_multiplier if ref else 1.0

        def project(x, y, sx, sy):
            px, py = x * scale + ox, y * scale + oy
            if ref is None:
                return px, py, scale
            px += (ref[0] - self._camera_position[0]) * scale * sx
            py += (ref[1] - self._camera_position[1]) * scale * sy
            return (px - 640) * zoom + 640, (py - 360) * zoom + 360, scale * zoom
        return project

    def _script_note_hit(self, index: int, note, judgement: str) -> bool:
        """True if a script cancelled the normal hit."""
        if not self.vslice.note_event("onNoteHit", note, judgement).cancelled:
            return False
        if self.health <= 0 and not self.practice_mode:
            self.phase = "game_over"
        return True

    def _begin_countdown(self, now_tick: int) -> None:
        """Begin the intro countdown; the music starts when it ends."""
        cutscene_log("countdown begins")
        ModuleHandler.call_event(CountdownScriptEvent(ScriptEventType.COUNTDOWN_START))
        self._script_lead_tick = now_tick
        if self.vslice.call("onCountdownStart", VEvent()).cancelled:
            self.vslice.hold = True
        bpm = 100.0
        time_changes = self.song.metadata.time_changes
        if time_changes and time_changes[0].bpm > 0:
            bpm = float(time_changes[0].bpm)
        self._countdown_beat_ms = 60000.0 / bpm
        self._stop_menu_music()
        lead_ms = self._countdown_beat_ms * (
            COUNTDOWN_LEAD_BEATS + COUNTDOWN_BEATS
        )
        # Song position starts negative and reaches 0 when the countdown ends.
        self.start_tick = now_tick + int(lead_ms)
        self._countdown_last = -1
        self._audio_pending = self.audio_manager is not None
        self.last_judgement_at = now_tick

    def _stop_menu_music(self) -> None:
        """Silence the menu/freeplay music when the countdown begins."""
        if self.audio_manager is not None:
            self.audio_manager.stop()
        elif pygame.mixer.get_init():
            pygame.mixer.music.stop()

    def _begin_song_audio(self, now_tick: int) -> None:
        self._audio_pending = False
        ModuleHandler.call_event(ScriptEvent(ScriptEventType.SONG_START))
        self.vslice.call("onSongStart", VEvent())
        self._song_audio_started = self.audio_manager is not None
        if self.audio_manager is None:
            return
        self.paused_duration = 0  # countdown pauses no longer matter
        audio_start_tick = self.audio_manager.play_song(self.song, now_tick)
        self.start_tick = (
            audio_start_tick if isinstance(audio_start_tick, int) else now_tick
        )

    def _update_countdown(self, now_tick: int) -> None:
        position = self._song_position(now_tick)
        if position >= 0:
            return
        beat = self._countdown_beat_ms
        index = int((position + COUNTDOWN_BEATS * beat) // beat)
        if index < 0 or index >= COUNTDOWN_BEATS or index <= self._countdown_last:
            return
        self._countdown_last = index
        if self.audio_manager is not None:
            sound_paths = (
                ("gameplay/countdown/pixel/{name}",) + COUNTDOWN_SOUND_PATHS
                if self._pixel
                else COUNTDOWN_SOUND_PATHS
            )
            for pattern in sound_paths:
                try:
                    played = self.audio_manager.play_sound(
                        pattern.format(name=COUNTDOWN_SOUNDS[index]), 0.6
                    )
                except Exception:
                    continue
                if played is not False:
                    break

    def _countdown_image(self, name: str) -> pygame.Surface | None:
        if name not in self._countdown_images:
            image = None
            if self._pixel:  # ready / set / go ("date") from ui/countdown/pixel
                for candidate in (name, "date") if name == "go" else (name,):
                    for pattern in (
                        "shared:ui/countdown/pixel/{name}",
                        "shared:weeb/pixelUI/{name}-pixel",
                        "week6:weeb/pixelUI/{name}-pixel",
                    ):
                        image = self.assets.load_image(pattern.format(name=candidate))
                        if image is not None:
                            break
                    if image is not None:
                        break
            for pattern in () if image is not None or self._pixel else COUNTDOWN_IMAGE_PATHS:
                image = self.assets.load_image(pattern.format(name=name))
                if image is not None:
                    break
            self._countdown_images[name] = image
        return self._countdown_images[name]

    def _draw_countdown(self, screen: pygame.Surface, now_tick: int) -> None:
        position = self._song_position(now_tick)
        if position >= 0 or self.phase not in ("playing", "paused"):
            return
        beat = self._countdown_beat_ms
        shifted = position + COUNTDOWN_BEATS * beat
        index = int(shifted // beat)
        if index not in COUNTDOWN_SPRITES:
            return
        t = (shifted % beat) / beat
        fade = 1.0 - t * t * (3.0 - 2.0 * t)
        alpha = max(0, min(255, int(255 * fade)))
        center = (screen.get_width() // 2, screen.get_height() // 2)
        image = self._countdown_image(COUNTDOWN_SPRITES[index])
        if image is not None:
            ratio = screen.get_width() / SCREEN_WIDTH
            if self._pixel:  # 6x nearest-neighbour, like the original week 6 sprites
                image = pygame.transform.scale(
                    image,
                    (
                        max(1, round(image.get_width() * 6.0 * ratio)),
                        max(1, round(image.get_height() * 6.0 * ratio)),
                    ),
                )
            elif ratio != 1.0:
                image = pygame.transform.smoothscale(
                    image,
                    (
                        max(1, round(image.get_width() * ratio)),
                        max(1, round(image.get_height() * ratio)),
                    ),
                )
            image = image.copy()
        else:
            image = self.assets.font(96).render(
                COUNTDOWN_FALLBACK_TEXT[index], True, (255, 255, 255)
            ).convert_alpha()
        image.set_alpha(alpha)
        screen.blit(image, image.get_rect(center=center))

    def _song_position(self, now_tick: int) -> float:
        if self.start_tick is None:
            return 0.0
        effective_tick = self.pause_tick if self.phase == "paused" else now_tick
        return float(effective_tick - self.start_tick - self.paused_duration)

    def _update_conductor(self, now_tick: int) -> float:
        position = self._song_position(now_tick)
        self.conductor.update(position)
        return self.conductor.song_position

    def handle_keydown(self, key: int, now_tick: int) -> None:
        if self.phase == "cutscene":
            if self._cutscene is not None:
                self._cutscene.handle_keydown(key, now_tick)
            return
        if self.phase == "game_over":
            if key == pygame.K_ESCAPE:
                if self._death_confirmed_at is None:  # goBack(): reset deaths, leave
                    self.death_counter = 0
                    if self.audio_manager is not None:
                        self.audio_manager.stop()
                    self._request_return_to_menu()
            elif key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE, pygame.K_r):
                if self._death_confirmed_at is None:  # confirmDeath()
                    self._death_confirmed_at = now_tick
                    length = None
                    if self.audio_manager is not None:
                        length = self.audio_manager.play_game_over_music(
                            now_tick, self._death_suffix, "End", loops=0
                        )
                    # FADE_TIMER = gameOverMusic.length / 7000 (seconds)
                    self._death_fade_delay_ms = (length or 0.0) * 1000 / 7
            return
        if key == pygame.K_ESCAPE:
            if self.phase == "playing":
                self.phase = "paused"
                self.pause_tick = now_tick
                self.pause_menu_mode = "standard"
                self.pause_selection = 0
                self.pause_menu_started_at = now_tick
                self._pause_entry_rects.clear()
                if self.audio_manager is not None:
                    if not self._audio_pending:
                        self.audio_manager.pause_music(now_tick)
                    self.audio_manager.play_pause_music(
                        now_tick,
                        "-pico" if self.player_character_id.startswith("pico") else "",
                    )
            elif self.phase == "paused":
                self._resume(now_tick)
            else:
                self._request_return_to_menu()
            return

        if self.phase == "paused":
            step = 1 if key in (pygame.K_UP, pygame.K_w) else -1 if key in (pygame.K_DOWN, pygame.K_s) else 0
            if step and pygame.key.get_mods() & pygame.KMOD_SHIFT:
                self._change_global_offset(step)
                return
            if key in (pygame.K_UP, pygame.K_w):
                self._change_pause_selection(-1)
            elif key in (pygame.K_DOWN, pygame.K_s):
                self._change_pause_selection(1)
            elif key == pygame.K_q:
                self._request_return_to_menu()
            elif key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                self._activate_pause_selection(now_tick)
            elif key == pygame.K_p:
                self._resume(now_tick)
            return

        if self.phase in ("results", "game_over"):
            if self.phase == "results" and key in (
                pygame.K_RETURN,
                pygame.K_KP_ENTER,
                pygame.K_SPACE,
            ):
                if self.result_state is not None:
                    self.result_state.begin_exit(now_tick)
                else:
                    self._request_return_to_menu()
            elif key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_r):
                self.restart(now_tick)
            return

        if key == pygame.K_r:
            self.restart(now_tick)
            return

        direction = LANE_KEYS.get(key)
        if direction is not None:
            self.pressed_keys.add(key)
            self.press_lane(direction, now_tick)

    def handle_keyup(self, key: int, now_tick: int) -> None:
        if self.phase == "cutscene":
            if hasattr(self._cutscene, "handle_keyup"):
                self._cutscene.handle_keyup(key, now_tick)
            return
        self.pressed_keys.discard(key)
        direction = LANE_KEYS.get(key)
        if direction is None:
            return
        state = self.receptor_animations.get(direction)
        if state is not None and state[0] == "press" and not self._lane_is_pressed(
            direction
        ):
            self.receptor_animations.pop(direction, None)

    def handle_pointer_down(
        self,
        pointer_id: tuple[str, int, int],
        x: float,
        y: float,
        now_tick: int,
    ) -> None:
        if self.phase == "cutscene":
            if self._cutscene is not None:
                self._cutscene.handle_pointer_down(x, y, now_tick)
            return
        if self.phase == "paused":
            self._handle_pause_pointer(x, y, now_tick)
            return
        if self.phase != "playing" or pointer_id in self.touch_lanes:
            return
        direction = self._lane_at_position(x, y, self.mobile_layout)
        if (
            direction is None
            and pointer_id[0] == "finger"
            and not self.mobile_layout
        ):
            direction = self._lane_at_position(x, y, mobile_layout=True)
            if direction is not None:
                self.mobile_layout = True
        if direction is None:
            return
        self.touch_lanes[pointer_id] = direction
        self.press_lane(direction, now_tick)

    def handle_pointer_up(self, pointer_id: tuple[str, int, int]) -> None:
        direction = self.touch_lanes.pop(pointer_id, None)
        if direction is None:
            return
        state = self.receptor_animations.get(direction)
        if state is not None and state[0] == "press" and not self._lane_is_pressed(
            direction
        ):
            self.receptor_animations.pop(direction, None)

    def _lane_is_pressed(self, direction: NoteDirection) -> bool:
        return any(
            LANE_KEYS.get(key) == direction for key in self.pressed_keys
        ) or direction in self.touch_lanes.values()

    def _strumline_geometry(
        self, is_player: bool, mobile_layout: bool | None = None
    ) -> tuple[list[float], float, float]:
        use_mobile_layout = (
            self.mobile_layout if mobile_layout is None else mobile_layout
        )
        if not use_mobile_layout:
            strumline_x = (
                PLAYER_STRUMLINE_X if is_player else OPPONENT_STRUMLINE_X
            )
            scale = NOTE_STYLE_SCALE
            centers = [
                strumline_x
                + lane * NOTE_SPACING
                + STRUMLINE_INITIAL_OFFSET
                + NOTE_FRAME_SIZE * scale / 2
                for lane in range(4)
            ]
            center_y = STRUMLINE_Y_OFFSET + NOTE_FRAME_SIZE * scale / 2
            return centers, center_y, scale

        amplification = 1.0
        if is_player:
            strumline_scale = (
                (SCREEN_HEIGHT / SCREEN_WIDTH) * 1.95 * amplification
            )
            note_spacing = (
                (SCREEN_HEIGHT / SCREEN_WIDTH) * 2.8 * amplification
            )
            spacing = NOTE_SPACING * note_spacing * strumline_scale
            line_width = 4 * spacing
            strumline_x = (SCREEN_WIDTH - line_width) / 2 + STRUMLINE_X_OFFSET
            mobile_offset = 35 * amplification
            x_offsets = (
                -mobile_offset * 2,
                -mobile_offset * 2 + spacing,
                mobile_offset + spacing * 2,
                mobile_offset + spacing * 3,
            )
            scale = NOTE_STYLE_SCALE * strumline_scale
            center_y = STRUMLINE_Y_OFFSET + NOTE_FRAME_SIZE * scale / 2
            centers = [
                strumline_x
                + x_offset
                + STRUMLINE_INITIAL_OFFSET
                + NOTE_FRAME_SIZE * scale / 2
                for x_offset in x_offsets
            ]
            return centers, center_y, scale

        scale = NOTE_STYLE_SCALE * 0.4 * amplification
        spacing = NOTE_SPACING * 0.4 * amplification
        strumline_x = OPPONENT_STRUMLINE_X - 30
        centers = [
            strumline_x
            + lane * spacing
            + STRUMLINE_INITIAL_OFFSET
            + NOTE_FRAME_SIZE * scale / 2
            for lane in range(4)
        ]
        center_y = (
            STRUMLINE_Y_OFFSET * 0.3 + NOTE_FRAME_SIZE * scale / 2
        )
        return centers, center_y, scale

    def _lane_at_position(
        self,
        x: float,
        y: float,
        mobile_layout: bool | None = None,
    ) -> NoteDirection | None:
        use_mobile_layout = (
            self.mobile_layout if mobile_layout is None else mobile_layout
        )
        centers, center_y, scale = self._strumline_geometry(
            is_player=True, mobile_layout=use_mobile_layout
        )
        icon_size = NOTE_FRAME_SIZE * scale
        if abs(y - center_y) > icon_size / 2:
            return None
        lane = min(range(4), key=lambda index: abs(x - centers[index]))
        hitbox_radius = icon_size if use_mobile_layout else icon_size / 2
        if abs(x - centers[lane]) <= hitbox_radius:
            return NoteDirection(lane)
        return None

    def _resume(self, now_tick: int) -> None:
        if self.pause_tick is not None:
            self.paused_duration += now_tick - self.pause_tick
        self.pause_tick = None
        self.pause_menu_started_at = None
        self._last_camera_tick = now_tick
        self.phase = "playing"
        if self.audio_manager is not None:
            if self._audio_pending:  # paused during the countdown
                self.audio_manager.stop_pause_music()
            else:
                self.audio_manager.resume_music(now_tick)

    def _request_return_to_menu(self) -> None:
        if self.audio_manager is not None:
            self.audio_manager.stop_pause_music()
        self.return_to_menu_requested = True

    def _pause_menu_entries(self) -> list[tuple[str, str]]:
        if self.pause_menu_mode == "difficulty":
            difficulties = [
                difficulty
                for difficulty, notes in self.song.chart.notes.items()
                if notes
            ]
            return [
                (
                    difficulty.replace("-", " ").replace("_", " ").title(),
                    "difficulty:" + difficulty,
                )
                for difficulty in difficulties
            ] + [("Back", "back")]

        entries = [
            ("Resume", "resume"),
            ("Restart Song", "restart"),
            ("Change Difficulty", "change_difficulty"),
        ]
        if not self.practice_mode:
            entries.append(("Enable Practice Mode", "practice"))
        entries.append(("Exit to Menu", "menu"))
        return entries

    def _change_pause_selection(self, amount: int) -> None:
        entries = self._pause_menu_entries()
        if not entries:
            return
        self.pause_selection = (self.pause_selection + amount) % len(entries)
        if self.audio_manager is not None:
            self.audio_manager.play_sound("scrollMenu", 0.4)

    def _activate_pause_selection(self, now_tick: int) -> None:
        entries = self._pause_menu_entries()
        if not entries:
            return
        _, action = entries[self.pause_selection]
        if self.audio_manager is not None:
            self.audio_manager.play_sound("confirmMenu", 0.7)

        if action == "resume":
            self._resume(now_tick)
        elif action == "restart":
            self.restart(now_tick)
        elif action == "change_difficulty":
            self.pause_menu_mode = "difficulty"
            self.pause_selection = 0
        elif action == "practice":
            self.practice_mode = True
            self.pause_selection = 0
        elif action == "menu":
            self._request_return_to_menu()
        elif action == "back":
            self.pause_menu_mode = "standard"
            self.pause_selection = 0
        elif action.startswith("difficulty:"):
            difficulty = action.partition(":")[2]
            if difficulty != self.song.difficulty:
                self.campaign_score = 0
            self.song = LoadedSong(
                self.song.metadata,
                self.song.chart,
                difficulty,
                self.song.song_id,
            )
            self.restart(now_tick)

    def _handle_pause_pointer(self, x: float, y: float, now_tick: int) -> None:
        for index, rect in enumerate(self._pause_entry_rects):
            if not rect.collidepoint(x, y):
                continue
            if index == self.pause_selection:
                self._activate_pause_selection(now_tick)
            else:
                self.pause_selection = index
                if self.audio_manager is not None:
                    self.audio_manager.play_sound("scrollMenu", 0.4)
            return

    def restart(self, now_tick: int) -> None:
        practice_mode = self.practice_mode
        deaths = self.death_counter + (self.phase == "game_over")
        if self.audio_manager is not None:
            self.audio_manager.stop_pause_music()
        self.__init__(
            self.song,
            mobile_layout=self.mobile_layout,
            audio_manager=self.audio_manager,
            playlist_songs=self.playlist_songs,
            campaign_score=self.campaign_score,
            variation=self.variation,
        )
        self.practice_mode = practice_mode
        self.death_counter = deaths
        self.start(now_tick, skip_cutscene=True)

    def press_lane(self, direction: NoteDirection | int, now_tick: int) -> str | None:
        if self.phase != "playing":
            return None
        current_position = self._update_conductor(now_tick)
        lane = NoteDirection.from_int(int(direction))
        self.receptor_animations[lane] = ("press", now_tick)
        candidates = []
        _threshold = Scoring.PBOT1_MISS_THRESHOLD
        for index in self._pending_sorted():
            _note = self.notes[index]
            if _note.time - current_position > _threshold:
                break  # notes are time-ordered; the rest are too far ahead
            if (
                _note.get_direction() == int(lane)
                and abs(current_position - _note.time) <= _threshold
            ):
                candidates.append(index)
        if not candidates:
            if current_position < 0:
                return None  # countdown: no ghost-miss penalty
            self.ghost_misses += 1
            self.score += SCORE_GHOST_MISS_PENALTY
            self.health = max(0.0, self.health + HEALTH_GHOST_MISS_PENALTY)
            if self.combo >= 10:
                self._set_combo_popup(0, now_tick)
            self._on_combo_break(self.combo, now_tick)
            self.combo = 0
            self.last_judgement = "ghost miss"
            self.last_judgement_at = now_tick
            self._start_player_animation(lane, now_tick, miss=True)
            if self.health <= 0 and not self.practice_mode:
                self.phase = "game_over"
            return None

        # hazard ("low priority") notes never steal a press from a normal note
        candidates.sort(key=lambda i: self.vslice.note_skin(self.notes[i].kind, 0) is not None)
        note_index = candidates[0]
        note = self.notes[note_index]
        timing = int(current_position - note.time)
        judgement = Scoring.judge_note(timing, ScoringSystem.PBOT1)
        self.pending_notes.remove(note_index)
        if self._script_note_hit(note_index, note, judgement):
            return judgement
        self.score += Scoring.score_note(timing, ScoringSystem.PBOT1)
        self.judgements[judgement] += 1
        if judgement == "sick":
            self.note_splashes[lane] = (now_tick, random.randint(1, 2))
            self.tallies.sick += 1
            self.combo += 1
            if self.combo >= 10:
                self._set_combo_popup(self.combo, now_tick)
            self.health += HEALTH_SICK_BONUS
        elif judgement == "good":
            self.tallies.good += 1
            self.combo += 1
            if self.combo >= 10:
                self._set_combo_popup(self.combo, now_tick)
            self.health += HEALTH_GOOD_BONUS
        elif judgement == "bad":
            if self.combo >= 10:
                self._set_combo_popup(0, now_tick)
            self._on_combo_break(self.combo, now_tick)
            self.combo = 0
            self.health += HEALTH_BAD_BONUS
        else:
            if self.combo >= 10:
                self._set_combo_popup(0, now_tick)
            self._on_combo_break(self.combo, now_tick)
            self.combo = 0
            self.health += HEALTH_SHIT_BONUS

        self.health = min(HEALTH_MAX, max(0.0, self.health))
        self.last_judgement = judgement
        self.last_judgement_at = now_tick
        self.receptor_animations[lane] = ("confirm", now_tick)
        self._start_player_animation(
            NoteDirection.from_int(note.get_direction()),
            now_tick,
            duration_ms=note.length,
            note=note,
        )
        if note.length > 0:
            self.active_holds[(True, note_index)] = ActiveHold(
                note=note,
                direction=lane,
                is_player=True,
                last_scored_position=max(current_position, note.time),
            )
            self.hold_covers[lane] = ("start", now_tick)
        self.judgement_popups.append(
            JudgementPopup(
                judgement,
                now_tick,
                -random.uniform(0.0, 10.0),
                -random.uniform(140.0, 175.0),
            )
        )
        if self.health <= 0 and not self.practice_mode:
            self.phase = "game_over"
        return judgement

    def _apply_global_offset(self) -> None:
        self.conductor.instrumental_offset = self._song_offset + int(self.global_offset)

    def _change_global_offset(self, amount: float) -> None:
        PlayState.global_offset = max(-1500.0, min(1500.0, PlayState.global_offset + amount))
        from funkin.save.Preferences import Preferences

        Preferences.set("globalOffset", int(PlayState.global_offset), flush=False)
        self._apply_global_offset()

    def _update_offset_hold(self, now_tick: int) -> None:
        """Holding SHIFT + UP/DOWN for 0.5s scrolls the offset at 30ms/s."""
        last, self._offset_tick = self._offset_tick, now_tick
        keys = pygame.key.get_pressed()
        up = keys[pygame.K_UP] or keys[pygame.K_w]
        down = keys[pygame.K_DOWN] or keys[pygame.K_s]
        if last is None or not (pygame.key.get_mods() & pygame.KMOD_SHIFT and (up or down)):
            self._offset_hold = 0.0
            return
        elapsed = (now_tick - last) / 1000
        self._offset_hold += elapsed
        if self._offset_hold > 0.5:
            self._change_global_offset((1 if up else -1) * elapsed * 30)

    def update(self, now_tick: int) -> None:
        self.max_combo = max(self.max_combo, self.combo)
        if self.vslice.hold:  # a script intro is playing; keep the song waiting
            self.start_tick = now_tick + int(self._countdown_beat_ms * 6)
        self.vslice.update(now_tick)
        if self.health <= 0 and self.phase == "playing" and not self.practice_mode:
            self.phase = "game_over"
        if self.phase == "cutscene":
            self._update_cutscene(now_tick)
            return
        if self.phase == "game_over":
            self._update_game_over(now_tick)
            return
        if self.phase == "paused":
            self._update_offset_hold(now_tick)
        if self.start_tick is None or self.phase != "playing":
            return
        if self._audio_pending and self._song_position(now_tick) >= 0:
            self._begin_song_audio(now_tick)
        self._update_countdown(now_tick)
        current_position = self._update_conductor(now_tick)
        if (
            self._roses_outro_tick is None
            and self.conductor.current_beat >= ROSES_OUTRO_BEAT
            and self._is_story_roses()
        ):
            self._roses_outro_tick = now_tick
        self._update_camera(now_tick, current_position)
        while (
            self.next_opponent_note < len(self.opponent_notes)
            and self.opponent_notes[self.next_opponent_note].time <= current_position
        ):
            note = self.opponent_notes[self.next_opponent_note]
            note_index = self.next_opponent_note
            self.next_opponent_note += 1
            self._start_dad_animation(note, now_tick)
            # V-Slice reports opponent hits to scripts with the judgement "perfect"
            self.vslice.note_event("onNoteHit", note, "perfect")
            if note.length > 0:
                self.active_holds[(False, note_index)] = ActiveHold(
                    note=note,
                    direction=NoteDirection.from_int(note.get_direction()),
                    is_player=False,
                    last_scored_position=max(current_position, note.time),
                )
            self.opponent_receptor_animations[
                NoteDirection.from_int(note.get_direction())
            ] = ("confirm", now_tick)

        for hold_key, hold in list(self.active_holds.items()):
            end_position = hold.note.time + hold.note.length
            hold_position = max(
                hold.note.time,
                min(current_position, end_position),
            )
            if hold.is_player:
                if not self._lane_is_pressed(hold.direction):
                    remaining = max(0.0, end_position - current_position)
                    if remaining > HOLD_DROP_PENALTY_THRESHOLD_MS:
                        penalty = (
                            SCORE_HOLD_DROP_PENALTY_PER_SECOND
                            * remaining
                            / 1000.0
                        )
                        self._apply_hold_score(hold, penalty)
                        if self.combo >= 10:
                            self._set_combo_popup(0, now_tick)
                        self._on_combo_break(self.combo, now_tick)
                        self.combo = 0
                        health_penalty = max(
                            HEALTH_HOLD_DROP_PENALTY_MAX
                            + HEALTH_MISS_PENALTY,
                            min(
                                0.0,
                                HEALTH_HOLD_DROP_PENALTY_PER_SECOND
                                * remaining
                                / 1000.0,
                            ),
                        )
                        self.health = max(0.0, self.health + health_penalty)
                        if self.health <= 0 and not self.practice_mode:
                            self.phase = "game_over"
                            return
                    self.hold_covers[hold.direction] = ("end", now_tick)
                    del self.active_holds[hold_key]
                    continue

                elapsed = max(
                    0.0, hold_position - hold.last_scored_position
                )
                self._apply_hold_score(
                    hold, SCORE_HOLD_BONUS_PER_SECOND * elapsed / 1000.0
                )
                self.health = min(
                    HEALTH_MAX,
                    self.health
                    + HEALTH_HOLD_BONUS_PER_SECOND * elapsed / 1000.0,
                )
                if self.health <= 0 and not self.practice_mode:
                    self.phase = "game_over"
                    return

            hold.last_scored_position = hold_position
            if current_position >= end_position:
                if hold.is_player:
                    self.hold_covers[hold.direction] = ("end", now_tick)
                del self.active_holds[hold_key]

        expired = []
        for index in self._pending_sorted():
            if (
                current_position - self.notes[index].time
                <= Scoring.PBOT1_MISS_THRESHOLD
            ):
                break  # time-ordered: nothing later can be expired either
            expired.append(index)
        for index in expired:
            note = self.notes[index]
            self.pending_notes.remove(index)
            if self.vslice.note_event("onNoteMiss", note).cancelled:
                continue
            self.score += Scoring.get_miss_score(ScoringSystem.PBOT1)
            if note.length > HOLD_DROP_PENALTY_THRESHOLD_MS:
                self.score += int(
                    SCORE_HOLD_DROP_PENALTY_PER_SECOND
                    * note.length
                    / 1000.0
                )
            self.tallies.missed += 1
            self.judgements["miss"] += 1
            if self.combo >= 10:
                self._set_combo_popup(0, now_tick)
            self._on_combo_break(self.combo, now_tick)
            self.combo = 0
            self.health = max(0.0, self.health + HEALTH_MISS_PENALTY)
            self.last_judgement = "miss"
            self.last_judgement_at = now_tick
            self._start_player_animation(
                NoteDirection.from_int(note.get_direction()), now_tick, miss=True
            )

        if self.health <= 0 and not self.practice_mode:
            self.phase = "game_over"
            return

        chart_finished = (
            not self.pending_notes
            and current_position
            > self.notes[-1].time + Scoring.PBOT1_MISS_THRESHOLD + 1000
        )
        if chart_finished:
            if not self._outro_checked:
                # A song-requested outro (a mod's texture-atlas cutscene, ...) still starts when
                # the chart ends and replaces the normal ending.
                self._outro_checked = True
                if self.stage_id == "schoolErect":
                    # schoolErect.hxc onSongEnd: targetOffset.y += 170 hides the tree cut-offs
                    self._camera_target = (self._camera_target[0], self._camera_target[1] + 170)
                outro = self._atlas_outro(now_tick)
                if outro is not None:
                    self._cutscene, self.phase = outro, "cutscene"
                    return
            # Otherwise the song ends when the instrumental AND the vocals have both finished,
            # not when the chart runs out, so the results screen appears on time.
            if not self._song_audio_done(current_position):
                return
            self.result_state = ResultState(self, now_tick)  # before saving: it checks for a new high score
            ModuleHandler.call_event(ScriptEvent(ScriptEventType.SONG_END))
            self.vslice.call("onSongEnd", VEvent())
            self.phase = "results"
            self._save_song_score()
            if self.next_song_id is not None:
                # Story mode mid-week (PlayState.hx endSong()): go straight to
                # the next song; the results screen only shows after the last.
                self._request_return_to_menu()
            # Win pose, matching PlayState.hx endSong():
            #   targetBF  (no gf on stage) -> boyfriend 'hey'
            #   targetDad  (dad is gf)     -> dad 'cheer'
            #   otherwise                  -> girlfriend 'cheer'
            target_dad = self.opponent_character_id == "gf"
            target_bf = not self.girlfriend_character_id and not target_dad
            if target_bf and self.player_character_id:
                self._set_character_animation(
                    "player", "hey", now_tick, int(self.conductor.beat_length_ms * 8), None
                )
            elif target_dad:
                self._set_character_animation(
                    "dad", "cheer", now_tick, int(self.conductor.beat_length_ms * 8), None
                )
            elif self.girlfriend_character_id:
                self._set_character_animation(
                    "girlfriend",
                    "cheer",
                    now_tick,
                    int(self.conductor.beat_length_ms * 8),
                    None,
                )

    def start_sound_subtitles(self, track, start_tick: int) -> None:
        """assignSubtitles(key, sound) for a scripted sound: follows that sound's clock."""
        self._sound_subtitles = (track, start_tick) if track else None

    def stop_sound_subtitles(self) -> None:
        self._sound_subtitles = None

    def _draw_subtitles(self, screen: pygame.Surface, now_tick: int) -> None:
        if not Subtitles.enabled():
            return
        line = None
        if self.phase in ("playing", "paused") and self._subtitles:
            line = self._subtitles.text_at(self._song_position(now_tick))
        elif self.phase == "cutscene" and self._sound_subtitles is not None:
            track, start = self._sound_subtitles
            line = track.text_at(now_tick - start)
        if line:
            Subtitles.draw(screen, line, Subtitles.game_alignment(), Subtitles.SUBTITLES_OFFSET)

    def _song_audio_done(self, current_position: float) -> bool:
        """Instrumental and vocals have both ended (or there is no audio to wait for)."""
        if self.audio_manager is None or not self._song_audio_started:
            return True
        if current_position > self.notes[-1].time + SONG_AUDIO_END_WAIT_CAP_MS:
            return True
        return self.audio_manager.song_audio_finished()

    def _update_camera(self, now_tick: int, current_position: float) -> None:
        elapsed = (
            0.0
            if self._last_camera_tick is None
            else max(0.0, (now_tick - self._last_camera_tick) / 1000.0)
        )
        self._last_camera_tick = now_tick
        if self._camera_zoom_rate > 0:
            decay = 0.95 ** (elapsed * 60)
            self._camera_bop_multiplier = 1.0 + (
                self._camera_bop_multiplier - 1.0
            ) * decay
            self._hud_camera_zoom = 1.0 + (
                self._hud_camera_zoom - 1.0
            ) * decay

        while (
            self._next_camera_event < len(self._camera_events)
            and self._camera_events[self._next_camera_event].time
            <= current_position
        ):
            event = self._camera_events[self._next_camera_event]
            self._next_camera_event += 1
            if self.vslice.song_event(event):
                pass
            elif event.event_kind in ("BlackSquare", "FlashCam", "ShakeCam"):
                self._apply_mod_event(event)
            elif event.event_kind == "FocusCamera":
                self._apply_focus_camera_event(event, current_position)
            elif event.event_kind == "ZoomCamera":
                self._apply_zoom_camera_event(event, current_position)
            elif event.event_kind == "ScrollSpeed":
                self._apply_scroll_speed_event(event)
            elif event.event_kind == "SetCameraBop":
                self._apply_camera_bop_event(event)
            elif event.event_kind == "PlayAnimation":
                # Mirrors funkin/play/event/PlayAnimationSongEvent.hx
                value = event.value
                if isinstance(value, dict):
                    self._apply_play_animation_event(
                        str(value.get("target", "boyfriend")),
                        str(value.get("anim", "")),
                        bool(value.get("force", True)),
                        now_tick,
                    )

        current_step = self.conductor.current_step
        if current_step != self._last_camera_step:
            for step in range(self._last_camera_step + 1, current_step + 1):
                if self._is_camera_bop_step(step):
                    self._camera_bop_multiplier = self._camera_bop_intensity
                    self._hud_camera_zoom = min(
                        1.35,
                        self._hud_camera_zoom
                        + self._hud_camera_zoom_intensity,
                    )
            self._last_camera_step = current_step

        if self._camera_tween is not None:
            start, target, started_at, duration, ease, ease_dir = (
                self._camera_tween
            )
            progress = (
                1.0
                if duration <= 0
                else max(0.0, min(1.0, (current_position - started_at) / duration))
            )
            eased = self._camera_ease(progress, ease, ease_dir)
            self._camera_position = (
                start[0] + (target[0] - start[0]) * eased,
                start[1] + (target[1] - start[1]) * eased,
            )
            if progress >= 1.0:
                self._camera_tween = None
        else:
            follow_alpha = 1.0 - (1.0 - CAMERA_FOLLOW_RATE) ** (
                elapsed * 60
            )
            self._camera_position = (
                self._camera_position[0]
                + (self._camera_target[0] - self._camera_position[0])
                * follow_alpha,
                self._camera_position[1]
                + (self._camera_target[1] - self._camera_position[1])
                * follow_alpha,
            )

        if self._camera_zoom_tween is not None:
            start, target, started_at, duration, ease, ease_dir = (
                self._camera_zoom_tween
            )
            progress = (
                1.0
                if duration <= 0
                else max(0.0, min(1.0, (current_position - started_at) / duration))
            )
            eased = self._camera_ease(progress, ease, ease_dir)
            self._current_camera_zoom = start + (target - start) * eased
            if progress >= 1.0:
                self._camera_zoom_tween = None

    def _is_camera_bop_step(self, step: int) -> bool:
        from funkin.save.Preferences import Preferences

        if self._camera_zoom_rate <= 0 or not Preferences.get("zoomCamera"):
            return False
        interval = self._camera_zoom_rate * 4
        offset = self._camera_zoom_rate_offset * 4
        remainder = (step + offset) % interval
        return math.isclose(remainder, 0.0, abs_tol=1e-6) or math.isclose(
            remainder, interval, abs_tol=1e-6
        )

    # ------------------------------------------------------------------
    # Blue Balls screen (GameOverSubState)
    # ------------------------------------------------------------------
    def _death_first_ms(self) -> float:
        frames = self.assets.character_animation_frames(self.player_character_id, "firstDeath")
        return (frames or 24) * 1000 / 24

    def _update_game_over(self, now_tick: int) -> None:
        audio = self.audio_manager
        if self._death_started_at is None:
            self._death_started_at = now_tick
            if audio is not None:
                audio.stop()  # song + vocals
                # playBlueBalledSFX(): fnf_loss_sfx + blueBallSuffix
                if not audio.play_sound("gameplay/gameover/fnf_loss_sfx" + self._death_sfx_suffix):
                    audio.play_sound("gameplay/gameover/fnf_loss_sfx")
            return
        if self._death_confirmed_at is not None:
            # deathConfirm + gameOverEnd, then a 2s fade to black, then retry
            if now_tick - self._death_confirmed_at >= self._death_fade_delay_ms + 2000:
                self.restart(now_tick)
            return
        if audio is None:
            return
        if (
            not self._death_music_started
            and now_tick - self._death_started_at >= self._death_first_ms()
        ):
            # firstDeath finished -> startDeathMusic(): gameOverStart once, then the loop
            self._death_music_started = True
            self._death_intro_music = (
                audio.play_game_over_music(now_tick, self._death_suffix, "Start", loops=0)
                is not None
            )
            if not self._death_intro_music:
                audio.play_game_over_music(now_tick, self._death_suffix, "", loops=-1)
        elif self._death_intro_music and not audio.music_busy():
            self._death_intro_music = False
            audio.play_game_over_music(now_tick, self._death_suffix, "", loops=-1)

    def _draw_game_over(self, screen: pygame.Surface, now_tick: int) -> None:
        screen.fill((0, 0, 0))
        started = self._death_started_at if self._death_started_at is not None else now_tick
        if self._death_confirmed_at is not None:
            animation = "deathConfirm"
            elapsed = now_tick - self._death_confirmed_at
        else:
            first_ms = self._death_first_ms()
            elapsed = now_tick - started
            if elapsed < first_ms:
                animation = "firstDeath"
            else:
                animation, elapsed = "deathLoop", elapsed - first_ms
        frame = int(max(0, elapsed) * 24 / 1000)

        scale = self.assets.stage_character_scale(self.stage_id, "bf")
        reference = self._camera_reference
        target, target_zoom = self.assets.death_camera_target(
            self.stage_id, "bf", self.player_character_id, scale
        )
        # The camera eases from where gameplay left it: position at half the
        # normal follow rate, zoom over CAMERA_ZOOM_DURATION (0.5s).
        if self._death_camera is None:
            start_zoom = self._current_camera_zoom * self._camera_bop_multiplier
            self._death_camera = [*self._camera_position, start_zoom, float(now_tick)]
        camera = self._death_camera
        dt = min(0.1, max(0.0, (now_tick - camera[3]) / 1000.0))
        camera[3] = float(now_tick)
        follow = 1.0 - (1.0 - CAMERA_FOLLOW_RATE / 2) ** (dt * 60)
        camera[0] += (target[0] - camera[0]) * follow
        camera[1] += (target[1] - camera[1]) * follow
        camera[2] += (target_zoom * self._stage_camera_zoom - camera[2]) * (1.0 - 0.01 ** (dt / 0.5))

        drawn = self.assets.draw_animate_stage_character(
            screen,
            self.player_character_id,
            animation,
            frame,
            scale=scale,
            stage_id=self.stage_id,
            position_id="bf",
            camera_reference=reference,
            camera_position=(camera[0], camera[1]),
            camera_zoom=camera[2],
        )
        if not drawn:  # character has no death animation: plain text fallback
            self._draw_overlay(screen, "GAME OVER", "Enter/R to retry  |  Esc to menu")
        if self._death_confirmed_at is not None:  # camera.fade(BLACK, 2s)
            fade = (
                now_tick - self._death_confirmed_at - self._death_fade_delay_ms
            ) / 2000
            if fade > 0:
                veil = pygame.Surface(screen.get_size())
                veil.set_alpha(round(255 * min(1.0, fade)))
                screen.blit(veil, (0, 0))

    def _abot_viz_levels(self, position_ms: float) -> list[float]:
        """Visualizer bar levels: real spectrum if numpy is available, otherwise
        a beat-driven approximation. Bars fall back smoothly between hits."""
        levels = (
            self.audio_manager.music_levels(position_ms)
            if self.audio_manager is not None
            else None
        )
        if levels is None:
            beat = self.conductor.beat_length_ms or 500.0
            kick = max(0.0, 1.0 - (position_ms % beat) / beat * 2.0)
            levels = [
                max(0.0, min(1.0, 0.15 + kick * (0.9 - 0.08 * i) + 0.1 * math.sin(position_ms / (130 + 25 * i) + i)))
                for i in range(7)
            ]
        self._abot_smooth = [max(level, old * 0.85) for level, old in zip(levels, self._abot_smooth)]
        return self._abot_smooth

    def _apply_focus_camera_event(self, event, current_position: float) -> None:
        value = event.value_as_struct()
        character = value.get("char", event.value)
        if character is None:
            character = 0
        if isinstance(character, bool) or not isinstance(character, (int, float)):
            return
        character = int(character)
        if character in (0, 1):  # nene.hxc: pupils follow the camera focus
            self._abot_pupil = (current_position, 17, 30) if character == 0 else (current_position, 0, 16)
        offset_x = self._event_number(value.get("x"), 0.0)
        offset_y = self._event_number(value.get("y"), 0.0)

        if character == -1:
            target = (offset_x, offset_y)
        else:
            role_data = {
                0: ("bf", self.player_character_id),
                1: (self._opponent_stage_role, self.opponent_character_id),
                2: ("gf", self.girlfriend_character_id),
            }.get(character)
            if role_data is None:
                return
            _, target, _ = self.assets.stage_camera_data(
                self.stage_id,
                role_data[0],
                role_data[1],
                self.assets.stage_character_scale(self.stage_id, role_data[0]),
            )
            if target is None:
                return
            target = (target[0] + offset_x, target[1] + offset_y)

        self._camera_target = target
        ease = value.get("ease", "CLASSIC")
        if not isinstance(ease, str):
            ease = "CLASSIC"
        ease = ease.upper()
        if ease == "CLASSIC":
            self._camera_tween = None
        elif ease == "INSTANT":
            self._camera_position = target
            self._camera_tween = None
        else:
            duration_steps = max(
                0.0, self._event_number(value.get("duration"), 4.0)
            )
            duration_ms = duration_steps * self.conductor.step_length_ms
            ease_dir = value.get("easeDir", "IN_OUT")
            if not isinstance(ease_dir, str):
                ease_dir = "IN_OUT"
            self._camera_tween = (
                self._camera_position,
                target,
                current_position,
                duration_ms,
                ease,
                ease_dir.upper(),
            )

    def _apply_camera_bop_event(self, event) -> None:
        value = event.value_as_struct()
        intensity = self._event_number(value.get("intensity"), 1.0)
        self._camera_bop_intensity = 1.0 + (
            CAMERA_BOP_INTENSITY - 1.0
        ) * intensity
        self._hud_camera_zoom_intensity = (
            CAMERA_BOP_INTENSITY - 1.0
        ) * intensity * 2.0
        self._camera_zoom_rate = self._event_number(
            value.get("rate"), CAMERA_BOP_RATE
        )
        self._camera_zoom_rate_offset = self._event_number(
            value.get("offset"), 0.0
        )

    def _apply_zoom_camera_event(self, event, current_position: float) -> None:
        value = event.value_as_struct()
        default_zoom = (
            float(event.value)
            if isinstance(event.value, (int, float))
            and not isinstance(event.value, bool)
            else 1.0
        )
        zoom = self._event_number(value.get("zoom"), default_zoom)
        mode = value.get("mode", "direct")
        if not isinstance(mode, str):
            mode = "direct"
        target = zoom * (
            self._stage_camera_zoom if mode.casefold() == "stage" else 1.0
        )
        ease = value.get("ease", "sine")
        if not isinstance(ease, str):
            ease = "sine"
        ease = ease.upper()
        if ease == "INSTANT":
            self._current_camera_zoom = target
            self._camera_zoom_tween = None
            return

        duration_steps = max(
            0.0, self._event_number(value.get("duration"), 4.0)
        )
        duration_ms = duration_steps * self.conductor.step_length_ms
        ease_dir = value.get("easeDir", "IN_OUT")
        if not isinstance(ease_dir, str):
            ease_dir = "IN_OUT"
        self._camera_zoom_tween = (
            self._current_camera_zoom,
            target,
            current_position,
            duration_ms,
            ease,
            ease_dir.upper(),
        )

    @staticmethod
    def _event_number(value, default: float) -> float:
        if isinstance(value, bool):
            return default
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, str):
            try:
                return float(value)
            except ValueError:
                return default
        return default

    @staticmethod
    def _camera_ease(progress: float, ease: str, ease_dir: str) -> float:
        normalized = ease.casefold()
        direction = ease_dir.replace("_", "").casefold()
        for suffix, value in (
            ("inout", "inout"),
            ("out", "out"),
            ("in", "in"),
        ):
            if normalized.endswith(suffix):
                normalized = normalized[: -len(suffix)]
                direction = value
                break

        if normalized == "linear":
            return progress

        def ease_in(value: float) -> float:
            if normalized == "sine":
                return 1.0 - math.cos(value * math.pi / 2)
            if normalized == "quad":
                return value * value
            if normalized in ("cube", "cubic"):
                return value**3
            if normalized == "quart":
                return value**4
            if normalized == "quint":
                return value**5
            if normalized == "expo":
                return 0.0 if value == 0 else 2 ** (10 * value - 10)
            if normalized == "circ":
                return 1.0 - math.sqrt(max(0.0, 1.0 - value * value))
            if normalized == "smoothstep":
                return value * value * (3.0 - 2.0 * value)
            if normalized == "smootherstep":
                return value**3 * (value * (value * 6 - 15) + 10)
            if normalized == "back":
                return 2.70158 * value**3 - 1.70158 * value**2
            if normalized == "elastic":
                if value in (0.0, 1.0):
                    return value
                return -(2 ** (10 * value - 10)) * math.sin(
                    (value * 10 - 10.75) * (2 * math.pi / 3)
                )
            if normalized == "bounce":
                return 1.0 - ease_out_bounce(1.0 - value)
            return value * value

        def ease_out_bounce(value: float) -> float:
            n1, d1 = 7.5625, 2.75
            if value < 1 / d1:
                return n1 * value * value
            if value < 2 / d1:
                value -= 1.5 / d1
                return n1 * value * value + 0.75
            if value < 2.5 / d1:
                value -= 2.25 / d1
                return n1 * value * value + 0.9375
            value -= 2.625 / d1
            return n1 * value * value + 0.984375

        if normalized == "bounce" and direction == "out":
            return ease_out_bounce(progress)
        if direction == "in":
            return ease_in(progress)
        if direction == "out":
            return 1.0 - ease_in(1.0 - progress)
        if direction == "inout":
            if progress < 0.5:
                return ease_in(progress * 2) / 2
            return 1.0 - ease_in((1.0 - progress) * 2) / 2
        return progress

    @property
    def completion(self) -> float:
        return Scoring.tally_completion(self.tallies)

    @property
    def total_score(self) -> int:
        """Campaign score so far, matching PlayState.hx campaignScore handling."""
        return self.campaign_score + self.score

    @property
    def next_song_id(self) -> str | None:
        """Next song in the playlist, or None if the week is over.

        Mirrors PlayState.hx endSong(): in story mode, if there is a next
        song, the state requests it instead of returning to the menu.
        """
        if not self.playlist_songs:
            return None
        remaining = self.playlist_songs[1:]
        return remaining[0] if remaining else None

    @property
    def rank(self) -> ScoringRank | None:
        return Scoring.calculate_rank(SaveScoreData(self.tallies))

    def draw(self, screen: pygame.Surface, now_tick: int) -> None:
        if self.phase == "cutscene":
            self._draw_background_for_cutscene(screen, now_tick)
            self._draw_subtitles(screen, now_tick)
            return
        if self.phase == "game_over":
            self._draw_game_over(screen, now_tick)
            return
        current_position = self._song_position(now_tick)
        if self.phase != "paused":
            self.conductor.update(current_position)
        current_position = self.conductor.song_position

        screen.fill((10, 12, 24))
        self._update_black_square(current_position)
        if self._camera_reference is not None:
            camera_zoom = self._current_camera_zoom * self._camera_bop_multiplier
            self._draw_background(
                screen,
                current_position,
                now_tick,
                camera_reference=self._camera_reference,
                camera_position=self._camera_position,
                camera_zoom=camera_zoom,
            )
        else:
            self._draw_background(screen, current_position, now_tick)

        self._script_screen = screen
        self.vslice.draw(screen, False, self._script_camera())
        self._draw_mod_camera_effects(screen, current_position)

        hud_alpha, red_alpha = 1.0, 0.0
        if self._roses_outro_tick is not None:
            outro_s = max(0.0, (now_tick - self._roses_outro_tick) / 1000.0)
            red_alpha = min(outro_s / ROSES_OUTRO_RED_S, 1.0)
            hud_alpha = 1.0 - min(outro_s / ROSES_OUTRO_HUD_S, 1.0)
        if self._hud_camera_zoom > 1.0001 or hud_alpha < 0.999:
            hud_surface = self._get_hud_surface(screen.get_size())
            hud_surface.fill((0, 0, 0, 0))
            self._draw_lanes(hud_surface, now_tick)
            self._draw_notes(hud_surface, current_position)
            self._draw_player_effects(hud_surface, now_tick)
            self._draw_hud(hud_surface, now_tick)
            self.vslice.draw(hud_surface, True)
            zoomed_size = (
                max(1, round(screen.get_width() * self._hud_camera_zoom)),
                max(1, round(screen.get_height() * self._hud_camera_zoom)),
            )
            if zoomed_size == hud_surface.get_size():
                zoomed_hud = hud_surface
            else:
                zoomed_hud = pygame.transform.scale(hud_surface, zoomed_size)
            zoomed_hud.set_alpha(int(255 * hud_alpha))
            screen.blit(
                zoomed_hud,
                (
                    (screen.get_width() - zoomed_size[0]) // 2,
                    (screen.get_height() - zoomed_size[1]) // 2,
                ),
            )
        else:
            self._draw_lanes(screen, now_tick)
            self._draw_notes(screen, current_position)
            self._draw_player_effects(screen, now_tick)
            self._draw_hud(screen, now_tick)
            self.vslice.draw(screen, True)

        self._draw_countdown(screen, now_tick)
        self._draw_subtitles(screen, now_tick)
        if red_alpha > 0.0:
            veil = pygame.Surface(screen.get_size())
            veil.fill(ROSES_OUTRO_RED)
            veil.set_alpha(int(255 * red_alpha))
            screen.blit(veil, (0, 0))
        if self.phase == "paused":
            self._draw_pause_menu(screen, now_tick)
        elif self.phase == "results":
            if self.result_state is not None:
                self.result_state.draw(screen, now_tick)
        elif self.phase == "game_over":
            self._draw_overlay(
                screen,
                "GAME OVER",
                "Enter/R to retry  |  Esc to menu",
            )

    def _apply_mod_event(self, event) -> None:
        value = event.value if isinstance(event.value, dict) else {}

        def number(key: str, default: float) -> float:
            found = value.get(key)
            return default if found is None else float(found)

        start = float(event.time)
        steps = number("duration", 4.0)
        duration = steps * self.conductor.step_length_ms
        if event.event_kind == "BlackSquare":
            # BlackSquareEvent.hxc: half a step or less is instant
            self._black_tween = (self._black_alpha(start), number("opacity", 0.0),
                                 start, duration if steps > 0.5 else 0.0)
        elif event.event_kind == "FlashCam":
            self._flash = (start, duration)
        else:
            self._shake = (start, duration, number("intensity", 0.03), number("ending", 0.0))

    def _black_alpha(self, position: float) -> float:
        first, last, start, duration = self._black_tween
        progress = 1.0 if duration <= 0 else max(0.0, min(1.0, (position - start) / duration))
        return first + (last - first) * progress

    def _update_black_square(self, position: float) -> None:
        stage = self.assets._load_stage_data(self.stage_id) or {}
        for prop in stage.get("props", []):
            if prop.get("name") == "blacksquare":
                prop["alpha"] = self._black_alpha(position)

    def _draw_mod_camera_effects(self, screen: pygame.Surface, position: float) -> None:
        """Shake and flash the game camera only; the HUD is drawn afterwards."""
        if self._shake is not None:
            start, duration, intensity, ending = self._shake
            if position >= start + duration:
                intensity = ending
            if intensity > 0 and self.phase != "paused":
                width, height = screen.get_size()
                world = screen.copy()
                screen.fill((0, 0, 0))
                screen.blit(world, (round(random.uniform(-intensity, intensity) * width),
                                    round(random.uniform(-intensity, intensity) * height)))
        if self._flash is not None:
            start, duration = self._flash
            left = 1.0 - (position - start) / duration if duration > 0 else 0.0
            if left > 0:
                veil = pygame.Surface(screen.get_size())
                veil.fill((0xBA, 0xBA, 0xBA))
                veil.set_alpha(int(255 * min(left, 1.0)))
                screen.blit(veil, (0, 0))

    def _get_hud_surface(
        self, size: tuple[int, int]
    ) -> pygame.Surface:
        if self._camera_surface_size != size or self._hud_surface is None:
            self._hud_surface = pygame.Surface(size, pygame.SRCALPHA)
            self._camera_surface_size = size
        assert self._hud_surface is not None
        return self._hud_surface

    def _draw_background(
        self,
        screen: pygame.Surface,
        current_position: float,
        now_tick: int,
        *,
        camera_reference: tuple[float, float] | None = None,
        camera_position: tuple[float, float] | None = None,
        camera_zoom: float = 1.0,
    ) -> None:
        """Draw the world at a steady zoom, then crop and scale the whole picture.

        Resizing every sprite separately on each camera bop made them jitter (each one
        rounds differently) and missed the scaled-image caches. Scaling one finished
        frame keeps everything locked together. The camera zooms about the screen
        centre, so a centre crop is exact for every scroll factor.
        """
        base = camera_zoom
        if camera_reference is not None:
            if self.phase == "cutscene":
                base = self._current_camera_zoom
            else:
                # Lock world render zoom to stage default during all gameplay ZoomCamera & beat-bop tweens
                # (both zoom-in and zoom-out!) so draw_stage never re-scales 4K stage layers mid-song.
                base = min(camera_zoom, self._stage_camera_zoom)
        ratio = camera_zoom / base if base > 0 else 1.0
        width, height = screen.get_size()
        crop = pygame.Rect(0, 0, width, height)
        if ratio > 1.0:
            crop.size = (2 * round(width / ratio / 2), 2 * round(height / ratio / 2))
            crop.center = (width // 2, height // 2)
        if camera_reference is None or crop.size == (width, height) or ratio <= 1.0:
            self._draw_world(screen, current_position, now_tick, camera_reference=camera_reference,
                             camera_position=camera_position, camera_zoom=camera_zoom)
            return
        canvas = getattr(self, "_world_canvas", None)
        if canvas is None or canvas.get_size() != screen.get_size():
            canvas = self._world_canvas = screen.copy()
        canvas.fill((0, 0, 0))
        self._draw_world(canvas, current_position, now_tick, camera_reference=camera_reference,
                         camera_position=camera_position, camera_zoom=base)
        if self._pixel:
            pygame.transform.scale(canvas.subsurface(crop), (width, height), screen)
        else:
            pygame.transform.smoothscale(canvas.subsurface(crop), (width, height), screen)

    def _draw_world(
        self,
        screen: pygame.Surface,
        current_position: float,
        now_tick: int,
        *,
        camera_reference: tuple[float, float] | None = None,
        camera_position: tuple[float, float] | None = None,
        camera_zoom: float = 1.0,
    ) -> None:
        if not self.assets.stage_has_data(self.stage_id):
            for y in range(0, SCREEN_HEIGHT, 8):
                shade = 14 + (y * 14 // SCREEN_HEIGHT)
                pygame.draw.line(
                    screen,
                    (shade, shade + 2, shade + 13),
                    (0, y),
                    (SCREEN_WIDTH, y),
                )

        idle_frame = int(max(0.0, current_position) * 24 / 1000)
        if self.assets.pop_stage_scared(self.stage_id):
            # spookyMansion.hxc doLightningStrike(): BF and GF play "scared"
            for role, char_id in (
                ("player", self.player_character_id),
                ("girlfriend", self.girlfriend_character_id),
            ):
                busy = role == "player" and self.player_animation is not None and self.player_animation[0] == "cheer"
                if char_id and not busy and self._has_animation(char_id, "scared"):
                    self._set_character_animation(
                        role, "scared", now_tick,
                        self._anim_length_ms(char_id, "scared") or 700, None,
                    )
        dad_animation, dad_frame = self._active_character_animation(
            self.dad_animation, now_tick, idle_frame
        )
        player_animation, player_frame = self._active_character_animation(
            self.player_animation, now_tick, idle_frame
        )
        if self._dad_bloody and not dad_animation.endswith("-bloody"):
            # after the knife scene tankman-bloody uses idle/sing "... knife" animations
            bloody = dad_animation + "-bloody"
            if self._has_animation(self.opponent_character_id, bloody):
                dad_animation = bloody
        self._process_idle_rules(now_tick)
        if dad_animation == "idle" and not self._opponent_is_gf:
            dad_animation, dad_frame = self._scripted_idle("dad", dad_animation, dad_frame, current_position)
        if player_animation == "idle":
            player_animation, player_frame = self._scripted_idle("player", player_animation, player_frame, current_position)
        if self._opponent_is_gf and dad_animation == "idle":
            # GF has no "idle"; she dances on the beat like the background GF.
            dad_animation, dad_frame = self._gf_dance_animation(current_position, "dad")
        character_draws = []
        if self.girlfriend_character_id and not self._opponent_is_gf:
            girlfriend_animation, girlfriend_frame = (
                self._active_girlfriend_animation(now_tick, current_position)
            )
            character_draws.append(
                (
                    self.assets.stage_character_z_index(
                        self.stage_id, "gf", 100.0
                    ),
                    self.girlfriend_character_id,
                    girlfriend_animation,
                    girlfriend_frame,
                    self.assets.stage_character_scale(self.stage_id, "gf"),
                    "gf",
                )
            )
        if self.opponent_character_id:
            character_draws.append(
                (
                    self.assets.stage_character_z_index(
                        self.stage_id,
                        self._opponent_stage_role,
                        100.0 if self._opponent_is_gf else 200.0,
                    ),
                    self.opponent_character_id,
                    dad_animation,
                    dad_frame,
                    self.assets.stage_character_scale(
                        self.stage_id, self._opponent_stage_role
                    ),
                    self._opponent_stage_role,
                )
            )
        if self.player_character_id:
            character_draws.append(
                (
                    self.assets.stage_character_z_index(
                        self.stage_id, "bf", 300.0
                    ),
                    self.player_character_id,
                    player_animation,
                    player_frame,
                    self.assets.stage_character_scale(self.stage_id, "bf"),
                    "bf",
                )
            )
        if camera_position is not None:
            camera_position = self._script_camera_shake(
                camera_position, now_tick, {"dad": dad_animation, "player": player_animation})
        character_draws.sort(key=lambda character: character[0])

        # Stage behaviour (Philly train + window lights, spooky lightning, ...).
        controller = self.assets.stage_controller(self.stage_id)
        if controller is not None:
            controller.advance(current_position, self.conductor.beat_length_ms)
        character_draws = [c for c in character_draws if self.script_alpha.get(c[5], 1.0) > 0.01]
        previous_z_index = None
        for (
            z_index,
            character_id,
            animation,
            frame,
            scale,
            role_id,
        ) in character_draws:
            if previous_z_index is None and self._tankmen and z_index > TANKMAN_GROUP_Z:
                # TankmanSpriteGroup has zIndex 30: behind the ground (z40) and characters
                self.assets.draw_stage(
                    screen,
                    self.stage_id,
                    camera_reference=camera_reference,
                    camera_position=camera_position,
                    camera_zoom=camera_zoom,
                    z_index_range=(None, TANKMAN_GROUP_Z),
                    current_position=current_position,
                    beat_length_ms=self.conductor.beat_length_ms,
                )
                for runner in self._tankmen:
                    if runner.strum_time - 3000 <= current_position:
                        self.assets.draw_tankman_runner(
                            screen,
                            self.stage_id,
                            runner,
                            current_position,
                            camera_reference=camera_reference,
                            camera_position=camera_position,
                            camera_zoom=camera_zoom,
                            sprite_scale=self._tankman_scale,
                        )
                previous_z_index = TANKMAN_GROUP_Z
            self.assets.draw_stage(
                screen,
                self.stage_id,
                camera_reference=camera_reference,
                camera_position=camera_position,
                camera_zoom=camera_zoom,
                z_index_range=(previous_z_index, z_index),
                current_position=current_position,
                beat_length_ms=self.conductor.beat_length_ms,
            )
            if role_id == "gf" and character_id.split("-")[0] == "nene" and "pixel" not in character_id:
                pupil_start, pupil_from, pupil_to = self._abot_pupil
                self.assets.draw_abot_speaker(
                    screen,
                    character_id,
                    stage_id=self.stage_id,
                    position_id=role_id,
                    scale=scale,
                    camera_reference=camera_reference,
                    camera_position=camera_position,
                    camera_zoom=camera_zoom,
                    beat_ms=current_position % self.conductor.beat_length_ms
                    if self.conductor.beat_length_ms > 0
                    else 0.0,
                    pupil_frame=min(
                        pupil_to,
                        pupil_from + int(max(0.0, current_position - pupil_start) * 24 / 1000),
                    ),
                    viz_levels=self._abot_viz_levels(current_position)
                    if current_position >= 0
                    else None,
                )
            self.assets.draw_animate_stage_character(
                screen,
                character_id,
                animation,
                frame,
                scale=scale,
                stage_id=self.stage_id,
                position_id=role_id,
                camera_reference=camera_reference,
                camera_position=camera_position,
                camera_zoom=camera_zoom,
            )
            previous_z_index = z_index

        self.assets.draw_stage(
            screen,
            self.stage_id,
            camera_reference=camera_reference,
            camera_position=camera_position,
            camera_zoom=camera_zoom,
            z_index_range=(previous_z_index, None),
            current_position=current_position,
            beat_length_ms=self.conductor.beat_length_ms,
        )
        self.assets.draw_stage_overlay(screen, self.stage_id)

    def _draw_lanes(self, screen: pygame.Surface, now_tick: int) -> None:
        self._draw_receptor_group(
            screen,
            now_tick,
            is_player=False,
            animations=self.opponent_receptor_animations,
        )
        self._draw_receptor_group(
            screen,
            now_tick,
            is_player=True,
            animations=self.receptor_animations,
        )

    def _draw_receptor_group(
        self,
        screen: pygame.Surface,
        now_tick: int,
        is_player: bool,
        animations: dict[NoteDirection, tuple[str, int]],
    ) -> None:
        centers, center_y, scale = self._strumline_geometry(is_player)
        font = self.assets.font(max(20, round(42 * scale / NOTE_STYLE_SCALE)))
        receptor_y = int(center_y + 0.5)
        for lane, center_x in enumerate(centers):
            direction = NoteDirection(lane)
            center = (round(center_x), receptor_y)
            animation = animations.get(direction)
            prefix = "static" + direction.name.capitalize()
            frame_index = 0
            if animation is not None:
                state, started_at = animation
                elapsed = now_tick - started_at
                if state == "confirm" and elapsed < RECEPTOR_CONFIRM_DURATION_MS:
                    prefix = "confirm" + direction.name.capitalize()
                    frame_index = int(elapsed * 24 / 1000)
                elif (
                    is_player
                    and state == "press"
                    and self._lane_is_pressed(direction)
                ):
                    prefix = self._note_style["press"] + direction.name.capitalize()
                    frame_index = int(elapsed * 24 / 1000)
                else:
                    animations.pop(direction, None)

            if not self.assets.draw_atlas_animation(
                screen,
                self._note_style["strum"],
                prefix,
                center,
                frame_index,
                scale * self._note_style["scale"] / NOTE_STYLE_SCALE,
                smooth=not self._pixel,
            ):
                color = pygame.Color((direction.color & 0xFFFFFF) << 8 | 0xFF)
                size = max(20, round(NOTE_FRAME_SIZE * scale))
                receptor = pygame.Rect(0, 0, size, size)
                receptor.center = center
                pygame.draw.rect(
                    screen, color, receptor, width=max(2, round(3 * scale)), border_radius=8
                )
                glyph = font.render(("<", "v", "^", ">")[lane], True, color)
                screen.blit(glyph, glyph.get_rect(center=center))

    def _draw_player_effects(self, screen: pygame.Surface, now_tick: int) -> None:
        """Hold covers and sick splashes. Drawn AFTER notes/sustains so the
        sustain trail no longer paints over them."""
        centers, center_y, scale = self._strumline_geometry(True)
        receptor_y = int(center_y + 0.5)
        for lane, center_x in enumerate(centers):
            direction = NoteDirection(lane)
            center = (
                round(center_x) + EFFECT_OFFSET_X,
                receptor_y + EFFECT_OFFSET_Y,
            )
            self._draw_note_splash(screen, direction, center, scale, now_tick)
            self._draw_hold_cover(screen, direction, center, scale, now_tick)

    def _anim_frame_count(self, atlas_path: str, prefix: str) -> int:
        """Real number of frames in an atlas animation (0 if missing)."""
        atlas = self.assets._load_atlas(atlas_path)
        if atlas is None:
            return 0
        return len(self.assets._find_frames(atlas[1], prefix))

    def _draw_note_splash(
        self,
        screen: pygame.Surface,
        direction: NoteDirection,
        center: tuple[int, int],
        scale: float,
        now_tick: int,
    ) -> None:
        splash = self.note_splashes.get(direction)
        if splash is None:
            return
        started_at, variant = splash
        frame_index = int(max(0, now_tick - started_at) * 24 / 1000)
        color = ("Purple", "Blue", "Green", "Red")[int(direction)]
        if self._pixel:  # notestyles/pixel.json noteSplash: purple1..3, blue1..3, ...
            atlas = "week6:pixelNoteSplash"
            prefix = ("purple", "blue", "green", "orange")[int(direction)] + str(variant)
            frame_index = int(max(0, now_tick - started_at) * 33 / 1000)
            count = self._anim_frame_count(atlas, prefix)
            if not count or frame_index >= count:
                self.note_splashes.pop(direction, None)
                return
            self.assets.draw_atlas_animation(
                screen, atlas, prefix, center, frame_index=frame_index,
                scale=scale * 4.0 / NOTE_STYLE_SCALE, looped=False, smooth=False,
            )
            return
        for prefix_format in NOTE_SPLASH_PREFIXES:
            prefix = prefix_format.format(variant=variant, lower=color.lower())
            count = self._anim_frame_count(NOTE_SPLASH_ATLAS, prefix)
            if not count:
                continue
            if frame_index >= count:
                # Animation finished: remove it right away.
                self.note_splashes.pop(direction, None)
                return
            self.assets.draw_atlas_animation(
                screen,
                NOTE_SPLASH_ATLAS,
                prefix,
                center,
                frame_index=frame_index,
                scale=scale,
                looped=False,
            )
            return
        self.note_splashes.pop(direction, None)  # asset missing: stop retrying

    def _draw_hold_cover(
        self,
        screen: pygame.Surface,
        direction: NoteDirection,
        center: tuple[int, int],
        scale: float,
        now_tick: int,
    ) -> None:
        cover = self.hold_covers.get(direction)
        if cover is None:
            return
        phase, started_at = cover
        elapsed = max(0, now_tick - started_at)
        color = ("Purple", "Blue", "Green", "Red")[int(direction)]
        if self._pixel:  # notestyles/pixel.json holdNoteCover
            atlas = "week6:pixelNoteHoldCover"
            if phase == "start" and elapsed >= round(1000 / 24):
                phase = "hold"
                self.hold_covers[direction] = (phase, now_tick - elapsed)
            prefix, looped = {
                "start": ("loop0000", False),
                "hold": ("loop", True),
                "end": ("explode", False),
            }[phase]
            frame_index = 0 if phase == "start" else int(elapsed * 24 / 1000)
            if phase == "end":
                frames = self._anim_frame_count(atlas, prefix)
                if frames and frame_index >= frames:
                    self.hold_covers.pop(direction, None)
                    return
            # pixelNoteHoldCover frames are 36x32 art inside a 200x59 box, so centring
            # the box put the glow ~150px left of the receptor: centre the art instead.
            self.assets.draw_atlas_animation(
                screen, atlas, prefix, center, frame_index=frame_index,
                scale=scale * 6.0 / NOTE_STYLE_SCALE, looped=looped, smooth=False,
                align_visible=True,
            )
            return
        if phase == "start" and elapsed >= round(1000 / 24):
            phase = "hold"
            started_at = now_tick - elapsed
            self.hold_covers[direction] = (phase, started_at)
        elif phase == "end":
            end_frames = self._anim_frame_count(
                "shared:holdCover" + color, "holdCoverEnd" + color
            )
            if end_frames and elapsed * 24 / 1000 >= end_frames:
                self.hold_covers.pop(direction, None)
                return

        if phase == "start":
            prefix = "holdCoverStart" + color
            frame_index = 0
            looped = False
        elif phase == "hold":
            prefix = "holdCover" + color
            frame_index = int(elapsed * 24 / 1000)
            looped = True
        else:
            prefix = "holdCoverEnd" + color
            frame_index = int(elapsed * 24 / 1000)
            looped = False
        self.assets.draw_atlas_animation(
            screen,
            "shared:holdCover" + color,
            prefix,
            (center[0], center[1] + round(HOLD_COVER_ANCHOR_Y * scale)),
            frame_index=frame_index,
            scale=scale,
            looped=looped,
        )

    def _apply_hold_score(self, hold: ActiveHold, amount: float) -> None:
        total = hold.score_fraction + amount
        whole = int(total)
        self.score += whole
        hold.score_fraction = total - whole

    def _apply_play_animation_event(
        self, target_name: str, anim: str, force: bool, now_tick: int
    ) -> None:
        """PlayAnimationSongEvent: force a named character animation."""
        if not anim:
            return
        role = None
        target = target_name.strip().lower()
        if target in ("boyfriend", "bf", "player"):
            role = "player"
        elif target in ("dad", "opponent"):
            role = "dad"
        elif target in ("girlfriend", "gf"):
            role = "girlfriend"
        if role is None:
            return
        char_id = {
            "player": self.player_character_id,
            "dad": self.opponent_character_id,
            "girlfriend": self.girlfriend_character_id,
        }[role]
        if not self._has_animation(char_id, anim) and self._has_animation(char_id, anim + "-bloody"):
            anim += "-bloody"  # e.g. tankman-bloody only has hehPrettyGood-bloody
        if role == "dad" and anim == "redheadsAnim":
            self._dad_bloody = True
        # play the whole animation (knifeToss, redheadsAnim, hehPrettyGood, ugh ...)
        duration_ms = self._anim_length_ms(char_id, anim) or self.conductor.beat_length_ms * 4
        self._set_character_animation(
            role, anim, now_tick, int(duration_ms), None
        )

    def _has_animation(self, character_id: str, name: str) -> bool:
        """True if the character JSON defines this animation."""
        a = self.assets
        definition = a._load_character_definition(a._resolve_gameplay_character_id(character_id))
        return definition is not None and a._find_character_animation(definition, name) is not None

    def _anim_length_ms(self, character_id: str, name: str) -> int | None:
        """Length of a character animation in ms, or None if it can't be told."""
        if not self._has_animation(character_id, name):
            return None
        ms = self.assets.character_animation_duration_ms(character_id, name)
        if ms:
            return int(ms) + 50
        frames = self.assets.character_animation_frames(character_id, name)  # int | None
        return int(frames * 1000 / 24) + 50 if frames else None

    def _set_character_animation(
        self,
        role: str,
        name: str,
        now_tick: int,
        duration_ms: int,
        hold_at: int | None,
    ) -> None:
        animation = (name, now_tick, now_tick + duration_ms, hold_at)
        self._note_idle_rules(role, name, now_tick, duration_ms)
        if role == "player":
            self.player_animation = animation
        elif role == "dad":
            self.dad_animation = animation
        elif role == "girlfriend":
            self.girlfriend_animation = animation

    def _start_player_animation(
        self,
        direction: NoteDirection,
        now_tick: int,
        miss: bool = False,
        duration_ms: float = 0.0,
        note: SongNoteData | None = None,
    ) -> None:
        name = "sing" + direction.name_upper
        if miss:
            name += "miss"
        elif note is not None:
            name = self._kind_animation(self.player_character_id, note, name)
            if name is None:
                return
        hold_at = (
            now_tick + CHARACTER_SING_HOLD_DELAY_MS
            if duration_ms >= 450 and not miss
            else None
        )
        active_duration = max(
            CHARACTER_SING_DURATION_MS,
            int(
                duration_ms
                + CHARACTER_SING_TIME_STEPS * self.conductor.step_length_ms
            ),
        )
        self.player_animation = (
            name,
            now_tick,
            now_tick + active_duration,
            hold_at,
        )

    def _kind_animation(self, character_id: str, note: SongNoteData, default: str) -> str | None:
        """Note-kind override (ugh / hehPrettyGood); None for 'noanim' notes."""
        kind = getattr(note, "kind", None)
        if kind == "noanim":
            return None
        name = SongNoteDataUtils.sing_animation_for(note, default)
        if name != default and not self._has_animation(character_id, name):
            return default  # character has no such animation
        return name

    def _start_dad_animation(self, note: SongNoteData, now_tick: int) -> None:
        direction = NoteDirection.from_int(note.get_direction())
        name = self._kind_animation(
            self.opponent_character_id, note, "sing" + direction.name_upper
        )
        if name is None:
            return
        special = SongNoteDataUtils.is_special_animation(name)
        hold_at = (
            now_tick + CHARACTER_SING_HOLD_DELAY_MS
            if note.length >= 450
            else None
        )
        active_duration = max(
            CHARACTER_SING_DURATION_MS,
            int(
                note.length
                + CHARACTER_SING_TIME_STEPS * self.conductor.step_length_ms
            ),
        )
        if special:  # let the whole kind animation (ugh, hehPrettyGood) play out
            active_duration = max(
                active_duration, self._anim_length_ms(self.opponent_character_id, name) or 1500
            )
            hold_at = None
        self.dad_animation = (
            name,
            now_tick,
            now_tick + active_duration,
            hold_at,
        )

    @staticmethod
    def _active_character_animation(
        animation: tuple[str, int, int, int | None] | None,
        now_tick: int,
        idle_frame: int,
    ) -> tuple[str, int]:
        if animation is None:
            return "idle", idle_frame
        name, started_at, until, hold_at = animation
        if now_tick >= until:
            return "idle", idle_frame
        if hold_at is not None and now_tick >= hold_at:
            return name + "-hold", int((now_tick - hold_at) * 24 / 1000)
        return name, int((now_tick - started_at) * 24 / 1000)

    def _pending_sorted(self) -> list[int]:
        """Pending player note indices in order, re-sorted only when the set changes."""
        pending = self.pending_notes
        cache = self.__dict__.get("_pending_sorted_cache")
        if cache is None or cache[0] is not pending or cache[1] != len(pending):
            cache = (pending, len(pending), sorted(pending))
            self._pending_sorted_cache = cache
        return cache[2]

    def _note_lanes(self, notes: list) -> list[int]:
        cache = self.__dict__.setdefault("_note_lane_cache", {})
        entry = cache.get(id(notes))
        if entry is None or entry[0] is not notes or entry[1] != len(notes):
            entry = (notes, len(notes), [n.get_direction() % 4 for n in notes])
            cache[id(notes)] = entry
        return entry[2]

    def _note_head_sprites(self, scale: float, smooth: bool) -> tuple:
        atlas = self._note_style["note"]
        key = (atlas, scale, smooth)
        cache = self.__dict__.setdefault("_note_head_cache", {})
        sprites = cache.get(key)
        if sprites is None:
            if len(cache) > 32:
                cache.clear()
            built = []
            for lane in range(4):
                image = self.assets.atlas_frame_sprite(
                    atlas,
                    "note" + NoteDirection(lane).name.capitalize(),
                    scale,
                    smooth,
                )
                built.append(
                    None
                    if image is None
                    else (image, image.get_width() // 2, image.get_height() // 2)
                )
            sprites = tuple(built)
            cache[key] = sprites
        return sprites

    def _draw_notes(self, screen: pygame.Surface, current_position: float) -> None:
        self._draw_note_group(
            screen,
            self.notes,
            self._pending_sorted(),
            current_position,
            is_player=True,
        )
        self._draw_note_group(
            screen,
            self.opponent_notes,
            range(self.next_opponent_note, len(self.opponent_notes)),
            current_position,
            is_player=False,
        )

    def _scroll_speed_at(self, is_player: bool, position: float) -> float:
        start, target, t0, ms = self._scroll_tween[is_player]
        if ms <= 0 or position >= t0 + ms:
            return target
        if position <= t0:
            return start
        value = _ease(self._scroll_tween_ease.get(is_player, "linear"), (position - t0) / ms)
        return start + (target - start) * value

    _scroll_tween_ease: dict = {}

    def _apply_scroll_speed_event(self, event) -> None:
        """Mirrors funkin/play/event/ScrollSpeedSongEvent.hx."""
        v = event.value if isinstance(event.value, dict) else {}
        scroll = float(v.get("scroll", 1.0))
        target = scroll if v.get("absolute", False) else self.scroll_speed * scroll
        ms = float(v.get("duration", 4.0)) * self.conductor.beat_length_ms / 4.0
        side = str(v.get("strumline", "both"))
        for is_player in (True, False):
            if side == "both" or side == ("player" if is_player else "opponent"):
                now_speed = self._scroll_speed_at(is_player, event.time)
                self._scroll_tween[is_player] = [now_speed, target, float(event.time), ms]
                self._scroll_tween_ease = {**self._scroll_tween_ease, is_player: str(v.get("ease", "linear"))}

    def _draw_note_group(
        self,
        screen: pygame.Surface,
        notes: list[SongNoteData],
        indices: range | list[int],
        current_position: float,
        is_player: bool,
    ) -> None:
        centers, receptor_y, scale = self._strumline_geometry(is_player)
        receptor_y = int(receptor_y + 0.5)
        scroll = NOTE_SCROLL_PIXELS_PER_MS * max(self._scroll_speed_at(is_player, current_position), 0.1)
        draw_scale = scale * self._note_style["scale"] / NOTE_STYLE_SCALE
        smooth = not self._pixel
        pixel = self._pixel
        heads = self._note_head_sprites(draw_scale, smooth)
        lanes = self._note_lanes(notes)
        center_xs = [round(c) for c in centers]
        screen_h = screen.get_height()
        draw_trail = self.assets.draw_sustain_trail
        window = NOTE_RENDER_WINDOW_MS
        miss_cutoff = -Scoring.PBOT1_MISS_THRESHOLD
        head_queue = []
        for index in indices:
            note = notes[index]
            until_hit = note.time - current_position
            if until_hit > window:
                break  # both note lists are time-ordered
            if until_hit < miss_cutoff:
                continue

            lane = lanes[index]
            center_x = center_xs[lane]
            head_y = int(receptor_y + until_hit * scroll)

            if note.length > 0:
                tail_y = receptor_y + (until_hit + note.length) * scroll
                if tail_y >= 0 and head_y <= screen_h:
                    draw_trail(
                        screen,
                        lane,
                        center_x,
                        head_y,
                        tail_y,
                        draw_scale,
                        pixel=pixel,
                    )
            skin = self.vslice.note_skin(notes[index].kind, lane, self.vslice.state.playerStrumline.isDownscroll)
            if skin is not None:
                atlas, prefix, off_x, off_y, flip = skin
                image = self.assets.atlas_frame_sprite(atlas, prefix, draw_scale)
                if image is not None:
                    # V-Slice centres the whole frame on the lane. A script that sets
                    # offset replaces Flixel's hitbox offset, frame * (1 - scale) / 2.
                    w, h = image.get_size()
                    pad = (1 - draw_scale) / (2 * draw_scale)
                    left = center_x - w / 2 + (0 if off_x is None else w * pad - off_x)
                    top = head_y - 56 + (0 if off_y is None else h * pad - off_y)
                    screen.blit(pygame.transform.flip(image, False, bool(flip)),
                                (round(left), round(top)))
                    continue
            sprite = heads[lane]
            if sprite is not None:
                image, half_w, half_h = sprite
                top = head_y - half_h
                if top <= screen_h and top + image.get_height() >= 0:
                    head_queue.append((image, (center_x - half_w, top)))
                continue
            center = (center_x, head_y)
            if not self.assets.draw_atlas_frame(
                screen,
                self._note_style["note"],
                "note" + NoteDirection(lane).name.capitalize(),
                center,
                draw_scale,
                smooth=smooth,
            ):
                size = max(12, round(NOTE_FRAME_SIZE * scale))
                head = pygame.Rect(0, 0, size, size)
                head.center = center
                pygame.draw.rect(
                    screen, NoteDirection(lane).color & 0xFFFFFF, head, border_radius=8
                )

        if head_queue:
            screen.blits(head_queue, doreturn=False)

        for hold in self.active_holds.values():
            if hold.is_player != is_player:
                continue
            remaining = max(
                0.0,
                min(
                    hold.note.length,
                    hold.note.time + hold.note.length - current_position,
                ),
            )
            if remaining <= 0:
                continue
            lane = int(hold.direction)
            center_x = round(centers[lane])
            self.assets.draw_sustain_trail(
                screen,
                lane,
                center_x,
                receptor_y,
                receptor_y + remaining * scroll,
                scale * self._note_style["scale"] / NOTE_STYLE_SCALE,
                pixel=self._pixel,
            )

    def _draw_judgement_popups(
        self, screen: pygame.Surface, now_tick: int
    ) -> None:
        lifetime = self.conductor.beat_length_ms + 200
        remaining_popups = []
        for popup in self.judgement_popups:
            elapsed_ms = max(0, now_tick - popup.created_at)
            if elapsed_ms >= lifetime:
                continue
            asset_path = "default:ui/popup/{}/{}".format(
                "pixel" if self._pixel else "funkin", popup.rating
            )
            source = self.assets.load_image(asset_path)
            if source is None:
                continue
            factor = 4.2 if self._pixel else 0.65
            asset = self.assets.scaled_image(
                asset_path,
                (
                    round(source.get_width() * factor),
                    round(source.get_height() * factor),
                ),
                smooth=not self._pixel,
            )
            if asset is None:
                continue
            age = elapsed_ms / 1000.0
            x = screen.get_width() * 0.474 - asset.get_width() / 2
            y = screen.get_height() * 0.45 - 60 - asset.get_height() / 2
            x += popup.velocity_x * age
            y += popup.velocity_y * age + 0.5 * 550.0 * age * age
            alpha = (
                255
                if elapsed_ms < self.conductor.beat_length_ms
                else round(255 * (lifetime - elapsed_ms) / 200)
            )
            rendered = asset.copy()
            rendered.set_alpha(max(0, min(255, alpha)))
            screen.blit(rendered, (round(x), round(y)))
            remaining_popups.append(popup)
        self.judgement_popups = remaining_popups

    def _draw_hud(self, screen: pygame.Surface, now_tick: int) -> None:
        screen_width, screen_height = screen.get_size()
        health_bar_image = self.assets.load_image("shared:healthBar")
        bar_width, bar_height = (
            health_bar_image.get_size() if health_bar_image is not None else (601, 19)
        )
        bar_background = pygame.Rect(
            (screen_width - bar_width) // 2,
            round(screen_height * 0.9),
            bar_width,
            bar_height,
        )
        health_bar = pygame.Rect(
            bar_background.x + 4,
            bar_background.y + 4,
            bar_background.width - 8,
            bar_background.height - 8,
        )
        if health_bar_image is not None:
            screen.blit(health_bar_image, bar_background)
        else:
            pygame.draw.rect(screen, (255, 255, 255), bar_background, width=1)

        health_ratio = min(1.0, max(0.0, self.health / HEALTH_MAX))
        red_width = round(health_bar.width * (1.0 - health_ratio))
        pygame.draw.rect(screen, (0x66, 0xFF, 0x33), health_bar)
        pygame.draw.rect(
            screen,
            (0xFF, 0x00, 0x00),
            pygame.Rect(
                health_bar.x,
                health_bar.y,
                red_width,
                health_bar.height,
            ),
        )

        # HealthIcon.hx:276-291 - POSITION_OFFSET (26) is the only constant;
        # icon id/scale/flip/offsets all come from the character JSONs.
        player_icon_data = self.assets.health_icon_data(self.player_character_id)
        opponent_icon_data = self.assets.health_icon_data(
            self.opponent_character_id
        )
        icon_size = round(150 * player_icon_data["scale"])
        opponent_icon_size = round(150 * opponent_icon_data["scale"])
        health_marker_x = (
            health_bar.x + health_bar.width * (1.0 - self.health / 2.0)
        )
        # POSITION_OFFSET from HealthIcon.hx:123.
        position_offset = 26
        icon_x = round(health_marker_x - position_offset)
        opponent_icon_x = round(
            health_marker_x - (opponent_icon_size - position_offset)
        )
        icon_y = health_bar.y - icon_size // 2
        player_icon_state = (
            "losing"
            if self.health < 0.4
            else "winning"
            if self.health > 1.6
            else "idle"
        )
        opponent_icon_state = (
            "winning"
            if self.health < 0.4
            else "losing"
            if self.health > 1.6
            else "idle"
        )
        score_font = self.assets.font(18)
        score_string = "Score: {:,}".format(self.score)
        score_text = score_font.render(score_string, True, (255, 255, 255))
        score_outline = score_font.render(score_string, True, (0, 0, 0))
        score_bounds = pygame.Rect(
            bar_background.right - 190,
            bar_background.y + 30,
            190,
            score_text.get_height(),
        )
        for offset in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            screen.blit(
                score_outline,
                score_outline.get_rect(midright=score_bounds.midright).move(offset),
            )
        screen.blit(
            score_text,
            score_text.get_rect(midright=score_bounds.midright),
        )
        self.assets.draw_health_icon(
            screen,
            self.opponent_character_id,
            (opponent_icon_x, icon_y),
            opponent_icon_state,
        )
        # initHealthIcon(false) flips the PLAYER icon after configure
        # (BaseCharacter.hx: "BF is looking the other way"). The opponent
        # icon keeps the JSON's flipX untouched.
        self.assets.draw_health_icon(
            screen,
            self.player_character_id,
            (icon_x, icon_y),
            player_icon_state,
            flip_x=not player_icon_data["flipX"],
        )

        self._draw_judgement_popups(screen, now_tick)
        elapsed = now_tick - self.last_judgement_at
        judgement_lifetime = self.conductor.beat_length_ms + 200
        if (
            self.last_judgement in {"miss", "ghost miss"}
            and elapsed < judgement_lifetime
        ):
            color = {
                "miss": (255, 80, 80),
                "ghost miss": (255, 80, 80),
            }[self.last_judgement]
            alpha = (
                255
                if elapsed < self.conductor.beat_length_ms
                else round(255 * (judgement_lifetime - elapsed) / 200)
            )
            judgement = self.assets.font(40).render(
                self.last_judgement.upper(), True, color
            )
            judgement.set_alpha(alpha)
            screen.blit(
                judgement,
                judgement.get_rect(
                    center=(
                        round(screen_width * 0.474),
                        round(screen_height * 0.45 - 60),
                    )
                ),
            )

        combo_elapsed = now_tick - self.combo_popup_at
        combo_lifetime = self.conductor.beat_length_ms * 2 + 200
        if self.combo_popup_value is not None and combo_elapsed < combo_lifetime:
            alpha = (
                255
                if combo_elapsed < self.conductor.beat_length_ms * 2
                else round(255 * (combo_lifetime - combo_elapsed) / 200)
            )
            combo_value = self.combo_popup_value
            if combo_value >= 0:
                # Separated score digits, matching PopUpStuff.displayCombo().
                separated_score = []
                temp_combo = combo_value
                while temp_combo != 0:
                    separated_score.append(temp_combo % 10)
                    temp_combo = temp_combo // 10
                while len(separated_score) < 3:
                    separated_score.append(0)

                age = combo_elapsed / 1000.0
                for da_loop, digit in enumerate(separated_score, start=1):
                    asset_path = "default:ui/popup/{}/num{}".format(
                        "pixel" if self._pixel else "funkin", digit
                    )
                    source = self.assets.load_image(asset_path)
                    if source is None:
                        continue
                    factor = 4.2 if self._pixel else 0.45
                    asset = self.assets.scaled_image(
                        asset_path,
                        (
                            round(source.get_width() * factor),
                            round(source.get_height() * factor),
                        ),
                        smooth=not self._pixel,
                    )
                    if asset is None:
                        continue
                    velocity_x, velocity_y = self.combo_popup_velocities[
                        min(da_loop - 1, len(self.combo_popup_velocities) - 1)
                    ]
                    x = screen_width * 0.507 - 36 * da_loop - 65
                    y = screen_height * 0.44 - asset.get_height() / 2
                    x += velocity_x * age
                    y += velocity_y * age + 0.5 * 275.0 * age * age
                    rendered = asset.copy()
                    rendered.set_alpha(alpha)
                    screen.blit(rendered, (round(x), round(y)))

    def _save_song_score(self) -> None:
        """Persist the score on completion, mirroring Save.hx applySongRank."""
        try:
            from funkin.save.Save import Save

            save = Save.instance()
            song_id = self.song.song_id or ""
            difficulty = self.song.difficulty
            # Pico mixes keep their own scores, e.g. "hard-pico" (PlayState.hx).
            if self.variation not in ("default", "erect"):
                difficulty = "{}-{}".format(difficulty, self.variation)
            save_data = save.get_song_score(song_id, difficulty)
            new_score_data = {
                "score": self.total_score,
                "tallies": {
                    "totalNotes": self.tallies.total_notes,
                    "sick": self.tallies.sick,
                    "good": self.tallies.good,
                    "missed": self.tallies.missed,
                },
            }
            if save_data is None or save.is_song_high_score(
                song_id, difficulty, new_score_data
            ):
                save.set_song_score(song_id, difficulty, new_score_data)
        except (OSError, KeyError, TypeError):
            pass  # Score saving must never block gameplay.

    def _set_combo_popup(self, value: int, now_tick: int) -> None:
        self.combo_popup_value = value
        self.combo_popup_at = now_tick
        # Per-digit physics matching PopUpStuff.displayCombo().
        self.combo_popup_velocities = [
            (
                random.uniform(-5.0, 5.0),
                -random.randint(130, 150),
            )
            for _ in range(3)
        ]

    def _on_combo_break(self, broken_combo: int, now_tick: int) -> None:
        """GF reacts to dropped combos, mirroring BaseCharacter.playComboDropAnimation.

        The drop animation is selected from the character's `drop###` animations
        (GF: `drop70` -> her Crying pose) via the highest threshold at or below
        the broken combo, so a combo of 10 gives GF nothing but 70+ makes her cry.
        """
        if not self.girlfriend_character_id or broken_combo < 10:
            return
        drop_thresholds = sorted(
            count
            for animation in self._girlfriend_animation_names()
            if animation.startswith("drop")
            and animation[4:].isdigit()
            and (count := int(animation[4:])) <= broken_combo
        )
        if drop_thresholds:
            self._set_character_animation(
                "girlfriend",
                "drop{}".format(drop_thresholds[-1]),
                now_tick,
                int(self.conductor.beat_length_ms * 4),
                None,
            )
            return
        # Only play a fallback animation the character actually has; asking for a
        # missing one (GF has no "Crying") draws nothing and she vanishes.
        for animation_name in ("gf cry", "cry"):
            if self.assets._has_gameplay_animations(
                self.girlfriend_character_id, (animation_name,)
            ):
                self._set_character_animation(
                    "girlfriend",
                    animation_name,
                    now_tick,
                    int(self.conductor.beat_length_ms * 4),
                    None,
                )
                return

    def _girlfriend_animation_names(self) -> list[str]:
        definition = self.assets._load_character_definition(
            self.girlfriend_character_id
        )
        if not definition:
            return []
        return [
            animation["name"]
            for animation in definition.get("animations", [])
            if isinstance(animation.get("name"), str)
        ]

    def _active_girlfriend_animation(
        self, now_tick: int, current_position: float
    ) -> tuple[str, int]:
        """GF dance cycle, or an override (scared / PlayAnimation events)."""
        if self._speaker_shots and self.girlfriend_animation is None:
            shot = self._speaker_shot_at(current_position)
            if shot is not None:
                return shot
        if self.girlfriend_animation is not None:
            name, started_at, ends_at, _ = self.girlfriend_animation
            if now_tick < ends_at:
                beat_position = max(0.0, current_position) % max(
                    1.0, self.conductor.beat_length_ms
                )
                return name, int(beat_position * 24 / 1000)
            self.girlfriend_animation = None
        if str(self.girlfriend_character_id).endswith("-speaker"):
            frame = int(max(0.0, current_position) * 24 / 1000)
            count = self.assets.character_animation_frames(self.girlfriend_character_id, "idle")
            return "idle", frame % count if count else frame
        return self._gf_dance_animation(current_position)

    def _speaker_shot_at(self, position: float) -> tuple[str, int] | None:
        """Pico-speaker shoot1-4 animations from the 'picospeaker' chart notes."""
        times = self._speaker_shot_times
        i = bisect.bisect_right(times, position) - 1
        if i < 0 or position - times[i] > 1100:
            return None
        return self._speaker_shots[i][1], int((position - times[i]) * 24 / 1000)

    # ---- mod character scripts: camera shake while singing ------------------------------------
    def _script_camera_shake(self, position, now_tick: int, animations: dict):
        """Offset the camera for any character .hxc that shakes it while someone sings."""
        if self.phase in ("paused", "cutscene"):
            return position
        from funkin.modding.ModRules import camera_shake_rules
        girlfriend = getattr(self, "girlfriend_animation", None)
        if girlfriend is not None and now_tick < girlfriend[2]:
            animations["girlfriend"] = girlfriend[0]
        roles = {"bf": "player", "dad": "dad", "gf": "girlfriend"}
        for role in ("player", "dad", "girlfriend"):
            char_id = self._role_character_id(role)
            for target, intensity, seconds in camera_shake_rules(char_id) if char_id else ():
                if animations.get(roles[target], "").startswith("sing"):
                    self._script_shake = (intensity, now_tick + int(seconds * 1000))
        intensity, until = getattr(self, "_script_shake", (0.0, 0))
        if now_tick >= until:
            return position
        # flixel shakes by a fraction of the screen size; convert to world units
        scale = intensity / max(self._current_camera_zoom, 0.1)
        return (position[0] + random.uniform(-1.0, 1.0) * scale * SCREEN_WIDTH,
                position[1] + random.uniform(-1.0, 1.0) * scale * SCREEN_HEIGHT)

    # ---- mod character scripts: idleSuffix / shouldAlternate / danceEvery ---------------------
    def _role_character_id(self, role: str):
        return {"player": self.player_character_id, "dad": self.opponent_character_id,
                "girlfriend": self.girlfriend_character_id}.get(role)

    def _note_idle_rules(self, role: str, name: str, now_tick: int, duration_ms: float) -> None:
        """Apply what the character's .hxc does for this animation (case "preDance": idleSuffix = '-alt' ...)."""
        char_id = self._role_character_id(role)
        if not char_id or not hasattr(self, "_idle_state"):
            return
        from funkin.modding.ModRules import character_rules
        rules = character_rules(char_id)
        if name in rules["play"]:
            self._idle_state.setdefault(role, {}).update(rules["play"][name])
        if name in rules["finished"]:
            self._idle_pending.append((now_tick + duration_ms, role, rules["finished"][name]))

    def _process_idle_rules(self, now_tick: int) -> None:
        pending = getattr(self, "_idle_pending", None)
        if not pending:
            return
        for item in [p for p in pending if p[0] <= now_tick]:
            pending.remove(item)
            self._idle_state.setdefault(item[1], {}).update(item[2])

    def _scripted_idle(self, role: str, name: str, frame: int, current_position: float) -> tuple[str, int]:
        """The idle pose a mod character script asks for (idle-alt, danceLeft-alt / danceRight-alt, ...)."""
        state = getattr(self, "_idle_state", {}).get(role)
        char_id = self._role_character_id(role)
        if not state or not char_id:
            return name, frame
        suffix, alternate = state.get("suffix", ""), state.get("alternate")
        if not suffix and alternate is None and not state.get("dance_every"):
            return name, frame
        every = max(1.0, float(state.get("dance_every") or 1.0))
        beat_ms = max(1.0, self.conductor.beat_length_ms) * every
        step = int(max(0.0, current_position) // beat_ms)
        beat_frame = int((max(0.0, current_position) % beat_ms) * 24 / 1000)
        if alternate or (alternate is None and role == "girlfriend"):
            left, right = "danceLeft" + suffix, "danceRight" + suffix
            if self._has_animation(char_id, left) and self._has_animation(char_id, right):
                return (right if step % 2 == 0 else left), beat_frame
        if self._has_animation(char_id, name + suffix):
            return name + suffix, frame
        return name, frame

    def _gf_dance_animation(self, current_position: float, role: str = "girlfriend") -> tuple[str, int]:
        scripted = self._scripted_idle(role, "idle", 0, current_position)
        if scripted[0] != "idle":
            return scripted
        animation = (
            "danceRight"
            if self.conductor.current_beat % 2 == 0
            else "danceLeft"
        )
        beat_position = max(0.0, current_position) % max(
            1.0, self.conductor.beat_length_ms
        )
        return animation, int(beat_position * 24 / 1000)

    def _draw_overlay(
        self, screen: pygame.Surface, title: str, subtitle: str
    ) -> None:
        overlay = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT), pygame.SRCALPHA)
        overlay.fill((3, 5, 14, 190))
        screen.blit(overlay, (0, 0))
        title_surface = self.assets.font(72).render(
            title, True, (250, 250, 255)
        )
        subtitle_surface = self.assets.font(30).render(
            subtitle, True, (204, 211, 231)
        )
        screen.blit(
            title_surface,
            title_surface.get_rect(center=(SCREEN_WIDTH // 2, 315)),
        )
        screen.blit(
            subtitle_surface,
            subtitle_surface.get_rect(center=(SCREEN_WIDTH // 2, 382)),
        )

    @staticmethod
    def _quart_out(t: float) -> float:
        t = max(0.0, min(1.0, t))
        return 1.0 - (1.0 - t) ** 4

    def _pause_label_surface(self, label: str) -> pygame.Surface:
        """Menu entry text in AtlasFont.BOLD (preload:fonts/bold), cached."""
        cached = self._pause_label_cache.get(label)
        if cached is None:
            canvas = pygame.Surface((1400, 160), pygame.SRCALPHA)
            if self.assets.draw_atlas_text(canvas, "preload:fonts/bold", label, (0, 0)):
                bounds = canvas.get_bounding_rect()
                if bounds.width and bounds.height:
                    # Keep the glyphs' vertical offset; trim only right/bottom.
                    cached = canvas.subsurface(
                        pygame.Rect(0, 0, bounds.right, bounds.bottom)
                    ).copy()
            if cached is None:  # atlas missing: fall back to the vcr font
                cached = self.assets.font(44).render(label, True, (255, 255, 255))
            self._pause_label_cache[label] = cached
        return cached

    def _pause_entry_targets(self, count: int, height: int, width: int) -> list[tuple[float, float]]:
        """PauseSubState.changeSelection targetX/targetY (remap 0..1 -> 0..1.3)."""
        left = max(90, 0)  # gameNotchSize.x is 0 on a 16:9 window
        return [
            (
                (index - self.pause_selection) * 1.3 * 20 + left,
                (index - self.pause_selection) * 1.3 * 120 + height * 0.48,
            )
            for index in range(count)
        ]

    def _draw_pause_menu(
        self, screen: pygame.Surface, now_tick: int
    ) -> None:
        screen_width, screen_height = screen.get_size()
        opened = self.pause_menu_started_at
        elapsed_ms = 10 ** 9 if opened is None else max(0, now_tick - opened)

        # background alpha 0 -> 0.6, 0.8s quartOut
        overlay = pygame.Surface(screen.get_size(), pygame.SRCALPHA)
        overlay.fill((0, 0, 0, round(153 * self._quart_out(elapsed_ms / 800))))
        screen.blit(overlay, (0, 0))

        # Metadata: vcr.ttf 32, right-aligned to width-20. Each line fades in and
        # drifts down 5px over 1.8s quartOut, starting 0.1s apart.
        metadata = (
            self.song.metadata.song_name,
            "Artist: " + self.song.metadata.artist,
            "Difficulty: " + self.song.difficulty.replace("-", " ").title(),
            "{} Blue Balls".format(self.death_counter),
        )
        if self.practice_mode:
            metadata += ("PRACTICE MODE",)
        metadata_font = self.assets.font(32)
        # Artist <-> charter: hold 15s, fade out 0.75s, swap, fade in 0.75s.
        swaps, phase_ms = divmod(0 if opened is None else elapsed_ms, 16500)
        showing_charter = (swaps + (phase_ms >= 15750)) % 2 == 1
        artist_fade = 1.0
        if phase_ms >= 15750:
            artist_fade = self._quart_out((phase_ms - 15750) / 750)
        elif phase_ms >= 15000:
            artist_fade = 1.0 - self._quart_out((phase_ms - 15000) / 750)
        if showing_charter:
            charter = getattr(self.song.metadata, "charter", None) or "Unknown"
            metadata = (metadata[0], "Charter: " + charter) + metadata[2:]

        for index, value in enumerate(metadata):
            eased = self._quart_out((elapsed_ms - 100 * (index + 1)) / 1800)
            text = metadata_font.render(value, True, (255, 255, 255))
            text.set_alpha(round(255 * eased * (artist_fade if index == 1 else 1.0)))
            screen.blit(
                text,
                text.get_rect(topright=(screen_width - 20, 15 + index * 32 + 5 * eased)),
            )

        # Entries tween (x, y) over 0.33s quartOut whenever the selection changes
        # or the menu is regenerated (opened / mode switched / entry removed).
        entries = self._pause_menu_entries()
        self._pause_entry_rects = []
        targets = self._pause_entry_targets(len(entries), screen_height, screen_width)

        def current(anim: list[float]) -> tuple[float, float]:
            eased = self._quart_out((now_tick - anim[4]) / 330)
            return (
                anim[0] + (anim[2] - anim[0]) * eased,
                anim[1] + (anim[3] - anim[1]) * eased,
            )

        key = (self.pause_menu_mode, len(entries), opened)
        if key != self._pause_anim_key or len(self._pause_anim) != len(entries):
            # regenerateMenu: entries start at (0, 70*i + 30) and slide into place
            self._pause_anim = [
                [0.0, 70.0 * i + 30, tx, ty, float(now_tick)]
                for i, (tx, ty) in enumerate(targets)
            ]
            self._pause_anim_key = key
            self._pause_anim_selection = self.pause_selection
        elif self._pause_anim_selection != self.pause_selection:
            # changeSelection: cancel the old tween, restart from where it is now
            for anim, (tx, ty) in zip(self._pause_anim, targets):
                x, y = current(anim)
                anim[:] = [x, y, tx, ty, float(now_tick)]
            self._pause_anim_selection = self.pause_selection

        for index, (label, _) in enumerate(entries):
            x, y = current(self._pause_anim[index])
            text = self._pause_label_surface(label)
            # alpha is set instantly: 1.0 selected, 0.6 otherwise
            text.set_alpha(255 if index == self.pause_selection else 153)
            rect = text.get_rect(topleft=(round(x), round(y)))
            self._pause_entry_rects.append(rect.inflate(30, 20))
            screen.blit(text, rect)
            screen.blit(text, rect)

        if not self.mobile_layout:
            offset_font = self.assets.font(16)
            eased = self._quart_out((elapsed_ms - 600) / 1800)
            lines = (
                ("Global Offset: {}ms".format(int(self.global_offset)), 80),
                ("Hold SHIFT-UP/DOWN,", 56),
                ("to change the offset.", 38),
            )
            for value, from_bottom in lines:
                text = offset_font.render(value, True, (255, 255, 255))
                text.set_alpha(round(255 * eased))
                screen.blit(
                    text,
                    text.get_rect(topright=(screen_width - 10, screen_height - from_bottom + 5 * eased)),
                )

# Weekend 1 Blazin' (see Blazin.py)
from funkin.play.Blazin import install as _blazin_install

_blazin_install(PlayState)