"""What the Folders page asks of the PinMAME Folder: how it stands, the folder VPX
already reads that could become it, and this device's path to the library's when the
library is on another device."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

from common import mounts
from common.config.paths import get_ini_config
from common.devices import serving
from common.games import launcher_ops, launchers, pinmame_folder, remote_library

logger = logging.getLogger("vpinfe.common.games.pinmame_folder_ops")


def describe() -> dict[str, Any]:
    """The folder as this install has it, and what could fill it in where it is empty."""
    folder = pinmame_folder.configured()
    if not folder:
        return {"path": "", "state": "", "reason": "", "roms": 0, "origin": None,
                "under": "", "offer": _offer(), "suggest": _suggest()}
    state = pinmame_folder.look(folder)
    where = _origin(folder)
    return {"path": folder, "state": state.state, "reason": state.reason,
            "roms": pinmame_folder.rom_count(folder) if state.reachable else 0,
            "origin": where[0].as_dict() if where else None,
            "under": where[1] if where else "", "offer": None, "suggest": None}


def _origin(folder: str) -> tuple[mounts.Origin, str] | None:
    """The share the folder is on and its place inside the share's mount, or None for a
    folder on this device."""
    path = Path(os.path.expanduser(folder))
    found = mounts.origin_of(str(path), mounts.mounted())
    if found is None:
        return None
    inside = path.relative_to(found.point).as_posix()
    return found, "" if inside == "." else inside


def _offer() -> dict[str, Any] | None:
    """The first folder a launcher's program already reads that holds ROMs."""
    for launcher in launchers.get_launcher_store().launchers():
        if not launcher.enabled:
            continue
        reads = getattr(launcher_ops.settings_surface(launcher), "pinmame_folder", None)
        if reads is None:
            continue
        try:
            folder = reads(launcher_ops.settings_of(launcher))
        except OSError:
            logger.debug("Could not read %s's PinMAME folder", launcher.launcher_id,
                         exc_info=True)
            continue
        if folder and (roms := pinmame_folder.rom_count(folder)):
            return {"path": folder, "roms": roms}
    return None


def _suggest() -> dict[str, str] | None:
    """Where this device reaches the library's PinMAME Folder, when the library is on
    another device and that folder sits on a share this device has mounted."""
    url = serving.network(get_ini_config().config).library_url
    if not url:
        return None
    try:
        theirs = remote_library.fetch_pinmame_folder(url)
    except Exception:  # noqa: BLE001 - a library that cannot be asked has nothing to suggest
        logger.debug("Could not ask %s for its PinMAME Folder", url, exc_info=True)
        return None
    origin = mounts.Origin.from_dict(theirs.get("origin"))
    if origin is None:
        return None
    under = str(theirs.get("under") or "")
    for mount in mounts.mounted():
        mine = mounts.origin_of_mount(mount)
        if mine is not None and (mine.protocol, mine.server.lower(), mine.share) == (
                origin.protocol, origin.server.lower(), origin.share):
            return {"path": str(Path(mine.point) / under)}
    return None
