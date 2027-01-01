"""The screens a Mac has right now, read from Core Graphics.

AppKit refreshes `NSScreen.screens()` only while a run loop runs in the process, and
VPinFE's main process runs none: the list it reads there is the one from startup, however
many screens were docked or undocked since. Core Graphics answers fresh on every call, and
a new process starts with AppKit's current list, which is how a model name is read.

Run as `python -m common.host.mac_screens` (or `--mac-screen-names` through the frozen
build's main) it prints the model of each screen as JSON, keyed by display id.
"""

from __future__ import annotations

import json
import logging
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger("vpinfe.common.host.mac_screens")

NAMES_FLAG = "--mac-screen-names"
NAMES_TIMEOUT_SECONDS = 10
WAKE_HOLD_SECONDS = 5
_MAX_DISPLAYS = 32


@dataclass(frozen=True)
class MacScreen:
    """One display: its Core Graphics id, its place in points with the origin at the top
    left of the main screen, which is what Chromium is given, and its size in millimeters."""

    id: int
    x: int
    y: int
    width: int
    height: int
    width_mm: float
    height_mm: float


def active() -> list[MacScreen]:
    """The screens that are on, the main one first and the rest in Core Graphics' order.
    One screen stands for each set of mirrored displays. Raises OSError where Core
    Graphics cannot be asked, and returns nothing while every display sleeps."""
    try:
        import Quartz
    except ImportError as exc:
        raise OSError from exc
    error, ids, _ = Quartz.CGGetActiveDisplayList(_MAX_DISPLAYS, None, None)
    if error:
        raise OSError(error)
    main = Quartz.CGMainDisplayID()
    shown = [one for one in ids or () if not Quartz.CGDisplayMirrorsDisplay(one)]
    shown.sort(key=lambda one: one != main)
    found = []
    for display in shown:
        bounds = Quartz.CGDisplayBounds(display)
        millimeters = Quartz.CGDisplayScreenSize(display)
        found.append(MacScreen(
            int(display), int(bounds.origin.x), int(bounds.origin.y), int(bounds.size.width),
            int(bounds.size.height), float(millimeters.width), float(millimeters.height)))
    return found


def asleep() -> bool:
    """Whether Core Graphics lists displays and every one of them sleeps, the state in
    which `active()` is empty. A Mac with no display at all is not asleep. Raises OSError
    where Core Graphics cannot be asked."""
    try:
        import Quartz
    except ImportError as exc:
        raise OSError from exc
    error, online, _ = Quartz.CGGetOnlineDisplayList(_MAX_DISPLAYS, None, None)
    if error:
        raise OSError(error)
    return bool(online) and all(Quartz.CGDisplayIsAsleep(one) for one in online)


def wake() -> subprocess.Popen[bytes] | None:
    """Turns the displays on and holds them on for `WAKE_HOLD_SECONDS`. Returns the
    process that holds them, or None where it cannot start."""
    try:
        return subprocess.Popen(
            ["caffeinate", "-u", "-t", str(WAKE_HOLD_SECONDS)], stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        logger.warning("Could not wake the displays", exc_info=True)
        return None


def read_names() -> dict[int, str]:
    """The model of every screen AppKit lists, by display id. Run in a process of its own."""
    import AppKit

    return {int(screen.deviceDescription()["NSScreenNumber"]): str(screen.localizedName() or "")
            for screen in AppKit.NSScreen.screens()}


def _names_command() -> list[str]:
    """A frozen build has no `-m`: its executable starts VPinFE whatever it is handed."""
    if getattr(sys, "frozen", False):
        return [sys.executable, NAMES_FLAG]
    return [sys.executable, "-m", "common.host.mac_screens"]


def _ask_names() -> dict[int, str]:
    done = subprocess.run(
        _names_command(), capture_output=True, text=True, timeout=NAMES_TIMEOUT_SECONDS,
        cwd=str(Path(__file__).resolve().parents[2]), check=True)
    lines = [line for line in done.stdout.splitlines() if line.strip()]
    return {int(display): str(name) for display, name in json.loads(lines[-1]).items()}


_held: dict[int, str] = {}
_lock = threading.Lock()


def names_of(displays: list[int]) -> list[str]:
    """One model name per display id, in order, "" where none is known. The names are
    read again, in a process of their own, only when a display is asked for that no earlier
    read covered: a screen that arrived since, whose name this process cannot see."""
    with _lock:
        if any(one not in _held for one in displays):
            try:
                asked = _ask_names()
                for one in displays:
                    _held.setdefault(one, "")
                _held.update(asked)
            except Exception:  # noqa: BLE001 - an unnamed screen is drawn by its size instead
                logger.debug("Could not read the screens' model names", exc_info=True)
        return [_held.get(one, "") for one in displays]


def main() -> int:
    print(json.dumps(read_names()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
