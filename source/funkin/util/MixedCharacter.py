"""Mixed-format characters: an Animate-atlas definition whose idle is a Sparrow/packer sheet.

Funkadelix's bffunk is one (renderType "multianimateatlas", but idle/sing poses set
"renderType": "sparrow"). Every other character returns None here and is handled as before.
"""

SHEET_TYPES = ("sparrow", "packer")


def idle_size(renderer, definition: dict) -> tuple[float, float] | None:
    """Scaled idle box of a mixed-format character, or None if this isn't one."""
    if definition.get("renderType") not in ("animateatlas", "multianimateatlas"):
        return None
    idle = renderer._find_character_animation(definition, "idle")
    if idle is None or idle.get("renderType") not in SHEET_TYPES:
        return None
    path = idle.get("assetPath", definition.get("assetPath"))
    prefix = idle.get("prefix")
    if not path or not prefix:
        return None
    load = renderer._load_packer_atlas if idle["renderType"] == "packer" else renderer._load_atlas
    atlas = load(path)
    frames = renderer._find_frames(atlas[1], prefix) if atlas else None
    if not frames:
        return None
    width, height = frames[0].box_size
    scale = float(definition.get("scale", 1.0))
    return width * scale, height * scale
