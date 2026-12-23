"""Story-mode cutscenes: week 6 dialogue + week 7 video cutscenes."""
from __future__ import annotations

import os

from funkin.play.cutscene.VideoCutscene import VideoCutscene, VIDEO_CUTSCENES, video_exists
from funkin.play.cutscene.SoundCutscene import SoundCutscene, SOUND_CUTSCENES
from funkin.play.cutscene.dialogue.Conversation import Conversation, CONVERSATIONS
from funkin.play.cutscene.ThornsIntro import ThornsIntro
from funkin.play.cutscene.AnimCutscene import AnimCutscene, load_timeline, intro_allowed, resolve_timeline, freeplay_intro
from funkin.play.cutscene.ScriptIntro import script_intro
from funkin.play.cutscene.log import log
from funkin.play.cutscene.dialogue.Conversation import mod_conversation_id
from funkin.play.cutscene.AtlasCutscene import AtlasCutscene, make_atlas_cutscene


# Intro videos that play ONLY in Story Mode with Boyfriend (never Freeplay, never a Pico mix).
STORY_ONLY_VIDEO = {"ugh", "guns"}
# Kept for old imports.
NO_PICO_CUTSCENE = STORY_ONLY_VIDEO


def _week7_intro(song_id, now_tick, video_override=None, **kw):
    """Ugh / Guns story intro: the video, or the voice-line sequence if the video can't play."""
    name = video_override or VIDEO_CUTSCENES.get((song_id, False))
    if name:
        video = VideoCutscene(name, now_tick, **kw)
        if not video.done:
            return video
        print(f"[cutscene] video '{name}' unavailable, falling back to the sound intro")
    sound = SoundCutscene(song_id, now_tick, **kw)
    return None if sound.done else sound


def make_cutscene(song_id, variation, now_tick, end=False, story_mode=False,
                  video_override=None, **kw):
    """Return a Conversation / VideoCutscene / SoundCutscene for this song, or None.

    Ugh and Guns: their intro plays only when story_mode is True and this is NOT a Pico mix.
    Pico mixes: their own dialogue / video cutscenes (e.g. Stress), never a BF one borrowed.
    video_override lets a mod (ScriptEventType.CUTSCENE_START) swap the video name.
    """
    is_pico = variation == "pico"
    key = (song_id, is_pico)
    if story_mode and not video_override:
        # Mod zips: a video in the mod's videos folder that belongs to this song plays automatically.
        from funkin.modding.PolymodHandler import PolymodHandler
        mod_path = PolymodHandler.find_story_video(song_id, is_pico, end)
        if mod_path:
            v = VideoCutscene(os.path.splitext(os.path.basename(mod_path))[0], now_tick, path=mod_path, **kw)
            if not v.done:
                return v
    if end:
        v = VIDEO_CUTSCENES.get(key + ("end",)) if is_pico else None
        return VideoCutscene(v, now_tick, **kw) if v else None
    if song_id in STORY_ONLY_VIDEO:
        if is_pico or not story_mode:
            return None
        return _week7_intro(song_id, now_tick, video_override, **kw)
    if (song_id, False) not in CONVERSATIONS:
        # Mod songs: dialogue and/or an animated intro, found from the mod's own data
        # (data/dialogue/conversations/<id>.json, data/cutscenes/<id>.json). No per-mod code.
        conv_id = mod_conversation_id(song_id, variation)
        timeline = load_timeline(song_id)
        if timeline is None and not end:                # an animated intro described by the song script
            timeline = script_intro(song_id, variation)
        play_state = kw.get("play_state")
        if not end and play_state is not None:  # a script-described texture-atlas intro
            atlas_intro = make_atlas_cutscene(song_id, variation, now_tick, end=False, story_mode=story_mode, **kw)
            if atlas_intro is not None:
                log("make_cutscene: using an atlas cutscene")
                return atlas_intro
        log(f"make_cutscene: dialogue={conv_id!r} intro timeline={'yes' if timeline is not None else 'no'}")
        if conv_id or timeline is not None:
            if end:
                return None
            if play_state is not None and intro_allowed(timeline, play_state, variation, is_pico):
                return AnimCutscene(song_id, conv_id, is_pico, now_tick, resolve_timeline(timeline, variation), **kw)
            return Conversation(conv_id, now_tick, **kw) if conv_id else None
    log(f"make_cutscene: using built-in rules for {song_id!r}")
    conv = CONVERSATIONS.get(key) or CONVERSATIONS.get((song_id, False))
    if conv:
        if conv == "thorns" and not is_pico:
            return ThornsIntro(now_tick, **kw)  # Senpai's explosion, then the dialogue
        return Conversation(conv, now_tick, **kw)
    if not is_pico:
        return None
    v = video_override or VIDEO_CUTSCENES.get(key)  # exact Pico entry only, no BF fallback
    return VideoCutscene(v, now_tick, **kw) if v else None
