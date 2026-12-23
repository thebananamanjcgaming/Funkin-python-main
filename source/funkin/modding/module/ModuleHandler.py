"""Port of funkin.modding.module.ModuleHandler: loads mod scripts and routes events to them."""
from __future__ import annotations

import importlib.util
import os
import traceback

from funkin.modding import PolymodErrorHandler
from funkin.modding.PolymodHandler import PolymodHandler
from funkin.modding.ScriptEvent import ScriptEvent
from funkin.modding.ScriptEventDispatcher import call_event as dispatch
from funkin.modding.module.Module import Module

_cache: dict[str, Module] = {}
_order: list[str] = []


def load_module_cache() -> None:
    """(Re)load every Module subclass found in mods/<id>/scripts/**/*.py."""
    clear_module_cache()
    for mod_dir in PolymodHandler.loaded_mod_dirs:
        scripts = os.path.join(mod_dir, "scripts")
        for dp, _dn, fns in os.walk(scripts):
            for fn in sorted(fns):
                if fn.endswith(".py") and not fn.startswith("_"):
                    _load_script(os.path.join(dp, fn))
    reorder_module_cache()
    print(f"[MODULEHANDLER] {len(_cache)} module(s): {list(_order)}")


def _load_script(path: str) -> None:
    mod_name = "fnf_mod_" + str(abs(hash(path)))
    try:
        spec = importlib.util.spec_from_file_location(mod_name, path)
        py = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(py)
        for obj in vars(py).values():
            if (isinstance(obj, type) and issubclass(obj, Module) and obj is not Module
                    and obj.__module__ == mod_name):
                inst = obj()
                if inst.module_id in _cache:
                    PolymodErrorHandler.warn("duplicate_module", f"{inst.module_id} replaced ({path})")
                _cache[inst.module_id] = inst
    except Exception:
        PolymodErrorHandler.on_error("script_error", f"{path}\n{traceback.format_exc()}")


def reorder_module_cache() -> None:
    _order[:] = sorted(_cache, key=lambda i: (_cache[i].priority, i))


def get_module(module_id: str) -> Module | None:
    return _cache.get(module_id)


def activate_module(module_id: str) -> None:
    if module_id in _cache:
        _cache[module_id].active = True


def deactivate_module(module_id: str) -> None:
    if module_id in _cache:
        _cache[module_id].active = False


def clear_module_cache() -> None:
    for m in list(_cache.values()):
        try:
            m.on_destroy(ScriptEvent("DESTROY"))
        except Exception:
            pass
    _cache.clear()
    _order.clear()


def call_event(event: ScriptEvent) -> ScriptEvent:
    """Send an event to every active module in priority order. Returns the event."""
    if not _order:
        return event
    for module_id in list(_order):
        module = _cache.get(module_id)
        if module is None or not module.active:
            continue
        try:
            dispatch(module, event)
        except Exception:
            PolymodErrorHandler.on_error("module_error", f"{module_id} on {event.type}\n{traceback.format_exc()}")
        if not event.should_propagate:
            break
    return event
