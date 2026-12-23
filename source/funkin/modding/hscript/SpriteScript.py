"""Runs a mod's custom sprite classes (`class X extends FunkinSprite`) and the character-script
code that attaches them to a character (`getFramesWithKeyword(kw)` ... `frame.add(element)`)."""
from __future__ import annotations

import traceback

from funkin.modding import PolymodErrorHandler
from funkin.modding.hscript.HScript import GHOST, HScript

SPRITE_BASE_NAMES = ("FunkinSprite", "FlxSprite", "FlxAtlasSprite")


class SpriteSpec:
    """What a sprite script's constructor asked for."""

    def __init__(self, x=0, y=0, *_):
        self.x, self.y = x, y
        self.asset_path, self.library = "", "shared"
        self.applyStageMatrix = False
        self.useRenderTexture = False
        self.anims = {}
        self.animation = _SpecAnim(self.anims)

    def loadTextureAtlas(self, path, library="shared", *_):
        self.asset_path = str(path)
        self.library = library if isinstance(library, str) else "shared"

    def loadSparrow(self, path, *_):
        self.asset_path = str(path)

    loadTexture = loadGraphic = loadSparrow

    def getDefaultSymbol(self):
        return "@timeline"


class _SpecAnim:
    def __init__(self, anims):
        self._anims = anims

    def _add(self, name, prefix, fps=24, looped=True, *_):
        self._anims[name] = {"name": name, "prefix": prefix, "frameRate": fps,
                             "looped": bool(looped), "offsets": [0, 0]}

    addBySymbol = addByFrameLabel = addByPrefix = _add

    def play(self, *_):
        return None


class _Element:
    def __init__(self, sprite=None, *_):
        self.sprite = sprite


class _Frames:
    def __init__(self, keyword, out):
        self.keyword, self.out = keyword, out

    def add(self, element):
        if isinstance(element, _Element):
            self.out.append((self.keyword, element.sprite))


class _CharacterHost:
    def __init__(self):
        self.attached = []
        self.shader = None

    def on_super(self, *_):
        return None

    def getFramesWithKeyword(self, keyword):
        return [_Frames(str(keyword), self.attached)]


def build_sprite(index, class_name, *args):
    """Run `new class_name(*args)` from whichever mod script declares it. None if no such class."""
    info = index.class_script(class_name)
    if info is None or not any(c == class_name and base in SPRITE_BASE_NAMES for c, base in info.classes):
        return None
    try:
        host = SpriteSpec(*args)
        HScript({"FlxG": GHOST}).compile(info.text()).instantiate(host, class_name)
        return host
    except Exception:
        PolymodErrorHandler.on_error("sprite_script", f"{info.path}\n{traceback.format_exc(limit=3)}")
        return None


def sprite_classes(index):
    return [c for info in index.scripts for c, base in info.classes if base in SPRITE_BASE_NAMES]


_cache: dict = {}


def character_attachments(index, character_id):
    """[(keyword, SpriteSpec)] a character script adds into its atlas in onCreate."""
    key = (id(index), character_id)
    if key in _cache:
        return _cache[key]
    result = []
    info = next((s for s in reversed(index.scripts) if s.super_id == character_id
                 and any(base.endswith("Character") for _, base in s.classes)), None)
    if info is not None and "getFramesWithKeyword" in info.text():
        try:
            host = _CharacterHost()
            env = {"FlxSpriteElement": _Element}
            for name in sprite_classes(index):
                env[name] = lambda *a, _n=name: build_sprite(index, _n, *a)
            obj = HScript(env).compile(info.text()).instantiate(host)
            obj.call("onCreate", GHOST)
            result = [(kw, spec) for kw, spec in host.attached if spec is not None and spec.asset_path]
            print(f"[CHARSCRIPT] {character_id}: {len(result)} attached sprite(s)")
        except Exception:
            PolymodErrorHandler.on_error("character_script", f"{info.path}\n{traceback.format_exc(limit=3)}")
    _cache[key] = result
    return result
