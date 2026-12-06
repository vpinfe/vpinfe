"""The pads macOS handles itself (Xbox, PlayStation, Switch), heard from a process of its own.

Apple's GameController framework reports a press to an app that is not in front only once it is
asked to, and only to a run loop that is running. This process asks and runs that loop. It writes
each change to its standard output as one JSON line, `{"pads": [{"buttons": [...]}]}`, with every
pad laid out as the standard layout numbers it. The buttons are read after every slice of the loop
as well as when a button's handler fires, so a handler that does not fire cannot leave a button
held. It ends when its standard input closes.
"""

from __future__ import annotations

import json
import logging
import sys
import threading
from collections.abc import Iterable
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

FLAG = "--system-pads"

# GameController's elements in the order of the standard layout, 0 to 16. A face button is
# named for its place, not its printing: `buttonA` is the bottom one on a Pro Controller.
BUTTONS = (
    "buttonA", "buttonB", "buttonX", "buttonY", "leftShoulder", "rightShoulder",
    "leftTrigger", "rightTrigger", "buttonOptions", "buttonMenu", "leftThumbstickButton",
    "rightThumbstickButton", None, None, None, None, "buttonHome")
DPAD = {12: "up", 13: "down", 14: "left", 15: "right"}

# The buttons past the standard layout's seventeen, numbered from 17 in this order on every pad: the
# Switch Pro's Capture and the Xbox Share, the DualShock touchpad click, paddles, grips, side
# buttons. They are not on `extendedGamepad`, only in the pad's physical input profile, under
# these names. A name is added at the end; a position is never reused, since a binding is a number.
# `common.config.input_registry` holds the words for the same positions.
SHARE_NAME = "Button Share"
EXTRAS = (
    SHARE_NAME, "Touchpad Button", "Left Paddle", "Right Paddle",
    "Paddle 1", "Paddle 2", "Paddle 3", "Paddle 4", "Grip",
    "Left Side Button", "Right Side Button", "Left Bumper", "Right Bumper", "Button Center",
    *(f"Back Left Button {n}" for n in range(4)), *(f"Back Right Button {n}" for n in range(4)))
SHARE = len(BUTTONS)

_LOOP_SECONDS = 0.02


def command() -> list[str]:
    """A frozen build has no `-m`: its executable starts VPinFE whatever it is handed."""
    if getattr(sys, "frozen", False):
        return [sys.executable, FLAG]
    return [sys.executable, "-m", "common.host.system_pads"]


def working_directory() -> str | None:
    """Where `command()` runs: `-m` finds the module only from the source tree's root."""
    if getattr(sys, "frozen", False):
        return None
    return str(Path(__file__).resolve().parents[2])


def extras_of(controller: Any) -> list[Any]:
    """The pad's elements for `EXTRAS`, in that order; None where it has no such button."""
    try:
        named = controller.physicalInputProfile().buttons()
    except AttributeError:
        return [None] * len(EXTRAS)
    return [named.get(name) for name in EXTRAS]


def pressed_extras(held: list[Any]) -> list[bool]:
    """Which of `extras_of`'s buttons are down, ending at the last one the pad has."""
    last = max((n for n, one in enumerate(held) if one is not None), default=-1)
    return [held[n] is not None and bool(held[n].isPressed()) for n in range(last + 1)]


def elements(layout: Any, controller: Any = None) -> list[Any]:
    """The pad's elements in standard-layout order, then those of `EXTRAS`; None where it has no
    such element."""
    out = []
    for number, name in enumerate(BUTTONS):
        if number in DPAD:
            out.append(getattr(layout.dpad(), DPAD[number])())
        else:
            out.append(getattr(layout, name)() if name else None)
    return out + (extras_of(controller) if controller is not None else [None] * len(EXTRAS))


def buttons(controllers: Iterable[Any]) -> list[dict[str, Any]]:
    """Each pad's buttons in standard-layout order, down or not. A pad with no standard
    layout is left out."""
    out = []
    for controller in controllers:
        layout = controller.extendedGamepad()
        if layout is not None:
            out.append({"buttons": [bool(one is not None and one.isPressed())
                                    for one in elements(layout, controller)]})
    return out


def run() -> int:
    try:
        import GameController
        from Foundation import NSDate, NSNotificationCenter, NSRunLoop
    except ImportError:
        logger.info("GameController is not here, so only USB pads are heard during play")
        return 0

    stopped = threading.Event()

    def watch_stdin() -> None:
        sys.stdin.read()
        stopped.set()

    threading.Thread(target=watch_stdin, daemon=True, name="system-pads-stdin").start()
    last: list[dict[str, Any]] = []
    attached: list[Any] = []

    def emit(*_args: Any) -> None:
        nonlocal last
        state = buttons(GameController.GCController.controllers())
        if state != last:
            last = state
            sys.stdout.write(json.dumps({"pads": state}) + "\n")
            sys.stdout.flush()

    def attach(controller: Any) -> None:
        layout = controller.extendedGamepad()
        if layout is None or any(controller is one for one in attached):
            return
        attached.append(controller)
        for one in elements(layout, controller):
            if one is not None:
                one.setValueChangedHandler_(emit)
        emit()

    GameController.GCController.setShouldMonitorBackgroundEvents_(True)
    NSNotificationCenter.defaultCenter().addObserverForName_object_queue_usingBlock_(
        GameController.GCControllerDidConnectNotification, None, None,
        lambda note: attach(note.object()))
    NSNotificationCenter.defaultCenter().addObserverForName_object_queue_usingBlock_(
        GameController.GCControllerDidDisconnectNotification, None, None, emit)
    for controller in GameController.GCController.controllers():
        attach(controller)
    while not stopped.is_set():
        NSRunLoop.currentRunLoop().runUntilDate_(
            NSDate.dateWithTimeIntervalSinceNow_(_LOOP_SECONDS))
        emit()
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
