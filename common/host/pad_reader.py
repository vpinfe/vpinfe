"""Hearing a USB pad while a table runs, for the actions a player uses during play.

WebKit does not run a page's gamepad polling while the table has the screen, so on a Mac drawn
with WebKit the page cannot answer Take Picture or Back from a pad. While a table runs, and
only where a pad button is bound to Take Picture, this reads the USB pads from outside the
page (`common/host/hid_pads.py`) and answers those actions in the host itself
(`common/host/input_actions.py`), as `key_reader` does for the keyboard.

Two sources feed it: the USB pads, straight from the hardware, and the pads Apple's GameController
framework handles (Xbox, PlayStation, Switch), heard from `common/host/system_pads.py`.
"""

from __future__ import annotations

import functools
import json
import logging
import subprocess
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from common import events
from common.config import input_registry
from common.devices import browser_engine
from common.host import input_actions, system_pads

from . import launch_state

logger = logging.getLogger("vpinfe.common.host.pad_reader")

SOURCE = "gamepad"

# How long a read waits before looking again whether it has been stopped.
_POLL_SECONDS = 0.25

# An action heard from one source and again from the other inside this long is one press: a
# pad both sources can see is heard by each.
_ONE_PRESS_SECONDS = 0.25

USB, SYSTEM = "usb", "system"


def _standard_buttons(bindings: Iterable[str] | None) -> list[int]:
    """Plain presses of a standard-layout pad: `pad:standard/button:<n>`, no hold or chord."""
    out = []
    for text in map(str, bindings or ()):
        pad, _, button = text.partition("/button:")
        if pad == input_registry.STANDARD_PAD and button.isdigit():
            out.append(int(button))
    return out


def _listening(bound: Mapping[str, Iterable[str]], buttons: Callable[[Any], Iterable[Any]]
               ) -> dict[int, list[str]]:
    """The buttons to listen for, and the actions each presses. Empty unless a pad button is
    bound to the first play-time action: the rest only answer it."""
    first, *_ = input_registry.IN_PLAY
    if not (input_registry.pad_buttons_in(bound.get(first)) or _standard_buttons(bound.get(first))):
        return {}
    out: dict[int, list[str]] = {}
    for action in input_registry.IN_PLAY:
        for button in buttons(bound.get(action)):
            out.setdefault(int(button), []).append(action)
    return out


def wanted(bound: Mapping[str, Iterable[str]]) -> dict[int, list[str]]:
    """Numbered bindings: the same button on any pad, as it is on the page."""
    return _listening(bound, lambda bindings: [
        one for one in input_registry.pad_buttons_in(bindings) if one.isdigit()])


def wanted_standard(bound: Mapping[str, Iterable[str]]) -> dict[int, list[str]]:
    """Standard-layout bindings. Only the system pads are laid out that way, so only they
    answer these."""
    return _listening(bound, _standard_buttons)


class Reader:
    """One table's worth of listening. `press` stands in for `input_actions.play`, and
    `source` for the USB pads: it is given `changed` and returns something to start and stop."""

    def __init__(self, listening: Mapping[int, list[str]], *,
                 standard: Mapping[int, list[str]] | None = None,
                 press: Callable[..., Any] = input_actions.play,
                 source: Callable[[Callable[..., None]], Any] | None = None,
                 clock: Callable[[], float] = time.monotonic,
                 ) -> None:
        self.listening = dict(listening)
        self.standard = dict(standard or {})
        self._press = press
        self._make_source = source or Sources
        self._clock = clock
        self._source: Any = None
        self._down: dict[str, dict[int, set[int]]] = {}
        self._pressed_at: dict[str, tuple[float, str]] = {}

    def changed(self, pads: list[dict[str, Any]], kind: str = USB) -> None:
        """Every pad of one kind as it is now. A button going down is a press; one already
        down is not."""
        now = {number: {i for i, held in enumerate(pad.get("buttons") or ()) if held}
               for number, pad in enumerate(pads)}
        before = self._down.get(kind, {})
        self._down[kind] = now
        for number, held in now.items():
            for button in sorted(held - before.get(number, set())):
                actions = list(self.listening.get(button, ()))
                if kind == SYSTEM:
                    actions += [one for one in self.standard.get(button, ()) if one not in actions]
                for action in actions:
                    at = self._clock()
                    last_at, last_kind = self._pressed_at.get(action, (-_ONE_PRESS_SECONDS, kind))
                    if last_kind != kind and at - last_at < _ONE_PRESS_SECONDS:
                        continue
                    self._pressed_at[action] = (at, kind)
                    logger.info("Heard %s pad %d button %d during play: %s",
                                kind, number, button, action)
                    self._press(action, source=SOURCE)

    def start(self) -> None:
        self._source = self._make_source(self.changed)
        self._source.start()

    def stop(self) -> None:
        if self._source is not None:
            self._source.stop()
            self._source = None


class Sources:
    """The USB pads and the system pads, started and stopped together."""

    def __init__(self, changed: Callable[..., None]) -> None:
        self._sources: list[UsbSource | SystemSource] = [
            UsbSource(functools.partial(changed, kind=USB)),
            SystemSource(functools.partial(changed, kind=SYSTEM))]

    def start(self) -> None:
        for one in self._sources:
            one.start()

    def stop(self) -> None:
        for one in self._sources:
            one.stop()


class SystemSource:
    """The pads macOS handles itself, heard from `system_pads` running as a process of its own
    (its run loop must be the one that runs), one line of JSON for each change."""

    def __init__(self, changed: Callable[[list[dict[str, Any]]], None]) -> None:
        self._changed = changed
        self._process: subprocess.Popen[str] | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        try:
            self._process = subprocess.Popen(
                system_pads.command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                cwd=system_pads.working_directory(), text=True, encoding="utf-8",
                start_new_session=True)
        except OSError:
            logger.exception("System pads could not be started")
            return
        self._thread = threading.Thread(target=self._read, args=(self._process,), daemon=True,
                                        name="play-system-pads")
        self._thread.start()

    def stop(self) -> None:
        process, self._process = self._process, None
        if process is None:
            return
        try:
            process.stdin.close()  # type: ignore[union-attr]
            process.wait(timeout=2)
        except (OSError, subprocess.TimeoutExpired):
            process.kill()
        if self._thread is not None:
            self._thread.join(1)
            self._thread = None

    def _read(self, process: subprocess.Popen[str]) -> None:
        for line in process.stdout or ():
            try:
                pads = json.loads(line)["pads"]
            except (ValueError, KeyError, TypeError):
                continue
            self._changed(pads)


class UsbSource:
    """The USB pads, read on a thread of their own that runs the run loop they report on."""

    def __init__(self, changed: Callable[[list[dict[str, Any]]], None]) -> None:
        self._changed = changed
        self._stopped = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True, name="play-pads")
        self._thread.start()

    def stop(self) -> None:
        self._stopped.set()
        if self._thread is not None:
            self._thread.join(2 * _POLL_SECONDS)
            self._thread = None

    def _run(self) -> None:
        from common.host import hid_pads

        pads = None
        try:
            pads = hid_pads.HidPads(self._changed)
            if not pads.start():
                return
            while not self._stopped.is_set():
                pads.run_loop(_POLL_SECONDS)
        except Exception:  # noqa: BLE001 - a pad that cannot be read must not touch the launch
            logger.exception("Pads could not be read during play")
        finally:
            if pads is not None:
                pads.stop()


# --- while a table runs -------------------------------------------------------------

_lock = threading.Lock()
_running: Reader | None = None
_registered = False


def _bound() -> dict[str, list[str]]:
    from common.config.paths import get_ini_config

    return input_registry.bound(get_ini_config())


def on_launched(**payload: Any) -> None:
    global _running
    if payload.get("source") == launch_state.SOURCE_CAPTURE:
        return
    if browser_engine.in_use() != browser_engine.WEBKIT:
        return
    bound = _bound()
    listening, standard = wanted(bound), wanted_standard(bound)
    if not listening and not standard:
        return
    reader = Reader(listening, standard=standard)
    with _lock:
        if _running is not None:
            _running.stop()
        _running = reader
    logger.info("Listening during play for pad buttons %s, standard-layout buttons %s",
                ", ".join(str(one) for one in sorted(listening)),
                ", ".join(str(one) for one in sorted(standard)))
    reader.start()


def on_exited(**_payload: Any) -> None:
    global _running
    with _lock:
        reader, _running = _running, None
    if reader is not None:
        reader.stop()


def register() -> None:
    """Listen while tables run. Idempotent."""
    global _registered
    if _registered:
        return
    events.subscribe(events.TABLE_LAUNCHED, on_launched)
    events.subscribe(events.TABLE_EXITED, on_exited)
    _registered = True


def reset_for_tests() -> None:
    global _registered
    on_exited()
    events.unsubscribe(events.TABLE_LAUNCHED, on_launched)
    events.unsubscribe(events.TABLE_EXITED, on_exited)
    _registered = False
