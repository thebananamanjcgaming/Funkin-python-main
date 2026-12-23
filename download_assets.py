import os
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

if os.name == "nt":
    import msvcrt
else:
    import select
    import termios
    import tty

print("ONLY UTILIZE THIS TOOL IF YOU CANNOT SUPPLY YOUR OWN FNF GAME ASSETS | PRESS K TO SKIP TO THE NEXT PART")
print("initializing TBMJCG's git-ripper v2")

OWNER = "FunkinCrew"
REPO = "funkin.assets"
BRANCH = "main"
REPO_ZIP_URL = "/".join(["https://github.com", OWNER, REPO, "archive", "refs", "heads", f"{BRANCH}.zip"])

# GitHub branch zips omit Content-Length; this fallback shows an approximate total if unknown
ESTIMATED_TOTAL_MB = 850.0
SKIP_PREFIXES = ()

if getattr(sys, "frozen", False):
    ROOT_DIR = Path(sys.executable).resolve().parent
else:
    ROOT_DIR = Path(__file__).resolve().parent

ASSETS_DIR = ROOT_DIR / "assets"


def _k_pressed() -> bool:
    """Non-blocking check to see if the user pressed K."""
    if os.name == "nt":
        while msvcrt.kbhit():
            ch = msvcrt.getwch()
            if ch.lower() == "k":
                return True
        return False
    else:
        if select.select([sys.stdin], [], [], 0)[0]:
            ch = sys.stdin.read(1)
            return ch.lower() == "k"
        return False


def ensure_assets(force: bool = False):
    if _k_pressed():
        print("\nSkipped by user (pressed K).")
        sys.exit(0)

    if ASSETS_DIR.exists() and any(ASSETS_DIR.iterdir()) and not force:
        print(f"Assets already present at {ASSETS_DIR}")
        return

    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    tmp_zip = Path(tempfile.gettempdir()) / "funkin_assets_main.zip"

    req = urllib.request.Request(
        REPO_ZIP_URL,
        headers={"User-Agent": "Mozilla/5.0"}
    )

    old_term_settings = None
    if os.name != "nt" and sys.stdin.isatty():
        old_term_settings = termios.tcgetattr(sys.stdin)
        tty.setcbreak(sys.stdin.fileno())

    try:
        with urllib.request.urlopen(req) as response, open(tmp_zip, "wb") as out_file:
            total_size = int(response.headers.get("Content-Length", 0))
            mb_total = total_size / (1024 * 1024) if total_size > 0 else 0.0
            downloaded = 0
            last_print = 0

            while True:
                if _k_pressed():
                    print("\nDownload skipped by user (pressed K).")
                    sys.exit(0)

                chunk = response.read(1024 * 512)  # 512 KB
                if not chunk:
                    break
                out_file.write(chunk)
                downloaded += len(chunk)

                if downloaded - last_print >= 5 * 1024 * 1024:  # Update every 5 MB
                    mb_done = downloaded / (1024 * 1024)
                    if mb_total > 0:
                        pct = min(100.0, (mb_done / mb_total) * 100)
                        sys.stdout.write(f"\rDownloading: {mb_done:.1f} / {mb_total:.1f} MB ({pct:5.1f}%)   ")
                    else:
                        sys.stdout.write(f"\rDownloading: {mb_done:.1f} / ~{ESTIMATED_TOTAL_MB:.1f} MB   ")
                    sys.stdout.flush()
                    last_print = downloaded

        final_mb = downloaded / (1024 * 1024)
        print(f"\rDownloading: {final_mb:.1f} / {final_mb:.1f} MB (100.0%)   ")
        print("Extracting...")

        with zipfile.ZipFile(tmp_zip, "r") as zip_ref:
            names = zip_ref.namelist()
            first_root = names[0].split("/")[0] + "/" if names and "/" in names[0] else ""
            has_wrapper = bool(first_root) and all(n.startswith(first_root) for n in names)
            top_prefix = first_root if has_wrapper else ""

            for member in zip_ref.infolist():
                if _k_pressed():
                    print("\nExtraction skipped by user (pressed K).")
                    sys.exit(0)

                if member.is_dir():
                    continue
                rel_path = member.filename[len(top_prefix):] if top_prefix else member.filename
                if not rel_path or rel_path.startswith(SKIP_PREFIXES):
                    continue

                target_path = ASSETS_DIR / rel_path
                target_path.parent.mkdir(parents=True, exist_ok=True)
                with zip_ref.open(member) as src, open(target_path, "wb") as dst:
                    shutil.copyfileobj(src, dst)

        print(f"Done! Assets ready at {ASSETS_DIR}")
    finally:
        if old_term_settings is not None:
            termios.tcsetattr(sys.stdin, termios.TCSADRAIN, old_term_settings)
        if tmp_zip.exists():
            tmp_zip.unlink()


if __name__ == "__main__":
    ensure_assets()