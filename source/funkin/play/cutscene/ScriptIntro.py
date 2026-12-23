"""Intro cutscenes read straight from a song script's onCountdownStart. Nothing here is specific to one mod.

A song script (.hxc) that takes over the countdown, plays character animations / voice lines on a clock and
calls startCountdown() when it is finished, e.g.

    override public function onCountdownStart(event) {
      event.cancel();
      PlayState.instance.camCutscene.fade(0xFF000000, 2.75, true, null, true);
      PlayState.instance.currentStage.getDad().playAnimation('still', true, true);
      cutieSfx = FunkinSound.load('sounds/gameplay/countdown/$lang/hi_cutie.ogg');
      cutsceneSeq = new Sequence([
        {time: 0.5,  callback: () -> { getDad().playAnimation("intro", true, false); }},
        {time: 1.09, callback: () -> { cutieSfx.play(); }},
        {time: 4,    callback: () -> { PlayState.instance.startCountdown(); }}]);
    }

becomes the config AnimCutscene plays: the opponent's animations and the sounds fire at those times and the
cutscene ends where startCountdown() is called. Sequence([...]) entries, new FlxTimer().start(t, ...) callbacks
and plain top-level statements are read, including the calls a mod makes for its own cameras and subtitles:

    PlayState.instance.tweenCameraToPosition(x, y, seconds, ease)    camera moves (opp / player focus points + offsets)
    PlayState.instance.tweenCameraZoom(zoom, seconds, true, ease)    zoom (stageZoom * n is relative to the stage)
    <camera>.fade(0xFF000000, seconds, fadeIn)                       fades to / from a colour
    <camera>.shake(amount, seconds)                                  shake
    PlayState.instance.subtitles.assignSubtitles(key, sound)         subtitle track that follows that sound

Music and HUD toggles are not replayed. A mod can still override all of this with data/cutscenes/<song>.json.
"""
from __future__ import annotations

import re

from funkin.play.cutscene.log import log
from funkin.play.cutscene.AtlasCutscene import _strip_comments, _close, _split_args, _methods, _num, _timers, _actions

FPS = 24.0
_CACHE: dict = {}
_ROLE = {"dad": "dad", "opponent": "dad", "boyfriend": "bf", "player": "bf", "girlfriend": "gf"}


def clear_cache() -> None:
    _CACHE.clear()


def script_intro(song_id, variation, index=None):
    """AnimCutscene config described by the song's script, or None. Cached per (song, variation)."""
    key = (song_id, variation or "")
    if index is None and key in _CACHE:
        return _CACHE[key]
    try:
        from funkin.modding.PolymodHandler import PolymodHandler
        cfg = _build(song_id, variation, index or PolymodHandler.asset_index())
    except Exception as error:                      # a script we misread must never crash a song
        log(f"script intro detection failed for {song_id}: {error!r}")
        cfg = None
    if index is None:
        _CACHE[key] = cfg
    return cfg


def _sound_name(arg: str):
    if "Paths.music" in arg:
        return None
    lit = re.search(r"['\"]([^'\"]+)['\"]", arg)
    if not lit:
        return None
    n = lit.group(1).replace("\\", "/").replace("${lang}", "$lang")
    n = re.sub(r"^(?:shared:|preload:)", "", n)
    n = re.sub(r"^(?:assets/)?(?:shared/)?sounds/", "", n)
    return re.sub(r"\.(?:ogg|mp3|wav)$", "", n)


def _blank(text: str, a: int, b: int) -> str:
    return text[:a] + " " * (b - a) + text[b:]


def _enclosing_block(text: str, pos: int):
    depth = 0
    for i in range(pos - 1, -1, -1):
        if text[i] == "}":
            depth += 1
        elif text[i] == "{":
            if depth == 0:
                return i, _close(text, i) + 1
            depth -= 1
    return None


def _build(song_id, variation, idx):
    info = idx.find_song_script(song_id, variation if variation not in ("", "default") else None)
    if info is None:
        log(f"detect ({variation!r}): {song_id}: no song script found")
        return None
    text = _strip_comments(info.text())
    span = _methods(text).get("onCountdownStart")
    if not span:
        log(f"detect ({variation!r}): {info.path}: has no onCountdownStart")
        return None
    body = text[span[0]:span[1]]
    if not re.search(r"\.cancel\(\s*\)", body) or "startCountdown" not in body:
        log(f"detect: {info.path} does not cancel and restart the countdown")
        return None

    roles = {}
    for m in re.finditer(r"\b(?:var\s+)?(\w+)\s*=\s*[\w.]*?\.?get(Dad|Boyfriend|Girlfriend|Player|Opponent)\(", body):
        roles[m.group(1)] = _ROLE[m.group(2).lower()]
    sounds = {}
    for m in re.finditer(r"\b(\w+)\s*=\s*FunkinSound\.load\(\s*(.+?)\s*(?:,\s*(?:true|false))?\s*\)\s*;", body):
        name = _sound_name(m.group(2))
        if name:
            sounds[m.group(1)] = name

    subs = {}                                          # assignSubtitles('subtitles/$lang/x', sound): sound variable -> key
    for m in re.finditer(r"assignSubtitles\(\s*([^,()]+?)\s*,\s*(\w+)\s*\)", body):
        lit = re.search(r"['\"]([^'\"]+)['\"]", m.group(1))
        if lit:
            subs[m.group(2)] = lit.group(1)
    arrays = {m.group(1): _split_args(m.group(2))     # var pos = [x, y] that tweenCameraToPosition(pos[0], pos[1], ..) reads
              for m in re.finditer(r"\b(?:var\s+)?(\w+)\s*=\s*\[([^\]\[]*(?:\[[^\]]*\][^\]\[]*)*)\]\s*;", body)}
    ctx = {"roles": roles, "sounds": {}, "subs": {}, "arrays": arrays, "sprite_var": None}

    # every Sequence([...]) array; only the one that ends in startCountdown() is the cutscene
    arrays = []
    for v in re.findall(r"new\s+Sequence\(\s*(\w+)\s*\)", body):
        for m in re.finditer(rf"\b{re.escape(v)}\s*=\s*\[", body):
            end = _close(body, m.end() - 1)
            arrays.append((m.start(), end + 1, body[m.end():end]))
    chosen = [a for a in arrays if "startCountdown" in a[2]]
    flat = body
    for a in arrays:
        if a not in chosen:                            # e.g. an easter-egg branch: drop its whole block
            blk = _enclosing_block(flat, a[0])
            flat = _blank(flat, *blk) if blk else _blank(flat, a[0], a[1])
    for a in chosen:
        flat = _blank(flat, a[0], a[1])

    events, ends = [], []                              # (seconds, kind, value)

    def read(chunk: str, t: float):
        for m in re.finditer(r"(?:\b(\w+)|get(Dad|Boyfriend|Girlfriend|Player|Opponent)\(\))\s*\.\s*playAnimation\(\s*['\"]([^'\"]+)['\"]", chunk):
            role = _ROLE.get(m.group(2).lower()) if m.group(2) else roles.get(m.group(1))
            if role in ("dad", "bf"):
                events.append((t, "dadAnim" if role == "dad" else "playerAnim", m.group(3)))
        for m in re.finditer(r"\b(\w+)\.play\(\s*\)", chunk):
            if m.group(1) in sounds:
                events.append((t, "sound", (sounds[m.group(1)], subs.get(m.group(1)))))
        for _pos, kind, p in _actions(chunk, ctx):       # the mod's own camera / fade / shake calls
            if kind == "zoom":
                events.append((t, "zoom", p))
            elif kind == "cam":
                events.append((t, "cam", p))
            elif kind == "shake":
                events.append((t, "shake", [p["amount"], p["dur"]]))
            elif kind == "fade":
                events.append((t, "fade", {"color": p["color"], "dur": p["dur"], "in": p["fade_in"]}))
        if re.search(r"\bstartCountdown\s*\(", chunk):
            ends.append(t)

    def walk(chunk: str, t0: float):
        timers = _timers(chunk)
        rest, last = [], 0
        for s, e, t, cb in timers:
            rest.append(chunk[last:s]); last = e
        rest.append(chunk[last:])
        read("".join(rest), t0)
        for s, e, t, cb in timers:
            walk(cb, t0 + t)

    walk(flat, 0.0)
    for _s, _e, inner in chosen:
        for entry in _split_args(inner):
            tm = re.search(r"\btime\s*:\s*([\d.]+)", entry)
            cb = re.search(r"callback\s*:\s*\(\s*\)\s*->\s*\{", entry)
            if tm and cb:
                walk(entry[cb.end() - 1:_close(entry, cb.end() - 1) + 1], float(tm.group(1)))

    dad = sorted((e for e in events if e[1] == "dadAnim"), key=lambda e: e[0])
    if not dad:
        log(f"detect: {info.path} has no opponent animation")
        return None
    initial = next((e for e in dad if e[0] == 0.0), dad[0])
    duration = min(ends) if ends else max(e[0] for e in events) + 2.0
    start_fade = next((e for e in events if e[1] == "fade" and e[0] == 0.0 and e[2]["in"]), None)
    out = []
    for t, kind, val in sorted(events, key=lambda e: e[0]):
        if (kind == "dadAnim" and t == 0.0 and val == initial[2]) or (start_fade is not None and (t, kind, val) == start_fade):
            continue                                   # the opening animation / fade-in are config, not events
        if kind == "sound":
            ev = {"frame": int(round(t * FPS)), "sound": val[0]}
            if val[1]:
                ev["subs"] = val[1]
            out.append(ev)
        else:
            out.append({"frame": int(round(t * FPS)), kind: val})

    cfg = {"animation": initial[2], "duration": duration, "fadeOut": 0, "fadeIn": 0, "holdAfter": 0,
           "events": out, "allowErect": True, "script": info.path}
    if start_fade is not None:
        c = start_fade[2]["color"]
        cfg["startFadeIn"] = start_fade[2]["dur"]
        cfg["fadeColor"] = [c >> 16 & 255, c >> 8 & 255, c & 255]
    cfg["storyOnly"] = bool(re.search(r"(?<![!\w])(?:\w+\.)*isStoryMode\b", body))
    log(f"detect: intro read from {info.path} (opening {initial[2]!r}, {duration:g}s, {len(out)} events)")
    return cfg
