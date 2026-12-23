"""The backgrounds a theme names in its `config.json` for the screens shown while the
collections wheel is up.

A theme names them under `collection_screens` as `topper`, `backglass`, `scoreview` and
`playfield`, each an image or a silent looping video inside the theme's own folder. A name
that is not a file of the right type there, or that leaves the folder, is no name at all.
"""

from __future__ import annotations

from pathlib import Path, PurePosixPath

from common.config import collection_screen_choices as choices

from .media_specs import IMAGE_FAMILY, VIDEO_FAMILY

BLOCK = "collection_screens"
SCREENS = (*choices.SCREENS, choices.PLAYFIELD)


def _inside(theme_dir: Path, name: str) -> str:
    leaf = PurePosixPath(name.replace("\\", "/"))
    if not name or leaf.is_absolute() or ".." in leaf.parts or ":" in name:
        return ""
    if leaf.suffix.lower() not in (*IMAGE_FAMILY, *VIDEO_FAMILY):
        return ""
    path = theme_dir.joinpath(*leaf.parts)
    return leaf.as_posix() if path.is_file() and not path.is_symlink() else ""


def is_video(relative: str) -> bool:
    return PurePosixPath(relative).suffix.lower() in VIDEO_FAMILY


def files(theme_dir: Path | None, config: dict | None) -> dict[str, str]:
    """The file the theme names for each screen, relative to its folder with `/` between
    parts; a screen it names nothing usable for maps to ""."""
    block = (config or {}).get(BLOCK)
    named = block if isinstance(block, dict) else {}
    return {screen: _inside(theme_dir, str(named.get(screen) or "").strip())
            if theme_dir is not None else ""
            for screen in SCREENS}


def draws_its_own(config: dict | None) -> bool:
    """Whether the theme turned core's behavior off: it draws its own screens or none."""
    block = (config or {}).get(BLOCK)
    return isinstance(block, dict) and block.get("enabled") is False
