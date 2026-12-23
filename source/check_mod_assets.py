"""Prints everything the engine detects in your mods: every script, every texture atlas, atlas cutscenes.

    python check_mod_assets.py            # the mods/ folder (or FNF_MODS)
    python check_mod_assets.py path/to/mod_folder [more folders ...]
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

from funkin.modding import AssetScanner  # noqa: E402
from funkin.modding.PolymodHandler import PolymodHandler  # noqa: E402


def main(dirs):
    if not dirs:
        PolymodHandler.load_enabled_mods()
        dirs = PolymodHandler.loaded_mod_dirs
    index = AssetScanner.scan(dirs)
    PolymodHandler.loaded_mod_dirs, PolymodHandler._asset_index = list(dirs), index
    print(f"\n== {len(index.scripts)} script(s)")
    for s in index.scripts:
        print(f"  {','.join(sorted(s.kinds)) or '-':14} {os.path.relpath(s.path, s.mod_dir)}"
              + (f"   id={s.super_id}" + (f"/{s.variation}" if s.variation else "") if s.super_id else ""))
    print(f"\n== {len(index.animate)} Adobe Animate atlas(es)")
    for a in index.animate.values():
        maps = ", ".join(f"{os.path.basename(j)}+{os.path.basename(p)}" for j, p in a.spritemaps)
        print(f"  {a.key or '(root)':46} {os.path.basename(a.animation)} | {maps} | {a.frames}f @ {a.fps:g}fps")
    print(f"\n== {len(index.sheets)} Sparrow / JSON atlas(es)")
    for a in index.sheets.values():
        print(f"  {a.key:46} {a.kind:8} {os.path.basename(a.data)} + {os.path.basename(a.image)}")
    print("\n== atlas cutscenes found in song scripts")
    from funkin.play.cutscene.AtlasCutscene import build_spec
    found = False
    for s in index.scripts_of("song"):
        spec = build_spec(s.super_id, s.variation, index) if s.super_id else None
        if spec:
            found = True
            print(f"  {s.super_id}{'/' + s.variation if s.variation else ''}: {spec['mode']} | atlas {spec['atlas']} | "
                  f"{len(spec['events'])} events | story only: {spec['story_only']}")
    if not found:
        print("  none")
    print("\n== animated intros found in song scripts (onCountdownStart)")
    from funkin.play.cutscene.ScriptIntro import script_intro
    found = False
    for s in index.scripts_of("song"):
        cfg = script_intro(s.super_id, s.variation, index) if s.super_id else None
        if cfg:
            found = True
            print(f"  {s.super_id}{'/' + s.variation if s.variation else ''}: opponent '{cfg['animation']}' | "
                  f"{len(cfg['events'])} events | {cfg['duration']:g}s | story only: {cfg['storyOnly']}")
    if not found:
        print("  none")


if __name__ == "__main__":
    main(sys.argv[1:])
