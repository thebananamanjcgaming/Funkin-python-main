"""Pico doppelganger cutscene from assets/preload/scripts/stages/phillyTrainErect.hxc.

Plays before the countdown on phillyTrainErect when the player is `pico-playable`.
50/50 who shoots; 8% "explode" (cigarette goes off). The song
always plays afterwards. Sprites are stage props added by AssetRenderer
(cutPicoPlayer, cutPicoOpponent, cutBloodPool, cutCigarette) driven through prop_state.
"""
from __future__ import annotations

import glob
import os
import random

import pygame

# Character top-left from the stage "feet" position (Flixel x/y); tune if the Picos sit off.
PLAYER_FEET = (175.0, 75.0)
OPPONENT_FEET = (147.0, 75.0)
PLAYER_FALLEN = (231.0, 90.0)
OPPONENT_FALLEN = (90.0, 90.0)
POOL_CENTRE = (1361.5, 629.5)
BF_BOX = (330.0, 400.0)
DAD_BOX = (330.0, 400.0)
_FOUND: dict = {}


def _find(patterns):
    """Cached: each search walks the whole asset tree, which stalls a frame."""
    key = tuple(patterns)
    if key not in _FOUND:
        _FOUND[key] = _search(patterns)
    return _FOUND[key]


def _search(patterns):
    d = os.path.dirname(os.path.abspath(__file__))
    for _ in range(8):
        for pat in patterns:
            hits = glob.glob(os.path.join(d, "assets", "**", pat), recursive=True)
            if hits:
                return hits[0]
        d = os.path.dirname(d)
    return None


class DopplegangerCutscene:
    overlay = True

    def __init__(self, now, assets, stage_id, focus_for, **_):
        self.assets, self.stage_id, self.t0 = assets, stage_id, now
        self.finished = False
        self.end_song = False
        self.skipped = False
        self.rng = random.Random()
        self.player_shoots = self.rng.random() < 0.5
        self.explode = self.rng.random() < 0.08
        self.camera_focus = None
        self.sounds = []          # (time_s, name)
        self._fired = set()
        self._played = []
        self.hold_hint = False

        stage = assets._load_stage_data(stage_id) or {}
        chars = stage.get("characters", {})
        bf = chars.get("bf", {}).get("position", [1000, 885])
        dad = chars.get("dad", {}).get("position", [450, 885])
        self.bf_xy = (bf[0] - BF_BOX[0] / 2, bf[1] - BF_BOX[1])
        self.dad_xy = (dad[0] - DAD_BOX[0] / 2, dad[1] - DAD_BOX[1])
        self.player_origin = (bf[0] - PLAYER_FEET[0], bf[1] - PLAYER_FEET[1])
        self.opp_origin = (dad[0] - OPPONENT_FEET[0], dad[1] - OPPONENT_FEET[1])
        if self.player_shoots:
            origin, fallen = self.opp_origin, OPPONENT_FALLEN
        else:
            origin, fallen = self.player_origin, PLAYER_FALLEN
        self.blood_xy = (origin[0] + fallen[0] - POOL_CENTRE[0], origin[1] + fallen[1] - POOL_CENTRE[1])
        bf_z = float(chars.get("bf", {}).get("zIndex", 300))
        dad_z = float(chars.get("dad", {}).get("zIndex", 200))
        self.z_player = bf_z + 1
        if self.player_shoots:
            self.z_opp, self.z_blood, self.z_cig = self.z_player - 1, self.z_player - 2, dad_z - 2
            self.cig_xy = (self.bf_xy[0] - 10, self.bf_xy[1] + 260)
            self.shooter, self.cigarette_pt = focus_for("bf"), focus_for("dad")
        else:
            self.z_opp, self.z_blood, self.z_cig = self.z_player + 1, self.z_player - 1, dad_z - 1
            self.cig_xy = (self.bf_xy[0] - 350, self.bf_xy[1] + 260)
            self.shooter, self.cigarette_pt = focus_for("dad"), focus_for("bf")
        mid = (
            (self.shooter[0] + self.cigarette_pt[0]) / 2,
            (self.shooter[1] + self.cigarette_pt[1]) / 2,
        )
        self.camera_focus = mid

        # sounds per PicoDopplegangerSprite.doAnim (both sprites gasp at 0.3s)
        self.sounds += [(0.3, "picoGasp"), (0.3, "picoGasp")]
        self.sounds += [(6.29, "picoShoot"), (10.33, "picoSpin")]
        if self.explode:
            self.sounds += [(3.7, "picoCigarette2"), (8.75, "picoExplode")]
        else:
            self.sounds += [(3.7, "picoCigarette")]
        self._music = _find(
            ["music/cutscene/cutscene2.ogg" if self.explode else "music/cutscene/cutscene.ogg"]
        )
        if self._music and pygame.mixer.get_init():
            try:
                pygame.mixer.music.load(self._music)
                pygame.mixer.music.set_volume(1.0)
                pygame.mixer.music.play(-1)
            except pygame.error:
                pass
        for _, name in self.sounds:  # warm the lookup cache so no frame stalls mid-cutscene
            _find([f"sounds/cutscene/{name}.ogg", f"sounds/cutscene/{name}.mp3"])
        assets.hidden_roles = {"bf", "dad"}
        self._apply(0.0)

    @property
    def done(self):
        return self.finished

    # ---- helpers -----------------------------------------------------------
    def _prop(self, name, **values):
        self.assets.prop_state[name] = values

    def _finish(self):
        self.finished = True
        self.assets.hidden_roles = set()
        for name in ("cutPicoPlayer", "cutPicoOpponent", "cutBloodPool", "cutCigarette"):
            self.assets.prop_state.pop(name, None)
        for s in self._played:
            s.stop()
        if pygame.mixer.get_init():
            pygame.mixer.music.stop()

    def _play(self, name):
        path = _find([f"sounds/cutscene/{name}.ogg", f"sounds/cutscene/{name}.mp3"])
        if path and pygame.mixer.get_init():
            try:
                snd = pygame.mixer.Sound(path)
                snd.play()
                self._played.append(snd)
            except pygame.error:
                pass

    def _sprite_state(self, role_suffix, shooting, t):
        if shooting:
            anim = "shoot" + role_suffix
        elif self.explode:
            anim = "explode" + role_suffix
            dur = self.assets.prop_animation_duration_ms(
                self.stage_id, "cutPicoPlayer", anim
            ) or 12000.0
            if t * 1000.0 >= dur:
                anim, t = "loop" + role_suffix, t * 1000.0 - dur
                return anim, t
        else:
            anim = "cigarette" + role_suffix
        return anim, t * 1000.0

    def _apply(self, t):
        explode_ending = self.explode
        p_anim, p_t = self._sprite_state("Player", self.player_shoots, t)
        o_anim, o_t = self._sprite_state("Opponent", not self.player_shoots, t)
        hide_player = t >= 13 and explode_ending and self.player_shoots
        hide_opp = t >= 13 and explode_ending and not self.player_shoots
        self._prop(
            "cutPicoPlayer", visible=not hide_player, x=self.player_origin[0], y=self.player_origin[1],
            zIndex=self.z_player, anim=p_anim, anim_time=p_t,
        )
        self._prop(
            "cutPicoOpponent", visible=not hide_opp, x=self.opp_origin[0], y=self.opp_origin[1],
            zIndex=self.z_opp, anim=o_anim, anim_time=o_t,
        )
        if self.explode and t >= 11.2:
            self._prop(
                "cutBloodPool", visible=True, x=self.blood_xy[0], y=self.blood_xy[1],
                zIndex=self.z_blood, anim="pool", anim_time=(t - 11.2) * 1000.0,
            )
        else:
            self._prop("cutBloodPool", visible=False)
        if not self.explode and t >= 11.5:
            self._prop(
                "cutCigarette", visible=True, x=self.cig_xy[0], y=self.cig_xy[1],
                zIndex=self.z_cig, anim="spit", anim_time=(t - 11.5) * 1000.0,
            )
        else:
            self._prop("cutCigarette", visible=False)

    # ---- per-frame --------------------------------------------------------
    def update(self, now):
        if self.finished:
            return
        t = (now - self.t0) / 1000.0
        for i, (when, name) in enumerate(self.sounds):
            if i not in self._fired and t >= when:
                self._fired.add(i)
                self._play(name)
        if t >= 8.75:
            self.camera_focus = self.cigarette_pt
        elif t >= 6.3:
            self.camera_focus = self.shooter
        elif t >= 4.0:
            self.camera_focus = self.cigarette_pt
        if t >= 13.0:
            self._finish()
            return
        self._apply(t)

    def handle_keydown(self, key, now):
        t = (now - self.t0) / 1000.0
        if key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE, pygame.K_ESCAPE):
            if t < 8.75:  # skipping is cut off after 8.75s, like the script
                if not self.hold_hint:
                    self.hold_hint = True      # first press shows "Skip", second skips
                else:
                    self.skipped, self.explode = True, False
                    self._finish()

    def handle_pointer_down(self, x, y, now):
        self.handle_keydown(pygame.K_RETURN, now)

    def draw(self, screen, now):
        if self.hold_hint and not self.finished and (now - self.t0) / 1000.0 < 8.75:
            font = pygame.font.SysFont("arial", 36, bold=True)
            img = font.render("Skip [ Enter ]", True, (255, 255, 255))
            screen.blit(img, img.get_rect(bottomright=(screen.get_width() - 40, screen.get_height() - 40)))