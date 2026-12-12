"""Opens a link in this device's default browser, where the device has one to open it in.

Never Python's `webbrowser` module: with no desktop it falls back to a text browser in the
terminal, which would take over the terminal VPinFE started from. VPinOS has no desktop and
no default browser, so nothing is opened there whatever the desktop variables say.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys

from common.devices import vpinos

logger = logging.getLogger("vpinfe.common.devices.browser_opener")

_LINUX_OPENERS = ("xdg-open", "gio")


def _linux_opener() -> list[str] | None:
    """The command that opens a link through the desktop, or None without a desktop session."""
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return None
    for name in _LINUX_OPENERS:
        found = shutil.which(name)
        if found:
            return [found, "open"] if name == "gio" else [found]
    return None


def can_open() -> bool:
    """Whether this device can open a link for a person to read."""
    if vpinos.detected():
        return False
    if sys.platform in ("win32", "darwin"):
        return True
    return _linux_opener() is not None


def open_link(url: str) -> bool:
    """Open `url`, and say whether the device took it. Nothing is waited for."""
    if not can_open():
        return False
    try:
        if sys.platform == "win32":
            os.startfile(url)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", url])
        else:
            command = _linux_opener()
            if command is None:
                return False
            subprocess.Popen([*command, url], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
    except OSError:
        logger.exception("Could not open %s in the default browser", url)
        return False
    return True
