"""Port of funkin.play.cutscene.VideoCutscene (week 7: ugh / guns / stress).

Plays assets/videos/<name>.mp4 with OpenCV frames + ffmpeg-extracted audio. If the file,
OpenCV or ffmpeg is missing it degrades (no video -> ends instantly, no ffmpeg -> silent),
so the song still starts. Hold ENTER/SPACE (or ESC) ~0.5s to skip, like the game.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile

import pygame

# (song_id, is_pico[, "end"]) -> video base name (vanilla scripts: ughCutscene, gunsCutscene, stressCutscene)
VIDEO_CUTSCENES = {
    ("ugh", False): "ughCutscene",
    ("guns", False): "gunsCutscene",
    ("stress", False): "stressCutscene",
    ("stress", True): "stressPicoCutscene",
}
VIDEO_DIRS = ("assets/videos/videos", "assets/videos", "assets/preload/videos", "assets/shared/videos", "videos")
SKIP_HOLD_MS = 500


def _mod_video(name):
    """A loaded mod's videos/<name>.* wins over the base game's file (Polymod overlay)."""
    try:
        from funkin.modding.PolymodHandler import PolymodHandler
        return PolymodHandler.find_video(name)
    except Exception:
        return None


def video_exists(name):
    """True if assets hold a video called <name> (same search as VideoCutscene itself)."""
    if _mod_video(name):
        return True
    here = os.path.dirname(os.path.abspath(__file__))
    for _ in range(8):
        for sub in VIDEO_DIRS:
            for ext in (".mkv", ".mp4", ".webm"):
                if os.path.exists(os.path.join(here, sub, name + ext)):
                    return True
        assets = os.path.join(here, "assets")
        if os.path.isdir(assets):
            for _dp, _dn, files in os.walk(assets):
                for fn in files:
                    if os.path.splitext(fn)[0].lower() == name.lower() and fn.lower().endswith(
                        (".mkv", ".mp4", ".webm", ".mov", ".avi", ".ogv")
                    ):
                        return True
            return False
        here = os.path.dirname(here)
    return False


def _srt(path):
    import re
    out = []
    try:
        blocks = open(path, encoding="utf-8").read().replace("\r", "").strip().split("\n\n")
    except OSError:
        return out
    ts = lambda s: sum(float(p.replace(",", ".")) * m for p, m in zip(s.split(":"), (3600, 60, 1))) * 1000
    for b in blocks:
        ln = b.split("\n")
        m = re.match(r"(\S+) --> (\S+)", ln[1]) if len(ln) > 2 else None
        if m:
            out.append((ts(m[1]), ts(m[2]), " ".join(ln[2:])))
    return out


class VideoCutscene:
    def __init__(self, name: str, now: int, data_root="data", video_dirs=None, path=None, **_):
        self.name, self.t0, self.finished = name, now, False
        self.cap = self.audio_file = self.frame = None
        self.hold_since = None
        self.subs = []
        here, roots = os.path.dirname(os.path.abspath(__file__)), []
        for _ in range(8):
            roots += [os.path.join(here, x) for x in VIDEO_DIRS]
            here = os.path.dirname(here)
        path = path or _mod_video(name) or next((os.path.join(d, name + ext) for d in (video_dirs or roots + list(VIDEO_DIRS))
                     for ext in (".mkv", ".mp4", ".webm") if os.path.exists(os.path.join(d, name + ext))), None)
        try:
            import cv2
            self.cv2 = cv2
            self.cap = cv2.VideoCapture(path) if path else None
        except ImportError:
            print("[VideoCutscene] OpenCV missing: run  pip install opencv-python")
            self.cap = None
        found = []
        d = os.path.dirname(os.path.abspath(__file__))
        for _ in range(8):                       # recursive hunt under any assets/ folder
            a = os.path.join(d, "assets")
            if os.path.isdir(a):
                for dp, _dn, fns in os.walk(a):
                    for fn in fns:
                        if fn.lower().endswith((".mkv", ".mp4", ".webm", ".mov", ".avi", ".ogv")):
                            found.append(os.path.join(dp, fn))
                break
            d = os.path.dirname(d)
        if not path:
            path = next((f for f in found if os.path.splitext(os.path.basename(f))[0].lower() == name.lower()), None)
            if path:
                self.cap = self.cv2.VideoCapture(path) if getattr(self, "cv2", None) else None
        if not path:
            print(f"[VideoCutscene] no video named {name} anywhere under assets/. Videos found: {found or 'NONE'}")
        elif self.cap is not None and not self.cap.isOpened():
            print(f"[VideoCutscene] OpenCV could not open {path} (codec?)")
        if not self.cap or not self.cap.isOpened():
            self.finished = True       # nothing to play -> go straight to the song
            return
        print(f"[VideoCutscene] playing {path}")
        self._load_subtitles(path)
        self.fps = self.cap.get(cv2.CAP_PROP_FPS) or 30.0
        self._start_audio(path)

    @staticmethod
    def _ffmpeg():
        exe = shutil.which("ffmpeg")
        if exe:
            return exe
        try:
            import imageio_ffmpeg
            return imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            return None

    def _load_subtitles(self, path):
        """A sidecar <video>.srt wins; otherwise the first text subtitle track inside the
        video (English preferred) is pulled out with ffmpeg. Bitmap tracks can't be read."""
        from funkin.play import Subtitles
        self.subs = []
        if not Subtitles.enabled():
            return
        cues = []
        sidecar = os.path.splitext(path)[0] + ".srt"
        if os.path.exists(sidecar):
            cues = Subtitles.load_file(sidecar)
        else:
            cues = self._embedded_subtitles(path)
        self.subs = [(c.start, c.end, c.text) for c in cues]
        print(f"[VideoCutscene] {len(self.subs)} subtitle cues for {self.name}")

    def _embedded_subtitles(self, path):
        import re
        from funkin.play import Subtitles
        exe = self._ffmpeg()
        if not exe:
            return []
        try:
            info = subprocess.run([exe, "-hide_banner", "-i", path], capture_output=True,
                                  text=True, timeout=60).stderr
        except (subprocess.SubprocessError, OSError):
            return []
        tracks = re.findall(r"Stream #0:(\d+)(?:\((\w+)\))?[^\n]*?: Subtitle: (\w+)", info)
        text_tracks = [(i, lang, codec) for i, lang, codec in tracks
                       if codec not in ("hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle", "xsub")]
        if not text_tracks:
            print(f"[VideoCutscene] no text subtitle track in {os.path.basename(path)}"
                  + (f" (only bitmap: {[t[2] for t in tracks]})" if tracks else ""))
            return []
        index = next((i for i, lang, _c in text_tracks if lang in ("eng", "en")), text_tracks[0][0])
        tmp = os.path.join(tempfile.gettempdir(), f"funkin_{self.name}_subs.srt")
        try:
            r = subprocess.run([exe, "-y", "-loglevel", "error", "-i", path, "-map", f"0:{index}",
                                "-c:s", "srt", tmp], capture_output=True, text=True, timeout=120)
            if r.returncode != 0 or not os.path.exists(tmp):
                print(f"[VideoCutscene] could not extract subtitles: {r.stderr.strip()[:300]}")
                return []
        except (subprocess.SubprocessError, OSError) as e:
            print(f"[VideoCutscene] subtitle extraction failed: {e!r}")
            return []
        return Subtitles.load_file(tmp, strip_ass=True)

    def _start_audio(self, path):
        """Extract the video's audio to a wav (played when the picture starts)."""
        self.audio_file = None
        exe = self._ffmpeg()
        if not exe:
            print("[VideoCutscene] no ffmpeg found, so the video will be silent. "
                  "Fix: pip install imageio-ffmpeg   (or install ffmpeg and add it to PATH)")
            return
        if not pygame.mixer.get_init():
            print("[VideoCutscene] pygame mixer is not initialised, so no audio")
            return
        tmp = os.path.join(tempfile.gettempdir(), f"funkin_{self.name}.wav")
        try:
            r = subprocess.run([exe, "-y", "-loglevel", "error", "-i", path, "-vn",
                                "-acodec", "pcm_s16le", "-ar", "44100", "-ac", "2", tmp],
                               capture_output=True, text=True, timeout=120)
            if r.returncode != 0 or not os.path.exists(tmp):
                print(f"[VideoCutscene] ffmpeg could not extract audio: {r.stderr.strip()[:300]}")
                return
            self.audio_file = tmp
        except (subprocess.SubprocessError, OSError) as e:
            print(f"[VideoCutscene] audio extraction failed: {e!r}")

    def _play_audio(self):
        if not self.audio_file:
            return
        try:
            pygame.mixer.music.stop()
            pygame.mixer.music.load(self.audio_file)
            pygame.mixer.music.set_volume(1.0)
            pygame.mixer.music.play()
        except pygame.error as e:
            print(f"[VideoCutscene] could not play extracted audio: {e!r}")

    @property
    def done(self):
        return self.finished

    def _finish(self):
        self.finished = True
        if self.cap:
            self.cap.release()
        if pygame.mixer.get_init():
            pygame.mixer.music.stop()

    def update(self, now):
        if self.finished:
            return
        if not getattr(self, "_started", False):   # audio extraction took time: sync clock now
            self._started, self.t0 = True, now
            self._play_audio()
        if self.hold_since is not None and now - self.hold_since >= SKIP_HOLD_MS:
            return self._finish()
        target = int((now - self.t0) * self.fps / 1000)
        pos = int(self.cap.get(self.cv2.CAP_PROP_POS_FRAMES))
        while pos <= target:                       # catch up to wall clock
            ok, bgr = self.cap.read()
            if not ok:
                return self._finish()
            pos += 1
            self.frame = self.cv2.cvtColor(bgr, self.cv2.COLOR_BGR2RGB)

    def handle_keydown(self, key, now):
        if key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE, pygame.K_ESCAPE):
            self.hold_since = self.hold_since or now

    def handle_keyup(self, key, now):
        self.hold_since = None

    def handle_pointer_down(self, x, y, now):
        self.hold_since = self.hold_since or now

    def draw(self, screen, now):
        screen.fill((0, 0, 0))
        if self.frame is not None:
            h, w = self.frame.shape[:2]
            surf = pygame.image.frombuffer(self.frame.tobytes(), (w, h), "RGB")
            sw, sh = screen.get_size()
            k = min(sw / w, sh / h)
            surf = pygame.transform.smoothscale(surf, (int(w * k), int(h * k)))
            screen.blit(surf, surf.get_rect(center=(sw // 2, sh // 2)))
        if self.subs:
            from funkin.play import Subtitles
            if Subtitles.enabled():
                t = now - self.t0
                shown = [txt for a, b, txt in self.subs if a <= t <= b]
                if shown:
                    Subtitles.draw(screen, "\n".join(reversed(shown)), "bottom", (0.0, 40.0))
