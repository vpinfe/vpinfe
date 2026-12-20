"""Which monitors are attached, kept current.

Every frontend window queries this from its own thread, and the X11 libraries behind
it are not thread-safe, so the answer is serialized and cached. While `start_watching`
runs, a thread reads the screens again every `POLL_SECONDS` and replaces the cached list
once a new one has held for `SETTLE_SECONDS`.
"""

from __future__ import annotations

import logging
import sys
import threading
import time
from typing import Any

from common.host import screen_layout, screen_names

logger = logging.getLogger("vpinfe.common.host.display_service")


# Xlib / libxcb / libXau are NOT thread-safe. screeninfo.get_monitors() opens an
# X11 display connection via ctypes, so calling it from several pywebview worker
# threads at once (each window's JS calls api.get_monitors() on its own thread)
# races inside libXau and corrupts the malloc heap -> SIGABRT. Serialize access
# with a lock and cache the result, so the X connections opened are the watcher's alone.
_monitors_lock = threading.Lock()
_monitors_cache = None
_names_cache: list[str] | None = None

POLL_SECONDS = 2.0
# A dock or undock passes through in-between layouts for about a second, and a monitor can
# wake in stages: only a list that has held this long counts as the change.
SETTLE_SECONDS = 3.0
# A new list seen by the watcher: what it looks like, the list itself, and when it was first seen.
_pending: tuple[tuple, list[Any], float] | None = None
_watcher: threading.Thread | None = None


# Two shapes with the same four fields: screeninfo's Monitor everywhere, and the
# frontend's own MonitorInfo on macOS, where screeninfo's coordinates are not the ones
# Chromium wants. Every reader here takes x, y, width and height and nothing else; the
# model name of each, which neither carries, comes from `get_display_names`.
def _query_monitors() -> list[Any]:
    if sys.platform == "darwin":
        from frontend.chromium_manager import get_mac_screens

        return get_mac_screens()

    from screeninfo import get_monitors

    return screen_layout.laid_out(list(get_monitors()))


def read_screens() -> list[Any]:
    """The screens now, read once. Holds the lock, so it never runs beside the watcher's own
    read or another caller's: the X11 libraries abort on two at once."""
    with _monitors_lock:
        return _query_monitors()


def _log_screens(monitors: list[Any], label: str = "Screens") -> None:
    """Size and position of each screen, in order, so a log read alone says what the run
    drew on. Never a model name, which can be a person's own label."""
    found = "; ".join(f"{number}: {one.width}x{one.height} at {one.x},{one.y}"
                      for number, one in enumerate(monitors))
    logger.info("%s: %s", label, found or "none found")


def _signature(monitors: list[Any]) -> tuple:
    return tuple((one.x, one.y, one.width, one.height, getattr(one, "id", 0),
                  str(getattr(one, "name", "") or "")) for one in monitors)


def poll(now: float | None = None) -> bool:
    """Read the screens once and keep them if they have changed and held. True when the
    kept list was replaced. An empty answer, every screen asleep or a session locked, is
    not a change, and a read that fails leaves what is kept as it was."""
    global _monitors_cache, _names_cache, _pending
    now = time.monotonic() if now is None else now
    with _monitors_lock:
        if _monitors_cache is None:
            return False
        try:
            seen = _query_monitors()
        except Exception:
            logger.debug("Could not read the screens", exc_info=True)
            return False
        signature = _signature(seen)
        if not seen or signature == _signature(_monitors_cache):
            _pending = None
            return False
        if _pending is None or _pending[0] != signature:
            _pending = (signature, seen, now)
            return False
        if now - _pending[2] < SETTLE_SECONDS:
            return False
        _monitors_cache, _names_cache, _pending = seen, None, None
        _log_screens(seen, "Screens changed")
        return True


def start_watching() -> None:
    """Keep the list current from here on, in a thread that ends with the process."""
    global _watcher
    with _monitors_lock:
        if _watcher is not None and _watcher.is_alive():
            return
        _watcher = threading.Thread(target=_watch, name="screens", daemon=True)
        _watcher.start()


def _watch() -> None:
    while True:
        time.sleep(POLL_SECONDS)
        try:
            poll()
        except Exception:
            logger.exception("The screen watcher failed to read the screens")


def get_display_monitors(refresh: bool = False) -> list[Any]:
    """Every display this machine has, or none when it cannot say.

    Enumeration fails on a machine with no session attached - a headless server, a
    container, a session that has gone away - and raising from here would strand the
    frontend. The theme asks for this list while it is starting up, so a throw leaves it
    connected, serving contract 2, and never finishing: a blank screen with everything
    reporting healthy. No monitors is a thing callers already handle; not answering is
    not.
    """
    global _monitors_cache, _names_cache, _pending
    with _monitors_lock:
        if refresh or _monitors_cache is None:
            try:
                _monitors_cache = _query_monitors()
            except Exception:
                logger.warning("Could not enumerate displays; continuing with none",
                               exc_info=True)
                _monitors_cache = []
            _names_cache = None
            _pending = None
            _log_screens(_monitors_cache)
        return _monitors_cache


def get_display_names(refresh: bool = False) -> list[str]:
    """One model name per monitor, in `get_display_monitors`' order, "" where unknown."""
    global _names_cache
    monitors = get_display_monitors(refresh)
    with _monitors_lock:
        if _names_cache is None or len(_names_cache) != len(monitors):
            _names_cache = screen_names.model_names(monitors)
        return list(_names_cache)


def monitors_as_dicts() -> list[dict[str, Any]]:
    return [
        {
            "name": f"Monitor {i}",
            "x": monitor.x,
            "y": monitor.y,
            "width": monitor.width,
            "height": monitor.height,
        }
        for i, monitor in enumerate(get_display_monitors())
    ]
