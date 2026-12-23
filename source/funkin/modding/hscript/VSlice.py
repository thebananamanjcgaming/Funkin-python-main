"""Generic runtime for V-Slice .hxc Module / Song / Stage / NoteKind / SongEvent scripts.
Mod-agnostic. Unknown APIs fall through to GHOST (silent no-op)."""
from __future__ import annotations
import glob, json, math, os, random, traceback
import pygame
from funkin.modding import PolymodErrorHandler
from funkin.modding.PolymodHandler import PolymodHandler
from funkin.modding.hscript.HScript import GHOST, HScript

KINDS = ("Module", "Song", "Stage", "NoteKind", "SongEvent")
DIRS = ("left", "down", "up", "right")


class NS:
    """Attribute bag that returns GHOST for anything it lacks."""
    def __init__(self, **k): self.__dict__.update(k)
    def __getattr__(self, n):
        if n.startswith("__"): raise AttributeError(n)
        return GHOST


class Vec(NS):
    def __init__(self, x=1.0, y=None): super().__init__(x=x, y=x if y is None else y)
    def set(self, x=1.0, y=None): self.x, self.y = x, x if y is None else y


class Anim(NS):
    def __init__(self, sp):
        super().__init__(sp=sp, defs={}, name=None, t=0.0, finishCallback=None, callback=None,
                         finished=True, curFrame=0, paused=False)
    def addByPrefix(self, n, prefix, fps=24, loop=True, *_): self.defs[n] = (prefix, None, fps, loop)
    def addByIndices(self, n, prefix, idx, _p="", fps=24, loop=True, *_): self.defs[n] = (prefix, list(idx), fps, loop)
    def play(self, n, force=False, *_):
        if n in self.defs and (force or n != self.name or self.finished):
            self.name, self.t, self.finished, self.curFrame = n, 0.0, False, 0
    def stop(self): self.finished = True
    def pause(self): self.paused = True
    def resume(self): self.paused = False
    @property
    def frameIndex(self): return self.curFrame
    @property
    def curAnim(self): return NS(name=self.name, curFrame=self.curFrame) if self.name else None
    def frames(self):
        if self.name is None: return []
        prefix, idx = self.defs[self.name][:2]
        all_ = self.sp.atlas_frames(prefix)
        return [all_[i] for i in idx if i < len(all_)] if idx else all_
    def step(self, dt):
        if self.name is None or self.finished or self.paused: return
        frames, (_, _, fps, loop) = self.frames(), self.defs[self.name]
        self.t += dt
        if not frames:  # missing art must never stall a scripted intro
            if not loop and self.t >= 1.0:
                self.finished = True
                if callable(self.finishCallback): self.finishCallback(self.name)
            return
        i = int(self.t * fps)
        prev = self.curFrame
        self.curFrame = i % len(frames) if loop else min(i, len(frames) - 1)
        if callable(self.callback) and self.curFrame != prev:
            self.callback(self.name, self.curFrame, self.curFrame)
        if not loop and i >= len(frames):
            self.finished = True
            if callable(self.finishCallback): self.finishCallback(self.name)


class Sprite(NS):
    def __init__(self, rt, x=0, y=0):
        super().__init__(rt=rt, x=x, y=y, alpha=1.0, angle=0.0, visible=True, flipX=False, flipY=False,
                         zIndex=0, cameras=None, path=None, scale=Vec(), offset=Vec(0.0),
                         scrollFactor=Vec(), antialiasing=True, hitbox=False)
        self.animation = Anim(self)
    def loadTexture(self, path, *_): self.path = str(path); return self
    loadGraphic = loadTexture
    def makeGraphic(self, w, h, color=-1, *_):
        self.surf = pygame.Surface((max(1, int(w)), max(1, int(h))), pygame.SRCALPHA)
        self.surf.fill(rgb(color)); return self
    def atlas_frames(self, prefix):
        a = self.rt.assets._load_atlas(self.path)
        return self.rt.assets._find_frames(a[1], prefix) if a else []
    def surface(self):
        if "surf" in self.__dict__: return self.surf
        if self.path is None: return None
        if self.animation.name:
            fr = self.animation.frames()
            if fr:
                f = fr[min(self.animation.curFrame, len(fr) - 1)]
                return self.rt.frame_surface(self.path, f)
        return self.rt.assets.load_image(self.path)
    @property
    def frameWidth(self):
        s = self.surface(); return s.get_width() if s else 0
    @property
    def width(self): return self.frameWidth * abs(self.scale.x)
    @property
    def height(self):
        s = self.surface(); return s.get_height() * abs(self.scale.y) if s else 0
    def setGraphicSize(self, w=0, h=0):
        s = self.surface()
        if s and w: self.scale.set(w / s.get_width(), h / s.get_height() if h else None)
    def updateHitbox(self): self.hitbox = True
    def origin(self):
        if "surf" not in self.__dict__ and self.path:
            a = self.rt.assets._load_atlas(self.path)
            if a:
                f = next(iter(a[1].values()))
                f = f[0] if isinstance(f, list) else f
                return (f.frame_width or f.width) / 2, (f.frame_height or f.height) / 2
        s = self.surface()
        return (s.get_width() / 2, s.get_height() / 2) if s else (0, 0)
    def setPosition(self, x=0, y=0): self.x, self.y = x, y
    def screenCenter(self, *_): self.x, self.y = (1280 - self.width) / 2, (720 - self.height) / 2
    def kill(self): self.visible = False
    destroy = kill


def ps_now(ps, rt):
    return rt.now or 0


def rgb(c):
    if isinstance(c, int):
        c &= 0xFFFFFFFF
        return ((c >> 16) & 255, (c >> 8) & 255, c & 255, (c >> 24) or 255)
    return (255, 255, 255, 255)


class Text(Sprite):
    def __init__(self, rt, x=0, y=0, fieldWidth=0, text="", size=8, *_):
        super().__init__(rt, x, y)
        self.text, self.size, self.color, self.font = str(text), int(size), -1, None
        self.borderColor, self.borderSize = 0xFF000000, 0
    def setFormat(self, font=None, size=8, color=-1, align=None, style=None, border=None, *_):
        self.font, self.size, self.color = font, int(size), color
        if border is not None: self.borderColor, self.borderSize = border, 2
    def setBorderStyle(self, _s, color=0xFF000000, size=2, *_): self.borderColor, self.borderSize = color, size
    def surface(self):
        font = self.rt.font(self.font, self.size)
        fg = font.render(self.text, True, rgb(self.color)[:3])
        b = int(self.borderSize)
        if not b: return fg
        out = pygame.Surface((fg.get_width() + 2 * b, fg.get_height() + 2 * b), pygame.SRCALPHA)
        edge = font.render(self.text, True, rgb(self.borderColor)[:3])
        for d in ((0, 0), (0, 2), (2, 0), (2, 2), (1, 0), (0, 1), (2, 1), (1, 2)):
            out.blit(edge, (d[0] * b, d[1] * b))
        out.blit(fg, (b, b)); return out


class Sound(NS):
    def __init__(self, path):
        super().__init__(snd=None)
        try:
            if path: self.snd = pygame.mixer.Sound(str(path))
        except pygame.error: pass
    def play(self, *_):
        if self.snd: self.snd.play()
        return self
    def stop(self):
        if self.snd: self.snd.stop()
    def fadeOut(self, t=1, *_):
        if self.snd: self.snd.fadeout(max(1, int(t * 1000)))


def _bounce(t):
    for lim, sub, add in ((1/2.75, 0, 0), (2/2.75, 1.5/2.75, .75), (2.5/2.75, 2.25/2.75, .9375), (2, 2.625/2.75, .984375)):
        if t < lim: return 7.5625 * (t - sub) ** 2 + add


def _ease(name):
    base = {"quad": lambda t: t * t, "cube": lambda t: t ** 3, "quart": lambda t: t ** 4, "quint": lambda t: t ** 5,
            "sine": lambda t: 1 - math.cos(t * math.pi / 2),
            "expo": lambda t: 0 if t <= 0 else 2 ** (10 * (t - 1)),
            "circ": lambda t: 1 - math.sqrt(max(0, 1 - t * t)),
            "back": lambda t: t * t * (2.70158 * t - 1.70158),
            "bounce": lambda t: 1 - _bounce(1 - t),
            "elastic": lambda t: 0 if t <= 0 else 1 if t >= 1 else -2 ** (10 * (t - 1)) * math.sin((t - 1.1) * 5 * math.pi)}
    for suf in ("InOut", "In", "Out"):
        if name.endswith(suf) and name[:-len(suf)] in base:
            f = base[name[:-len(suf)]]
            if suf == "In": return f
            if suf == "Out": return lambda t: 1 - f(1 - t)
            return lambda t: f(2 * t) / 2 if t < .5 else 1 - f(2 - 2 * t) / 2
    return lambda t: t


class Eases(NS):
    def __getattr__(self, n):
        if n.startswith("__"): raise AttributeError(n)
        return _ease(n)


class Timer(NS):
    def __init__(self, rt): super().__init__(rt=rt, active=True, dead=False)
    def start(self, time=1.0, cb=None, loops=1):
        self.time, self.cb, self.loops, self.t, self.dead = max(time, 1e-3), cb, loops, 0.0, False
        self.rt.jobs.append(self); return self
    def reset(self, time=None): self.start(time or self.time, self.cb, self.loops)
    def cancel(self): self.dead = True
    def step(self, dt):
        self.t += dt
        if self.t < self.time: return
        self.t -= self.time
        if self.loops == 1: self.dead = True
        elif self.loops > 1: self.loops -= 1
        if callable(self.cb): self.cb(self)


class Tween(NS):
    def __init__(self, obj, props, duration, opts):
        super().__init__(obj=obj, props=props, d=max(duration, 1e-3), o=opts or {}, t=0.0,
                         percent=0.0, active=True, dead=False, start=None)
    def cancel(self): self.dead = True
    def step(self, dt):
        self.t += dt
        wait = self.o.get("startDelay", 0)
        if self.t < wait: return
        if self.start is None: self.start = {k: getattr(self.obj, k) for k in self.props}
        self.percent = min(1.0, (self.t - wait) / self.d)
        e = self.o.get("ease") or (lambda v: v)
        for k, end in self.props.items():
            a = self.start[k]
            if isinstance(a, (int, float)): setattr(self.obj, k, a + (end - a) * e(self.percent))
        if callable(self.o.get("onUpdate")): self.o["onUpdate"](self)
        if not self.dead and self.percent >= 1:
            self.dead = True
            if callable(self.o.get("onComplete")): self.o["onComplete"](self)


class Event(NS):
    cancelled = False
    def cancel(self): self.cancelled = True
    cancelEvent = cancel


class Host(NS):
    """Base object a script class extends."""
    def __init__(self, rt, kind):
        super().__init__(rt=rt, kind=kind, id=None, extra=())
    def on_super(self, ident=None, *a): self.id, self.extra = ident, a
    def add(self, s): self.rt.add(s)
    def refresh(self): pass


class CharHost(Host):
    def __init__(self, rt, kind):
        super().__init__(rt, kind)
        self.role, self.last, self.holdTimer = None, None, 0.0

    @property
    def animation(self):
        name = self.rt.animation_of(self.role)
        return NS(curAnim=NS(name=name) if name else None)

    def playAnimation(self, *_): pass  # the engine already animates the character


class IconP1(NS):
    y = 573.0
    x = property(lambda s: 340 + 600 * (1 - min(2.0, max(0.0, s.ps.health)) / 2) - 26)

    def __init__(self, ps): super().__init__(ps=ps)


class Runtime:
    def animation_of(self, role):
        ps = self.ps
        cur = {"dad": ps.dad_animation, "bf": ps.player_animation,
               "gf": getattr(ps, "girlfriend_animation", None)}.get(role)
        return cur[0] if cur and ps_now(ps, self) < cur[2] else "idle"

    def __init__(self, ps):
        self.ps, self.assets = ps, ps.assets
        self.sprites, self.jobs, self.scripts, self.now = [], [], [], None
        self.hold, self._frames, self._fonts, self.styles = False, {}, {}, {}
        self.music_length = 0.0
        self.roles = {ps.girlfriend_character_id: "gf", ps.opponent_character_id: "dad",
                      ps.player_character_id: "bf"}
        self.singing = {}
        self._build_globals()
        for mod in PolymodHandler.loaded_mod_dirs:
            for path in sorted(glob.glob(os.path.join(mod, "scripts", "**", "*.hxc"), recursive=True)):
                self._load(path)
        self.call("onCreate", Event())
        self.call("onAdd", Event())

    # -- loading
    def _load(self, path):
        try:
            with open(path, encoding="utf-8-sig", errors="ignore") as f: src = f.read()
            interp = HScript(self.env)
            program = interp.compile(src)
            for cls in program.classes:
                kind = "Character" if str(cls[2]).endswith("Character") else cls[2]
                if kind not in KINDS + ("Character",): continue
                host = (CharHost if kind == "Character" else Host)(self, kind)
                obj = program.instantiate(host, cls[1])
                if kind == "Character":
                    host.role = self.roles.get(host.id)
                    if host.role is None: continue
                if cls[2] == "Song" and host.id != self.ps._current_song_id(): continue
                if cls[2] == "Stage" and host.id != self.ps.stage_id: continue
                self.scripts.append((kind, host.id, obj, path))
                if cls[2] == "Stage": self._safe(obj, "buildStage", path=path)
        except Exception:
            PolymodErrorHandler.on_error("script_error", f"{path}\n{traceback.format_exc(limit=3)}")

    def _safe(self, obj, name, *args, path=""):
        if not obj.has(name): return None
        for interp in (obj.methods[name].interp,): interp.steps = 0
        try: return obj.call(name, *args)
        except Exception:
            PolymodErrorHandler.on_error("script_error", f"{path} {name}\n{traceback.format_exc(limit=3)}")

    def call(self, name, event, kind=None):
        """Modules, song and stage get every event; note kinds only their own notes."""
        for k, ident, obj, path in self.scripts:
            if k in ("Module", "Song", "Stage", "Character") or (k == "NoteKind" and ident == kind):
                self._safe(obj, name, event, path=path)
        return event

    def module(self, ident):
        for k, i, obj, path in self.scripts:
            if k == "Module" and i == ident:
                return NS(scriptCall=lambda n, a=(), o=obj, p=path: self._safe(o, n, *a, path=p))
        return GHOST

    def song_event(self, event):
        for k, ident, obj, path in self.scripts:
            if k == "SongEvent" and ident == event.event_kind:
                value = NS(**event.value) if isinstance(event.value, dict) else event.value
                self._safe(obj, "handleEvent", NS(value=value, time=event.time), path=path)
                return True
        return False

    def note_event(self, name, note, judgement=None):
        kind = note.kind
        data = NS(kind=kind, getDirection=lambda: note.get_direction())
        ev = Event(note=NS(noteData=data, kind=kind, offset=Vec(0.0), lowPriority=False),
                   judgement=judgement)
        return self.call(name, ev, kind)

    # -- per frame
    def add(self, s):
        if isinstance(s, Sprite) and s not in self.sprites: self.sprites.append(s)

    def remove(self, s, *_):
        if s in self.sprites: self.sprites.remove(s)

    def update(self, now):
        dt = 0.0 if self.now is None else min(0.1, max(0.0, (now - self.now) / 1000))
        self.now = now
        if self.ps.phase in ("paused", "game_over"): return
        self.conductor.songPosition = pos = self.ps.conductor.song_position
        beat = self.conductor.beatLengthMs
        self.conductor.currentBeat = int(pos // beat)
        self.conductor.currentStep = int(pos // (beat / 4))
        self.state.health = self.ps.health
        for job in list(self.jobs):
            try:
                if job.active and not job.dead: job.step(dt)
            except Exception:
                job.dead = True
                PolymodErrorHandler.on_error("script_error", traceback.format_exc(limit=3))
        self.jobs = [j for j in self.jobs if not j.dead]
        for s in list(self.sprites): s.animation.step(dt)
        for kind, _, obj, path in self.scripts:  # forward character animation changes
            if kind != "Character": continue
            anim = obj.base.animation.curAnim
            if anim and anim.name != obj.base.last:
                obj.base.last = anim.name
                self._safe(obj, "playAnimation", anim.name, False, path=path)
        self.call("onUpdate", Event(elapsed=dt))

    def reset_now(self): self.now = None

    # -- assets
    def frame_surface(self, path, f):
        """The frame in its untrimmed box, so x/y/scale behave as they do in Flixel."""
        key = (path, f.name)
        if key not in self._frames:
            sheet = self.assets._load_atlas(path)[0]
            img = sheet.subsurface(pygame.Rect(f.x, f.y, f.width, f.height).clip(sheet.get_rect()))
            if getattr(f, "rotated", False): img = pygame.transform.rotate(img, 90)
            box = pygame.Surface((f.frame_width or img.get_width(), f.frame_height or img.get_height()),
                                 pygame.SRCALPHA)
            box.blit(img, (-f.frame_x, -f.frame_y))
            self._frames[key] = box
        return self._frames[key]

    def font(self, name, size):
        key = (name, size)
        if key not in self._fonts:
            found = name and PolymodHandler.find_asset(f"fonts/{os.path.basename(str(name))}")
            self._fonts[key] = pygame.font.Font(found or None, max(8, size))
        return self._fonts[key]

    def sound(self, name):
        name = str(name)
        return Sound(PolymodHandler.find_sound(name) or self.assets._find_sound(name.split("/")[-1]))

    def style(self, style_id):
        if style_id not in self.styles:
            path = PolymodHandler.find_asset(f"data/notestyles/{style_id}.json")
            try:
                with open(path, encoding="utf-8-sig") as f: self.styles[style_id] = json.load(f)
            except (TypeError, OSError, ValueError): self.styles[style_id] = None
        return self.styles[style_id]

    def note_skin(self, kind, lane, downscroll=False):
        """(atlas, prefix, offset_x, offset_y, flip_y) for a scripted note kind, else None."""
        for k, ident, obj, path in self.scripts:
            if k == "NoteKind" and ident == kind:
                extra = obj.base.extra
                style = self.style(extra[1]) if len(extra) > 1 else None
                note = (style or {}).get("assets", {}).get("note")
                if not note: return None
                ev = Event(note=NS(offset=Vec(None), flipY=False))
                self._safe(obj, "onNoteIncoming", ev, path=path)
                # NoteStyle scripts may swap the down/up art when flipped for downscroll
                art = {1: 2, 2: 1}.get(lane, lane) if ev.note.flipY else lane
                return (note["assetPath"], note["data"][DIRS[art]]["prefix"],
                        ev.note.offset.x, ev.note.offset.y, ev.note.flipY)
        return None

    # -- drawing
    def draw(self, screen, hud, camera=None):
        for s in sorted(self.sprites, key=lambda s: s.zIndex):
            if bool(s.cameras) != hud or not s.visible or s.alpha <= 0.01: continue
            img = s.surface()
            if img is None: continue
            x, y, zx, zy = s.x, s.y, s.scale.x, s.scale.y
            if camera:  # world space -> screen
                x, y, k = camera(x, y, s.scrollFactor.x, s.scrollFactor.y)
                zx, zy = zx * k, zy * k
            w, h = max(1, int(img.get_width() * abs(zx))), max(1, int(img.get_height() * abs(zy)))
            if w > 4096 or h > 4096: continue
            if (w, h) != img.get_size(): img = pygame.transform.smoothscale(img.convert_alpha(), (w, h))
            if s.flipX or s.flipY: img = pygame.transform.flip(img, bool(s.flipX), bool(s.flipY))
            # Flixel scales/rotates about an origin fixed at load time (the first frame's
            # centre); later frames with a different box size still pivot there.
            ox, oy = s.origin()
            k = (zx / s.scale.x) if s.scale.x else 1.0  # world-camera scale
            dx = (img.get_width() / abs(zx or 1) / 2 - ox) if zx else 0
            dy = (img.get_height() / abs(zy or 1) / 2 - oy) if zy else 0
            dx, dy = dx * zx, dy * zy
            a = math.radians(s.angle)
            dx, dy = dx * math.cos(a) - dy * math.sin(a), dx * math.sin(a) + dy * math.cos(a)
            center = (x + ox * k + dx, y + oy * k + dy)
            if s.hitbox:
                center = (center[0] - ox * (k - zx), center[1] - oy * (k - zy))
            if s.angle: img = pygame.transform.rotate(img, -s.angle)
            if s.alpha < 1:
                img = img.copy(); img.set_alpha(int(255 * s.alpha))
            screen.blit(img, img.get_rect(center=(round(center[0]), round(center[1]))))

    # -- script-visible API
    def _build_globals(self):
        rt, ps = self, self.ps
        self.game_over = NS(musicSuffix=None, blueBallSuffix=None)
        bpm = float(ps.song.metadata.time_changes[0].bpm) if ps.song.metadata.time_changes else 100.0
        self.conductor = NS(songPosition=0.0, currentBeat=0, currentStep=0, beatLengthMs=60000 / bpm,
                            update=lambda *a: None)
        centers, cy, _ = ps._strumline_geometry(True)
        left = 1280 / 2 + 48  # PlayState.playerStrumline.x
        strum = NS(x=left, y=24.0, isDownscroll=bool(ps.downscroll) if "downscroll" in vars(ps) else False,
                   showNotesplash=False, getXPos=lambda d=0: centers[int(d)] - centers[0],
                   killNote=lambda *a: None, add=rt.add)

        class Character(NS):
            def __init__(s, role): super().__init__(role=role)
            alpha = property(lambda s: ps.script_alpha.get(s.role, 1.0),
                             lambda s, v: ps.script_alpha.__setitem__(s.role, v))
            def isSinging(s): return rt.animation_of(s.role).startswith("sing")
            cameraFocusPoint = property(lambda s: Vec(*ps._camera_target))

        stage = NS(getDad=lambda: Character("dad"), getBoyfriend=lambda: Character("bf"),
                   getGirlfriend=lambda: Character("gf"), add=rt.add, refresh=lambda: None)

        class State(NS):
            health = property(lambda s: ps.health, lambda s, v: setattr(ps, "health", float(v)))
            isInCutscene = property(lambda s: rt.hold, lambda s, v: None)
        self.state = State.__new__(State)
        self.state.__dict__.update(
            playerStrumline=strum, currentStage=stage, camHUD="hud", camGame="game", camCutscene="hud",
            iconP1=IconP1(ps), healthBar=NS(x=340.0, width=600.0), healthBarBG=NS(x=340.0, y=648.0),
            add=rt.add, remove=rt.remove, insert=lambda i, s: rt.add(s), refresh=lambda: None,
            currentSong=NS(id=ps._current_song_id()), startCountdown=ps.script_start_countdown,
            tweenCameraToPosition=lambda x, y, *a: setattr(ps, "_camera_target", (x, y)),
            vocals=GHOST)

        def sparrow(x, y, key, *_):
            s = Sprite(rt, x, y).loadTexture(key); return s
        music = NS()
        type(music).length = property(lambda s: rt.music_length)
        self.env = {
            "PlayState": NS(instance=self.state), "Conductor": NS(instance=self.conductor),
            "FunkinSprite": NS(createSparrow=sparrow, create=sparrow),
            "FlxSprite": lambda x=0, y=0, *_: Sprite(rt, x, y),
            "FlxText": lambda *a: Text(rt, *a), "FlxTimer": lambda *a: Timer(rt),
            "FlxTween": NS(tween=self._tween, globalManager=GHOST), "FlxEase": Eases(),
            "FlxMath": NS(lerp=lambda a, b, t: a + (b - a) * t,
                          remapToRange=lambda v, a, b, c, d: c + (v - a) * (d - c) / ((b - a) or 1)),
            "FlxG": NS(width=1280, height=720, sound=NS(music=music, play=lambda p, *_: rt.sound(p).play()),
                       random=NS(int=lambda a=0, b=100, *_: random.randint(a, b),
                                 float=lambda a=0, b=1, *_: random.uniform(a, b),
                                 bool=lambda p=50: random.random() * 100 < p),
                       camera=NS(shake=lambda i=.05, d=.5, *_: ps.script_shake(i, d), zoom=1.0)),
            "Paths": NS(sound=lambda n, *_: n, image=lambda n, *_: n, font=lambda n, *_: n,
                        getSparrowAtlas=lambda n, *_: n, videos=lambda n, *_: n),
            "FunkinSound": NS(playOnce=lambda p, *_: rt.sound(p).play(), load=lambda p, *_: rt.sound(p)),
            "ModuleHandler": NS(getModule=self.module),
            "Highscore": NS(tallies=ps.script_tallies),
            "Constants": NS(DEFAULT_VARIATION="default"),
            "GameOverSubState": self.game_over,
        }

    def _tween(self, obj, props, duration=1.0, opts=None):
        t = Tween(obj, dict(props), duration, opts); self.jobs.append(t); return t
