"""Port of funkin.modding.module.Module: a script object that lives across states.

Subclass it in mods/<id>/scripts/*.py and override any on_* handler:

    from funkin.modding.module.Module import Module

    class MyModule(Module):
        def __init__(self):
            super().__init__("my-module", priority=500)

        def on_cutscene_start(self, event):
            if event.song_id == "guns":
                event.cancel_event()          # skip the Guns intro
"""
from __future__ import annotations


class Module:
    def __init__(self, module_id: str, priority: int = 1000, params: dict | None = None) -> None:
        self.module_id = module_id
        self._priority = priority
        self.active = True
        self.params = params or {}

    @property
    def priority(self) -> int:
        return self._priority

    @priority.setter
    def priority(self, value: int) -> None:
        self._priority = value
        from funkin.modding.module import ModuleHandler
        ModuleHandler.reorder_module_cache()

    def __repr__(self) -> str:
        return f"Module({self.module_id})"

    # Every handler is optional; the default does nothing.
    def on_script_event(self, event): pass
    def on_create(self, event): pass
    def on_destroy(self, event): pass
    def on_update(self, event): pass
    def on_pause(self, event): pass
    def on_resume(self, event): pass
    def on_song_start(self, event): pass
    def on_song_end(self, event): pass
    def on_game_over(self, event): pass
    def on_note_incoming(self, event): pass
    def on_note_hit(self, event): pass
    def on_note_miss(self, event): pass
    def on_note_hold_drop(self, event): pass
    def on_note_ghost_miss(self, event): pass
    def on_step_hit(self, event): pass
    def on_beat_hit(self, event): pass
    def on_song_event(self, event): pass
    def on_countdown_start(self, event): pass
    def on_countdown_step(self, event): pass
    def on_countdown_end(self, event): pass
    def on_song_loaded(self, event): pass
    def on_state_change_begin(self, event): pass
    def on_state_change_end(self, event): pass
    def on_focus_gained(self, event): pass
    def on_focus_lost(self, event): pass
    def on_song_retry(self, event): pass
    def on_state_create(self, event): pass
    def on_dialogue_start(self, event): pass
    def on_dialogue_line(self, event): pass
    def on_dialogue_end(self, event): pass
    def on_cutscene_start(self, event): pass
    def on_cutscene_end(self, event): pass
