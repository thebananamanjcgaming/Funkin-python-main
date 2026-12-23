"""Rules read from a mod's own scripts, so no mod (Qt, Whitty, ...) needs per-mod code in the engine.

stage_shading(stage_id)
    Erect-style character shading from the stage .hxc: every `new DropShadowShader()` (rim light) and
    `new AdjustColorShader()` plus the role (bf / dad / gf) it is assigned to.
      -> {"adjust": {role: (brightness, hue, contrast, saturation)},
          "rim":    {role: (angle, threshold, width, (r, g, b))}}  or None for a stage with no shader.
    An erect stage (id ends in "Erect") whose script gives no rim light still gets a default one.

character_rules(character_id)
    Idle-state changes a character .hxc makes when an animation plays / finishes
    (`case "preDance": idleSuffix = '-alt'; shouldAlternate = true; danceEvery = 2;` ...):
      -> {"finished": {anim: {...}}, "play": {anim: {...}}}  with keys suffix / alternate / dance_every.
"""
from __future__ import annotations

import re

_ROLE_NAMES = {"boyfriend": "bf", "bf": "bf", "player": "bf", "dad": "dad", "opponent": "dad",
               "girlfriend": "gf", "gf": "gf"}
_GETTER_ROLE = {"boyfriend": "bf", "player": "bf", "dad": "dad", "opponent": "dad", "girlfriend": "gf"}
DEFAULT_RIM = (90.0, 0.1, 8.0, (0xFF, 0xE6, 0xA8))
_NUM = r"(-?\d+(?:\.\d+)?)"
_cache: dict = {}


def clear_cache() -> None:
    _cache.clear()


def _helpers():
    import importlib
    ac = importlib.import_module("funkin.play.cutscene.AtlasCutscene")  # the package re-exports the class of that name
    return ac._strip_comments, ac._methods


def _script_text(path: str) -> str:
    try:
        with open(path, encoding="utf-8-sig", errors="ignore") as f:
            return f.read()
    except OSError:
        return ""


# --------------------------------------------------------------------------------------------
# erect shading
# --------------------------------------------------------------------------------------------
def _color(text: str):
    m = re.search(r"0x(?:[0-9a-fA-F]{2})?([0-9a-fA-F]{6})\b", text)
    if not m:
        return None
    v = int(m.group(1), 16)
    return v >> 16 & 255, v >> 8 & 255, v & 255


def _parse_shading(text: str):
    strip, _ = _helpers()
    text = strip(text)
    kinds = {m.group(1): m.group(2) for m in re.finditer(
        r"\b(\w+)\s*(?::\s*\w+)?\s*=\s*new\s+(DropShadowShader|AdjustColorShader)\s*\(", text)}
    if not kinds:
        return None
    adjust, rim = {}, {}
    for var, kind in kinds.items():
        v = re.escape(var)
        if kind == "AdjustColorShader":
            vals = [re.search(rf"\b{v}\.{p}\s*=\s*{_NUM}", text) for p in ("brightness", "hue", "contrast", "saturation")]
            adjust[var] = tuple(float(m.group(1)) if m else 0.0 for m in vals)
            continue
        m = re.search(rf"\b{v}\.setAdjustColor\(\s*{_NUM}\s*,\s*{_NUM}\s*,\s*{_NUM}\s*,\s*{_NUM}", text)
        if m:
            adjust[var] = tuple(float(g) for g in m.groups())

        def prop(name, default):
            mm = re.search(rf"\b{v}\.{name}\s*=\s*{_NUM}", text)
            return float(mm.group(1)) if mm else default
        col = re.search(rf"\b{v}\.color\s*=\s*([^;]+);", text)
        rim[var] = (prop("angle", 90.0), prop("threshold", 0.1), prop("distance", 15.0),
                    (_color(col.group(1)) if col else None) or (0xFF, 0xFF, 0xFF))
    # which shader goes on which character
    names = dict(_ROLE_NAMES)
    for m in re.finditer(r"\b(\w+)\s*=\s*[\w.]*?\bget(Boyfriend|Dad|Girlfriend|Player|Opponent)\s*\(", text):
        names[m.group(1)] = _GETTER_ROLE[m.group(2).lower()]
    roles: dict = {}
    for m in re.finditer(r"(?:\bget(Boyfriend|Dad|Girlfriend|Player|Opponent)\s*\(\s*\)|\b(\w+))\s*\.shader\s*=\s*(\w+)", text):
        role = _GETTER_ROLE[m.group(1).lower()] if m.group(1) else names.get(m.group(2))
        if role:
            roles.setdefault(role, m.group(3))
    for var in list(kinds):                                  # "bf.shader = var" inside helper functions
        for m in re.finditer(rf"\b(\w+)\s*\.\s*shader\s*=\s*{re.escape(var)}\b", text):
            if names.get(m.group(1)):
                roles.setdefault(names[m.group(1)], var)
    out_adjust, out_rim = {}, {}
    for role in ("bf", "dad", "gf"):
        var = roles.get(role) or (next(iter(rim or adjust)) if len(set(kinds)) == 1 or not roles else None)
        if var is None:
            continue
        if var in adjust:
            out_adjust[role] = adjust[var]
        if var in rim:
            out_rim[role] = rim[var]
    return {"adjust": out_adjust, "rim": out_rim}


def stage_shading(stage_id: str):
    if stage_id in _cache:
        return _cache[stage_id]
    result = None
    try:
        from funkin.modding.PolymodHandler import PolymodHandler
        path = PolymodHandler.find_stage_script(stage_id)
        if path:
            result = _parse_shading(_script_text(path))
    except Exception as error:                              # a script we misread must never break a song
        print(f"[rules] stage shading for {stage_id}: {error!r}")
    if str(stage_id).lower().endswith("erect"):
        result = result or {"adjust": {}, "rim": {}}
        for role in ("bf", "dad", "gf"):
            result["rim"].setdefault(role, DEFAULT_RIM)
    _cache[stage_id] = result
    return result


# --------------------------------------------------------------------------------------------
# character idle rules
# --------------------------------------------------------------------------------------------
def _case_blocks(body: str):
    heads = list(re.finditer(r"\bcase\s+((?:[\"'][^\"']+[\"']\s*\|?\s*)+):", body))
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(body)
        yield re.findall(r"[\"']([^\"']+)[\"']", m.group(1)), body[m.end():end]


def _assignments(block: str) -> dict:
    out = {}
    m = re.search(r"\b(?:idleSuffix|altSuffix)\s*=\s*[\"']([^\"']*)[\"']", block)
    if m:
        out["suffix"] = m.group(1)
    m = re.search(r"\bshouldAlternate\s*=\s*(true|false|null)", block)
    if m:
        out["alternate"] = {"true": True, "false": False, "null": None}[m.group(1)]
    m = re.search(r"\bcanAlternate\s*=\s*(true|false)", block)
    if m:
        out["alternate"] = True if m.group(1) == "true" else False
    m = re.search(rf"\bdanceEvery\s*=\s*{_NUM}", block)
    if m:
        out["dance_every"] = float(m.group(1))
    return out


def character_rules(character_id: str) -> dict:
    if ("char", character_id) in _cache:
        return _cache[("char", character_id)]
    rules = {"finished": {}, "play": {}}
    try:
        from funkin.modding.PolymodHandler import PolymodHandler
        strip, methods_of = _helpers()
        info = next((s for s in reversed(PolymodHandler.asset_index().scripts)
                     if s.super_id == character_id and any(e.endswith("Character") for _, e in s.classes)), None)
        if info is not None:
            text = strip(info.text())
            methods = methods_of(text)
            for hook, key in (("onAnimationFinished", "finished"), ("playAnimation", "play")):
                if hook in methods:
                    a, b = methods[hook]
                    for names, block in _case_blocks(text[a:b]):
                        found = _assignments(block)
                        if found:
                            for n in names:
                                rules[key][n] = found
    except Exception as error:
        print(f"[rules] character rules for {character_id}: {error!r}")
    _cache[("char", character_id)] = rules
    return rules


# --------------------------------------------------------------------------------------------
# character camera shake
# --------------------------------------------------------------------------------------------
def _parse_shakes(body: str) -> list:
    """`if (...getDad().isSinging()) FlxG.camera.shake(0.02, 0.2);` -> [("dad", 0.02, 0.2)]"""
    pattern = (r"\bget(Boyfriend|Dad|Girlfriend|Player|Opponent)\s*\(\s*\)\s*\.\s*isSinging\s*\(\s*\)\s*\)"
               rf"\s*\{{?\s*(?:FlxG\.camera|[\w.]*\bcamGame)\.shake\(\s*{_NUM}\s*,\s*{_NUM}")
    return [(_GETTER_ROLE[m.group(1).lower()], float(m.group(2)), float(m.group(3)))
            for m in re.finditer(pattern, body)]


def camera_shake_rules(character_id: str) -> list:
    """Shakes a character's .hxc runs from onUpdate while some role is singing."""
    if ("shake", character_id) in _cache:
        return _cache[("shake", character_id)]
    rules = []
    try:
        from funkin.modding.PolymodHandler import PolymodHandler
        strip, methods_of = _helpers()
        info = next((s for s in reversed(PolymodHandler.asset_index().scripts)
                     if s.super_id == character_id and any(e.endswith("Character") for _, e in s.classes)), None)
        if info is not None:
            text = strip(info.text())
            methods = methods_of(text)
            if "onUpdate" in methods:
                a, b = methods["onUpdate"]
                rules = _parse_shakes(text[a:b])
    except Exception as error:
        print(f"[rules] camera shake for {character_id}: {error!r}")
    _cache[("shake", character_id)] = rules
    return rules