"""Generic mod intro cutscene: the opponent plays its "cutscene" animation, then the mod's dialogue.

Nothing here is specific to a mod. A song gets this when a loaded mod ships
data/cutscenes/<song id>.json, or when it has dialogue and its opponent has a "cutscene" animation, or when
its song script's onCountdownStart describes an animated intro (see ScriptIntro.py: nothing to add to the mod).
The json is optional (it overrides what the script says) and every key is optional:

  animation        opponent animation to play                        (default "cutscene")
  ambience         looping sound for the duration
  fadeColor        [r,g,b] used for the end fade                      (default black)
  fadeOut/fadeIn   seconds of the end fade                            (default 1.0 / 1.0)
  startFadeIn      seconds to fade in from the fade colour at the start
  holdAfter        seconds to wait after the fade before the dialogue
  hideRoles        roles hidden while it plays, e.g. ["gf"]
  camera           [dx, dy] from the opponent's camera focus
  playerCamera     [dx, dy]; moves there at playerCameraFrame
  skipVariants / skipPico   when to skip the animation (dialogue still plays)
  duration         seconds the animation phase lasts (default: the animation's own length)
  freeplay         true = also play in Freeplay (default: story mode / Pico only)
  variants         {"erect": {...}} per-variation overrides of any key above; an "erect" entry
                   is also what allows the intro on the erect variation (otherwise it is skipped)
  settle           seconds to ease the camera / zoom back to normal when the animation ends (default 0.4,
                   only if the cutscene moved them)
  events           [{frame, sound, subs, picoSound, playerAnim, picoPlayerAnim, onlyPico, dadAnim,
                     shake: [amount, seconds], stopShake,
                     zoom: {zoom, relative, dur, ease}, cam: {x, y, dur, ease}, fade: {color, dur, in}}]
                   frames are 24 fps; "subs" is a subtitle key that follows that event's sound; cam x / y are
                   ["abs", n] or ["role", "dad" | "bf", offset]
Esc / Enter / Space skips to the dialogue.
"""
from __future__ import annotations

import json
import random

import pygame

from funkin.play.cutscene.AtlasCutscene import _ease
from funkin.play.cutscene.dialogue.Conversation import Conversation, load_sound
from funkin.play.cutscene.log import log, check_animation

FPS = 24.0


def load_timeline(song_id):
    """Parsed data/cutscenes/<song id>.json from the highest-priority mod, or None."""
    from funkin.modding.PolymodHandler import PolymodHandler
    path = PolymodHandler.find_asset(f"data/cutscenes/{song_id}.json")
    if not path:
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as error:
        log(f"bad timeline file {path}: {error!r}")
        return None


def _load_sound(name):
    """load_sound, with a script's $lang placeholder filled by a language folder the mod / game has."""
    if "$lang" not in name:
        return load_sound(name)
    head = name.split("$lang")[0].strip("/")
    langs = ["english", "en"]
    try:
        from funkin.modding.PolymodHandler import PolymodHandler
        import os
        for d in PolymodHandler.find_dirs(f"sounds/{head}" if head else "sounds"):
            langs += [n for n in sorted(os.listdir(d)) if os.path.isdir(os.path.join(d, n))]
    except Exception:
        pass
    for lang in dict.fromkeys(langs):
        snd = load_sound(name.replace("$lang", lang))
        if snd is not None:
            return snd
    return None


def resolve_timeline(timeline, variation):
    """The timeline with its "variants"[variation] overrides applied."""
    tl = dict(timeline or {})
    over = (tl.pop("variants", None) or {}).get(variation) or {}
    tl.update(over)
    return tl


def intro_allowed(timeline, play_state, variation, is_pico):
    """Animation plays unless the timeline skips this variation, or the opponent has none."""
    raw = timeline or {}

    def reject(reason):
        log(f"intro REJECTED (variation={variation!r}): {reason}")
        return False

    if variation == "erect" and "erect" not in (raw.get("variants") or {}) and not raw.get("allowErect"):
        return reject("erect variation without an 'erect' variant or allowErect")
    if raw.get("storyOnly") and not getattr(play_state, "playlist_songs", None):
        return reject("story mode only")
    tl = resolve_timeline(raw, variation)
    if variation in tl.get("skipVariants", []):
        return reject("variation listed in skipVariants")
    if is_pico and tl.get("skipPico", False):
        return reject("skipPico is set")
    name = tl.get("animation", "cutscene")
    if not play_state._has_animation(play_state.opponent_character_id, name):
        check_animation(play_state.assets, play_state.opponent_character_id, name)
        return reject(f"opponent {play_state.opponent_character_id!r} has no animation {name!r}")
    log(f"intro allowed: opening animation {name!r}")
    return True


def freeplay_intro(song_id, variation, now, play_state, audio_manager=None, **kw):
    """Animated intro for a Freeplay song, only for timelines that opt in with "freeplay": true."""
    raw = load_timeline(song_id)
    source = "data/cutscenes json"
    if raw is None:
        from funkin.play.cutscene.ScriptIntro import script_intro
        raw = script_intro(song_id, variation)           # read from the song script itself
        if raw is None:
            log(f"freeplay: no intro timeline or script intro for {song_id!r} ({variation!r})")
            return None
        if raw.get("storyOnly"):
            print(f"[cutscene] {song_id}: its script intro is story-mode only, skipped in Freeplay")
            return None
        source = raw.get("script", "song script")
    elif not resolve_timeline(raw, variation).get("freeplay"):
        log(f"freeplay: data/cutscenes/{song_id}.json lacks \"freeplay\": true, so it is skipped")
        return None
    if not intro_allowed(raw, play_state, variation, False):
        cfg = resolve_timeline(raw, variation)
        print(f"[cutscene] {song_id} ({variation}): intro found in {source} but not played "
              f"(opponent animation {cfg.get('animation')!r} missing, or this variation is skipped)")
        return None
    try:
        cut = AnimCutscene(song_id, None, False, now, resolve_timeline(raw, variation),
                           play_state=play_state, audio_manager=audio_manager, **kw)
    except Exception as error:                           # never stop the song from starting
        print(f"[cutscene] {song_id}: could not start the intro: {error!r}")
        return None
    print(f"[cutscene] {song_id} ({variation}): playing the animated intro from {source}")
    return cut


class AnimCutscene:
    overlay = True

    def __init__(self, song_id, conv_id, is_pico, now, tl, play_state=None, audio_manager=None,
                 size=(1280, 720), **_):
        self.cfg, self.conv_id, self.is_pico = tl, conv_id, is_pico
        self.ps, self.t0 = play_state, now
        self._kw = {"audio_manager": audio_manager, "size": size}
        self.conv, self.name = None, song_id + "-intro"
        self._fired, self._loop, self._shake = set(), None, None
        self._phase, self._phase_t = "anim", now
        self._rng = random.Random()
        ps, anim = self.ps, tl.get("animation", "cutscene")
        self.anim_ms = int(tl["duration"] * 1000) if tl.get("duration") else (
            ps._anim_length_ms(ps.opponent_character_id, anim) or 7000)
        self._base = ps._cutscene_focus("dad")
        self.camera_focus = self._offset(tl.get("camera", [0, 0]))
        self._cam = self.camera_focus                       # where the camera is meant to be; camera_focus adds shake
        self._tweens, self._veil_ev, self._touched = [], None, set()
        self._sounds, self._settle_until, self._warned = [], 0, set()
        log(f"AnimCutscene created: {anim!r}, {self.anim_ms} ms, {len(tl.get('events', []))} events")
        check_animation(ps.assets, ps.opponent_character_id, anim)
        ps.assets.hidden_roles = set(tl.get("hideRoles", []))
        ps._set_character_animation("dad", anim, now, self.anim_ms, None)
        snd = load_sound(tl["ambience"]) if tl.get("ambience") else None
        if snd is not None:
            snd.set_volume(0.0)
            snd.play(-1)
            self._loop = snd
        self._prewarm_animations()

    def _prewarm_animations(self) -> None:
        """Pre-compose and pre-shade cutscene character frames at load so animation changes never stutter."""
        ps = self.ps
        if ps is None or getattr(ps, "assets", None) is None:
            return
        try:
            scratch = pygame.Surface((1280, 720))
            jobs = [("dad", ps.opponent_character_id, self.cfg.get("animation", "cutscene"))]
            for ev in self.cfg.get("events", []):
                if ev.get("dadAnim"):
                    jobs.append(("dad", ps.opponent_character_id, ev["dadAnim"]))
                p_anim = (ev.get("picoPlayerAnim") if self.is_pico else None) or ev.get("playerAnim")
                if p_anim:
                    jobs.append(("bf", ps.player_character_id, p_anim))
            seen = set()
            for role, char_id, anim_name in jobs:
                if not char_id or not anim_name or (role, char_id, anim_name) in seen:
                    continue
                seen.add((role, char_id, anim_name))
                if not ps._has_animation(char_id, anim_name):
                    continue
                count = ps.assets.character_animation_frames(char_id, anim_name) or 1
                scale = ps.assets.stage_character_scale(ps.stage_id, role)
                for f in range(count):
                    ps.assets.draw_animate_stage_character(
                        scratch,
                        char_id,
                        anim_name,
                        f,
                        scale=scale,
                        stage_id=ps.stage_id,
                        position_id=role,
                        camera_reference=ps._camera_reference,
                        camera_position=ps._camera_position,
                        camera_zoom=ps._stage_camera_zoom,
                    )
        except Exception:
            pass

    # ---- helpers ---------------------------------------------------------
    @property
    def done(self):
        return self.conv is not None and self.conv.done

    def _offset(self, off):
        return (self._base[0] + off[0], self._base[1] + off[1])

    def _restore(self, skipped=False):
        ps = self.ps
        if "zoom" in self._touched:
            ps._current_camera_zoom = ps._stage_camera_zoom
        self._tweens, self._veil_ev = [], None
        if skipped:                                         # Esc / Enter: cut the voice lines off as well
            for s in self._sounds:
                try:
                    s.stop()
                except Exception:
                    pass
        if hasattr(ps, "stop_sound_subtitles"):
            ps.stop_sound_subtitles()
        self.ps.assets.hidden_roles = set()
        self.ps.dad_animation = self.ps.player_animation = None
        if self._loop is not None:
            self._loop.fadeout(1000)
            self._loop = None

    def _start_dialogue(self, now, skipped=False):
        log(f"AnimCutscene ended after {now - self.t0} of {self.anim_ms} ms, "
            f"{len(self._fired)}/{len(self.cfg.get('events', []))} events fired, skipped={skipped}")
        self._restore(skipped)
        self.conv = Conversation(self.conv_id, now, **self._kw) if self.conv_id else _NoDialogue()

    def _fire(self, ev, now):
        if ev.get("onlyPico") and not self.is_pico:
            return
        name = (ev.get("picoSound") if self.is_pico else None) or ev.get("sound")
        snd = _load_sound(name) if name else None
        ps = self.ps
        log(f"event at frame {ev.get('frame')} (+{now - self.t0} ms): "
            f"{ {k: v for k, v in ev.items() if k != 'frame'} }")
        if name and snd is None:
            log(f"  sound NOT FOUND (or mixer off): {name}")
        if ev.get("dadAnim"):
            check_animation(ps.assets, ps.opponent_character_id, ev["dadAnim"])
        if snd is not None:
            snd.play()
            self._sounds.append(snd)
            if ev.get("subs"):
                self._start_subtitles(ev["subs"], now)
        if ev.get("zoom"):
            z = ev["zoom"]
            goal = z["zoom"] * (ps._stage_camera_zoom if z.get("relative") else 1.0)
            self._tween("zoom", now, z.get("dur", 0.0), ps._current_camera_zoom, goal, z.get("ease", ""))
        if ev.get("cam"):
            c, goal = ev["cam"], list(self._cam)
            for i, axis in enumerate(("x", "y")):
                tg = c.get(axis)
                if tg:
                    goal[i] = tg[1] if tg[0] == "abs" else self._role_focus(tg[1])[i] + tg[2]
            self._tween("cam", now, c.get("dur", 0.0), tuple(self._cam), tuple(goal), c.get("ease", ""))
        if ev.get("fade"):
            f = ev["fade"]
            self._veil_ev = {"t": now, "d": max(f.get("dur", 0.0) * 1000.0, 1.0), "color": f.get("color", 0),
                             "in": bool(f.get("in"))}
        if ev.get("dadAnim") and ps._has_animation(ps.opponent_character_id, ev["dadAnim"]):
            ms = ps._anim_length_ms(ps.opponent_character_id, ev["dadAnim"]) or 2000
            ps._set_character_animation("dad", ev["dadAnim"], now, ms, None)
        anim = (ev.get("picoPlayerAnim") if self.is_pico else None) or ev.get("playerAnim")
        if anim and ps._has_animation(ps.player_character_id, anim):
            ms = ps._anim_length_ms(ps.player_character_id, anim) or 420
            ps._set_character_animation("player", anim, now, ms, None)
        if self.cfg.get("playerCamera") and ev["frame"] == self.cfg.get("playerCameraFrame"):
            self._cam = self.camera_focus = self._offset(self.cfg["playerCamera"])
        if ev.get("shake"):
            self._shake = (ev["shake"][0], now + int(ev["shake"][1] * 1000))
        if ev.get("stopShake"):
            self._shake = None

    # ---- camera / subtitle helpers (calls a mod's own script makes) --------------
    def _role_focus(self, role):
        try:
            return self.ps._cutscene_focus("bf" if role == "bf" else "dad")
        except Exception:
            return self._base

    def _tween(self, kind, now, seconds, a, b, ease):
        self._touched.add(kind)
        self._tweens = [t for t in self._tweens if t["k"] != kind]
        if seconds <= 0:
            if kind == "zoom":
                self.ps._current_camera_zoom = b
            else:
                self._cam = self.camera_focus = self.ps._camera_target = self.ps._camera_position = tuple(b)
            return
        if kind == "cam":
            self.ps._camera_target = tuple(b)
        self._tweens.append({"k": kind, "t": now, "d": max(seconds * 1000.0, 0.0), "a": a, "b": b, "e": ease})

    def _start_subtitles(self, key, now):
        """assignSubtitles(key, sound): the track follows the clock of the sound that just started."""
        try:
            from funkin.play import Subtitles
            if Subtitles.enabled() and hasattr(self.ps, "start_sound_subtitles"):
                track = Subtitles.SubtitleTrack.for_key_any_lang(self.ps.assets.asset_root, key)
                if track:
                    self.ps.start_sound_subtitles(track, now)
        except Exception as error:                           # a missing subtitle file must not stop the intro
            print(f"[cutscene] subtitles {key!r}: {error!r}")

    def _warn(self, what, error):
        if what not in self._warned:
            self._warned.add(what)
            print(f"[cutscene] intro {what} failed and was skipped: {error!r}")

    def _run_tweens(self, now):
        try:
            self._advance_tweens(now)
        except Exception as error:                          # camera trouble: drop the moves, keep the intro
            self._tweens = []
            self._warn("camera", error)

    def _advance_tweens(self, now):
        for tw in list(self._tweens):
            k = (now - tw["t"]) / tw["d"] if tw["d"] > 0 else 1.0
            v = _ease(tw["e"], k)
            if tw["k"] == "zoom":
                self.ps._current_camera_zoom = tw["a"] + (tw["b"] - tw["a"]) * v
            else:
                self._cam = (tw["a"][0] + (tw["b"][0] - tw["a"][0]) * v, tw["a"][1] + (tw["b"][1] - tw["a"][1]) * v)
                self.ps._camera_target = self._cam
            if k >= 1.0:
                self._tweens.remove(tw)
        self.camera_focus = self._cam

    def _begin_settle(self, now):
        """Animation over: ease whatever the script moved back to the normal view before the countdown."""
        seconds = self.cfg.get("settle", 0.4)
        if not self._touched or seconds <= 0:
            return
        ps = self.ps
        if "zoom" in self._touched:
            self._tween("zoom", now, seconds, ps._current_camera_zoom, ps._stage_camera_zoom, "quadInOut")
        if "cam" in self._touched:
            self._tween("cam", now, seconds, tuple(self._cam), tuple(self._base), "quadInOut")
        self._settle_until = now + int(seconds * 1000)

    # ---- flow ------------------------------------------------------------
    def update(self, now):
        if not getattr(self, "_updated", False):
            self._updated = True
            log(f"first update at +{now - self.t0} ms")
        if self.conv is not None:
            self.conv.update(now)
            return
        cfg = self.cfg
        if self._loop is not None:
            self._loop.set_volume(min(1.0, (now - self.t0) / 1000.0))
        if self._phase == "anim":
            frame = int((now - self.t0) * FPS / 1000.0)
            for i, ev in enumerate(cfg.get("events", [])):
                if ev["frame"] <= frame and i not in self._fired:
                    self._fired.add(i)
                    try:
                        self._fire(ev, now)
                    except Exception as error:          # one bad event must not take the whole intro down
                        self._warn("event", error)
            if self._shake and now > self._shake[1]:
                self._shake = None
            self._run_tweens(now)
            if self._shake:
                a = self._shake[0] * 480
                f = self.camera_focus
                self.camera_focus = (f[0] + self._rng.uniform(-a, a), f[1] + self._rng.uniform(-a, a))
            if now - self.t0 >= self.anim_ms:
                self._phase, self._phase_t = "fade_out", now
                self._begin_settle(now)
            return
        self._run_tweens(now)
        t = (now - self._phase_t) / 1000.0
        if self._phase == "fade_out" and t >= cfg.get("fadeOut", 1.0):
            self.ps.dad_animation = self.ps.player_animation = None
            self.ps.assets.hidden_roles = set()
            self._phase, self._phase_t = "fade_in", now
        elif self._phase == "fade_in" and t >= cfg.get("fadeIn", 1.0):
            self._phase, self._phase_t = "hold", now
        elif self._phase == "hold" and t >= cfg.get("holdAfter", 0.0) and now >= self._settle_until:
            self._start_dialogue(now)

    # ---- input -----------------------------------------------------------
    def handle_keydown(self, key, now):
        if self.conv is not None:
            self.conv.handle_keydown(key, now)
        elif now - self.t0 >= 500 and key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE, pygame.K_ESCAPE):
            log(f"SKIP key {pygame.key.name(key)!r} pressed {now - self.t0} ms into the intro")
            self._start_dialogue(now, skipped=True)

    def handle_pointer_down(self, x, y, now):
        if self.conv is not None:
            self.conv.handle_pointer_down(x, y, now)

    # ---- draw ------------------------------------------------------------
    def _veil(self, screen, alpha):
        if alpha > 0:
            v = pygame.Surface(screen.get_size())
            v.fill(tuple(self.cfg.get("fadeColor", (0, 0, 0))))
            v.set_alpha(int(255 * min(alpha, 1.0)))
            screen.blit(v, (0, 0))

    def _draw_scripted_fade(self, screen, now):
        f = self._veil_ev
        if not f:
            return
        k = (now - f["t"]) / f["d"]
        alpha = (1.0 - min(k, 1.0)) if f["in"] else min(k, 1.0)
        if k >= 0 and alpha > 0:
            v = pygame.Surface(screen.get_size())
            v.fill((f["color"] >> 16 & 255, f["color"] >> 8 & 255, f["color"] & 255))
            v.set_alpha(int(255 * alpha))
            screen.blit(v, (0, 0))

    def draw(self, screen, now):
        if not getattr(self, "_drawn", False):
            self._drawn = True
            log(f"first draw at +{now - self.t0} ms")
        if self.conv is not None:
            self.conv.draw(screen, now)
            return
        self._draw_scripted_fade(screen, now)
        cfg, t = self.cfg, (now - self._phase_t) / 1000.0
        if self._phase == "anim":
            fi = cfg.get("startFadeIn", 0.0)
            if fi and (now - self.t0) / 1000.0 < fi:
                self._veil(screen, 1.0 - (now - self.t0) / 1000.0 / fi)
        elif self._phase == "fade_out":
            self._veil(screen, t / max(cfg.get("fadeOut", 1.0), 0.01))
        elif self._phase == "fade_in":
            self._veil(screen, 1.0 - t / max(cfg.get("fadeIn", 1.0), 0.01))


class _NoDialogue:
    done = True
    def update(self, *a): pass
    def draw(self, *a): pass
    def handle_keydown(self, *a): pass
    def handle_pointer_down(self, *a): pass
