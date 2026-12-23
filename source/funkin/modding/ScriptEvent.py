"""Port of funkin.modding.events.ScriptEvent (base class + the payload events the engine fires)."""
from __future__ import annotations


class ScriptEvent:
    def __init__(self, type: str, cancelable: bool = False, **data) -> None:
        self.type = type
        self.cancelable = cancelable
        self.should_propagate = True
        self.event_canceled = False
        self.__dict__.update(data)  # payload fields, e.g. event.song_id

    def cancel_event(self) -> None:
        if self.cancelable:
            self.event_canceled = True

    def stop_propagation(self) -> None:
        self.should_propagate = False

    def __repr__(self) -> str:
        return f"ScriptEvent({self.type}, canceled={self.event_canceled})"


class UpdateScriptEvent(ScriptEvent):
    def __init__(self, elapsed: float) -> None:
        super().__init__("UPDATE", False, elapsed=elapsed)


class SongTimeScriptEvent(ScriptEvent):
    def __init__(self, type: str, beat: int, step: int) -> None:
        super().__init__(type, True, beat=beat, step=step)


class CountdownScriptEvent(ScriptEvent):
    def __init__(self, type: str, step: int = 0, cancelable: bool = True) -> None:
        super().__init__(type, cancelable, step=step)


class CutsceneScriptEvent(ScriptEvent):
    """CUTSCENE_START / CUTSCENE_END. kind is "video", "sound", "dialogue" or None (undecided)."""

    def __init__(self, type: str, song_id: str, variation: str, story_mode: bool,
                 kind: str | None = None, name: str | None = None) -> None:
        super().__init__(type, type == "CUTSCENE_START", song_id=song_id, variation=variation,
                         story_mode=story_mode, kind=kind, name=name, video_override=None)


class StateChangeScriptEvent(ScriptEvent):
    def __init__(self, type: str, target_state=None) -> None:
        super().__init__(type, type == "STATE_CHANGE_BEGIN", target_state=target_state)
