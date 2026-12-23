"""Subtitles for songs, scripted sounds and video cutscenes (gated by the "Subtitles" option).

Port of funkin.play.components.Subtitles + funkin.util.SRTUtil.

Song subtitles are Paths.srt('songs/<song id>/subtitles/song-lyrics[-<variation>]'), i.e.

    assets/data/songs/<song id>/subtitles/song-lyrics.srt          (default variation)
    assets/data/songs/<song id>/subtitles/song-lyrics-<variation>.srt

and a loaded mod's copy of that path replaces the base game's. Scripts can assign a track to a sound
(blissful.hxc: assignSubtitles('subtitles/$lang/hi-cutie', sfx) -> assets/data/subtitles/<lang>/hi-cutie.srt);
see ``SubtitleTrack.for_key``. Times are milliseconds on the song/sound clock (the instrumental's own
time, not shifted by the global offset). Entries are drawn in SubtitleEntry id order with the newest on top,
and SRT text keeps its HTML tags ({i} is turned into <i>, like SRTParser.convertBracesToAngles).

Legacy fallbacks for hand-made files (default variation only): subtitles.srt/.json or any single file in
data/songs/<song id>/subtitles/, and the same names under songs/<song id>/.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

import pygame

CONVERT_BRACES_TO_ANGLES = True  # SRTParser.convertBracesToAngles
SUBTITLES_OFFSET = (0.0, 139.0)  # PlayState: new Subtitles(0, 139, alignment)
_ARROWS = ("-->", "->", "\u2014>", "\u2013>")
_ASS = re.compile(r"\{\\[^}]*\}")  # {\an8}-style override blocks (embedded video subtitle tracks)


@dataclass(frozen=True)
class Cue:
    start: float
    end: float
    text: str
    id: int = 0


def parse_timecode(t: str) -> float | None:
    """01:02:03,456 or 01:02:03.456 -> ms (SRTParser.parseTimecode); None if malformed."""
    parts = t.strip().replace(",", ".").split(":")
    if len(parts) != 3:
        return None
    try:
        hh, mm = int(parts[0]), int(parts[1])
        sec, _, frac = parts[2].partition(".")
        ss = int(sec)
        ms = int(frac[:3].ljust(3, "0")) if frac else 0
    except ValueError:
        return None
    return (hh * 3600 + mm * 60 + ss) * 1000.0 + ms


def parse_time_line(line: str):
    for arrow in _ARROWS:
        parts = line.split(arrow)
        if len(parts) == 2:
            start, end = parse_timecode(parts[0]), parse_timecode(parts[1])
            if start is None or end is None or start < 0 or end < 0:
                return None
            return start, end
    return None


def parse_srt(text: str, strip_ass: bool = False) -> list[Cue]:
    """SRTParser.parseFromString: blocks split on blank lines, optional numeric index, entries
    sorted by id. strip_ass drops {\\an8}-style overrides instead of converting braces."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if text.startswith("\ufeff"):
        text = text[1:]
    cues: list[Cue] = []
    for block in re.split(r"\n[ \t]*\n", text):
        block = block.strip()
        if not block:
            continue
        lines = block.split("\n")
        idx, number = 0, 0
        if lines[0].strip().isascii() and lines[0].strip().isdigit():
            number, idx = int(lines[0].strip()), 1
        if idx >= len(lines):
            continue
        times = parse_time_line(lines[idx])
        if times is None:
            continue
        body = "\n".join(lines[idx + 1:])
        if strip_ass:
            body = _ASS.sub("", body)
        elif CONVERT_BRACES_TO_ANGLES:
            body = body.replace("{", "<").replace("}", ">")
        cues.append(Cue(times[0], times[1], body, number))
    return sorted(cues, key=lambda c: c.id)


def parse_json(text: str) -> list[Cue]:
    data = json.loads(text.lstrip("\ufeff"))
    if isinstance(data, dict):
        data = data.get("cues", data.get("subtitles", []))
    cues: list[Cue] = []
    for n, item in enumerate(data if isinstance(data, list) else [], 1):
        if not isinstance(item, dict) or not isinstance(item.get("text"), str):
            continue
        start = item.get("start", item.get("time"))
        end = item.get("end")
        if end is None and isinstance(item.get("duration"), (int, float)) and isinstance(start, (int, float)):
            end = start + item["duration"]
        if isinstance(start, (int, float)) and isinstance(end, (int, float)):
            cues.append(Cue(float(start), float(end), item["text"].strip(), n))
    return cues


def load_file(path: Path, strip_ass: bool = False) -> list[Cue]:
    try:
        text = Path(path).read_text(encoding="utf-8")
        is_json = str(path).lower().endswith(".json") or (
            not str(path).lower().endswith(".srt") and text.lstrip("\ufeff").lstrip()[:1] in ("{", "[")
        )
        return parse_json(text) if is_json else parse_srt(text, strip_ass)
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        print(f"[subtitles] could not read {path}: {exc!r}")
        return []


def _find(directory: Path, stem: str, exts=(".srt", ".json", "")) -> Path | None:
    """A file called <stem><ext> in directory (case-insensitive)."""
    try:
        entries = [e for e in directory.iterdir() if e.is_file()]
    except OSError:
        return None
    for ext in exts:
        for entry in entries:
            if entry.name.lower() == stem.lower() + ext:
                return entry
    return None


def find_srt(asset_root, key: str) -> Path | None:
    """Paths.srt(key) = data/<key>.srt. A loaded mod's file wins over the base game's."""
    try:
        from funkin.modding.PolymodHandler import PolymodHandler
        mod = PolymodHandler.find_asset(f"data/{key}", (".srt",))
        if mod:
            return Path(mod)
    except Exception:
        pass
    rel = Path(*key.replace("\\", "/").split("/"))
    return _find(Path(asset_root) / "data" / rel.parent, rel.name, (".srt",))


def _find_in_folder(folder: Path, song_id: str) -> Path | None:
    for stem in ("subtitles", "default", song_id, "lyrics"):
        found = _find(folder, stem)
        if found is not None:
            return found
    try:
        loose = sorted(e for e in folder.iterdir() if e.is_file() and e.suffix.lower() in (".srt", ".json"))
    except OSError:
        return None
    return loose[0] if loose else None


class SubtitleTrack:
    """SubtitleEntry list (id order), looked up by the assigned sound's time."""

    def __init__(self, cues: list[Cue] | None = None) -> None:
        self.cues = sorted(cues or [], key=lambda c: c.id)

    def __bool__(self) -> bool:
        return bool(self.cues)

    def text_at(self, position_ms: float) -> str | None:
        # Subtitles.update(): every entry with start <= time <= end, each unshifted onto the list,
        # so the highest id ends up first (top line).
        shown = [c.text for c in self.cues if c.start <= position_ms <= c.end]
        return "\n".join(reversed(shown)) if shown else None

    @classmethod
    def for_key(cls, asset_root, key: str) -> "SubtitleTrack":
        """assignSubtitles(key, ...): data/<key>.srt (mods first)."""
        found = find_srt(asset_root, key)
        if found is None:
            return cls()
        track = cls(load_file(found))
        print(f"[subtitles] {key}: loaded {len(track.cues)} cues from {found}")
        return track

    @classmethod
    def for_key_any_lang(cls, asset_root, key: str) -> "SubtitleTrack":
        """for_key with $lang / ${lang} filled in: english, en, then any language folder that has the file
        (scripts read the language from the mod's own options, which the port doesn't have)."""
        if not re.search(r"\$\{?lang\}?", key):
            return cls.for_key(asset_root, key)
        for lang in ("english", "en"):
            track = cls.for_key(asset_root, re.sub(r"\$\{?lang\}?", lang, key))
            if track:
                return track
        head, tail = re.split(r"\$\{?lang\}?", key, maxsplit=1)
        roots = [Path(asset_root) / "data"]
        try:
            from funkin.modding.PolymodHandler import PolymodHandler
            roots = [Path(d) for d in PolymodHandler.find_dirs("data")][::-1] + roots
        except Exception:
            pass
        base = head.rstrip("/")
        for root in roots:
            try:
                langs = sorted(e.name for e in (root / base).iterdir() if e.is_dir())
            except OSError:
                continue
            for lang in langs:
                track = cls.for_key(asset_root, f"{head}{lang}{tail}")
                if track:
                    return track
        return cls()

    @classmethod
    def for_song(cls, asset_root, song_id: str, variation: str | None = None) -> "SubtitleTrack":
        if not song_id:
            print("[subtitles] chart has no song id; cannot look up subtitles")
            return cls()
        named = variation and variation != "default"
        key = f"songs/{song_id}/subtitles/song-lyrics" + (f"-{variation}" if named else "")
        found = find_srt(asset_root, key)
        if found is not None:
            track = cls(load_file(found))
            print(f"[subtitles] {song_id}: loaded {len(track.cues)} cues from {found}")
            return track
        root = Path(asset_root)
        if not named:  # hand-made legacy layouts
            for base in (root / "data" / "songs" / song_id, root / "songs" / song_id):
                folder = base / "subtitles"
                legacy = _find_in_folder(folder, song_id) if folder.is_dir() else _find(base, "subtitles")
                if legacy is not None:
                    track = cls(load_file(legacy))
                    print(f"[subtitles] {song_id}: loaded {len(track.cues)} cues from {legacy}")
                    return track
        print(f"[subtitles] {song_id}: no subtitles found (expected data/{key}.srt)")
        return cls()


def enabled() -> bool:
    try:
        from funkin.save.Preferences import Preferences
        return bool(Preferences.get("subtitles"))
    except Exception:
        return True


def game_alignment() -> str:
    """PlayState: SUBTITLES_TOP with downscroll, SUBTITLES_BOTTOM otherwise."""
    try:
        from funkin.save.Preferences import Preferences
        return "top" if Preferences.get("downscroll") else "bottom"
    except Exception:
        return "bottom"


_FONTS: dict[tuple, pygame.font.Font] = {}
_TOKEN = re.compile(r"<\s*(/?)\s*(b|i|u|font|br)\b([^>]*)>|([^<]+|<)", re.IGNORECASE)
_COLOR = re.compile(r"""color\s*=\s*["']?\s*(#[0-9a-fA-F]{6}|#[0-9a-fA-F]{3}|[a-zA-Z]+)""")
_NAMED = {"white": (255, 255, 255), "black": (0, 0, 0), "red": (255, 0, 0), "green": (0, 128, 0),
          "blue": (0, 0, 255), "yellow": (255, 255, 0), "cyan": (0, 255, 255),
          "magenta": (255, 0, 255), "orange": (255, 165, 0), "pink": (255, 192, 203),
          "gray": (128, 128, 128), "grey": (128, 128, 128), "purple": (128, 0, 128)}


def _font(size: int, bold: bool, italic: bool, underline: bool) -> pygame.font.Font:
    key = (size, bold, italic, underline)
    font = _FONTS.get(key)
    if font is None:
        try:  # "VCR OSD Mono" is assets/fonts/vcr.ttf in this port
            from funkin.util.AssetRenderer import DEFAULT_ASSET_ROOT
            path = DEFAULT_ASSET_ROOT / "fonts" / "vcr.ttf"
            font = pygame.font.Font(str(path), size) if path.is_file() else None
        except Exception:
            font = None
        if font is None:
            font = pygame.font.SysFont("couriernew,arial", size)
        font.set_bold(bold)
        font.set_italic(italic)
        font.set_underline(underline)
        _FONTS[key] = font
    return font


def _color(value: str):
    value = value.lower()
    if value in _NAMED:
        return _NAMED[value]
    if value.startswith("#"):
        h = value[1:]
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        try:
            return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
        except ValueError:
            pass
    return None


def _layout(text: str, size: int, max_width: int):
    """HTML-ish text (<b> <i> <u> <font color> <br>) -> lines of (word, style) runs, wrapped."""
    import html
    bold = italic = underline = 0
    colors: list = []
    lines: list[list[tuple[str, tuple]]] = [[]]
    for m in _TOKEN.finditer(text.replace("\r", "")):
        closing, tag, attrs, chunk = m.groups()
        if tag:
            tag = tag.lower()
            if tag == "br":
                lines.append([])
            elif tag == "b":
                bold = max(0, bold + (-1 if closing else 1))
            elif tag == "i":
                italic = max(0, italic + (-1 if closing else 1))
            elif tag == "u":
                underline = max(0, underline + (-1 if closing else 1))
            elif tag == "font":
                if closing:
                    if colors:
                        colors.pop()
                else:
                    cm = _COLOR.search(attrs)
                    colors.append(_color(cm.group(1)) if cm else None)
            continue
        style = (bool(bold), bool(italic), bool(underline),
                 next((c for c in reversed(colors) if c), (255, 255, 255)))
        for n, part in enumerate(html.unescape(chunk).split("\n")):
            if n:
                lines.append([])
            for word in re.findall(r"\S+|\s+", part):
                lines[-1].append((word, style))
    # greedy wrap on whitespace (Subtitles.hx itself never wraps, this only stops overflow)
    wrapped: list[list[tuple[str, tuple]]] = []
    for runs in lines:
        current: list[tuple[str, tuple]] = []
        width = 0
        for word, style in runs:
            w = _font(size, *style[:3]).size(word)[0]
            if current and not word.isspace() and width + w > max_width:
                while current and current[-1][0].isspace():
                    current.pop()
                wrapped.append(current)
                current, width = [], 0
            if not current and word.isspace():
                continue
            current.append((word, style))
            width += w
        while current and current[-1][0].isspace():
            current.pop()
        wrapped.append(current)
    return [l for l in wrapped if l]


def draw(screen: pygame.Surface, text: str, alignment: str = "bottom",
         offset: tuple[float, float] = (0.0, 0.0)) -> None:
    """Draw subtitle text the way funkin.play.components.Subtitles does: 30px VCR text,
    centred, on a black 50% box that hugs the text and sits on the bottom (or top) edge.
    ``offset`` is Subtitles.offsets ([x, y], in 1280x720 units)."""
    if not text:
        return
    sw, sh = screen.get_size()
    ratio = sw / 1280
    size = max(10, round(30 * ratio))
    lines = _layout(text, size, int(sw * 0.96))
    if not lines:
        return
    line_h = _font(size, False, False, False).get_linesize()
    widths = [sum(_font(size, *st[:3]).size(w)[0] for w, st in runs) for runs in lines]
    width, height = max(widths), line_h * len(lines)
    box = pygame.Surface((width, height), pygame.SRCALPHA)
    box.fill((0, 0, 0, 128))
    for row, (runs, line_w) in enumerate(zip(lines, widths)):
        x = (width - line_w) // 2
        for word, st in runs:
            img = _font(size, *st[:3]).render(word, True, st[3])
            box.blit(img, (x, row * line_h))
            x += img.get_width()
    x = (sw - width) // 2 + round(offset[0] * ratio)
    y = round(offset[1] * ratio) if alignment == "top" else sh - height - round(offset[1] * ratio)
    screen.blit(box, (x, y))
