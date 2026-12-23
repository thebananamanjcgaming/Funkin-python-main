"""Finds EVERY script and EVERY texture atlas in the loaded mods, by content rather than by file name.

Atlases (all of them are located and paired by what is inside the files):
  * Adobe Animate texture atlas  Animation.json + spritemap*.json + spritemap*.png
      - the Animation json may be named anything (Animation_1.json, qt.json ...)
      - each spritemap is paired with its png by the png's pixel size, then meta.image / file stem
      - each Animation json is paired with the spritemaps that actually contain the sprites it uses
      - several atlases may share one folder (renamed duplicates), the long-key export is detected too
  * Sparrow  <name>.xml (<TextureAtlas>) + png
  * JSON     <name>.json ({"frames": {...} | [...]}, TexturePacker / Aseprite style) + png

Scripts: every .hxc / .hscript / .hx / .py file, with its classes, what they extend, the id passed to
super('id') (+ variation), every atlas / sound / image the script names and every `new X()` it makes.

    index = scan(PolymodHandler.loaded_mod_dirs)
    index.find_animate("characters/QT_assets/qtCutscene")   -> AnimateAtlas | None
    index.find_sheet("characters/foo")                       -> SheetAtlas   | None
    index.scripts_of("song")                                 -> [ScriptInfo, ...]
"""
from __future__ import annotations

import json
import os
import re
import struct
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

SCRIPT_EXTS = (".hxc", ".hscript", ".hx", ".py")
SKIP_DIRS = {".cache", "__pycache__", ".git", "node_modules"}
LIB_PREFIXES = ("assets/", "shared/", "preload/", "images/")

_ASI = re.compile(r'"(?:ASI|ATLAS_SPRITE_instance)"\s*:\s*\{[^{}]*?"(?:N|name)"\s*:\s*"([^"]+)"')
_RE_CLASS = re.compile(r"class\s+(\w+)(?:\s+extends\s+(\w+))?")
_RE_SUPER = re.compile(r"super\(\s*['\"]([\w\-]+)['\"]\s*(?:,\s*\{([^}]*)\})?")
_RE_VARIATION = re.compile(r"variation\s*:\s*['\"](\w+)['\"]")
_RE_ATLAS = re.compile(
    r"(?:animateAtlas|loadTextureAtlas|getSparrowAtlas|getPackerAtlas|loadSparrowFrames|"
    r"loadAnimateAtlas|loadGraphic|loadTexture|image)\(\s*['\"]([^'\"]+)['\"]")
_RE_SOUND = re.compile(r"(?:Paths\.(?:sound|music)|FunkinSound\.load|playSound)\(\s*['\"]([^'\"]+)['\"]")
_RE_NEW = re.compile(r"new\s+(\w+)\s*\(")
SPRITE_BASES = {"FlxAtlasSprite", "ScriptedFlxAtlasSprite", "FunkinSprite", "FlxSprite", "BaseCharacter",
                "StageProp", "FlxAnimate", "ScriptedFunkinSprite"}
KIND_BY_BASE = {"Song": "song", "Stage": "stage", "Module": "module", "Event": "event"}


# --------------------------------------------------------------------------------------------
# records
# --------------------------------------------------------------------------------------------
@dataclass
class ScriptInfo:
    path: str
    mod_dir: str
    classes: list = field(default_factory=list)      # [(class name, extends)]
    super_id: str | None = None
    variation: str | None = None
    kinds: set = field(default_factory=set)
    atlas_refs: list = field(default_factory=list)
    sound_refs: list = field(default_factory=list)
    instantiates: list = field(default_factory=list)

    def text(self) -> str:
        try:
            return Path(self.path).read_text(encoding="utf-8-sig", errors="ignore")
        except OSError:
            return ""


@dataclass
class AnimateAtlas:
    key: str                  # asset path under images/, e.g. characters/QT_assets/qtCutscene
    folder: str
    animation: str            # the Animation json (any file name)
    spritemaps: list          # [(spritemap json, png)]
    mod_dir: str = ""
    _labels: dict | None = None
    _fps: float = 24.0
    _frames: int = 0

    def _load(self):
        if self._labels is not None:
            return
        self._labels = {}
        try:
            data = json.loads(Path(self.animation).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return
        self._fps = float((data.get("MD") or data.get("METADATA") or {}).get("FRT", 24.0) or 24.0)
        layers = ((data.get("AN") or {}).get("TL") or {}).get("L") or []
        for layer in layers:
            for fr in layer.get("FR", []):
                self._frames = max(self._frames, int(fr.get("I", 0)) + int(fr.get("DU", 1)))
                if fr.get("N"):
                    self._labels.setdefault(fr["N"], (int(fr.get("I", 0)), int(fr.get("DU", 1))))

    @property
    def labels(self) -> dict:
        self._load()
        return self._labels

    @property
    def fps(self) -> float:
        self._load()
        return self._fps

    @property
    def frames(self) -> int:
        self._load()
        return self._frames

    def duration_ms(self, label: str | None = None) -> float:
        self._load()
        n = self._labels.get(label, (0, self._frames))[1] if label else self._frames
        return n / max(self._fps, 1.0) * 1000.0


@dataclass
class SheetAtlas:
    key: str
    image: str
    data: str
    kind: str                 # "sparrow" | "json"
    mod_dir: str = ""


class AssetIndex:
    def __init__(self):
        self.scripts: list[ScriptInfo] = []
        self.animate: dict[str, AnimateAtlas] = {}
        self.sheets: dict[str, SheetAtlas] = {}
        self._scanned: set[str] = set()

    # ---- lookups -----------------------------------------------------------------------
    @staticmethod
    def norm(key: str) -> str:
        k = str(key).replace("\\", "/").strip("/")
        if ":" in k:
            k = k.split(":", 1)[1]
        low = k.lower()
        for _ in range(3):
            for p in LIB_PREFIXES:
                if low.startswith(p):
                    k, low = k[len(p):], low[len(p):]
        return os.path.splitext(k)[0] if k.lower().endswith((".png", ".xml", ".json")) else k

    def _lookup(self, table: dict, key: str, strict: bool = False):
        k = self.norm(key)
        if k in table:
            return table[k]
        low = k.lower()
        hits = [v for name, v in table.items() if name.lower() == low]
        if strict:
            return hits[-1] if hits else None
        hits = hits or [v for name, v in table.items() if name.lower().endswith("/" + low)]
        hits = hits or [v for name, v in table.items() if low.endswith("/" + name.lower())]
        hits = hits or [v for name, v in table.items() if name.lower().rsplit("/", 1)[-1] == low.rsplit("/", 1)[-1]]
        return hits[-1] if hits else None                 # later mods were added last, so they win

    def find_animate(self, key: str, strict: bool = False) -> AnimateAtlas | None:
        return self._lookup(self.animate, key, strict)

    def find_sheet(self, key: str, strict: bool = False) -> SheetAtlas | None:
        return self._lookup(self.sheets, key, strict)

    def scripts_of(self, kind: str) -> list[ScriptInfo]:
        return [s for s in self.scripts if kind in s.kinds]

    def find_song_script(self, song_id: str, variation: str | None = None) -> ScriptInfo | None:
        best = None
        for s in self.scripts_of("song"):
            if s.super_id != song_id:
                continue
            if (s.variation or None) == (variation or None):
                best = s                                  # exact variation, later mods win
            elif best is None and variation in (None, "", "default") and s.variation is None:
                best = s
        if best is None and variation not in (None, "", "default"):
            # erect / custom variation with no script of its own: the song's base script still runs
            best = next((s for s in reversed(self.scripts_of("song")) if s.super_id == song_id and not s.variation), None)
        return best

    def class_script(self, class_name: str) -> ScriptInfo | None:
        return next((s for s in reversed(self.scripts) if any(c[0] == class_name for c in s.classes)), None)

    def all_atlases(self):
        return list(self.animate.values()) + list(self.sheets.values())

    # ---- lazy scan of one folder (base game assets are not walked at start-up) -----------
    def scan_folder(self, folder: str, root: str, recursive: bool = False) -> None:
        folder = os.path.normpath(folder)
        if folder in self._scanned or not os.path.isdir(folder):
            return
        self._scanned.add(folder)
        _scan_atlases(self, root, folder, recursive)


# --------------------------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------------------------
def _png_size(path: str):
    try:
        with open(path, "rb") as f:
            head = f.read(24)
        if head[:8] == b"\x89PNG\r\n\x1a\n":
            return struct.unpack(">II", head[16:24])
    except OSError:
        pass
    return None


def _sniff(path: str, n: int = 400) -> str:
    try:
        with open(path, "rb") as f:
            return f.read(n).decode("utf-8-sig", errors="ignore")
    except OSError:
        return ""


def _read_json(path: str):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def _key_for(root: str, folder: str, stem: str | None = None) -> str:
    rel = os.path.relpath(folder, root).replace("\\", "/")
    rel = "" if rel == "." else rel
    low = rel.lower()
    for _ in range(3):
        for p in LIB_PREFIXES:
            if low.startswith(p):
                rel, low = rel[len(p):], low[len(p):]
        if low in ("assets", "shared", "preload", "images"):
            rel = low = ""
    return f"{rel}/{stem}".strip("/") if stem else rel


def _scan_atlases(index: AssetIndex, root: str, folder: str, recursive: bool = True) -> None:
    walker = os.walk(folder) if recursive else [(folder, [], os.listdir(folder))]
    for dp, dns, fns in walker:
        dns[:] = [d for d in dns if d not in SKIP_DIRS]
        files = {fn: os.path.join(dp, fn) for fn in fns if os.path.isfile(os.path.join(dp, fn))}
        pngs = {fn: p for fn, p in files.items() if fn.lower().endswith(".png")}
        if not pngs:
            continue
        sizes = {fn: _png_size(p) for fn, p in pngs.items()}
        animations, spritemaps = [], []          # (path, names) / (path, names, meta)
        for fn, p in files.items():
            low = fn.lower()
            if low.endswith(".json"):
                head = _sniff(p)
                if re.search(r'^\s*\{\s*"(AN|ANIMATION)"', head):
                    text = Path(p).read_text(encoding="utf-8-sig", errors="ignore")
                    animations.append((p, set(_ASI.findall(text))))
                elif re.search(r'^\s*\{\s*"ATLAS"', head):
                    data = _read_json(p) or {}
                    names = {str((e.get("SPRITE") or {}).get("name", "")) for e in data.get("ATLAS", {}).get("SPRITES", [])}
                    spritemaps.append((p, names, data.get("meta") or {}))
                elif '"frames"' in head or '"meta"' in head or '"frames"' in _sniff(p, 4000):
                    _add_json_sheet(index, root, dp, p, pngs, sizes)
            elif low.endswith(".xml") and "TextureAtlas" in _sniff(p, 600):
                _add_sparrow(index, root, dp, p, pngs)
        if not animations:
            continue
        # spritemap -> png (by pixel size first, then meta.image, then stem)
        maps = []
        for p, names, meta in spritemaps:
            want = (meta.get("size") or {})
            wh = (int(want.get("w", 0)), int(want.get("h", 0))) if want else None
            cands = [fn for fn in pngs if not wh or sizes[fn] == wh] or list(pngs)
            stem = os.path.splitext(os.path.basename(p))[0].lower()
            image = str(meta.get("image", "")).lower()
            cands.sort(key=lambda fn: (os.path.splitext(fn)[0].lower() != stem, fn.lower() != image))
            maps.append((p, pngs[cands[0]], names))
        multi = len(animations) > 1
        for ap, needed in animations:
            scored = sorted(maps, key=lambda m: (-len(needed & m[2]), _suffix_miss(ap, m[0])))
            chosen, left = [], set(needed)
            for m in scored:
                cover = left & m[2]
                if cover and (not chosen or cover):
                    chosen.append((m[0], m[1]))
                    left -= cover
                if not left:
                    break
            if not chosen and maps:
                chosen = [(maps[0][0], maps[0][1])]
            stem = os.path.splitext(os.path.basename(ap))[0]
            atlas = AnimateAtlas(_key_for(root, dp, stem if multi else None),
                                 dp, ap, chosen, root)
            index.animate[atlas.key] = atlas
            if multi:                                    # also reachable by the folder name
                index.animate.setdefault(_key_for(root, dp), atlas)


def _suffix_miss(animation: str, spritemap: str) -> bool:
    """Animation_1.json <-> spritemap1_1.json: the same trailing tag breaks ties."""
    a = re.search(r"(_[0-9a-f]+)$", os.path.splitext(os.path.basename(animation))[0], re.I)
    b = re.search(r"(_[0-9a-f]+)$", os.path.splitext(os.path.basename(spritemap))[0], re.I)
    return (a.group(1) if a else "") != (b.group(1) if b else "")


def _add_sparrow(index, root, dp, xml_path, pngs):
    try:
        atlas_root = ET.parse(xml_path).getroot()
    except ET.ParseError:
        return
    stem = os.path.splitext(os.path.basename(xml_path))[0]
    want = os.path.basename(atlas_root.get("imagePath", "")).lower()
    png = next((p for fn, p in pngs.items() if fn.lower() == want), None) \
        or next((p for fn, p in pngs.items() if os.path.splitext(fn)[0] == stem), None)
    if png:
        key = _key_for(root, dp, stem)
        index.sheets[key] = SheetAtlas(key, png, xml_path, "sparrow", root)


def _add_json_sheet(index, root, dp, json_path, pngs, sizes):
    data = _read_json(json_path)
    if not isinstance(data, dict) or not isinstance(data.get("frames"), (dict, list)):
        return
    stem = os.path.splitext(os.path.basename(json_path))[0]
    meta = data.get("meta") or {}
    want = os.path.basename(str(meta.get("image", ""))).lower()
    png = next((p for fn, p in pngs.items() if os.path.splitext(fn)[0] == stem), None) \
        or next((p for fn, p in pngs.items() if fn.lower() == want), None)
    if png:
        key = _key_for(root, dp, stem)
        index.sheets[key] = SheetAtlas(key, png, json_path, "json", root)


def load_json_sheet_frames(data: dict) -> list[dict]:
    """TexturePacker (hash or array) / Aseprite frames -> [{name,x,y,w,h,rotated,fx,fy,fw,fh}]."""
    frames = data.get("frames", {})
    items = frames.items() if isinstance(frames, dict) else ((f.get("filename", str(i)), f) for i, f in enumerate(frames))
    out = []
    for name, f in items:
        r = f.get("frame") or f
        src = f.get("spriteSourceSize") or {"x": 0, "y": 0}
        size = f.get("sourceSize") or {"w": r.get("w", 0), "h": r.get("h", 0)}
        out.append({"name": os.path.splitext(str(name))[0] if str(name).lower().endswith(".png") else str(name),
                    "x": int(r.get("x", 0)), "y": int(r.get("y", 0)), "w": int(r.get("w", 0)), "h": int(r.get("h", 0)),
                    "rotated": bool(f.get("rotated", False)),
                    "fx": -int(src.get("x", 0)), "fy": -int(src.get("y", 0)),
                    "fw": int(size.get("w", 0)), "fh": int(size.get("h", 0))})
    return out


def _scan_scripts(index: AssetIndex, root: str) -> None:
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if d not in SKIP_DIRS]
        for fn in fns:
            if not fn.lower().endswith(SCRIPT_EXTS):
                continue
            path = os.path.join(dp, fn)
            try:
                text = Path(path).read_text(encoding="utf-8-sig", errors="ignore")
            except OSError:
                continue
            info = ScriptInfo(path, root)
            info.classes = [(m[0], m[1] or "") for m in _RE_CLASS.findall(text)] if not fn.endswith(".py") else []
            if fn.lower().endswith(".py"):
                info.kinds.add("module")
            for _name, ext in info.classes:
                info.kinds.add(KIND_BY_BASE.get(ext, "sprite" if ext in SPRITE_BASES or "Sprite" in ext else "other"))
            sup = _RE_SUPER.search(text)
            if sup:
                info.super_id = sup.group(1)
                var = _RE_VARIATION.search(sup.group(2) or "")
                info.variation = var.group(1) if var else None
            info.atlas_refs = list(dict.fromkeys(_RE_ATLAS.findall(text)))
            info.sound_refs = list(dict.fromkeys(_RE_SOUND.findall(text)))
            info.instantiates = list(dict.fromkeys(_RE_NEW.findall(text)))
            index.scripts.append(info)


def scan(mod_dirs) -> AssetIndex:
    """Walk every loaded mod (load order, later wins) and index all scripts and atlases."""
    index = AssetIndex()
    for root in mod_dirs:
        if not os.path.isdir(root):
            continue
        _scan_scripts(index, root)
        _scan_atlases(index, root, root, True)
    return index
