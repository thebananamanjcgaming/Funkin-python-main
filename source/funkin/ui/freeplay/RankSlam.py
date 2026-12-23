"""Freeplay rank slam (FreeplayState.hx rankAnimStart -> rankDisplayNew -> rankAnimSlam), one module.

ResultState sets `pending` when you leave the results screen; FreeplayState.draw calls
RankSlam.draw(self, screen, now_tick) as its last line and the slam plays over the selected capsule.
"""
from __future__ import annotations

import math
import random
import time

import pygame

BADGE_DX = 70  # badge centre, px from the capsule's right edge (shared with FreeplayState)
pending: dict | None = None  # {"old": ScoringRank|None, "new": ScoringRank, "at": time.time()}
_run: dict | None = None
COLORS = {"PERFECT_GOLD": (255, 220, 90), "PERFECT": (255, 220, 90), "EXCELLENT": (90, 220, 255),
          "GREAT": (110, 255, 140), "GOOD": (255, 170, 90), "SHIT": (200, 80, 80)}
ICON = {"PERFECT_GOLD": "PERFECTSICK", "PERFECT": "PERFECT", "EXCELLENT": "EXCELLENT", "GREAT": "GREAT", "GOOD": "GOOD", "SHIT": "LOSS"}
SOUND = {"SHIT": "loss", "GOOD": "good", "GREAT": "great", "EXCELLENT": "excellent", "PERFECT": "perfect", "PERFECT_GOLD": "perfect"}


def _c(p): return min(max(p, 0.0), 1.0)
def sine_in(p): return 1 - math.cos(_c(p) * math.pi / 2)
def quart_in(p): return _c(p) ** 4
def expo_in(p): p = _c(p); return 0.0 if p == 0 else 2 ** (10 * (p - 1))
def expo_out(p): p = _c(p); return 1.0 if p == 1 else 1 - 2 ** (-10 * p)
def back_out(p): p = _c(p) - 1; return p * p * (2.70158 * p + 1.70158) + 1
def back_in(p): p = _c(p); return p * p * (2.70158 * p - 1.70158)
def back_inout(p): p = _c(p); return back_in(p * 2) / 2 if p < 0.5 else 1 - back_in((1 - p) * 2) / 2
def elastic_out(p): p = _c(p); return 1.0 if p in (0, 1) else 2 ** (-10 * p) * math.sin((p - 0.075) * 2 * math.pi / 0.3) + 1
def lerp(a, b, p): return a + (b - a) * p


def _badge(fp, rank, scale, atlas):
    """Rank badge surface from freeplay/rankbadges (text fallback if the atlas/frames aren't there)."""
    key = rank.value
    if atlas is not None:
        for pre in (ICON[key], ICON[key].replace("SICK", " GOLD"), ICON[key].lower()):
            if atlas.n(pre):
                img = atlas.seq[pre][0][0]
                break
        else:
            img = None
    else:
        img = None
    if img is None:
        img = fp.assets.font(34).render(ICON[key], True, COLORS[key])
    return pygame.transform.smoothscale(img, (max(1, round(img.get_width() * scale)), max(1, round(img.get_height() * scale))))


def install():
    """Wrap FreeplayState.draw once so no edit to FreeplayState.py is needed."""
    from funkin.ui.freeplay.FreeplayState import FreeplayState
    if getattr(FreeplayState, "_rank_slam", False):
        return
    orig = FreeplayState.draw

    def wrapped(self, screen, now_tick, underlay=False):
        orig(self, screen, now_tick, underlay)
        draw(self, screen, now_tick)

    FreeplayState.draw, FreeplayState._rank_slam = wrapped, True


def _add(screen, img, pos, tint=(255, 255, 255), fade=1.0):
    """Additive blit that respects per-pixel alpha (BLEND_ADD alone ignores it and floods the screen)."""
    flat = pygame.Surface(img.get_size())
    flat.blit(img, (0, 0))  # alpha-blended over black = premultiplied
    flat.fill(tuple(round(c * fade) for c in tint), special_flags=pygame.BLEND_MULT)
    screen.blit(flat, pos, special_flags=pygame.BLEND_ADD)


def draw(fp, screen, now_tick):
    global pending, _run
    W, H = screen.get_size()
    if _run is None:
        if pending is None or time.time() - pending["at"] > 8:
            pending = None
            return
        rect = next((r for i, r in fp._row_rects if i == fp.selected_index), None)
        if rect is None:
            return
        rect = rect.inflate(-20, -12).clip(screen.get_rect())
        from funkin.ui.results.ResultState import Sparrow
        _run = dict(p=pending, t0=now_tick, o=rect.topleft, cap=screen.subsurface(rect).copy(), fired=set(),
                    badges=Sparrow(fp.assets, "freeplay/rankbadges"), sparks=Sparrow(fp.assets, "freeplay/sparks"),
                    vig=fp.assets.load_image("freeplay/rankVignette", "preload"))
        pending = None
    r = _run
    t = (now_tick - r["t0"]) / 1000.0
    if t > 2.7:
        _run = None
        return
    sound = lambda n, name: (n not in r["fired"] and r["fired"].add(n) is None and fp.audio_manager is not None and fp.audio_manager.play_sound(name))
    new, old = r["p"]["new"], r["p"]["old"]
    cap, (ox, oy) = r["cap"], r["o"]
    cw, ch = cap.get_size()
    cx0, cy0 = W / 2 - cw / 2, H / 2 - ch / 2
    # --- camera zooms (rankCamera / funnyCam) ---
    if t < 0.6: z, fz = lerp(1.85, 1.8, sine_in(t / 0.6)), lerp(1.15, 1.1, sine_in(t / 0.6))
    elif t < 0.9: z, fz = lerp(1.3, 1.5, back_inout((t - 0.6) / 0.3)), lerp(1.1, 1.05, elastic_out((t - 0.6) / 0.3))
    elif t < 1.6: z, fz = lerp(1.5, 1.2, back_in((t - 0.9) / 0.8)), lerp(1.05, 1.0, sine_in((t - 0.9) / 0.8))
    else: z, fz = lerp(0.8, 1.0, elastic_out(t - 1.6)), lerp(0.8, 1.0, elastic_out((t - 1.6) / 0.8))
    # --- capsule position / angle ---
    angle = 0.0
    if t < 0.6: px, py = cx0, cy0
    elif t < 1.6:
        angle = lerp(-3, 0, back_out((t - 0.6) / 0.5))
        p = quart_in((t - 0.9) / 1.3) if t >= 0.9 else 0.0
        px, py = lerp(cx0 - 10, ox - 7, p), lerp(cy0 - 20, oy - 80, p)
    else:
        k = max(0.0, 1 - (t - 1.6) / 0.6)
        rnd = random.Random(int(t * 24))
        px, py = ox + rnd.uniform(-8, 8) * k, oy + rnd.uniform(-8, 8) * k
    if t >= 0.6: sound("in", "ranks/rankinperfect" if new.value.startswith("PERFECT") else "ranks/rankinbad" if new.value == "SHIT" else "ranks/rankinnormal")
    if t >= 1.1: sound("slam", "ranks/" + SOUND[new.value])
    # --- compose: freeplay (funnyCam), rank backdrop, capsule + badge (rankCamera) ---
    if 1.6 <= t < 1.95:  # funnyCam shake only; the freeplay layer behind is no longer zoomed/resized
        base = screen.copy()
        screen.fill((0, 0, 0))
        screen.blit(base, (round(random.uniform(-3, 3)), round(random.uniform(-3, 3))))
    dark = pygame.Surface((W, H)); dark.set_alpha(round(211 * (1 - expo_in((t - 1.1) / 0.5))) if t >= 1.1 else 211)
    screen.blit(dark, (0, 0))
    # rankCamera zoom pivots on the screen centre, but once slammed the capsule just scales in place
    to_screen = (lambda x, y: (x, y)) if t >= 1.6 else (lambda x, y: (W / 2 + (x - W / 2) * z, H / 2 + (y - H / 2) * z))
    img = pygame.transform.rotozoom(cap, -angle, z)
    sx, sy = to_screen(px + cw / 2, py + ch / 2)
    screen.blit(img, img.get_rect(center=(round(sx), round(sy))))
    bx, by = to_screen(px + cw - BADGE_DX, py + ch / 2)
    if t < 0.5 and old is not None:
        b = _badge(fp, old, z, r["badges"]); screen.blit(b, b.get_rect(center=(round(bx), round(by))))
    elif t >= 0.5:
        b = _badge(fp, new, z * (lerp(20, 0.9, _c((t - 0.5) / 0.1)) if t < 0.6 else 0.9), r["badges"])
        screen.blit(b, b.get_rect(center=(round(bx), round(by))))
    if old is not None and 0.6 <= t < 1.6 and r["sparks"].n("sparks"):  # sparks over the badge, additive
        sp = r["sparks"].seq["sparks"][min(int((t - 0.6) * 24), r["sparks"].n("sparks") - 1)][0]
        sp = pygame.transform.smoothscale(sp, (round(sp.get_width() * 0.5 * z), round(sp.get_height() * 0.5 * z)))
        _add(screen, sp, sp.get_rect(center=(round(bx), round(by))).topleft, COLORS[old.value])
    if t >= 1.6 and r["vig"] is not None and t < 2.3:  # vignette flash on slam
        v = pygame.transform.smoothscale(r["vig"], (W, H))
        _add(screen, v, (0, 0), COLORS[new.value], 1 - expo_out((t - 1.6) / 0.6))
    if t < 0.5:  # rankCamera.fade from black
        fl = pygame.Surface((W, H)); fl.set_alpha(round(255 * (1 - t / 0.5))); screen.blit(fl, (0, 0))
