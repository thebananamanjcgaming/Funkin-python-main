"""Results screen (ResultState.hx port) in one self-contained module.

PlayState owns it: ResultState(ps, now_tick) when the song ends, .draw(screen, now_tick) each frame.
Assets: <assets>/{shared|preload}/images/resultScreen/**, music/results*/, data/players/*.json.
"""
from __future__ import annotations

import json
import math
import time
import xml.etree.ElementTree as ET

import pygame

NAUGHTY = True  # BF "perfect" has a naughty and a safe variant; True shows the naughty one
RANKS = {  # rank -> (text asset, player json key)
    "PERFECT_GOLD": ("PERFECT", "perfectGold"), "PERFECT": ("PERFECT", "perfect"),
    "EXCELLENT": ("EXCELLENT", "excellent"), "GREAT": ("GREAT", "great"),
    "GOOD": ("GOOD", "good"), "SHIT": ("LOSS", "loss"),
}
# seconds, from ScoringRank.hx: (music, character, flash, highscore)
DELAYS = {
    "PERFECT_GOLD": (95 / 24, 95 / 24, 129 / 24, 140 / 24), "PERFECT": (95 / 24, 95 / 24, 129 / 24, 140 / 24),
    "EXCELLENT": (0.0, 97 / 24, 122 / 24, 140 / 24), "GREAT": (5 / 24, 95 / 24, 109 / 24, 129 / 24),
    "GOOD": (3 / 24, 95 / 24, 107 / 24, 127 / 24), "SHIT": (2 / 24, 95 / 24, 186 / 24, 207 / 24),
}
SCRIPTS = {  # scriptClass in players/*.json -> atlas folder
    "BFBedPerfectResults": "results-bf/resultsPERFECT/bed", "BFShitResults": "results-bf/resultsSHIT",
    "PicoPerfectResults": "results-pico/resultsPERFECT", "PicoGreatResults": "results-pico/resultsGREAT",
    "PicoGoodResults": "results-pico/resultsGOOD",
}
TALLY_COLORS = [(255,) * 3, (255,) * 3, (0x89, 0xE5, 0x9E), (0x89, 0xC9, 0xE5), (0xE6, 0xCF, 0x8A), (0xE6, 0x8C, 0x8A), (0xC6, 0x8A, 0xE6)]
WORDS = "ZERO ONE TWO THREE FOUR FIVE SIX SEVEN EIGHT NINE".split()


def quart_out(p): p = min(max(p, 0.0), 1.0); return 1 - (1 - p) ** 4
def expo_out(p): p = min(max(p, 0.0), 1.0); return 1.0 if p >= 1 else 1 - 2 ** (-10 * p)


class Sparrow:
    """Starling/Sparrow atlas; frames grouped by name prefix, trimmed frames re-boxed."""

    def __init__(self, r, path):
        self.f, self.seq = {}, {}
        png = r._resolve_path(path, ".png", "shared")
        try:
            img = pygame.image.load(str(png)).convert_alpha()
            root = ET.parse(png.with_suffix(".xml")).getroot()
        except (OSError, pygame.error, ET.ParseError):
            return
        for e in root.iter("SubTexture"):
            a = {k: int(float(v)) for k, v in e.attrib.items() if k != "name" and v.lstrip("-").replace(".", "").isdigit()}
            sub = img.subsurface((a["x"], a["y"], a["width"], a["height"])).copy()
            if e.get("rotated") == "true":
                sub = pygame.transform.rotate(sub, 90)
            self.f[e.get("name")] = (sub, -a.get("frameX", 0), -a.get("frameY", 0), a.get("frameWidth") or sub.get_width())

    def n(self, prefix):
        if prefix not in self.seq:
            self.seq[prefix] = [self.f[k] for k in sorted(self.f) if k.startswith(prefix)]
        return len(self.seq[prefix])

    def draw(self, scr, prefix, i, x, y, tint=None, alpha=255):
        """Draw frame i of prefix with its box top-left at (x, y); returns the box width."""
        if not self.n(prefix):
            return 0
        sub, ox, oy, fw = self.seq[prefix][min(max(int(i), 0), len(self.seq[prefix]) - 1)]
        if tint or alpha < 255:
            sub = sub.copy()
            if tint: sub.fill((*tint, 255), special_flags=pygame.BLEND_RGBA_MULT)
            sub.set_alpha(alpha)
        scr.blit(sub, (round(x + ox), round(y + oy)))
        return fw


class Char:
    """One results-character layer (animateatlas or sparrow) from players/<id>.json."""

    def __init__(self, r, d):
        self.r, self.d = r, d
        self.path = "resultScreen/" + SCRIPTS[d["scriptClass"]] if "scriptClass" in d else d["assetPath"].split(":")[-1]
        self.sparrow = d.get("renderType") == "sparrow"
        self.off, self.scale, self.delay = d.get("offsets", [0, 0]), d.get("scale", 1.0), d.get("delay", 0.0)
        self.first, self.loop, self.total = 0, d.get("loopFrame"), 1
        if self.sparrow:
            self.atlas = Sparrow(r, self.path)
            self.total = self.atlas.n("") or 1
            return
        asset = r._load_animate_asset("shared:" + self.path)
        self.ok = asset is not None
        if not self.ok:
            return
        layers = asset[0]["AN"]["TL"]["L"]
        frames = [f for l in layers for f in l.get("FR", [])]
        self.total = max((f.get("I", 0) + f.get("DU", 1) for f in frames), default=1)
        lab = {str(f["N"]).strip().casefold(): f.get("I", 0) for f in frames if "N" in f}
        u = r._animate_union_topleft("results:" + self.path, *asset) or (0, 0)  # offsets place the union box
        self.pos = (round(self.off[0] - u[0] * self.scale), round(self.off[1] - u[1] * self.scale))
        self.first = lab.get(str(d.get("startFrameLabel", "")).strip().casefold(), 0)
        if d.get("loopFrameLabel"):
            self.loop = lab.get(str(d["loopFrameLabel"]).strip().casefold(), self.loop)

    def draw(self, scr, t):
        f = int(t * 24)
        if f < 0 or (not self.sparrow and not self.ok):
            return
        f += self.first
        if f >= self.total:
            f = self.total - 1 if self.loop is None else self.loop + (f - self.total) % max(1, self.total - self.loop)
        if self.sparrow:
            return self.atlas.draw(scr, "", f, *self.off)
        self.r.draw_animate_asset(scr, "shared:" + self.path, [{"name": "a", "prefix": "@timeline"}], "a", f,
                                  self.pos, self.scale, top_left=True, timeline_origin=True)


class ResultState:
    def __init__(self, ps, now_tick):
        self.ps, self.r, self.t0 = ps, ps.assets, now_tick
        r, j = self.r, ps.judgements
        rank = ps.rank.value if ps.rank is not None else "SHIT"
        self.rank, (self.txt, key) = rank, RANKS.get(rank, RANKS["SHIT"])
        self.music_d, self.char_d, self.flash_d, self.high_d = DELAYS.get(rank, DELAYS["SHIT"])
        self.score, self.pct = ps.total_score, int(ps.completion * 100)
        hit = sum(j[k] for k in ("sick", "good", "bad", "shit"))
        vals = [hit, getattr(ps, "max_combo", 0), j["sick"], j["good"], j["bad"], j["shit"], j["miss"]]
        xs = [375 - 30 * (hit >= 1000), 375 - 30 * (hit >= 1000), 230, 210, 190, 220, 260]
        ys = [150, 200] + [54 * n + 7 for n in range(5, 10)]
        self.tallies = list(zip(vals, xs, ys, TALLY_COLORS))
        # new high score? (must be checked before PlayState saves the score)
        self.new_high, self.old_rank, self.exit_t0, self.exit_done = False, None, None, False
        try:
            from funkin.save.Save import Save
            diff = ps.song.difficulty if ps.variation in ("default", "erect") else f"{ps.song.difficulty}-{ps.variation}"
            prev = Save.instance().get_song_score(ps.song.song_id or "", diff)
            self.new_high = prev is None or self.score > int(prev.get("score", 0))
            if prev:
                from funkin.play.scoring.Scoring import SaveScoreData, ScoreTallies, Scoring
                t_ = prev.get("tallies", {})
                self.old_rank = Scoring.calculate_rank(SaveScoreData(ScoreTallies(
                    t_.get("totalNotes", 0), t_.get("sick", 0), t_.get("good", 0), t_.get("missed", 0))))
        except Exception:
            pass
        # player data -> character layers + music
        pid = "pico" if str(ps.player_character_id).startswith("pico") else "bf"
        data = {}
        for lib in ("preload", "shared"):
            p = r.asset_root / lib / "data" / "players" / f"{pid}.json"
            if p.is_file():
                data = json.loads(p.read_text(encoding="utf-8-sig")).get("results", {})
                break
        self.music = data.get("music", {}).get(rank)
        layers = [d for d in data.get(key, []) if d.get("filter", "naughty" if NAUGHTY else "safe") == ("naughty" if NAUGHTY else "safe")]
        self.chars = sorted((Char(r, d) for d in layers), key=lambda c: c.d.get("zIndex", 500))
        self.music_started = False
        if ps.audio_manager is not None:
            ps.audio_manager.stop()
        # art
        S = lambda p: Sparrow(r, "resultScreen/" + p)
        self.results, self.ratings, self.scorep, self.high, self.sound = S("results"), S("ratingsPopin"), S("scorePopin"), S("highscoreNew"), S("soundSystem")
        self.digits, self.tally_n = S("score-digital-numbers"), S("tallieNumber")
        self.cp_s, self.cp_l, self.cp_r = (S("clearPercent/clearPercentNumber" + n) for n in ("Small", "Left", "Right"))
        self.cp_text = r.load_image("resultScreen/clearPercent/clearPercentText")
        self.cp_text_s = r.load_image("resultScreen/clearPercent/clearPercentTextSmall")
        self.bar = r.load_image("resultScreen/topBarBlack")
        diff = str(ps.song.difficulty).lower()
        self.diff = r.load_image("resultScreen/diff_" + diff) or r.load_image("resultScreen/diff_normal")
        self.scroll = r.load_image("resultScreen/rankText/rankScroll" + self.txt)
        self.vert = r.load_image("resultScreen/rankText/rankText" + self.txt)
        self.title = self._title(getattr(ps.song.metadata, "song_name", None) or str(ps.song.song_id or ""),
                                 getattr(ps.song.metadata, "artist", None))
        orig_keydown = ps.handle_keydown  # Enter/Space starts the exit animation (no PlayState edit needed)

        def keydown(key, tick):
            if ps.phase == "results" and key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                self.begin_exit(tick)
            elif ps.phase == "results" and self.exit_t0 is not None:
                return  # leaving: ignore retry etc.
            else:
                orig_keydown(key, tick)

        ps.handle_keydown = keydown
        self.bg = pygame.Surface((1, 720))
        for y in range(720):
            c = (0xFE, 0xCC - round(12 * y / 719), 0x5C)
            self.bg.set_at((0, y), c)
        self.bg = pygame.transform.scale(self.bg, (1280, 720))

    def begin_exit(self, now_tick):
        """Enter/Space: music fades out (0.8s) while the screen fades to black (0.5s expoOut), then leave."""
        if self.exit_t0 is not None:
            return
        self.exit_t0 = now_tick
        new = self.ps.rank
        if self.new_high and new is not None and (self.old_rank is None or new > self.old_rank):
            from funkin.ui.freeplay import RankSlam  # Freeplay plays the slam when it next draws
            RankSlam.install()
            RankSlam.pending = {"old": self.old_rank, "new": new, "at": time.time()}

    def _title(self, name, artist):
        """tardlingSpritesheet bitmap font (49x61 cells, letterSpacing -15), rotated -4.4 degrees."""
        sheet = self.r.load_image("resultScreen/tardlingSpritesheet")
        if sheet is None:
            return None
        letters = "AaBbCcDdEeFfGgHhiIJjKkLlMmNnOoPpQqRrSsTtUuVvWwXxYyZz:1234567890().-"
        text = f"{name} by {artist}" if artist else str(name)
        cols = max(1, sheet.get_width() // 49)
        surf = pygame.Surface((34 * len(text) + 15, 61), pygame.SRCALPHA)
        for k, ch in enumerate(text):
            if ch in letters:
                i = letters.index(ch)
                surf.blit(sheet, (34 * k, 0), ((i % cols) * 49, (i // cols) * 61, 49, 61))
        return surf

    def _num(self, scr, atlas, value, x, y, tint=None):  # TallyCounter: 43px per digit
        for k, ch in enumerate(str(int(value))):
            atlas.draw(scr, ch + " small", 0, x + 43 * k, y, tint)

    def _clear(self, scr, value, x, y, small):  # ClearPercentCounter.hx layout
        d = str(int(value))
        off = 1 if len(d) == 1 else -1 if len(d) == 3 else 0
        if small:
            if self.cp_text_s: scr.blit(self.cp_text_s, (round(x + 40), round(y)))
        elif self.cp_text:
            scr.blit(self.cp_text, (round(x), round(y)))
        for k, ch in enumerate(d):
            right = k >= 1 if len(d) == 3 else True
            atlas = self.cp_s if small else self.cp_r if right else self.cp_l
            n = k + off
            atlas.draw(scr, f"number {ch} 0", 0, x + (n * 32 - 24 if small else n * 72), y + (-4 * n if small else 72))

    def draw(self, scr, now_tick):
        t = (now_tick - self.t0) / 1000.0
        W, H = scr.get_size()
        flash_t = t - self.flash_d
        bh = self.bar.get_height() if self.bar else 149
        scr.blit(self.bg, (0, 0))
        for start, dur in ((0.0, 5 / 24), (self.flash_d, 14 / 24)):  # bgFlash sits right above the gradient
            a = 1 - (t - start) / dur
            if 0 < a <= 1:
                fl = pygame.Surface((W, H)); fl.fill((255, 255, 255)); fl.set_alpha(round(255 * a)); scr.blit(fl, (0, 0))
        # big clear percent (zIndex 450)
        if t >= 0.2 and flash_t < 0:
            lo = max(0, self.pct - 36)
            self._clear(scr, round(lo + (self.pct - lo) * quart_out((t - 0.2) / (58 / 24))), W / 2 + 190, H / 2 - 70, False)
        # scrolling rank text (rotated like the scroll camera) after the flash
        if self.scroll and flash_t > 0:
            layer = pygame.Surface((W, H), pygame.SRCALPHA)
            sw = self.scroll.get_width()
            for i in range(12):
                x = (W // 2 - 320 + (-7 if i % 2 == 0 else 7) * flash_t) % sw - sw
                for k in range(W // sw + 3):
                    layer.blit(self.scroll, (x + k * sw, 50 + 135 * i // 2 + 10))
            rot = pygame.transform.rotate(layer, -3.8)
            scr.blit(rot, rot.get_rect(center=(W // 2, H // 2)))
        for c in self.chars:  # zIndex 500
            c.draw(scr, t - self.char_d - c.delay)
        if self.vert and flash_t > 0.25:  # vertical rank strip (990)
            y = 100 - 80 * max(0.0, flash_t - 30 / 24) - self.vert.get_height()
            while y < H:
                scr.blit(self.vert, (W - 44, round(y)))
                y += self.vert.get_height() + 30
        # difficulty, small clear percent, scrolling title (1000)
        e = lambda d, end: -150 + (end + 150) * expo_out((t - d) / 0.5) if t >= d else -150
        dy = e(0.8, 122 + bh - 148)
        if self.diff: scr.blit(self.diff, (555, round(dy)))
        small_x = 555 + (self.diff.get_width() if self.diff else 0) + 60
        self._clear(scr, self.pct, small_x, round(e(0.85, 117 + bh - 148)), True)
        if self.title is not None and t >= 3 / 24 + 7 / 24:
            ang = math.radians(4.4)
            rot = pygame.transform.rotate(self.title, 4.4)
            end_y = 122 - 25 - (0.5 * self.title.get_width() * math.sin(ang) - 10) + bh - 148
            move = max(0.0, t - 4.0) * 60
            x = small_x + 94 - move * math.cos(ang)
            y = e(0.9, end_y) + move * math.sin(ang)
            scr.set_clip((520, 0, W - 520, H))
            scr.blit(rot, (round(x), round(y)))
            scr.set_clip(None)
        if self.bar: scr.blit(self.bar, (0, round(-bh * (1 - quart_out((t - 3 / 24) / (7 / 24))))))  # 1010
        if t >= 8 / 24: self.sound.draw(scr, "sound system", min((t - 8 / 24) * 24, 64), -15, -180)  # 1100
        # zIndex 1200: results header, ratings, score popin, score, tallies, highscore
        if t >= 6 / 24: self.results.draw(scr, "results instance 1", (t - 6 / 24) * 24, W - 1480, -10)
        if t >= 21 / 24: self.ratings.draw(scr, "Categories", (t - 21 / 24) * 24, -135, 135)
        if t >= 36 / 24: self.scorep.draw(scr, "tally score", (t - 36 / 24) * 24, -180, 515)
        if t >= 37 / 24:  # ScoreNum members sit at group offset + own offset: (70 + 65i, 610)
            txt = str(min(self.score, 10 ** 10 - 1))
            n = len(txt)
            for i in range(10):
                x, y = 70 + 65 * i, 610
                if i < 10 - n:
                    self.digits.draw(scr, "DISABLED", 0, x, y)
                    continue
                ch = txt[i - (10 - n)]
                el = (t - 37 / 24 - max(i - 1, 0) / 24) * 24  # ticks since this digit started
                if el < 0:
                    self.digits.draw(scr, "GONE", 0, x, y)
                elif el < 41:  # cycling 0..9 once per tick
                    self.digits.draw(scr, WORDS[int(el) % 10] + " DIGITAL", 0 if el < 1 else 4, x, y)
                elif el < 64:  # quadOut tween 0 -> final digit
                    p = (el - 41) / 23
                    self.digits.draw(scr, WORDS[int(int(ch) * (1 - (1 - p) ** 2))] + " DIGITAL", 4, x, y)
                else:  # glow replays once settled
                    self.digits.draw(scr, WORDS[int(ch)] + " DIGITAL", min(4, max(0, int(el - 64 - (n - (i - (10 - n)))))), x, y)
        for n, (v, x, y, col) in enumerate(self.tallies):
            st = 1.2 + 0.3 * n
            if t >= st:
                self._num(scr, self.tally_n, round(v * quart_out((t - st) / 0.5)), x, y, col)
        if self.new_high and t >= self.high_d:
            self.high.draw(scr, "highscoreAnim0", min((t - self.high_d) * 24, 28), 44, 557)
        if self.exit_t0 is not None:
            p = (now_tick - self.exit_t0) / 1000.0
            try:
                pygame.mixer.music.set_volume(max(0.0, 1 - p / 0.8))
            except pygame.error:
                pass
            veil = pygame.Surface((W, H)); veil.set_alpha(round(255 * expo_out(p / 0.5))); scr.blit(veil, (0, 0))
            if p >= 0.5 and not self.exit_done:
                self.exit_done = True
                self.ps._request_return_to_menu()
            return
        if not self.music_started and t >= self.music_d and self.music and self.ps.audio_manager is not None:
            self.music_started = True
            self.ps.audio_manager.play_music(self.music, now_tick, loop=True)