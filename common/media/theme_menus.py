"""The stylesheet a theme names for VPinFE's menus in its `config.json`.

A theme names it under `menus` as `stylesheet`, a path inside the theme's own folder. A name
that is not a `.css` file there, or that leaves the folder, is no name at all.
"""

from __future__ import annotations

from pathlib import Path, PurePosixPath

BLOCK = "menus"
LOOK_KEY = "menus.look"
THEME_LOOK = "theme"
VPINFE_LOOK = "vpinfe"
LOOKS = (THEME_LOOK, VPINFE_LOOK)


def stylesheet(theme_dir: Path | None, config: dict | None) -> str:
    """The theme's menu stylesheet relative to its folder with `/` between parts, or "" when
    it names none it can use."""
    block = (config or {}).get(BLOCK)
    name = str(block.get("stylesheet") or "").strip() if isinstance(block, dict) else ""
    leaf = PurePosixPath(name.replace("\\", "/"))
    if theme_dir is None or not name or leaf.is_absolute() or ".." in leaf.parts or ":" in name:
        return ""
    if leaf.suffix.lower() != ".css":
        return ""
    path = theme_dir.joinpath(*leaf.parts)
    return leaf.as_posix() if path.is_file() and not path.is_symlink() else ""


def look_of(chosen: dict | None) -> str:
    """Which look the person picked: the theme's own unless they asked for VPinFE's."""
    return VPINFE_LOOK if (chosen or {}).get(LOOK_KEY) == VPINFE_LOOK else THEME_LOOK
