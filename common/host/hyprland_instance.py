"""Names the running Hyprland in the environment when VPinFE was started without it.

VPinOS starts VPinFE beside the compositor, not under it, so VPinFE has a Wayland display
and nothing that says which compositor serves it.
"""

from __future__ import annotations

import os
import sys
from collections.abc import MutableMapping
from pathlib import Path

SIGNATURE = "HYPRLAND_INSTANCE_SIGNATURE"

# Where Linux lists processes. Patched by tests, so that no real signal is ever sent.
_PROC = Path("/proc")


def _is_hyprland(pid: int) -> bool:
    """A lock file outlives a compositor that crashed, and its number can be reused."""
    try:
        name = (_PROC / str(pid) / "comm").read_text(encoding="utf-8")
    except OSError:
        return False
    return "hyprland" in name.lower()


def _lock(folder: Path) -> tuple[int, str] | None:
    """The compositor's number and the Wayland display it serves, from its lock file."""
    try:
        lines = (folder / "hyprland.lock").read_text(encoding="utf-8").split()
        pid = int(lines[0])
    except (OSError, ValueError, IndexError):
        return None
    return (pid, lines[1] if len(lines) > 1 else "") if pid > 0 else None


def running(env: MutableMapping[str, str]) -> str:
    """The signature of the Hyprland running in this user's runtime folder that serves
    `WAYLAND_DISPLAY`, the newest if several do, or "". Hyprland has kept its folder there
    since 0.40."""
    runtime = str(env.get("XDG_RUNTIME_DIR") or "")
    display = os.path.basename(str(env.get("WAYLAND_DISPLAY") or ""))
    if not runtime:
        return ""
    found: list[tuple[float, str]] = []
    try:
        for folder in (Path(runtime) / "hypr").iterdir():
            lock = _lock(folder)
            if lock is None or lock[1] not in ("", display) or not _is_hyprland(lock[0]):
                continue
            found.append(((folder / "hyprland.lock").stat().st_mtime, folder.name))
    except OSError:
        return ""
    return max(found)[1] if found else ""


def adopt(env: MutableMapping[str, str] | None = None) -> str:
    """Puts the running Hyprland's signature in `env` where a session names no compositor,
    and returns it, or "" where nothing changed. A session that names another desktop is
    left as it is."""
    env = os.environ if env is None else env
    if not sys.platform.startswith("linux") or not env.get("WAYLAND_DISPLAY"):
        return ""
    if env.get("SWAYSOCK") or env.get(SIGNATURE):
        return ""
    desktop = str(env.get("XDG_CURRENT_DESKTOP") or "").lower()
    if desktop and "hyprland" not in desktop:
        return ""
    signature = running(env)
    if signature:
        env[SIGNATURE] = signature
    return signature
