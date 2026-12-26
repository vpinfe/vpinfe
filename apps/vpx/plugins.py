"""The plugins an installed Visual Pinball has, as each one's `plugin.cfg` names it.

The program loads them from two places: its own folder, then `plugins` in the settings
folder of its version. With one id in both, the program's copy is the one it loads.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import ini as vini


@dataclass(frozen=True)
class Plugin:
    id: str
    name: str = ""
    description: str = ""


def folder(bin_path: str) -> Path | None:
    """Where the program loads plugins from: inside the bundle on macOS, beside the
    program elsewhere. None where no program is named."""
    program = Path(str(bin_path or "").strip())
    if not program.name:
        return None
    for candidate in (program, *program.parents):
        if candidate.suffix.lower() == ".app":
            return candidate / "Contents" / "PlugIns"
    return program.parent / "plugins"


def installed(bin_path: str, settings_folder: Path | None = None) -> dict[str, Plugin] | None:
    """Every plugin the program loads, by id, or None where there is no program folder to
    read. A folder whose `plugin.cfg` names no id is not a plugin to the program.

    The settings folder's plugins count only where the program's own folder was read: a
    program that cannot be listed may hold plugins this would not show, so a part of the
    list is never given for the whole."""
    where = _plugins_folder(bin_path)
    if where is None:
        return None
    found: dict[str, Plugin] = {}
    added = settings_folder / "plugins" if settings_folder is not None else None
    for place in (where, added):
        if place is None:
            continue
        for manifest in sorted(place.glob("*/plugin.cfg")):
            one = _read(manifest)
            if one is not None:
                found.setdefault(one.id, one)
    return found


def _plugins_folder(bin_path: str) -> Path | None:
    """The program's plugins folder where there is one, looked for beside the path given
    and then beside where a link at that path leads."""
    for where in (folder(bin_path), folder(_resolved(bin_path))):
        if where is not None and where.is_dir():
            return where
    return None


def _resolved(bin_path: str) -> str:
    given = str(bin_path or "").strip()
    try:
        return str(Path(given).resolve()) if given else ""
    except OSError:
        return given


def present(bin_path: str, settings_folder: Path | None = None, *,
            predates_plugins: bool = False) -> frozenset[str] | None:
    """The ids of the plugins the program loads, or None where they cannot be read. A
    program with no plugins folder has none only when its build is known to predate
    plugins; otherwise the folder may be somewhere this path does not lead to, as with a
    wrapper script."""
    found = installed(bin_path, settings_folder)
    if found is not None:
        return frozenset(found)
    program = Path(str(bin_path or "").strip())
    return frozenset() if predates_plugins and program.name and program.exists() else None


def _read(manifest: Path) -> Plugin | None:
    try:
        said = vini.parse(manifest.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return None

    def given(key: str) -> str:
        return (said.value(f"configuration.{key}") or "").strip().strip('"')

    return Plugin(given("id"), given("name"), given("description")) if given("id") else None
