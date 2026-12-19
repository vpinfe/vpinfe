"""Carrying an Open Pinball Device's buttons to the windows.

The page hears keys and gamepads itself, and an Open Pinball Device is neither, so the host
reads it (`common/host/opd_reader.py`) while the frontend is up and hands each button to the
windows as the selector it is bound by. The page then does with it exactly what it does with
a pad button: the actions bound to it, holds, chords, the repeat while it is kept down, and
a Manager's capture. Broadcast to every window, as `input_events` does: which one is the
controller is the browser's to know.

While a table runs the board is not read at all: it is let go before the launch, as DOF is,
so the table has it (`common/host/peripherals.py`). Releasing it lets go of whatever it held,
so nothing the page saw go down stays down there.
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Any

from common import events
from common.host import frontend_state, opd_reader

if TYPE_CHECKING:
    from frontend.device_channel import DeviceChannel

MESSAGE_TYPE = "HostInput"
DOWN, UP = "down", "up"

_lock = threading.Lock()
_registered = False
_bridge: Any = None
_listening: int | None = None


def heard(selector: str, down: bool) -> None:
    """One button of the board went down or came up. Runs on the reader's thread."""
    bridge = _bridge
    if bridge is not None:
        bridge.send_event_all_with_iframe({"type": MESSAGE_TYPE, "token": selector,
                                           "phase": DOWN if down else UP})


def _follow(running: bool) -> None:
    """Read the board while the windows are up, and not otherwise."""
    global _listening
    with _lock:
        if running and _listening is None:
            _listening = opd_reader.listen(heard)
        elif not running and _listening is not None:
            handle, _listening = _listening, None
            opd_reader.unlisten(handle)


def _frontend_changed(*, state: dict, **_payload: Any) -> None:
    _follow(bool(state.get("running")))


def register(ws_bridge: DeviceChannel) -> None:
    """Attach the bridge, and read the board whenever the frontend is up. Idempotent."""
    global _registered, _bridge
    _bridge = ws_bridge
    if _registered:
        return
    events.subscribe(events.FRONTEND_STATE_CHANGED, _frontend_changed)
    _registered = True
    _follow(frontend_state.current().running)


def reset_for_tests() -> None:
    global _registered, _bridge
    _follow(False)
    events.unsubscribe(events.FRONTEND_STATE_CHANGED, _frontend_changed)
    _registered = False
    _bridge = None
