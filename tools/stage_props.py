"""List every prop a stage will draw, so a wrong texture can be matched to its prop.

    python tools/stage_props.py <stage_id> [<stage_id> ...]      (run from the project root)

For each prop (after the mod's stage script has run) it prints name, assetPath, the file it
resolves to, the image size, alpha, position, scale, zIndex and animations, then audit_stage().
A flat rectangle on screen is usually a "#RRGGBB" prop or a plain image with no atlas; the
'resolved' column shows which file (base game or mod) it really came from.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame  # noqa: E402

pygame.init()
pygame.display.set_mode((1280, 720))
from funkin.util.AssetRenderer import AssetRenderer  # noqa: E402


def main(stage_ids):
    r = AssetRenderer()
    for sid in stage_ids:
        stage = r._load_stage_data(sid)
        print("=" * 78)
        if stage is None:
            print(f"{sid}: stage data not found")
            continue
        print(f"{sid}  directory={stage.get('directory', 'shared')}  zoom={stage.get('cameraZoom')}")
        for role, c in (stage.get("characters") or {}).items():
            print(f"  char {role:4} pos={c.get('position')} scale={c.get('scale')} z={c.get('zIndex')}")
        print(f"  {'z':>6}  {'name':<22} {'alpha':>5}  {'pos':<16} {'scale':<14} asset -> resolved")
        for p in r._stage_props.get(sid, ()):
            path = p.get("assetPath", "")
            d = stage.get("directory", "shared")
            if isinstance(path, str) and path.startswith("#"):
                res = "(solid colour)"
            else:
                try:
                    f = r._resolve_path(path, ".png", d)
                    img = r.load_image(path, d)
                    res = f"{f}  {img.get_size() if img else 'MISSING'}"
                except Exception as e:  # keep listing
                    res = f"error {e!r}"
            anims = [a.get("name") for a in p.get("animations", []) if isinstance(a, dict)]
            flags = ("scriptOnly " if p.get("scriptOnly") else "") + (f"anims={anims} start={p.get('startingAnimation')}" if anims else "")
            print(f"  {float(p.get('zIndex', 0) or 0):>6.0f}  {str(p.get('name', '')):<22} {p.get('alpha', 1.0):>5}  "
                  f"{str(p.get('position')):<16} {str(p.get('scale')):<14} {path} -> {res} {flags}")
        report = r.audit_stage(sid)
        print("  audit_stage:", "clean" if not report else "")
        for line in report:
            print("   -", line)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1:])
