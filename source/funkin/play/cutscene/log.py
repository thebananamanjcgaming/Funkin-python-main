"""Cutscene logging: printed to the console and appended to cutscene_debug.log (in the working folder)."""
import time

LOG_FILE = "cutscene_debug.log"
_ONCE: set = set()


def log(message: str) -> None:
    line = f"[cutscene] {time.strftime('%H:%M:%S')} {message}"
    try:
        print(line, flush=True)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:          # logging must never break a song
        pass


def log_once(message: str) -> None:
    if message not in _ONCE:
        _ONCE.add(message)
        log(message)


def check_animation(assets, character_id: str, name: str) -> None:
    """Report whether an animation can really be drawn: character JSON, atlas, frame label."""
    try:
        cid = assets._resolve_gameplay_character_id(character_id)
        definition = assets._load_character_definition(cid)
        if definition is None:
            log(f"  check {cid}/{name}: character JSON NOT LOADED")
            return
        anim = assets._find_character_animation(definition, name)
        if anim is None:
            names = [a.get("name") for a in definition.get("animations", [])]
            log(f"  check {cid}/{name}: animation MISSING. JSON has {names}")
            return
        kind = anim.get("renderType") or definition.get("renderType")
        path = anim.get("assetPath", definition.get("assetPath"))
        prefix = anim.get("prefix", "")
        if kind not in ("animateatlas", "multianimateatlas"):
            log(f"  check {cid}/{name}: found ({kind}, {path})")
            return
        loaded = assets._load_animate_asset(path)
        if loaded is None:
            log(f"  check {cid}/{name}: atlas FAILED TO LOAD: {path}")
            return
        tag = assets._find_animate_tag(loaded[0], prefix)
        state = f"ok, {tag.get('DU')} frames" if tag else "frame label MISSING from atlas"
        log(f"  check {cid}/{name}: atlas {path}, label {prefix!r}: {state}, {len(loaded[2])} sprites")
    except Exception as error:
        log(f"  check {character_id}/{name} raised {error!r}")
