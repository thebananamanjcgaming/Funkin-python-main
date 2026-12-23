"""Port of funkin.modding.PolymodHandler: FNF (Polymod) mod loading.

Drop a mod into <project>/mods/ (override with the FNF_MODS env var), either as a folder or as a
.zip (a wrapper folder inside the zip is fine). Zips are unpacked once into mods/.cache/.

A mod mirrors the game's asset layout; "assets/" in front of it is optional:

    _polymod_meta.json
    data/levels/<week>.json            story weeks          (shown in the Story Menu)
    data/songs/<song>/<song>-chart.json
    songs/<song>/Inst.ogg, Voices-*.ogg
    images/...                         overrides / adds images
    videos/<name>.mp4                  story-mode cutscenes (auto-detected, see find_story_video)
    scripts/**/*.hxc                   Haxe scripts: NOT executed, but scanned for video names
    <any folder>/ Animation*.json + spritemap*.json/png, *.xml + png, *.json + png
                                       texture atlases: ALL detected by content (see AssetScanner)
    scripts/**/*.py                    Python Module subclasses (see module/Module.py)

Later mods in the load order win. mods/modlist.json ({"enabled": [ids]}) picks the mods;
without it every mod loads, so dropping a zip in is enough.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from funkin.modding import PolymodErrorHandler

API_VERSION = "0.8.0"
API_VERSION_RULE = ">=0.8.0 <0.9.0"
META_NAMES = ("_polymod_meta.json", "_polymod_metadata.json")
MODLIST_FILE = "modlist.json"
ASSET_PREFIXES = ("", "assets/", "assets/shared/", "assets/preload/", "shared/", "preload/")
VIDEO_EXTS = (".mp4", ".mkv", ".webm", ".mov", ".avi", ".ogv")
TOP_DIRS = {"images", "songs", "music", "sounds", "data", "videos", "fonts", "shaders",
            "scripts", "stages", "characters"}
INTRO_NAMES = {"", "cutscene", "intro", "start", "video", "introcutscene", "cutsceneintro",
               "cutscenestart", "startcutscene", "introvideo"}
END_NAMES = {"end", "outro", "ending", "endcutscene", "cutsceneend", "outrocutscene",
             "cutsceneoutro", "endvideo", "endingcutscene"}
CACHE_DIR = ".cache"


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text).lower())


@dataclass
class ModMetadata:
    id: str
    dir: str
    title: str = ""
    description: str = ""
    author: str = ""
    api_version: str = "0.0.0"
    mod_version: str = "1.0.0"
    license: str = ""
    dependencies: dict = field(default_factory=dict)
    optional: dict = field(default_factory=dict)


def _ver(text: str) -> tuple:
    return tuple(int(x) for x in (re.findall(r"\d+", str(text)) + ["0", "0", "0"])[:3])


def _satisfies(version: str, rule: str) -> bool:
    for op, num in re.findall(r"(>=|<=|>|<|=)?\s*(\d+(?:\.\d+){0,2})", rule):
        a, b = _ver(version), _ver(num)
        ok = {">=": a >= b, "<=": a <= b, ">": a > b, "<": a < b}.get(op, a == b)
        if not ok:
            return False
    return True


class PolymodHandler:
    loaded_mod_dirs: list[str] = []
    loaded_mod_ids: list[str] = []

    # ---- folders -------------------------------------------------------------------
    @staticmethod
    def mod_folder() -> str:
        env = os.environ.get("FNF_MODS")
        if env:
            return os.path.abspath(env)
        cwd_mods = os.path.join(os.getcwd(), "mods")
        if os.path.isdir(cwd_mods):
            return cwd_mods
        root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
        return os.path.join(root, "mods")

    @classmethod
    def create_mod_root(cls) -> None:
        os.makedirs(cls.mod_folder(), exist_ok=True)

    # ---- discovery -----------------------------------------------------------------
    @staticmethod
    def _meta_in(d: str) -> str | None:
        return next((os.path.join(d, m) for m in META_NAMES if os.path.isfile(os.path.join(d, m))), None)

    @classmethod
    def _mod_root_of(cls, d: str) -> str | None:
        """d itself, or its only/first child folder, if that holds a _polymod_meta.json."""
        if cls._meta_in(d):
            return d
        for child in sorted(os.listdir(d)):
            c = os.path.join(d, child)
            if os.path.isdir(c) and not child.startswith(".") and cls._meta_in(c):
                return c
        return None

    @classmethod
    def _unpack_zip(cls, zpath: str) -> str | None:
        """Extract mods/<name>.zip into mods/.cache/<name>/ (once per file version); return the mod root."""
        name = os.path.splitext(os.path.basename(zpath))[0]
        st = os.stat(zpath)
        stamp = f"{st.st_size}-{st.st_mtime_ns}"
        out = os.path.join(cls.mod_folder(), CACHE_DIR, name)
        stamp_file = os.path.join(out, ".zipstamp")
        try:
            if not (os.path.isfile(stamp_file) and open(stamp_file).read() == stamp):
                shutil.rmtree(out, ignore_errors=True)
                os.makedirs(out, exist_ok=True)
                with zipfile.ZipFile(zpath) as z:
                    base = os.path.realpath(out)
                    for info in z.infolist():
                        if info.filename.startswith("__MACOSX/") or info.filename.endswith(".DS_Store"):
                            continue
                        target = os.path.realpath(os.path.join(out, info.filename))
                        if not (target == base or target.startswith(base + os.sep)):
                            PolymodErrorHandler.warn("zip_slip", f"{name}: skipped unsafe path {info.filename}")
                            continue
                        z.extract(info, out)
                with open(stamp_file, "w") as f:
                    f.write(stamp)
        except (OSError, zipfile.BadZipFile) as e:
            PolymodErrorHandler.on_error("bad_zip", f"{name}.zip: {e}")
            return None
        root = cls._mod_root_of(out)
        if root is None:
            # no metadata: still usable if it looks like game assets (lenient, like many hand-made zips)
            kids = [k for k in os.listdir(out) if not k.startswith(".")]
            root = os.path.join(out, kids[0]) if len(kids) == 1 and os.path.isdir(os.path.join(out, kids[0])) else out
            PolymodErrorHandler.warn("no_meta", f"{name}.zip has no _polymod_meta.json; loading it anyway")
        return root

    @classmethod
    def get_all_mods(cls) -> list[ModMetadata]:
        root, mods, seen = cls.mod_folder(), [], set()
        if not os.path.isdir(root):
            return mods
        sources = []  # (mod id, directory holding the mod's files)
        for name in sorted(os.listdir(root)):
            p = os.path.join(root, name)
            if name.startswith("."):
                continue
            if os.path.isdir(p):
                r = cls._mod_root_of(p)
                if r:
                    sources.append((name, r))
            elif name.lower().endswith(".zip"):
                r = cls._unpack_zip(p)
                if r:
                    sources.append((os.path.splitext(name)[0], r))
        for mod_id, d in sources:
            if mod_id in seen:
                PolymodErrorHandler.warn("duplicate_mod", f"{mod_id}: duplicate, ignored")
                continue
            seen.add(mod_id)
            raw, meta_path = {}, cls._meta_in(d)
            if meta_path:
                try:
                    with open(meta_path, encoding="utf-8-sig") as f:
                        raw = json.load(f)
                except (OSError, ValueError) as e:
                    PolymodErrorHandler.on_error("bad_meta", f"{mod_id}: cannot read metadata ({e})")
            mods.append(ModMetadata(
                id=mod_id, dir=d, title=raw.get("title", mod_id),
                description=raw.get("description", ""), author=raw.get("author", ""),
                api_version=str(raw.get("api_version", API_VERSION)),
                mod_version=str(raw.get("mod_version", "1.0.0")),
                license=raw.get("license", ""),
                dependencies=raw.get("dependencies", {}) or {},
                optional=raw.get("optional", {}) or {},
            ))
        return mods

    @classmethod
    def get_all_mod_ids(cls) -> list[str]:
        return [m.id for m in cls.get_all_mods()]

    @classmethod
    def get_enabled_mods(cls) -> list[ModMetadata]:
        mods = cls.get_all_mods()
        path = os.path.join(cls.mod_folder(), MODLIST_FILE)
        if not os.path.isfile(path):
            return mods
        try:
            with open(path, encoding="utf-8") as f:
                enabled = json.load(f).get("enabled", [])
        except (OSError, ValueError):
            return mods
        by_id = {m.id: m for m in mods}
        return [by_id[i] for i in enabled if i in by_id]  # modlist order = load order

    @classmethod
    def set_enabled_mods(cls, ids: list[str]) -> None:
        cls.create_mod_root()
        with open(os.path.join(cls.mod_folder(), MODLIST_FILE), "w", encoding="utf-8") as f:
            json.dump({"enabled": list(ids)}, f, indent=2)

    # ---- loading -------------------------------------------------------------------
    @classmethod
    def load_all_mods(cls) -> None:
        cls._load(cls.get_all_mods())

    @classmethod
    def load_enabled_mods(cls) -> None:
        cls._load(cls.get_enabled_mods())

    @classmethod
    def load_no_mods(cls) -> None:
        cls._load([])

    @classmethod
    def load_mods_by_id(cls, ids: list[str]) -> None:
        by_id = {m.id: m for m in cls.get_all_mods()}
        cls._load([by_id[i] for i in ids if i in by_id])

    @classmethod
    def _load(cls, mods: list[ModMetadata]) -> None:
        PolymodErrorHandler.clear()
        usable, ids = [], {m.id for m in mods}
        for m in mods:
            if not _satisfies(m.api_version, API_VERSION_RULE):
                PolymodErrorHandler.warn("api_version", f"{m.id}: api_version {m.api_version} "
                                         f"does not match {API_VERSION_RULE}")
            missing = [d for d in m.dependencies if d not in ids]
            if missing:
                PolymodErrorHandler.on_error("missing_dependency", f"{m.id} needs {missing}; skipped")
                continue
            usable.append(m)
        # dependencies load before the mods that need them
        ordered, seen = [], set()
        by_id = {m.id: m for m in usable}

        def visit(m: ModMetadata, stack=()):
            if m.id in seen or m.id in stack:
                return
            for dep in m.dependencies:
                if dep in by_id:
                    visit(by_id[dep], stack + (m.id,))
            seen.add(m.id)
            ordered.append(m)
        for m in usable:
            visit(m)
        cls.loaded_mod_dirs = [m.dir for m in ordered]
        cls.loaded_mod_ids = [m.id for m in ordered]
        print(f"[POLYMOD] loaded mods: {cls.loaded_mod_ids or 'none'}")
        cls._build_video_index()
        cls._build_script_index()
        cls._build_asset_index()

    @classmethod
    def force_reload_assets(cls) -> None:
        """Re-run the mod list and rebuild the module cache (like forceReloadAssets)."""
        cls.load_enabled_mods()
        from funkin.modding.module import ModuleHandler
        ModuleHandler.load_module_cache()

    # ---- asset overlay -------------------------------------------------------------
    @classmethod
    def find_asset(cls, relpath: str, exts: tuple = ("",)) -> str | None:
        """Path of <relpath> in the highest-priority loaded mod, or None (use the base game)."""
        rel = relpath.replace("\\", "/").lstrip("/")
        for d in reversed(cls.loaded_mod_dirs):
            for prefix in ASSET_PREFIXES:
                for ext in exts:
                    p = os.path.join(d, *(prefix + rel + ext).split("/"))
                    if os.path.isfile(p):
                        return p
        return None

    @classmethod
    def find_video(cls, name: str) -> str | None:
        """Mod override for videos/<name>.<ext> (e.g. ughCutscene, gunsCutscene)."""
        return cls.find_asset(f"videos/{name}", VIDEO_EXTS)

    @classmethod
    def find_sound(cls, name: str) -> str | None:
        return cls.find_asset(f"sounds/{name}", (".ogg", ".mp3", ".wav"))

    @classmethod
    def find_dirs(cls, relpath: str) -> list[str]:
        """Every existing <mod>/<prefix>/<relpath> folder, in load order (later = higher priority)."""
        rel = relpath.replace("\\", "/").strip("/")
        out = []
        for d in cls.loaded_mod_dirs:
            for prefix in ASSET_PREFIXES:
                p = os.path.join(d, *(prefix + rel).split("/"))
                if os.path.isdir(p) and p not in out:
                    out.append(p)
        return out

    @classmethod
    def override_for(cls, base_path, exts=("",)) -> str | None:
        """Mod replacement for a base-game asset path like <project>/assets/<lib>/images/foo (no ext)."""
        if not cls.loaded_mod_dirs:
            return None
        parts = Path(base_path).parts
        lower = [p.lower() for p in parts]
        if "assets" not in lower:
            return None
        rest = list(parts[len(parts) - lower[::-1].index("assets"):])
        if len(rest) > 1 and rest[0].lower() not in TOP_DIRS:
            rest = rest[1:]  # drop the library folder (preload/shared/weekN)
        if not rest:
            return None
        rel = "/".join(rest)
        for ext in exts:
            r = str(Path(rel).with_suffix(ext)).replace("\\", "/") if ext else rel
            found = cls.find_asset(r)
            if found:
                return found
        return None

    # ---- story-mode cutscene auto-detection -----------------------------------------
    _video_files: list[tuple[str, str, str]] = []   # (normalized stem, path, parent folder name)
    _script_videos: dict[str, list[str]] = {}        # song id -> video paths named in its .hxc

    @classmethod
    def _build_video_index(cls) -> None:
        cls._video_files, cls._script_videos = [], {}
        by_stem: dict[str, str] = {}
        for d in cls.loaded_mod_dirs:                       # later mods overwrite earlier ones
            for rel in ("videos", "assets/videos", "assets/shared/videos", "assets/preload/videos",
                        "shared/videos", "preload/videos"):
                vd = os.path.join(d, *rel.split("/"))
                for dp, _dn, fns in os.walk(vd):
                    for fn in fns:
                        stem, ext = os.path.splitext(fn)
                        if ext.lower() in VIDEO_EXTS:
                            by_stem[_norm(stem)] = os.path.join(dp, fn)
                            cls._video_files.append((_norm(stem), os.path.join(dp, fn),
                                                     os.path.basename(dp)))
        if not by_stem:
            return
        # Haxe scripts: class XSong extends Song { super('songid') ... 'videos/whatever' ... }
        for d in cls.loaded_mod_dirs:
            for dp, _dn, fns in os.walk(d):
                for fn in fns:
                    if not fn.lower().endswith(".hxc"):
                        continue
                    try:
                        text = open(os.path.join(dp, fn), encoding="utf-8", errors="ignore").read()
                    except OSError:
                        continue
                    sid = re.search(r"super\(\s*['\"]([\w\-]+)['\"]", text)
                    if not sid:
                        continue
                    for lit in re.findall(r"['\"]([^'\"\n]{1,200})['\"]", text):
                        stem = _norm(os.path.splitext(lit.replace("\\", "/").rsplit("/", 1)[-1])[0])
                        if stem in by_stem and by_stem[stem] not in cls._script_videos.setdefault(sid[1], []):
                            cls._script_videos[sid[1]].append(by_stem[stem])
        if cls._script_videos:
            print(f"[POLYMOD] cutscene videos referenced by scripts: "
                  f"{ {k: [os.path.basename(p) for p in v] for k, v in cls._script_videos.items()} }")

    @classmethod
    def find_story_video(cls, song_id: str, is_pico: bool = False, end: bool = False) -> str | None:
        """Path of a mod video that is this song's intro (or end) cutscene, else None.

        1. A video named by the mod's .hxc song script (super('<song>') + a video file name).
        2. By name in the videos folder: <song>Cutscene, <song>-intro, <song>_start, <song>/intro,
           cutscene-<song>, plus -end/-outro for the ending; "pico" in the name marks a Pico mix.
        """
        sid, found = _norm(song_id), []
        def wants(name_norm: str) -> bool:
            return ("pico" in name_norm) == is_pico

        def kind_of(rest: str) -> str | None:
            rest = rest.replace("pico", "")
            return "end" if rest in END_NAMES else "intro" if rest in INTRO_NAMES else None

        for p in reversed(cls._script_videos.get(song_id, [])):
            n = _norm(os.path.splitext(os.path.basename(p))[0])
            if wants(n) and (kind_of(n.replace(sid, "", 1)) or ("end" if "end" in n or "outro" in n else "intro")) == ("end" if end else "intro"):
                return p
        for stem, path, parent in reversed(cls._video_files):
            n = stem
            if _norm(parent) == sid:
                n = sid + stem                     # videos/<song>/intro.mp4
            if sid and sid in n and wants(n):
                if kind_of(n.replace(sid, "", 1)) == ("end" if end else "intro"):
                    return path
        return None

    # ---- stage scripts ---------------------------------------------------------------
    _stage_scripts: dict[str, str] = {}

    @classmethod
    def _build_script_index(cls) -> None:
        """Map stage id -> .hxc path for every `class X extends Stage { ... super('id') ... }`."""
        cls._stage_scripts = {}
        for d in cls.loaded_mod_dirs:                       # later mods overwrite earlier ones
            for dp, _dn, fns in os.walk(d):
                for fn in fns:
                    if not fn.lower().endswith(".hxc"):
                        continue
                    path = os.path.join(dp, fn)
                    try:
                        text = open(path, encoding="utf-8", errors="ignore").read()
                    except OSError:
                        continue
                    if re.search(r"extends\s+Stage\b", text):
                        m = re.search(r"super\(\s*['\"]([\w\-]+)['\"]", text)
                        if m:
                            cls._stage_scripts[m.group(1)] = path

    @classmethod
    def find_stage_script(cls, stage_id: str) -> str | None:
        return cls._stage_scripts.get(stage_id)

    # ---- every script / every texture atlas (AssetScanner) ---------------------------------
    _asset_index = None

    @classmethod
    def _build_asset_index(cls) -> None:
        from funkin.modding import AssetScanner
        cls._asset_index = AssetScanner.scan(cls.loaded_mod_dirs)
        from funkin.modding import ModRules
        ModRules.clear_cache()
        try:  # a stale "no atlas cutscene" answer must not survive a mod (re)load
            from funkin.play.cutscene import AtlasCutscene as _atlas
            _atlas.clear_cache()
            from funkin.play.cutscene import ScriptIntro as _intro
            _intro.clear_cache()
        except Exception:
            pass
        i = cls._asset_index
        if i.scripts or i.animate or i.sheets:
            print(f"[POLYMOD] found {len(i.scripts)} script(s), {len(i.animate)} Animate atlas(es), "
                  f"{len(i.sheets)} Sparrow/JSON atlas(es)")

    @classmethod
    def asset_index(cls):
        if cls._asset_index is None:
            from funkin.modding import AssetScanner
            cls._asset_index = AssetScanner.AssetIndex()
        return cls._asset_index

    @classmethod
    def _lazy_scan(cls, key: str, bases) -> None:
        """Base-game folders are not walked at start-up: look at the one folder a miss points to."""
        k = cls.asset_index().norm(key)
        for base in bases or ():
            images = os.path.join(str(base), "images")
            for folder in (os.path.join(images, *k.split("/")), os.path.join(images, *k.split("/")[:-1])):
                cls.asset_index().scan_folder(folder, images)

    @classmethod
    def find_animate_atlas(cls, key: str, bases=()):
        """Adobe Animate atlas for an asset path (mods first; `bases` = base-game image roots)."""
        found = cls.asset_index().find_animate(key)
        if found is None and bases:
            cls._lazy_scan(key, bases)
            found = cls.asset_index().find_animate(key)
        return found

    @classmethod
    def find_sheet_atlas(cls, key: str, bases=()):
        """Sparrow (.xml) or JSON atlas for an asset path."""
        found = cls.asset_index().find_sheet(key)
        if found is None and bases:
            cls._lazy_scan(key, bases)
            found = cls.asset_index().find_sheet(key)
        return found

    @classmethod
    def find_song_script(cls, song_id: str, variation: str | None = None):
        return cls.asset_index().find_song_script(song_id, variation)

    @classmethod
    def all_scripts(cls, kind: str | None = None):
        i = cls.asset_index()
        return i.scripts_of(kind) if kind else list(i.scripts)
