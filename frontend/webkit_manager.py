"""The frontend's windows on a Mac, each one a `frontend.webkit_host` process.

`WebKitManager` answers every call `ChromiumManager` does, so the frontend, Setup, the screen
numbers, the screen card and the gamepad page open a window the same way on either engine.
Closing, watching and waiting are inherited: a helper that ends is a window that was closed.
"""

from __future__ import annotations

import json
import logging
import subprocess
import sys
import threading
from collections.abc import Callable
from typing import IO, Any

from common import i18n
from common.config.config_store import ConfigStore
from common.devices import browser_engine
from frontend.chromium_manager import ChromiumManager

logger = logging.getLogger("vpinfe.frontend.webkit_manager")

HELPER_FLAG = "--webkit-host"


def helper_command() -> list[str]:
    """A frozen build has no `-m`: its executable starts VPinFE whatever it is handed."""
    if getattr(sys, "frozen", False):
        return [sys.executable, HELPER_FLAG]
    return [sys.executable, "-m", "frontend.webkit_host"]


def helper_arguments(window_name: str, url: str, monitor: Any, muted: bool,
                     language: str = "") -> list[str]:
    """What one window's helper is started with."""
    frame = ",".join(str(int(getattr(monitor, field))) for field in ("x", "y", "width", "height"))
    args = ["--url", url, "--frame", frame, "--name", window_name]
    if muted:
        # Muted is every window but the controller, the one that takes the keyboard. Two
        # helpers both taking it leaves it with whichever ran last.
        args += ["--muted", "--no-keyboard"]
    if language:
        args += ["-AppleLanguages", f"({language})"]
    return args


def make_manager(store: ConfigStore | None = None) -> ChromiumManager:
    """The manager for the engine this system draws its windows with."""
    if browser_engine.in_use(store) == browser_engine.WEBKIT:
        return WebKitManager()
    return ChromiumManager()


class WebKitManager(ChromiumManager):
    def launch_window(self, window_name: str, url: str, monitor: Any, index: int,
                      mute_audio: bool = False, additional_options: str = "",
                      include_default_options: bool = True, exclude_options: str = "",
                      stderr: IO[bytes] | None = None) -> subprocess.Popen[Any]:
        """Start one window's helper. The Chromium arguments are not read: no flag of
        theirs means anything here, and there is no profile folder."""
        args = [*helper_command(),
                *helper_arguments(window_name, url, monitor, mute_audio, i18n.language())]
        logger.info("Opening '%s' on screen %s (%sx%s at %s,%s) with WebKit", window_name,
                    index, monitor.width, monitor.height, monitor.x, monitor.y)
        proc = subprocess.Popen(
            args, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE if stderr is None else stderr, start_new_session=True)
        if proc.stderr is not None:
            threading.Thread(target=_pass_on_log, args=(proc.stderr, window_name),
                             daemon=True, name=f"webkit-log-{window_name}").start()
        with self._lock:
            self._processes.append((window_name, proc, "", monitor))
        return proc

    def watch(self, is_window_connected: Callable[[str], bool] | None = None,
              on_lost: Callable[[], None] | None = None) -> None:
        """Never asks the channel: a helper that ends has closed its window, even while
        another page holds that window's connection."""
        super().watch(None, on_lost)

    def _tell(self, order: dict[str, Any], *, controller_last: bool = False) -> None:
        """One order to every helper that is up."""
        with self._lock:
            held = [(name, proc) for name, proc, _dir, _screen in self._processes
                    if proc.poll() is None and proc.stdin is not None]
        if controller_last:
            held.sort(key=lambda one: one[0] == self._controller)
        line = (json.dumps(order) + "\n").encode()
        for name, proc in held:
            try:
                proc.stdin.write(line)  # type: ignore[union-attr]
                proc.stdin.flush()  # type: ignore[union-attr]
            except (OSError, ValueError):
                logger.warning("'%s' did not take the order %s", name, order)

    def table_started(self, pid: int) -> None:
        """A table is up: the windows let clicks through and follow its windows."""
        self._tell({"play": int(pid)})

    def activate_all_mac(self) -> None:
        """The table has exited: each window comes back on top, the controller last."""
        self._tell({"back": True}, controller_last=True)


def _pass_on_log(stream: IO[bytes], window_name: str) -> None:
    for raw in iter(stream.readline, b""):
        text = raw.decode("utf-8", "replace").rstrip()
        if text:
            logger.info("[%s] %s", window_name, text)
