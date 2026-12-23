"""Options menu: Preferences, Controls, Lag Adjustment and Clear Save Data.

Ports OptionsState.hx / PreferencesMenu.hx / ControlsMenu.hx / OffsetMenu.hx /
SaveDataMenu.hx and the Checkbox / Enum / Number preference items.
"""

from __future__ import annotations

import array
import math

import pygame

from funkin.save.Preferences import DEFAULTS, Preferences
from funkin.save.Save import Save
from funkin.util.AssetRenderer import AssetRenderer
from funkin.util.MathUtil import smooth_lerp_precision

HOLD_DELAY_MS = 300  # NumberPreferenceItem.HOLD_DELAY
CHANGE_RATE_MS = 80  # NumberPreferenceItem.CHANGE_RATE
CALIBRATION_BPM = 100.0
CALIBRATION_TAPS_NEEDED = 8
LANES = (("LEFT", "NOTE LEFT"), ("DOWN", "NOTE DOWN"), ("UP", "NOTE UP"), ("RIGHT", "NOTE RIGHT"))

WHITE, GREY, YELLOW = (255, 255, 255), (170, 170, 190), (255, 230, 120)


def _check(label, key, desc):
    return {"kind": "check", "label": label, "key": key, "desc": desc}


def _number(label, key, desc, lo, hi, step, fmt="{}"):
    return {"kind": "number", "label": label, "key": key, "desc": desc,
            "min": lo, "max": hi, "step": step, "fmt": fmt}


def _enum(label, key, desc, choices):
    return {"kind": "enum", "label": label, "key": key, "desc": desc, "choices": choices}


def _button(label, action, desc=""):
    return {"kind": "button", "label": label, "action": action, "desc": desc}


PAGES: dict[str, list[dict]] = {
    "options": [
        _button("PREFERENCES", "page:preferences"),
        _button("CONTROLS", "page:controls"),
        _button("LAG ADJUSTMENT", "page:offsets"),
        _button("CLEAR SAVE DATA", "clear_save"),
        _button("EXIT", "exit"),
    ],
    "preferences": [
        _check("Downscroll", "downscroll", "When enabled, notes move downwards toward the strumline at the bottom of the screen."),
        _number("Strumline Background", "strumlineBackgroundOpacity", "Show a semi-transparent background behind the strumline.", 0, 100, 10, "{}%"),
        _check("Flashing Lights", "flashingLights", "When disabled, flashing effects are dampened. Useful for people with photosensitive epilepsy."),
        _check("Camera Zooms", "zoomCamera", "When enabled, the camera bounces during songs."),
        _check("Subtitles", "subtitles", "When enabled, subtitles appear during some songs and cutscenes."),
        _enum("Debug Display", "debugDisplay", "When enabled, FPS and other debug stats are displayed.", ("Advanced", "Simple", "Off")),
        _number("Debug Display BG", "debugDisplayBGOpacity", "Adjust the debug display's background opacity.", 0, 100, 10, "{}%"),
        _check("Pause on Unfocus", "autoPause", "When enabled, the game automatically pauses when losing focus."),
        _check("Launch in Fullscreen", "autoFullscreen", "When enabled, the game automatically starts up in fullscreen mode."),
        _check("Fullscreen", "_fullscreen", "Switch fullscreen on or off right now."),
        _check("Unlocked Framerate", "unlockedFramerate", "When enabled, the framerate is unlocked.\nThis setting is mutually exclusive with FPS."),
        _number("FPS", "framerate", "The maximum framerate that the game targets.\nThis setting is mutually exclusive with Unlocked Framerate.", 30, 500, 5),
    ],
    "controls": (
        [{"kind": "header", "label": "NOTES"}]
        + [{"kind": "rebind", "label": label, "lane": lane} for lane, label in LANES]
        + [_button("RESET TO DEFAULTS", "reset_controls"), _button("EXIT", "back")]
    ),
    "offsets": [
        _number("Offset", "globalOffset", "Global audio offset in milliseconds. Use calibration if you aren't sure.", -1500, 1500, 1, "{}ms"),
        _button("Reset Offset", "reset_offset", "Set the offset back to 0ms."),
        _button("Offset Calibration", "calibrate", "Tap any key in time with the clicks to measure your latency."),
        _button("EXIT", "back"),
    ],
}


def _make_click() -> pygame.mixer.Sound | None:
    """A short 1 kHz tick for the calibration metronome."""
    init = pygame.mixer.get_init()
    if not init or abs(init[1]) != 16 or init[1] > 0 and init[1] == 16:
        return None
    freq, _size, channels = init
    count = int(freq * 0.03)
    data = array.array("h")
    for i in range(count):
        value = int(20000 * math.sin(2 * math.pi * 1000 * i / freq) * (1 - i / count))
        data.extend([value] * channels)
    return pygame.mixer.Sound(buffer=data.tobytes())


class OptionsState:
    """Returns \"back\" / \"toggle_fullscreen\" from handle_event(), like before."""

    fullscreen = bool(Preferences.get("autoFullscreen"))

    def __init__(self, assets: AssetRenderer | None = None) -> None:
        self.assets = assets or AssetRenderer()
        self.page = "options"
        self._selected: dict[str, int] = {}
        self._cursor_x = 0  # which binding column on the controls page
        self._item_rects: list[tuple[pygame.Rect, int]] = []
        self._scroll: float | None = None
        self._last_tick: int | None = None
        self._tint: dict[tuple[int, int], pygame.Surface] = {}
        self._rebinding: tuple[str, int] | None = None
        self._prompt: dict | None = None
        self._calibration: dict | None = None
        self._hold: list | None = None  # [direction, key, pressed_at, last_change]
        self._click = None

    # ------------------------------------------------------------------ state
    @property
    def selected_index(self) -> int:
        return self._selected.get(self.page, self._first_selectable())

    @selected_index.setter
    def selected_index(self, value: int) -> None:
        self._selected[self.page] = value

    @property
    def captures_keys(self) -> bool:
        """True while a key press belongs to this menu (rebinding / tapping)."""
        return self._rebinding is not None or self._calibration is not None or self._prompt is not None

    def _items(self) -> list[dict]:
        return PAGES[self.page]

    def _first_selectable(self) -> int:
        return next((i for i, item in enumerate(PAGES[self.page]) if item["kind"] != "header"), 0)

    def _value(self, item: dict):
        if item["key"] == "_fullscreen":
            return type(self).fullscreen
        return Preferences.get(item["key"])

    # ------------------------------------------------------------------ input
    def handle_event(self, event: pygame.event.Event) -> str | None:
        if event.type == pygame.KEYUP and self._hold and event.key == self._hold[1]:
            self._hold = None
        if event.type == pygame.KEYDOWN:
            return self._on_key(event.key)
        if event.type == pygame.MOUSEMOTION and not self.captures_keys:
            self._select_at(event.pos)
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1 and not self.captures_keys:
            index = self._index_at(event.pos)
            if index is not None:
                if index != self.selected_index:
                    self.selected_index = index
                else:
                    return self._activate()
        return None

    def _on_key(self, key: int) -> str | None:
        now = pygame.time.get_ticks()
        if self._prompt is not None:
            return self._prompt_key(key)
        if self._rebinding is not None:
            self._rebind_key(key)
            return None
        if self._calibration is not None:
            return self._calibration_key(key, now)
        if key in (pygame.K_ESCAPE, pygame.K_BACKSPACE):
            return self._back()
        if key in (pygame.K_UP, pygame.K_w):
            self._move(-1)
        elif key in (pygame.K_DOWN, pygame.K_s):
            self._move(1)
        elif key in (pygame.K_LEFT, pygame.K_a):
            self._hold = [-1, key, now, now]
            return self._adjust(-1)
        elif key in (pygame.K_RIGHT, pygame.K_d):
            self._hold = [1, key, now, now]
            return self._adjust(1)
        elif key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            return self._activate()
        return None

    def _back(self) -> str | None:
        if self.page == "options":
            return "back"
        if self.page == "offsets":
            self._stop_calibration()
        self.page = "options"
        self._scroll = None
        return None

    def _move(self, amount: int) -> None:
        items = self._items()
        index = self.selected_index
        for _ in range(len(items)):
            index = (index + amount) % len(items)
            if items[index]["kind"] != "header":
                break
        self.selected_index = index

    def _adjust(self, direction: int) -> str | None:
        item = self._items()[self.selected_index]
        kind = item["kind"]
        if kind == "rebind":
            self._cursor_x = max(0, min(1, self._cursor_x + direction))
        elif kind == "check":
            return self._toggle(item)
        elif kind == "number":
            self._step_number(item, direction)
        elif kind == "enum":
            choices = item["choices"]
            current = self._value(item)
            index = choices.index(current) if current in choices else 0
            Preferences.set(item["key"], choices[(index + direction) % len(choices)])
        return None

    def _toggle(self, item: dict) -> str | None:
        if item["key"] == "_fullscreen":
            type(self).fullscreen = not type(self).fullscreen
            return "toggle_fullscreen"
        Preferences.set(item["key"], not Preferences.get(item["key"]))
        return None

    def _step_number(self, item: dict, direction: int) -> None:
        value = self._value(item) + direction * item["step"]
        value = max(item["min"], min(item["max"], value))
        Preferences.set(item["key"], int(value), flush=self._hold is None)
        if item["key"] == "globalOffset":
            self._push_offset()

    def _push_offset(self) -> None:
        from funkin.play.PlayState import PlayState

        PlayState.global_offset = float(Preferences.get("globalOffset"))

    def _activate(self) -> str | None:
        item = self._items()[self.selected_index]
        kind = item["kind"]
        if kind == "check":
            return self._toggle(item)
        if kind == "rebind":
            self._rebinding = (item["lane"], self._cursor_x)
            return None
        if kind != "button":
            return None
        action = item["action"]
        if action.startswith("page:"):
            self.page = action[5:]
            self._scroll = None
        elif action in ("exit",):
            return "back"
        elif action == "back":
            return self._back()
        elif action == "clear_save":
            self._prompt = {"text": ["This will delete", "ALL your save data.", "Are you sure?"],
                            "yes": "Delete", "choice": 1, "do": self._clear_save}
        elif action == "reset_controls":
            Preferences.reset_note_keys()
            self._reload_keys()
        elif action == "reset_offset":
            Preferences.set("globalOffset", 0)
            self._push_offset()
        elif action == "calibrate":
            self._start_calibration()
        return None

    # ------------------------------------------------------------------ controls page
    def _rebind_key(self, key: int) -> None:
        lane, column = self._rebinding  # type: ignore[misc]
        self._rebinding = None
        if key == pygame.K_ESCAPE:
            return
        keys = Preferences.get("noteKeys")
        old = keys[lane][column]
        if key == pygame.K_BACKSPACE:
            keys[lane][column] = 0
        else:
            for other_lane, bound in keys.items():  # replaceBinding(): swap with the user
                for i, existing in enumerate(bound):
                    if existing == key:
                        bound[i] = old
            keys[lane][column] = key
        Preferences.set("noteKeys", keys)
        self._reload_keys()

    @staticmethod
    def _reload_keys() -> None:
        from funkin.play.PlayState import reload_lane_keys

        reload_lane_keys()

    # ------------------------------------------------------------------ save data prompt
    def _prompt_key(self, key: int) -> str | None:
        prompt = self._prompt
        assert prompt is not None
        if key in (pygame.K_LEFT, pygame.K_RIGHT, pygame.K_a, pygame.K_d):
            prompt["choice"] = 1 - prompt["choice"]
        elif key == pygame.K_ESCAPE:
            self._prompt = None
        elif key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            self._prompt = None
            if prompt["choice"] == 0:
                prompt["do"]()
        return None

    def _clear_save(self) -> None:
        Save.instance().clear_data()
        self._reload_keys()
        self._push_offset()
        self.page = "options"

    # ------------------------------------------------------------------ calibration
    def _start_calibration(self) -> None:
        if self._click is None:
            self._click = _make_click()
        self._calibration = {
            "start": pygame.time.get_ticks(), "beat_ms": 60000.0 / CALIBRATION_BPM,
            "lead_in": 1500, "next_click": 0, "taps": [], "message": "Tap to the beat!",
        }

    def _stop_calibration(self) -> None:
        self._calibration = None

    def _beat_time(self, n: int) -> float:
        c = self._calibration
        return c["start"] + c["lead_in"] + n * c["beat_ms"]

    def _calibration_key(self, key: int, now: int) -> str | None:
        c = self._calibration
        if key == pygame.K_ESCAPE:
            self._stop_calibration()
            return None
        taps = c["taps"]
        if key in (pygame.K_RETURN, pygame.K_KP_ENTER) and len(taps) >= CALIBRATION_TAPS_NEEDED:
            Preferences.set("globalOffset", int(round(sum(taps) / len(taps))))
            self._push_offset()
            self._stop_calibration()
            return None
        if now < c["start"] + c["lead_in"] - c["beat_ms"] / 2:
            return None
        n = round((now - c["start"] - c["lead_in"]) / c["beat_ms"])
        diff = self._beat_time(n) - now  # > 0: early, < 0: late (OffsetMenu.hx)
        if abs(diff) > c["beat_ms"] / 2:
            return None
        taps.append(diff)
        del taps[:-12]
        average = sum(taps) / len(taps)
        c["message"] = ("Early!" if diff > 0 else "Late!") + "\n{}ms".format(int(diff)) + "\nAvg: {}ms".format(int(average))
        return None

    # ------------------------------------------------------------------ drawing
    def draw(self, screen: pygame.Surface, now_tick: int) -> None:
        self._draw_background(screen)
        elapsed = 0.0 if self._last_tick is None else max(0.0, (now_tick - self._last_tick) / 1000.0)
        self._last_tick = now_tick
        if self._calibration is not None:
            self._draw_calibration(screen, now_tick)
            return
        self._update_hold(now_tick)
        width, height = screen.get_size()
        items = self._items()
        selected = self.selected_index
        if self._scroll is None:
            self._scroll = float(selected)
        else:
            self._scroll = smooth_lerp_precision(self._scroll, float(selected), elapsed, 0.451)
        menu_page = self.page == "options"
        spacing = 100 if menu_page else 78
        self._item_rects = []
        for index, item in enumerate(items):
            y = round(height // 2 - 20 + (index - self._scroll) * spacing)
            if y < -80 or y > height + 80:
                continue
            rect = self._draw_item(screen, item, y, index == selected, menu_page)
            if item["kind"] != "header":
                self._item_rects.append((rect, index))
        desc = items[selected].get("desc", "")
        if desc and not menu_page:
            self._draw_description(screen, desc)
        hint = "UP / DOWN  SELECT     LEFT / RIGHT  CHANGE     ENTER  CONFIRM     ESC  BACK"
        screen.blit(self.assets.font(17).render(hint, True, (220, 220, 235)), (24, height - 27))
        if self._rebinding is not None:
            self._draw_box(screen, ["Press any key to rebind", "", "Backspace to unbind", "Escape to cancel"], None)
        elif self._prompt is not None:
            self._draw_box(screen, self._prompt["text"] + [""], self._prompt)

    def _draw_item(self, screen, item, y, selected, menu_page) -> pygame.Rect:
        width = screen.get_width()
        color = WHITE if selected else GREY
        kind = item["kind"]
        font = self.assets.font(40 if menu_page else 34)
        if kind == "header":
            text = self.assets.font(28).render(item["label"], True, YELLOW)
            rect = text.get_rect(center=(width // 2, y))
            screen.blit(text, rect)
            return rect
        label = font.render(item["label"], True, color)
        if menu_page or kind == "button":
            rect = label.get_rect(center=(width // 2, y))
            screen.blit(label, rect)
            return rect
        left = 120 + (30 if selected else 0)
        rect = label.get_rect(midleft=(left, y))
        screen.blit(label, rect)
        if kind == "check":
            box = pygame.Rect(0, 0, 40, 40)
            box.midleft = (rect.right + 40, y)
            pygame.draw.rect(screen, color, box, width=4, border_radius=4)
            if self._value(item):
                pygame.draw.lines(screen, YELLOW, False, [(box.x + 8, box.centery), (box.x + 17, box.bottom - 9), (box.right - 7, box.y + 8)], 6)
            rect = rect.union(box)
        elif kind == "rebind":
            names = Preferences.get("noteKeys")[item["lane"]]
            x = max(rect.right + 60, width // 2)
            for column, key in enumerate(names):
                active = selected and column == self._cursor_x
                name = pygame.key.name(key).upper() if key else "---"
                cell = self.assets.font(26).render(name, True, YELLOW if active else GREY)
                cell_rect = cell.get_rect(midleft=(x + column * 230, y))
                if active:
                    pygame.draw.rect(screen, YELLOW, cell_rect.inflate(24, 12), width=3, border_radius=6)
                screen.blit(cell, cell_rect)
                rect = rect.union(cell_rect)
        else:
            value = self._value(item)
            text = item["fmt"].format(value) if kind == "number" else str(value)
            if kind in ("number", "enum") and selected:
                text = "<  " + text + "  >"
            shown = self.assets.font(30).render(text, True, YELLOW)
            shown_rect = shown.get_rect(midleft=(max(rect.right + 40, width // 2 + 80), y))
            screen.blit(shown, shown_rect)
            rect = rect.union(shown_rect)
        return rect

    def _draw_description(self, screen, text: str) -> None:
        width, height = screen.get_size()
        font = self.assets.font(24)
        lines: list[str] = []
        for paragraph in text.split("\n"):
            current = ""
            for word in paragraph.split():
                trial = (current + " " + word).strip()
                if font.size(trial)[0] > width - 120 and current:
                    lines.append(current)
                    current = word
                else:
                    current = trial
            lines.append(current)
        rendered = [font.render(line, True, WHITE) for line in lines]
        box = pygame.Surface((width - 80, 18 + 28 * len(rendered)), pygame.SRCALPHA)
        box.fill((0, 0, 0, 153))
        top = height - 40 - box.get_height()
        screen.blit(box, (40, top))
        for i, line in enumerate(rendered):
            screen.blit(line, line.get_rect(midtop=(width // 2, top + 9 + 28 * i)))

    def _draw_box(self, screen, lines, prompt) -> None:
        width, height = screen.get_size()
        veil = pygame.Surface((width, height), pygame.SRCALPHA)
        veil.fill((0, 0, 0, 170))
        screen.blit(veil, (0, 0))
        box = pygame.Rect(0, 0, 640, 80 + 44 * len(lines))
        box.center = (width // 2, height // 2)
        pygame.draw.rect(screen, (250, 253, 109), box, border_radius=10)
        pygame.draw.rect(screen, (20, 20, 30), box.inflate(-12, -12), border_radius=8)
        for i, line in enumerate(lines):
            text = self.assets.font(34).render(line, True, WHITE)
            screen.blit(text, text.get_rect(center=(box.centerx, box.y + 50 + 44 * i)))
        if prompt is not None:
            for column, label in enumerate((prompt["yes"], "Cancel")):
                text = self.assets.font(34).render(label, True, YELLOW if prompt["choice"] == column else GREY)
                screen.blit(text, text.get_rect(center=(box.centerx + (-120 if column == 0 else 120), box.bottom - 38)))

    def _draw_calibration(self, screen, now_tick: int) -> None:
        c = self._calibration
        width, height = screen.get_size()
        while now_tick >= self._beat_time(c["next_click"]):  # metronome
            if self._click is not None and now_tick - self._beat_time(c["next_click"]) < 100:
                self._click.play()
            c["next_click"] += 1
        receptor_y = height - 150
        pixels_per_ms = 0.25
        pygame.draw.circle(screen, WHITE, (width // 2, receptor_y), 46, width=6)
        first = c["next_click"] - 1
        for n in range(max(0, first), first + 8):
            y = receptor_y - (self._beat_time(n) - now_tick) * pixels_per_ms
            if -60 < y < height:
                pygame.draw.circle(screen, (255, 90, 160), (width // 2, round(y)), 34)
        taps = c["taps"]
        lines = [c["message"]]
        if taps:
            lines.append("Current offset: {}ms".format(int(sum(taps) / len(taps))))
        lines.append("Taps {}/{}   ENTER apply   ESC cancel".format(min(len(taps), CALIBRATION_TAPS_NEEDED), CALIBRATION_TAPS_NEEDED))
        y = 90
        for line in "\n".join(lines).split("\n"):
            text = self.assets.font(36).render(line, True, WHITE)
            screen.blit(text, text.get_rect(center=(width // 2, y)))
            y += 48

    def _update_hold(self, now_tick: int) -> None:
        """Holding LEFT/RIGHT on a number repeats it (NumberPreferenceItem)."""
        hold = self._hold
        if hold is None:
            return
        if not pygame.key.get_pressed()[hold[1]]:
            self._hold = None
            Save.instance().flush()
            return
        item = self._items()[self.selected_index]
        if item["kind"] == "number" and now_tick - hold[2] >= HOLD_DELAY_MS and now_tick - hold[3] >= CHANGE_RATE_MS:
            hold[3] = now_tick
            self._step_number(item, hold[0])

    def _draw_background(self, screen: pygame.Surface) -> None:
        width, height = screen.get_size()
        background = self.assets.load_image("preload:menuBG")
        if background is None:
            screen.fill((27, 16, 46))
            return
        target_width = round(width * 1.1)
        target_height = round(background.get_height() * target_width / background.get_width())
        scaled = self.assets.scaled_image("preload:menuBG", (target_width, target_height))
        if scaled is not None:
            screen.blit(scaled, scaled.get_rect(center=(width // 2, height // 2)))
        tint = self._tint.get(screen.get_size())
        if tint is None:
            tint = pygame.Surface(screen.get_size(), pygame.SRCALPHA)
            tint.fill((80, 34, 120, 55))
            self._tint[screen.get_size()] = tint
        screen.blit(tint, (0, 0))

    def _index_at(self, position) -> int | None:
        return next((i for rect, i in self._item_rects if rect.collidepoint(position)), None)

    def _select_at(self, position) -> None:
        index = self._index_at(position)
        if index is not None:
            self.selected_index = index
