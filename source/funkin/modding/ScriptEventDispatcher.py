"""Port of funkin.modding.events.ScriptEventDispatcher."""
from __future__ import annotations

from funkin.modding.ScriptEvent import ScriptEvent

# event type -> handler name on the target (snake_case version of the Haxe onXxx names)
HANDLERS = {
    "CREATE": "on_create", "STATE_CREATE": "on_state_create", "DESTROY": "on_destroy",
    "ADDED": "on_add", "UPDATE": "on_update", "PAUSE": "on_pause", "RESUME": "on_resume",
    "SONG_BEAT_HIT": "on_beat_hit", "SONG_STEP_HIT": "on_step_hit",
    "NOTE_INCOMING": "on_note_incoming", "NOTE_HIT": "on_note_hit", "NOTE_MISS": "on_note_miss",
    "NOTE_HOLD_DROP": "on_note_hold_drop", "NOTE_GHOST_MISS": "on_note_ghost_miss",
    "SONG_EVENT": "on_song_event", "SONG_START": "on_song_start", "SONG_END": "on_song_end",
    "COUNTDOWN_START": "on_countdown_start", "COUNTDOWN_STEP": "on_countdown_step",
    "COUNTDOWN_END": "on_countdown_end", "GAME_OVER": "on_game_over", "SONG_RETRY": "on_song_retry",
    "KEY_DOWN": "on_key_down", "KEY_UP": "on_key_up", "SONG_LOADED": "on_song_loaded",
    "STATE_CHANGE_BEGIN": "on_state_change_begin", "STATE_CHANGE_END": "on_state_change_end",
    "SUBSTATE_OPEN_BEGIN": "on_substate_open_begin", "SUBSTATE_OPEN_END": "on_substate_open_end",
    "SUBSTATE_CLOSE_BEGIN": "on_substate_close_begin", "SUBSTATE_CLOSE_END": "on_substate_close_end",
    "FOCUS_GAINED": "on_focus_gained", "FOCUS_LOST": "on_focus_lost",
    "CAPSULE_SELECTED": "on_capsule_selected", "DIFFICULTY_SWITCH": "on_difficulty_switch",
    "SONG_SELECTED": "on_song_selected", "FREEPLAY_INTRO": "on_freeplay_intro_done",
    "FREEPLAY_OUTRO": "on_freeplay_outro", "DIALOGUE_START": "on_dialogue_start",
    "DIALOGUE_LINE": "on_dialogue_line", "DIALOGUE_COMPLETE_LINE": "on_dialogue_complete_line",
    "DIALOGUE_SKIP": "on_dialogue_skip", "DIALOGUE_END": "on_dialogue_end",
    "CUTSCENE_START": "on_cutscene_start", "CUTSCENE_END": "on_cutscene_end",
}


def call_event(target, event: ScriptEvent) -> None:
    """Send the event to target.on_script_event, then to its specific handler if it has one."""
    if target is None or event is None:
        return
    target.on_script_event(event)
    name = HANDLERS.get(event.type)
    handler = getattr(target, name, None) if name else None
    if callable(handler):
        handler(event)


def call_event_on_all_targets(targets, event: ScriptEvent) -> None:
    for t in targets:
        call_event(t, event)
        if not event.should_propagate:
            break
