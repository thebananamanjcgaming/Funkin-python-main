"""Texture-atlas cutscenes, found from the mod's own files. Nothing here is specific to one mod.

A song script (.hxc) that makes a scripted atlas sprite inside onSongEnd / onCountdownStart / onSongStart, e.g.

    qtCutscene = new QtTransformSongOutro();              // an Animate atlas sprite
    qtCutscene.setPosition(dad.x - 45, dad.y - 269);
    qtCutscene.doAnim();                                  // or playAnimation("label")
    new FlxTimer().start(1, _ -> cutsceneSfx.play());
    new FlxTimer().start(2.26, _ -> FlxTween.tween(getNamedProp("blackScreen"), {alpha: 1}, 1.1));
    new FlxTimer().start(17.5, _ -> playState.endSong(true));

becomes a cutscene: the atlas (any Animate Animation/spritemap pair found by AssetScanner, wherever it
lives and whatever it is named) plays at that position while the timers' sounds, camera moves / zooms,
shakes, fades, prop alpha tweens and the ending are replayed on the same clock.

Which atlas: data/cutscenes/<song>.json {"atlas": "path", "label": "...", "offset": [dx, dy], "role": "dad"}
if given, otherwise the atlas the sprite's class names, then one the song / stage scripts name, then the
best name match among the mod's atlases. Esc / Enter / Space skips.
"""
from __future__ import annotations

import random
import re

import pygame

from funkin.play.cutscene.dialogue.Conversation import load_sound

ENGINE_CLASSES = {"FlxTimer", "FlxText", "Conductor", "Sequence", "FlxSprite", "FlxTween", "FlxPoint",
                  "FlxTypedGroup", "FlxGroup", "FlxBackdrop", "FunkinSound", "Array", "Map", "StringMap"}
ROLE_OF = {"dad": "dad", "opponent": "dad", "getdad": "dad", "getopponent": "dad", "opp": "dad",
           "bf": "bf", "boyfriend": "bf", "player": "bf", "getboyfriend": "bf", "getplayer": "bf",
           "gf": "gf", "girlfriend": "gf", "getgirlfriend": "gf"}
HOOK_OUTRO = ("onSongEnd",)
HOOK_INTRO = ("onCountdownStart", "onSongStart")
HOOKS = set(HOOK_OUTRO + HOOK_INTRO + ("onCreate", "onUpdate", "onBeatHit", "onStepHit", "onDestroy", "onPause",
                                       "onResume", "onSongRetry", "onSongLoad", "new"))
_SPEC_CACHE: dict = {}


# --------------------------------------------------------------------------------------------
# tiny Haxe text helpers
# --------------------------------------------------------------------------------------------
def _strip_comments(text: str) -> str:
    out, i, q = [], 0, None
    while i < len(text):
        c = text[i]
        if q:
            out.append(c)
            if c == "\\" and i + 1 < len(text):
                out.append(text[i + 1]); i += 2; continue
            if c == q:
                q = None
        elif c in "'\"":
            q = c; out.append(c)
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = len(text) if j < 0 else j; continue
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = len(text) if j < 0 else j + 2; continue
        else:
            out.append(c)
        i += 1
    return "".join(out)


def _close(text: str, i: int) -> int:
    """Index of the bracket that closes the one at text[i]."""
    close = {"(": ")", "{": "}", "[": "]"}[text[i]]
    depth, q, j = 0, None, i
    while j < len(text):
        c = text[j]
        if q:
            if c == "\\":
                j += 2; continue
            if c == q:
                q = None
        elif c in "'\"":
            q = c
        elif c == text[i]:
            depth += 1
        elif c == close:
            depth -= 1
            if depth == 0:
                return j
        j += 1
    return len(text) - 1


def _split_args(s: str) -> list[str]:
    out, depth, q, cur = [], 0, None, []
    for c in s:
        if q:
            cur.append(c)
            if c == q:
                q = None
        elif c in "'\"":
            q = c; cur.append(c)
        elif c in "([{":
            depth += 1; cur.append(c)
        elif c in ")]}":
            depth -= 1; cur.append(c)
        elif c == "," and depth == 0:
            out.append("".join(cur).strip()); cur = []
        else:
            cur.append(c)
    if "".join(cur).strip():
        out.append("".join(cur).strip())
    return out


def _methods(text: str) -> dict:
    found = {}
    for m in re.finditer(r"\bfunction\s+(\w+)\s*\(", text):
        end = _close(text, m.end() - 1)
        brace = text.find("{", end)
        if brace < 0 or ";" in text[end:brace]:
            continue
        found.setdefault(m.group(1), (brace + 1, _close(text, brace)))
    return found


def _num(expr: str, names: dict | None = None):
    """Evaluate a number-only expression (+ - * / and a few named values); None if it is anything else."""
    e = expr.strip()
    for name, value in (names or {}).items():
        e = re.sub(rf"(?:\w+\.)*{name}\b", repr(float(value)), e)
    if re.fullmatch(r"[\d.\s+\-*/()eE]+", e) and e:
        try:
            return float(eval(e, {"__builtins__": {}}))
        except (SyntaxError, ZeroDivisionError, ValueError):
            return None
    return None


# --------------------------------------------------------------------------------------------
# spec extraction (script text -> timeline)
# --------------------------------------------------------------------------------------------
def _timers(text: str):
    """[(start, end, seconds, callback text)] of every `new FlxTimer().start(t, cb)` in text."""
    out = []
    for m in re.finditer(r"FlxTimer\(\)\s*\.start\(", text):
        end = _close(text, m.end() - 1)
        args = _split_args(text[m.end():end])
        t = _num(args[0]) if args else None
        if t is not None and len(args) > 1:
            out.append((m.start(), end + 1, t, ",".join(args[1:])))
    return out


def _actions(text: str, ctx: dict) -> list:
    """Ordered (pos, kind, params) for the cutscene calls in text."""
    acts = []
    for var, snd in ctx["sounds"].items():
        for m in re.finditer(rf"\b{re.escape(var)}\.play\(\s*\)", text):
            acts.append((m.start(), "sound", {"name": snd, "subs": ctx.get("subs", {}).get(var)}))
    for m in re.finditer(r"tweenCameraZoom\(", text):
        a = _split_args(text[m.end():_close(text, m.end() - 1)])
        z = _num(a[0], {"stageZoom": 1.0}) if a else None
        if z is not None and len(a) > 1:
            rel = "stageZoom" in a[0]
            acts.append((m.start(), "zoom", {"zoom": z, "relative": rel, "dur": _num(a[1]) or 0.0,
                                             "ease": a[3] if len(a) > 3 else ""}))
    for m in re.finditer(r"tweenCameraToPosition\(", text):
        a = _split_args(text[m.end():_close(text, m.end() - 1)])
        if len(a) >= 3:
            acts.append((m.start(), "cam", {"x": _target(a[0], "x", ctx), "y": _target(a[1], "y", ctx),
                                            "dur": _num(a[2]) or 0.0, "ease": a[3] if len(a) > 3 else ""}))
    for m in re.finditer(r"\.shake\(\s*([\d.]+)\s*,\s*([\d.]+)", text):
        acts.append((m.start(), "shake", {"amount": float(m.group(1)), "dur": float(m.group(2))}))
    fades = []                                           # (call start, call end, seconds): callbacks wait for it
    for m in re.finditer(r"\.fade\(\s*(0x[0-9A-Fa-f]{6,8})\s*,\s*([\d.]+)\s*(?:,\s*(true|false))?", text):
        acts.append((m.start(), "fade", {"color": int(m.group(1), 16) & 0xFFFFFF, "dur": float(m.group(2)),
                                         "fade_in": m.group(3) == "true"}))
        fades.append((m.start(), _close(text, text.index("(", m.start())), float(m.group(2))))
    for m in re.finditer(r"FlxTween\.tween\(", text):
        a = _split_args(text[m.end():_close(text, m.end() - 1)])
        prop = re.search(r"getNamedProp\(\s*['\"](\w+)['\"]", a[0]) if a else None
        al = re.search(r"alpha\s*:\s*([\d.]+)", a[1]) if len(a) > 1 else None
        if prop and al:
            ease = re.search(r"FlxEase\.(\w+)", ",".join(a[3:])) if len(a) > 3 else None
            acts.append((m.start(), "alpha", {"prop": prop.group(1), "to": float(al.group(1)),
                                              "dur": _num(a[2]) or 0.0, "ease": ease.group(1) if ease else "linear"}))
    for m in re.finditer(r"\bendSong\(|\bstartCountdown\(", text):
        acts.append((m.start(), "end", {}))
    if ctx.get("sprite_var"):
        for m in re.finditer(rf"\b{re.escape(ctx['sprite_var'])}\.destroy\(\s*\)", text):
            wait = next((d for a, b, d in fades if a < m.start() < b), 0.0)
            acts.append((m.start(), "hide", {"delay": wait}))
    return sorted(acts, key=lambda a: a[0])


def _target(expr: str, axis: str, ctx: dict):
    """Camera target: ('role', offset) / ('abs', n) / None (= leave that axis alone)."""
    e = expr.replace(" ", "")
    arr = re.fullmatch(r"(\w+)\[(\d)\]", e)                 # var opponentPos = [dad focus x, follow point y]
    if arr and arr.group(1) in ctx.get("arrays", {}):
        items = ctx["arrays"][arr.group(1)]
        i = int(arr.group(2))
        return _target(items[i], axis, {**ctx, "arrays": {}}) if i < len(items) else None
    off = 0.0
    m = re.search(r"([+-][\d.]+)$", e)
    if m:
        off, e = float(m.group(1)), e[:m.start()]
    n = _num(e)
    if n is not None:
        return ("abs", n + off)
    low = e.lower()
    for var, role in ctx["roles"].items():
        if var.lower() in low:
            return ("role", role, off)
    for token, role in ROLE_OF.items():
        if token in low and "followpoint" not in low:
            return ("role", role, off)
    return None


def _words(s: str) -> set:
    return {w.lower() for w in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+", s.replace("_", " ").replace("-", " ").replace("/", " "))}


def _resolve_atlas(index, cls, song_info, forced=None):
    from funkin.modding.PolymodHandler import PolymodHandler
    if forced:
        return PolymodHandler.asset_index().find_animate(forced)
    refs = []
    cls_script = index.class_script(cls) if cls else None
    if cls_script is not None:
        refs += cls_script.atlas_refs                                      # the sprite class names its atlas
    refs += song_info.atlas_refs                                           # the song script names it
    for st in index.scripts_of("stage"):                                   # a stage of the same mod ships it
        if st.mod_dir == song_info.mod_dir:
            refs += [r for r in st.atlas_refs if "cutscene" in r.lower() or _words(r) & _words(cls or "")]
    for r in refs:
        hit = index.find_animate(r, strict=False)
        if hit is not None:
            return hit
    best, score = None, 0
    want = _words(cls or "") | {"cutscene"}
    for atlas in index.animate.values():
        if atlas.mod_dir != song_info.mod_dir:
            continue
        s = len(_words(atlas.key) & want) + (2 if "cutscene" in atlas.key.lower() else 0)
        if s > score:
            best, score = atlas, s
    return best


def build_spec(song_id: str, variation: str | None, index=None):
    """The atlas cutscene a song's script describes, or None. Cached per (song, variation)."""
    key = (song_id, variation or "")
    if key in _SPEC_CACHE and index is None:
        return _SPEC_CACHE[key]
    from funkin.modding.PolymodHandler import PolymodHandler
    idx = index or PolymodHandler.asset_index()
    spec = _build(song_id, variation, idx)
    if index is None:
        _SPEC_CACHE[key] = spec
    return spec


def clear_cache() -> None:
    _SPEC_CACHE.clear()


def _build(song_id, variation, idx):
    info = idx.find_song_script(song_id, variation if variation not in ("pico", "default") else None)
    if info is None:
        return None
    text = _strip_comments(info.text())
    methods = _methods(text)
    body = {n: text[a:b] for n, (a, b) in methods.items()}
    calls = lambda n: {m for m, b in body.items() if m != n and re.search(rf"\b{re.escape(n)}\s*\(", b)}

    forced = {}
    try:
        from funkin.play.cutscene.AnimCutscene import load_timeline
        forced = load_timeline(song_id) or {}
    except Exception:
        pass

    # 1. the atlas sprite the script makes
    creator = None
    for m in re.finditer(r"(?:\b(\w+)\s*=\s*)?new\s+(\w+)\s*\(", text):
        var, cls = m.group(1), m.group(2)
        if cls in ENGINE_CLASSES or not var:
            continue
        owner = next((n for n, (a, b) in methods.items() if a <= m.start() < b and n not in HOOKS), None) \
            or next((n for n, (a, b) in methods.items() if a <= m.start() < b), None)
        used = re.search(rf"\b{re.escape(var)}\.(?:doAnim|playAnimation|play|setPosition)\(", text) \
            and re.search(rf"\badd\(\s*{re.escape(var)}\s*\)", text)
        cls_script = idx.class_script(cls)
        is_atlas = used or (cls_script is not None and "sprite" in cls_script.kinds and cls_script.atlas_refs
                            and re.search(rf"\b{re.escape(var)}\.(?:doAnim|playAnimation)\(", text))
        if is_atlas and owner:
            creator = (var, cls, owner)
            break
    if creator is None:
        return None
    var, cls, owner = creator

    # 2. intro or outro: which hook reaches the method that makes the sprite
    seen, frontier = {owner}, [owner]
    while frontier:
        for c in calls(frontier.pop()):
            if c not in seen:
                seen.add(c); frontier.append(c)
    mode = "outro" if any(h in seen for h in HOOK_OUTRO) else "intro" if any(h in seen for h in HOOK_INTRO) else None
    if mode is None:
        return None
    hook = next(h for h in (HOOK_OUTRO if mode == "outro" else HOOK_INTRO) if h in seen)
    roots = {m for m in seen if m not in HOOKS and hook in calls(m)} or {owner}
    cut, frontier = set(roots) | {owner}, list(roots | {owner})
    while frontier:                                                     # everything the cutscene calls
        b = body.get(frontier.pop(), "")
        for n in body:
            if n not in cut and n not in HOOKS and re.search(rf"\b{re.escape(n)}\s*\(", b):
                cut.add(n); frontier.append(n)

    atlas = _resolve_atlas(idx, cls, info, forced.get("atlas"))
    if atlas is None:
        return None

    roles = {}
    for m in re.finditer(r"\b(?:var\s+)?(\w+)\s*=\s*[\w.]*?\.?get(Dad|Boyfriend|Girlfriend|Player|Opponent)\(", text):
        roles[m.group(1)] = ROLE_OF[("get" + m.group(2)).lower()]
    sounds = {}
    for m in re.finditer(r"\b(\w+)\s*=\s*FunkinSound\.load\(\s*(.+?)\s*(?:,\s*(?:true|false))?\s*\)\s*;", text):
        lit = re.search(r"['\"]([^'\"]+)['\"]", m.group(2))
        if lit:
            sounds[m.group(1)] = lit.group(1)
    subs = {}  # assignSubtitles('subtitles/$lang/hi-cutie', cutieSfx): sound variable -> subtitle key
    for m in re.finditer(r"assignSubtitles\(\s*([^,()]+?)\s*,\s*(\w+)\s*\)", text):
        lit = re.search(r"['\"]([^'\"]+)['\"]", m.group(1))
        if lit:
            subs[m.group(2)] = lit.group(1)
    arrays = {m.group(1): _split_args(m.group(2))
              for m in re.finditer(r"\b(?:var\s+)?(\w+)\s*=\s*\[([^\]\[]*(?:\[[^\]]*\][^\]\[]*)*)\]\s*;", text)}
    ctx = {"roles": roles, "sounds": sounds, "subs": subs, "sprite_var": var, "arrays": arrays}

    # 3. position / hidden roles / animation label
    joined = "\n".join(body[n] for n in cut if n in body)
    role, offset = forced.get("role", "dad"), forced.get("offset")
    pos = re.search(rf"\b{re.escape(var)}\.setPosition\(([^;]*?)\)\s*;", joined)
    if pos and offset is None:
        a = _split_args(pos.group(1))
        parts = []
        for e, axis in zip(a[:2], "xy"):
            t = _target(e, axis, ctx)
            parts.append(t[2] if t and t[0] == "role" else t[1] if t else 0.0)
            if t and t[0] == "role":
                role = t[1]
        offset = parts
    offset = offset or [0.0, 0.0]
    hide = {ROLE_OF.get(v.lower(), roles.get(v)) for v in re.findall(r"\b(\w+)\.visible\s*=\s*false", joined)}
    hide |= {ROLE_OF[("get" + g).lower()] for g in re.findall(r"get(Dad|Boyfriend|Girlfriend)\(\)\.visible\s*=\s*false", joined)}
    hide = {h for h in hide if h in ("dad", "bf", "gf")}
    label = forced.get("label")
    lm = re.search(rf"\b{re.escape(var)}\.playAnimation\(\s*['\"]([^'\"]+)['\"]", joined)
    label = label or (lm.group(1) if lm else None)
    zm = re.search(rf"\b{re.escape(var)}\.zIndex\s*=\s*(\d+)", joined)

    # 4. the timeline: top-level statements run at 0, each FlxTimer shifts what is inside it
    events = []

    def walk(chunk: str, t0: float):
        timers = _timers(chunk)
        flat, last = [], 0
        for s, e, t, cb in timers:
            flat.append(chunk[last:s]); last = e
        flat.append(chunk[last:])
        for pos_, kind, params in _actions("".join(flat), ctx):
            events.append((t0 + params.get("delay", 0.0), pos_, kind, params))
        for s, e, t, cb in timers:
            walk(cb, t0 + t)

    for name in sorted(cut, key=lambda n: methods[n][0]):
        walk(body[name], 0.0)
    events.sort(key=lambda ev: (ev[0], ev[1]))
    gate = body.get(hook, "")
    return {
        "song": song_id, "mode": mode, "atlas": atlas.key, "label": label, "role": role, "offset": offset,
        "hide": hide or ({role} if role in ("dad", "bf", "gf") else set()), "z": float(zm.group(1)) if zm else 400.0,
        "events": [(t, k, p) for t, _p, k, p in events],
        "story_only": bool(re.search(r"isStoryMode", gate)),
        "skip_pico": bool(re.search(r"['\"]pico['\"]", gate)),
        "script": info.path,
    }


# --------------------------------------------------------------------------------------------
# playback
# --------------------------------------------------------------------------------------------
def _ease(name: str, t: float) -> float:
    t = max(0.0, min(1.0, t))
    n = (name or "").split(".")[-1]
    if n == "linear":
        return t
    if n.startswith("expoOut"):
        return 1.0 if t >= 1 else 1 - 2 ** (-10 * t)
    if n.startswith("smoothStep"):
        return t * t * (3 - 2 * t)
    if n.endswith("Out"):
        return 1 - (1 - t) ** 2
    return 2 * t * t if t < 0.5 else 1 - (-2 * t + 2) ** 2 / 2          # quadInOut and anything else


def make_atlas_cutscene(song_id, variation, now, end=False, story_mode=False, play_state=None,
                        audio_manager=None, **_):
    """AtlasCutscene for this song (outro when end=True, else intro), or None."""
    if play_state is None:
        return None
    try:
        spec = build_spec(song_id, None if variation == "pico" else variation)
    except Exception as error:                                           # a script we misread must never crash a song
        print(f"[cutscene] atlas cutscene detection failed for {song_id}: {error!r}")
        return None
    if spec is None or (spec["mode"] == "outro") != bool(end):
        return None
    if spec["mode"] == "outro" and (spec["story_only"] and not story_mode or spec["skip_pico"] and variation == "pico"):
        return None
    return AtlasCutscene(spec, now, play_state, audio_manager=audio_manager)


class AtlasCutscene:
    overlay = True
    PROP = "atlasCutsceneSprite"

    def __init__(self, spec, now, play_state, audio_manager=None, **_):
        from funkin.modding.PolymodHandler import PolymodHandler
        self.spec, self.ps, self.t0 = spec, play_state, now
        self.name = f"{spec['song']}-{spec['mode']}"
        self.end_song = self.make_results = spec["mode"] == "outro"
        self.camera_focus, self.finished, self._fired = None, False, 0
        self._rng = random.Random()
        self._tweens, self._fade, self._shake, self._sounds, self._touched = [], None, None, [], {}
        atlas = PolymodHandler.asset_index().find_animate(spec["atlas"])
        fps = atlas.fps if atlas else 24.0
        duration = atlas.duration_ms(spec["label"]) / 1000.0 if atlas else 5.0
        ends = [t for t, k, _ in spec["events"] if k == "end"]
        self.length = min(ends) if ends else duration + 0.25
        a = self.ps.assets
        self.stage = self.ps.stage_id
        x, y = self._character_topleft(spec["role"])
        self.pos = (x + spec["offset"][0], y + spec["offset"][1])
        a.add_script_prop(self.stage, {
            "name": self.PROP, "assetPath": spec["atlas"], "animType": "animateatlas", "scriptOnly": True,
            "timelineOrigin": True, "zIndex": spec["z"], "position": list(self.pos),
            "animations": [{"name": "cutscene", "prefix": spec["label"] or "@timeline", "frameRate": fps,
                            "looped": False, "offsets": [0, 0]}],
            "startingAnimation": "cutscene"})
        a.hidden_roles = set(spec["hide"])
        self._place(0.0)

    # ---- helpers ---------------------------------------------------------
    @property
    def done(self):
        return self.finished

    def _character_topleft(self, role):
        """Flixel x/y of a stage character: its stage position minus (half width, full height)."""
        a, ps = self.ps.assets, self.ps
        stage = a._load_stage_data(self.stage) or {}
        data = (stage.get("characters") or {}).get({"dad": "dad", "bf": "bf", "gf": "gf"}.get(role, "dad")) or {}
        px, py = data.get("position", [0.0, 0.0])
        cid = {"dad": ps.opponent_character_id, "bf": ps.player_character_id, "gf": ps.girlfriend_character_id}.get(role)
        w = h = 0.0
        try:
            definition = a._load_character_definition(cid)
            if definition:
                w, h = a._character_idle_size(cid, definition)
        except Exception:
            pass
        return float(px) - w / 2.0, float(py) - h

    def _focus(self, role):
        try:
            return self.ps._cutscene_focus("bf" if role == "bf" else "dad")
        except Exception:
            return self.ps._camera_position

    def _place(self, t, visible=True):
        self.ps.assets.prop_state[self.PROP] = {"visible": visible, "x": self.pos[0], "y": self.pos[1],
                                                "anim": "cutscene", "anim_time": t * 1000.0, "zIndex": self.spec["z"]}

    def _prop_alpha(self, name):
        state = self.ps.assets.prop_state.get(name, {})
        if "alpha" in state:
            return float(state["alpha"])
        prop = next((p for p in self.ps.assets._stage_props.get(self.stage, ()) if p.get("name") == name), {})
        return float(prop.get("alpha", 1.0))

    def _start_subtitles(self, key, t):
        """assignSubtitles(key, sound): the track runs on the clock of the sound that just started."""
        from funkin.play import Subtitles
        if not Subtitles.enabled():
            return
        track = Subtitles.SubtitleTrack.for_key_any_lang(self.ps.assets.asset_root, key)
        if track:
            self.ps.start_sound_subtitles(track, self.t0 + int(t * 1000))

    def _fire(self, kind, p, t):
        ps = self.ps
        if kind == "sound":
            names = [p["name"]] + [re.sub(r"\$\{?lang\}?", lang, p["name"]) for lang in ("english", "en")]
            for n in names:
                n = re.sub(r"^sounds/", "", n)
                n = re.sub(r"\.(ogg|mp3|wav)$", "", n)
                snd = load_sound(n)
                if snd is not None:
                    snd.play(); self._sounds.append(snd)
                    if p.get("subs"):
                        self._start_subtitles(p["subs"], t)
                    break
        elif kind == "zoom":
            z = p["zoom"] * (ps._stage_camera_zoom if p["relative"] else 1.0)
            self._tweens.append({"k": "zoom", "t": t, "d": p["dur"], "a": ps._current_camera_zoom, "b": z, "e": p["ease"]})
        elif kind == "cam":
            cur = self.camera_focus or ps._camera_position
            goal = list(cur)
            for i, axis in enumerate(("x", "y")):
                tg = p[axis]
                if tg is None:
                    continue
                goal[i] = tg[1] if tg[0] == "abs" else self._focus(tg[1])[i] + tg[2]
            self._tweens.append({"k": "cam", "t": t, "d": p["dur"], "a": tuple(cur), "b": tuple(goal), "e": p["ease"]})
        elif kind == "shake":
            self._shake = (p["amount"], t + p["dur"])
        elif kind == "fade":
            self._fade = {"color": p["color"], "t": t, "d": max(p["dur"], 0.0001), "in": p["fade_in"]}
        elif kind == "alpha":
            self._touched.setdefault(p["prop"], self._prop_alpha(p["prop"]))
            self._tweens.append({"k": "alpha", "t": t, "d": p["dur"], "a": self._prop_alpha(p["prop"]), "b": p["to"],
                                 "e": p["ease"], "prop": p["prop"]})
        elif kind == "hide":
            self._place(t, visible=False)
            self._hidden = True

    # ---- flow ------------------------------------------------------------
    def update(self, now):
        if self.finished:
            return
        t = (now - self.t0) / 1000.0
        ev = self.spec["events"]
        while self._fired < len(ev) and ev[self._fired][0] <= t:
            _t, kind, params = ev[self._fired]
            self._fired += 1
            if kind != "end":
                self._fire(kind, params, _t)
        if not getattr(self, "_hidden", False):
            self._place(t)
        for tw in list(self._tweens):
            k = (t - tw["t"]) / tw["d"] if tw["d"] > 0 else 1.0
            v = _ease(tw["e"], k)
            if tw["k"] == "zoom":
                self.ps._current_camera_zoom = tw["a"] + (tw["b"] - tw["a"]) * v
            elif tw["k"] == "cam":
                self.camera_focus = (tw["a"][0] + (tw["b"][0] - tw["a"][0]) * v, tw["a"][1] + (tw["b"][1] - tw["a"][1]) * v)
            elif tw["k"] == "alpha":
                st = self.ps.assets.prop_state.setdefault(tw["prop"], {})
                st["alpha"] = tw["a"] + (tw["b"] - tw["a"]) * v
                st["visible"] = st["alpha"] > 0.0 or st.get("visible", True)
            if k >= 1.0:
                self._tweens.remove(tw)
        if self._shake and t < self._shake[1]:
            amp = self._shake[0] * 1280.0 / max(self.ps._current_camera_zoom, 0.1)
            base = self.camera_focus or self.ps._camera_position
            self.camera_focus = (base[0] + self._rng.uniform(-amp, amp), base[1] + self._rng.uniform(-amp, amp))
        if t >= self.length:
            self._finish()

    def _finish(self):
        if self.finished:
            return
        self.finished = True
        a = self.ps.assets
        a.hidden_roles = set()
        a.remove_script_prop(self.stage, self.PROP)
        for name, alpha in self._touched.items():
            a.prop_state.pop(name, None)
        for s in self._sounds:
            s.stop()
        self.ps.stop_sound_subtitles()

    # ---- input / draw ------------------------------------------------------
    def handle_keydown(self, key, now):
        if key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE, pygame.K_ESCAPE):
            self._finish()

    def handle_pointer_down(self, x, y, now):
        pass

    def draw(self, screen, now):
        f = self._fade
        if not f:
            return
        k = ((now - self.t0) / 1000.0 - f["t"]) / f["d"]
        if k < 0:
            return
        alpha = (1.0 - min(k, 1.0)) if f["in"] else min(k, 1.0)
        if alpha > 0:
            veil = pygame.Surface(screen.get_size())
            veil.fill((f["color"] >> 16 & 255, f["color"] >> 8 & 255, f["color"] & 255))
            veil.set_alpha(int(255 * alpha))
            screen.blit(veil, (0, 0))
