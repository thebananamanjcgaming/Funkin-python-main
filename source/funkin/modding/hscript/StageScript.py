"""Runs a mod's stage .hxc script (HScript) and writes its results into the stage data.

The renderer positions everything from the stage dict (stage["characters"][role]["position"],
stage["props"], ...). A script that does

    getBoyfriend().x += 40;   getDad().zIndex = 120;   getNamedProp('bg').scale.set(1.2, 1.2);
    var s = new FunkinSprite(-600, -200); s.loadTexture('whitty/bg'); s.scrollFactor.set(.9, .9); addProp(s);

therefore ends up as different numbers in that dict, which is all the renderer needs.
Character x/y follow V-Slice: the sprite's top-left, i.e. stage position minus the character's
origin (half width, full height of its idle frame).
"""
from __future__ import annotations

import traceback

from funkin.modding import PolymodErrorHandler
from funkin.modding.hscript.HScript import GHOST, HScript, HScriptError

DEFAULT_CHARACTER = {"bf": "bf", "dad": "dad", "gf": "gf"}


class _Vec:
    """A live x/y pair (like FlxPoint) backed by getter/putter callables."""

    def __init__(self, get, put):
        object.__setattr__(self, "_g", get)
        object.__setattr__(self, "_p", put)

    @property
    def x(self): return self._g()[0]

    @x.setter
    def x(self, v): self._p(v, self._g()[1])

    @property
    def y(self): return self._g()[1]

    @y.setter
    def y(self, v): self._p(self._g()[0], v)

    def set(self, x=0, y=None):
        self._p(x, x if y is None else y)
        return self

    def copyFrom(self, o):
        self._p(o.x, o.y)
        return self

    def add(self, x=0, y=0):
        a = self._g()
        self._p(a[0] + x, a[1] + y)
        return self

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return GHOST


def _pair(d, key, default):
    def get():
        v = d.get(key, default)
        if isinstance(v, (int, float)):
            return (float(v), float(v))
        return (float(v[0]), float(v[1]))

    def put(x, y):
        d[key] = [float(x), float(y)]
    return get, put


class _Anim:
    def __init__(self, prop):
        self._prop = prop

    def addByPrefix(self, name, prefix, fps=24, looped=True, *_):
        self._add(name, prefix, fps, looped, None)

    def addByIndices(self, name, prefix, indices, postfix="", fps=24, looped=True, *_):
        self._add(name, prefix, fps, looped, [int(i) for i in indices])

    def _add(self, name, prefix, fps, looped, indices):
        anim = {"name": name, "prefix": prefix, "frameRate": fps, "looped": bool(looped), "offsets": [0, 0]}
        if indices is not None:
            anim["frameIndices"] = indices
        anims = self._prop.setdefault("animations", [])
        anims[:] = [a for a in anims if a.get("name") != name] + [anim]
        self._prop.setdefault("startingAnimation", name)

    def play(self, name, *_):
        self._prop["startingAnimation"] = name

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return GHOST


class _Entity:
    """Shared x/y-less attributes for characters and sprites."""

    def __init__(self, data):
        object.__setattr__(self, "_d", data)

    def __getattr__(self, name):
        if name.startswith("__") or name.startswith("_"):
            raise AttributeError(name)
        return GHOST

    zIndex = property(lambda s: s._d.get("zIndex", 0), lambda s, v: s._d.__setitem__("zIndex", float(v)))
    alpha = property(lambda s: s._d.get("alpha", 1.0), lambda s, v: s._d.__setitem__("alpha", float(v)))
    flipX = property(lambda s: bool(s._d.get("flipX", False)), lambda s, v: s._d.__setitem__("flipX", bool(v)))
    angle = property(lambda s: s._d.get("angle", 0.0), lambda s, v: s._d.__setitem__("angle", float(v)))


class CharHost(_Entity):
    def __init__(self, role, data, size_fn):
        super().__init__(data)
        object.__setattr__(self, "_role", role)
        object.__setattr__(self, "_size", size_fn)
        get, _ = _pair(data, "scale", 1.0)
        # character scale is a single number in stage JSON, so write back a scalar
        self.scale = _Vec(get, lambda x, y: data.__setitem__("scale", float(x)))

    def _origin(self):
        w, h = self._size(self._role)
        return w / 2.0, h

    characterOrigin = property(lambda s: _Vec(lambda: s._origin(), lambda x, y: None))
    originalPosition = property(lambda s: _Vec(*_pair(s._d, "position", [0.0, 0.0])))
    characterType = property(lambda s: s._role)

    @property
    def x(self): return float(self._d["position"][0]) - self._origin()[0]

    @x.setter
    def x(self, v): self._d["position"][0] = float(v) + self._origin()[0]

    @property
    def y(self): return float(self._d["position"][1]) - self._origin()[1]

    @y.setter
    def y(self, v): self._d["position"][1] = float(v) + self._origin()[1]

    def resetCharacter(self, *_): return None
    def setPosition(self, x, y): self.x, self.y = x, y


class SpriteHost(_Entity):
    """A stage prop, whether it came from the stage JSON or from `new FunkinSprite()`."""

    def __init__(self, data=None, x=0, y=0):
        data = data if data is not None else {"name": "", "assetPath": "", "position": [float(x), float(y)],
                                              "scale": [1.0, 1.0], "scroll": [1.0, 1.0], "zIndex": 0}
        super().__init__(data)
        data.setdefault("position", [0.0, 0.0])
        self.scale = _Vec(*_pair(data, "scale", [1.0, 1.0]))
        self.scrollFactor = _Vec(*_pair(data, "scroll", [1.0, 1.0]))
        self.animation = _Anim(data)

    @property
    def x(self): return float(self._d["position"][0])

    @x.setter
    def x(self, v): self._d["position"][0] = float(v)

    @property
    def y(self): return float(self._d["position"][1])

    @y.setter
    def y(self, v): self._d["position"][1] = float(v)

    visible = property(lambda s: s._d.get("alpha", 1.0) > 0,
                       lambda s, v: s._d.__setitem__("alpha", 1.0 if v else 0.0))
    antialiasing = property(lambda s: not s._d.get("isPixel", False),
                            lambda s, v: s._d.__setitem__("isPixel", not v))
    name = property(lambda s: s._d.get("name", ""), lambda s, v: s._d.__setitem__("name", str(v)))

    def loadTexture(self, path, *_):
        self._d["assetPath"] = str(path)
        return self

    loadGraphic = loadTexture

    def setPosition(self, x=0, y=0): self.x, self.y = x, y
    def playAnimation(self, name, *_): self._d["startingAnimation"] = name
    def updateHitbox(self): return None

    @staticmethod
    def create(x, y, path):
        return SpriteHost(None, x, y).loadTexture(path)


class FunkinSprite(SpriteHost):
    """What scripts get from `new FunkinSprite(x, y)` / FunkinSprite.create(x, y, path)."""

    def __init__(self, x=0, y=0, *_):
        super().__init__(None, x if isinstance(x, (int, float)) else 0, y if isinstance(y, (int, float)) else 0)

    @staticmethod
    def create(x, y, path, *_):
        return FunkinSprite(x, y).loadTexture(path)


class _FlxG:
    """The bits of FlxG stage scripts read (e.g. prop.scale.set(FlxG.width, FlxG.height))."""
    width, height = 1280, 720

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return GHOST


class StageHost:
    """The `Stage` base class a script extends."""

    def __init__(self, stage_id, stage, size_fn):
        self.stageId = stage_id
        self._stage, self._size = stage, size_fn
        self.added = 0

    def on_super(self, stage_id=None, *_):
        if stage_id:
            self.stageId = stage_id

    cameraZoom = property(lambda s: s._stage.get("cameraZoom", 1.0),
                          lambda s, v: s._stage.__setitem__("cameraZoom", float(v)))

    def getCharacter(self, role):
        data = self._stage.get("characters", {}).get(role)
        return CharHost(role, data, self._size) if isinstance(data, dict) and "position" in data else GHOST

    def getBoyfriend(self): return self.getCharacter("bf")
    def getDad(self): return self.getCharacter("dad")
    def getGirlfriend(self): return self.getCharacter("gf")
    getPlayer = getBoyfriend
    getOpponent = getDad

    def getNamedProp(self, name):
        for p in self._stage.get("props", []):
            if isinstance(p, dict) and p.get("name") == name:
                return SpriteHost(p)
        return GHOST

    getProp = getNamedProp

    def addProp(self, sprite, name=None, *_):
        if not isinstance(sprite, SpriteHost):
            return
        if float(sprite._d.get("alpha", 1.0)) < 0.01:
            return  # hidden until a script animates it: the VSlice runtime draws these
        if not sprite._d.get("assetPath"):
            return  # solid-colour / procedural sprites have no image to draw
        if name is not None:
            sprite._d["name"] = str(name)
        if not sprite._d.get("name"):
            self.added += 1
            sprite._d["name"] = f"scriptProp{self.added}"
        props = self._stage.setdefault("props", [])
        if sprite._d not in props:
            props.append(sprite._d)

    add = addProp

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return GHOST


def _add_sprite_classes(interp, index) -> None:
    """`new BusSprite(x, y)` in a stage script becomes an atlas prop."""
    from funkin.modding.hscript.SpriteScript import build_sprite, sprite_classes

    def make(name, x=0, y=0):
        spec = build_sprite(index, name, x, y)
        if spec is None:
            return GHOST
        prop = FunkinSprite(x, y).loadTexture(spec.asset_path)
        if spec.anims:
            prop._d["animations"] = list(spec.anims.values())
        return prop

    for name in sprite_classes(index):
        interp.globals_env.vars[name] = lambda *a, _n=name: make(_n, *a)


def apply_stage_script(renderer, stage_id: str, stage: dict) -> bool:
    """If a loaded mod has a script for this stage, run it against `stage`. True if one ran."""
    from funkin.modding.PolymodHandler import PolymodHandler
    path = PolymodHandler.find_stage_script(stage_id)
    if not path:
        return False

    def size_fn(role):
        try:
            cid = DEFAULT_CHARACTER.get(role, role)
            definition = renderer._load_character_definition(cid)
            if definition:
                w, h = renderer._character_idle_size(cid, definition)
                return float(w), float(h)
        except Exception:
            pass
        return 0.0, 0.0

    try:
        with open(path, encoding="utf-8-sig", errors="ignore") as f:
            src = f.read()
        interp = HScript({"FunkinSprite": FunkinSprite, "FlxSprite": FunkinSprite, "StageProp": FunkinSprite,
                          "FlxG": _FlxG()})
        _add_sprite_classes(interp, PolymodHandler.asset_index())
        program = interp.compile(src)
        host = StageHost(stage_id, stage, size_fn)
        obj = program.instantiate(host)
        # V-Slice's Stage.onCreate() runs buildStage(); scripts override it to hide / scale / add props
        # (QtStage*.hxc hide blackScreen / redScreen there). Each hook is isolated so a failure in
        # one doesn't skip the other.
        for hook, args in (("buildStage", ()), ("onCreate", (GHOST,))):
            if obj.has(hook):
                try:
                    obj.call(hook, *args)
                except (HScriptError, RecursionError, Exception):
                    PolymodErrorHandler.on_error("stage_script", f"{path} ({hook})\n{traceback.format_exc(limit=3)}")
        print(f"[STAGESCRIPT] {stage_id}: ran {path.split('scripts')[-1]} "
              f"({interp.steps} steps, {host.added} script prop(s))")
        return True
    except (HScriptError, RecursionError, Exception):
        PolymodErrorHandler.on_error("stage_script", f"{path}\n{traceback.format_exc(limit=3)}")
        return False
