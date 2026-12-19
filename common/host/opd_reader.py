"""Reading the Open Pinball Devices plugged in here, for whoever is listening.

An Open Pinball Device (`common/host/opd.py`) is neither a keyboard nor a gamepad, so the
page never hears one: VPinFE reads it itself and hands each button going down or coming up
to every listener as the selector a binding names it by. The reading runs while anybody
listens - the frontend while its windows are up, an Input page while it wants presses - and
stops with the last of them.

Devices are found and read through the hidapi the DOF bundle carries (`common/host/hidapi.py`),
the same way on Linux, a Mac and Windows, and the way Visual Pinball finds them: a device whose
top-level collection is a Pinball Device, confirmed by its report descriptor. Each board is
read on a thread of its own; a board plugged in later is found on the next look, and one that
goes away has whatever it held let go. A device this user cannot open is said once, with the
fix, and left alone. A button already down when a board is opened is where it starts from,
not a press.

Before a table launches the boards are let go, as DOF lets go of its own, and taken back once
it has exited: what a table runs owns the cabinet while it plays (`release`, `reacquire`).
"""

from __future__ import annotations

import logging
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass, field

from . import hidapi, opd

logger = logging.getLogger("vpinfe.common.host.opd_reader")

# How long a read waits before looking again whether it has been stopped, and how often the
# devices are listed again for one plugged in since.
_READ_MS = 250
_RESCAN_SECONDS = 2.0
_READ_BYTES = 256

Heard = Callable[[str, bool], None]


def supported() -> bool:
    """Whether there is a hidapi to read an Open Pinball Device with."""
    return hidapi.find_library() is not None


@dataclass(frozen=True)
class Board:
    """One device that is an Open Pinball Device."""

    path: bytes
    layout: opd.Layout
    name: str = ""
    vendor: int = 0
    product: int = 0

    @property
    def where(self) -> str:
        return self.path.decode("utf-8", "replace")


def is_pinball_device(info: hidapi.Info) -> bool:
    """A Pinball Device by its top-level collection: worth opening to read its descriptor."""
    return info.usage_page == opd.GAME_CONTROLS and info.usage == opd.PINBALL_DEVICE


@dataclass
class _Reading:
    board: Board
    device: hidapi.Device
    thread: threading.Thread | None = None
    last: opd.Report | None = None
    # Down when the board was opened, so not pressed here: their release is not told either.
    ignored: set[str] = field(default_factory=set)


class Reader:
    """Every Open Pinball Device here, each change handed to `heard`.

    `hid` gives the library, so a test can stand in for it.
    """

    def __init__(self, heard: Heard, *,
                 hid: Callable[[], hidapi.Library | None] = hidapi.load) -> None:
        self._heard = heard
        self._hid = hid
        self._lib: hidapi.Library | None = None
        self._stopped = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._reading: dict[bytes, _Reading] = {}
        # Pinball Devices whose descriptor is not an Open Pinball Device's, not opened again.
        self._other: set[bytes] = set()
        self._said: set[bytes] = set()

    def start(self) -> None:
        self._stopped.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="opd-reader")
        self._thread.start()

    def stop(self) -> None:
        """Stop reading and close every board before returning."""
        self._stopped.set()
        if self._thread is not None:
            self._thread.join(4 * _RESCAN_SECONDS)
            self._thread = None
        with self._lock:
            reading = list(self._reading.values())
        for one in reading:
            if one.thread is not None:
                one.thread.join(4 * _READ_MS / 1000)

    def _run(self) -> None:
        try:
            self._lib = self._hid()
            if self._lib is None:
                return
            while not self._stopped.is_set():
                self.scan()
                self._stopped.wait(_RESCAN_SECONDS)
        except Exception:  # noqa: BLE001 - a board that cannot be read must not take the host down
            logger.exception("Open Pinball Devices could not be read")

    def scan(self) -> None:
        """Opens every Open Pinball Device not open yet, each read on its own thread."""
        lib = self._lib
        if lib is None:
            return
        seen: dict[bytes, hidapi.Info] = {}
        for info in lib.enumerate():
            if is_pinball_device(info):
                seen.setdefault(info.path, info)
        self._other &= set(seen)
        self._said &= set(seen)
        with self._lock:
            reading = set(self._reading)
        for path, info in seen.items():
            if path in reading or path in self._other or self._stopped.is_set():
                continue
            one = self.open(lib, info)
            if one is not None:
                one.thread = threading.Thread(target=self.follow, args=(one,), daemon=True,
                                              name="opd-board")
                one.thread.start()

    def open(self, lib: hidapi.Library, info: hidapi.Info) -> _Reading | None:
        """Open one Pinball Device and keep it when its descriptor is an Open Pinball
        Device's."""
        try:
            device = lib.open(info.path)
        except OSError as exc:
            if info.path not in self._said:
                self._said.add(info.path)
                self._cannot_open(info, exc)
            return None
        self._said.discard(info.path)
        where = opd.layout(device.descriptor())
        if where is None:
            device.close()
            self._other.add(info.path)
            logger.debug("The Pinball Device at %r is not an Open Pinball Device", info.path)
            return None
        board = Board(info.path, where, info.name, info.vendor, info.product)
        one = _Reading(board, device)
        with self._lock:
            self._reading[info.path] = one
        logger.info("Reading the Open Pinball Device at %s (%s, %04x:%04x)", board.where,
                    board.name or "unnamed", board.vendor, board.product)
        return one

    @staticmethod
    def _cannot_open(info: hidapi.Info, exc: OSError) -> None:
        """Say why a Pinball Device will not open; on Linux, with the udev rule that fixes it."""
        where = info.path.decode("utf-8", "replace")
        if sys.platform.startswith("linux") and "denied" in repr(exc).lower():
            # A uaccess tag is acted on by 73-seat-late.rules, so the rule's file has to sort
            # ahead of it.
            logger.warning("Found an Open Pinball Device at %s (%s), but this user can't read "
                           "it, so its buttons do nothing in VPinFE. To fix it, put the line "
                           'SUBSYSTEM=="hidraw", ATTRS{idVendor}=="%04x", '
                           'ATTRS{idProduct}=="%04x", TAG+="uaccess" in '
                           "/etc/udev/rules.d/70-opd.rules (the number has to be below 73), "
                           "then run sudo udevadm control --reload and sudo udevadm trigger, or "
                           "plug the board in again", where, info.name or "unnamed",
                           info.vendor, info.product)
            return
        logger.warning("Could not open the Pinball Device at %s (%s): %s", where,
                       info.name or "unnamed", exc)

    def follow(self, one: _Reading) -> None:
        """Read one board until it goes away or the reading stops, then close it."""
        try:
            while not self._stopped.is_set():
                try:
                    data = one.device.read(_READ_BYTES, _READ_MS)
                except OSError as exc:
                    logger.info("The Open Pinball Device at %s went away (%s)", one.board.where,
                                exc)
                    return
                if data:
                    self.take(one, data)
        finally:
            one.device.close()
            with self._lock:
                self._reading.pop(one.board.path, None)
            if one.last is not None:
                for selector in opd.held(one.last):
                    if selector not in one.ignored:
                        self._tell(selector, False)

    def take(self, one: _Reading, data: bytes) -> None:
        """One report: tell each button that changed since the last."""
        report = opd.parse(data, one.board.layout)
        if report is None:
            return
        before, one.last = one.last, report
        if before is None:
            one.ignored = set(opd.held(report))
            return
        for selector, down in opd.edges(before, report):
            if selector in one.ignored:
                if not down:
                    one.ignored.discard(selector)
                continue
            self._tell(selector, down)

    def _tell(self, selector: str, down: bool) -> None:
        try:
            self._heard(selector, down)
        except Exception:  # noqa: BLE001 - one listener must not stop the reading
            logger.exception("An Open Pinball Device press was not taken: %s", selector)


# --- one reader, shared ----------------------------------------------------------------

_lock = threading.Lock()
_listeners: dict[int, Heard] = {}
_reader: Reader | None = None
_released = False
_next = 0
_make: Callable[[Heard], Reader] = Reader


def _heard(selector: str, down: bool) -> None:
    with _lock:
        listeners = list(_listeners.values())
    for one in listeners:
        try:
            one(selector, down)
        except Exception:  # noqa: BLE001 - one listener must not stop the others
            logger.exception("An Open Pinball Device listener failed on %s", selector)


def _start_locked() -> Reader | None:
    """The reader to start, when somebody listens and the boards are not handed over."""
    global _reader
    if _reader is not None or _released or not _listeners:
        return None
    _reader = _make(_heard)
    return _reader


def listen(heard: Heard, *, make: Callable[[Heard], Reader] | None = None) -> int:
    """Hands every press and release to `heard` until `unlisten` with what this returns.
    The first listener starts the reading."""
    global _next, _make
    with _lock:
        if make is not None:
            _make = make
        _next += 1
        _listeners[_next] = heard
        handle = _next
        reader = _start_locked()
    if reader is not None:
        reader.start()
    return handle


def unlisten(handle: int) -> None:
    """Stops handing presses to one listener; the last one stops the reading."""
    global _reader
    with _lock:
        _listeners.pop(handle, None)
        reader = _reader if not _listeners else None
        if reader is not None:
            _reader = None
    if reader is not None:
        reader.stop()


def release() -> None:
    """Let every board go, and keep them let go until `reacquire`. Returns once they are
    closed, so what launches next can have them."""
    global _reader, _released
    with _lock:
        _released = True
        reader, _reader = _reader, None
    if reader is not None:
        reader.stop()
        logger.info("Let go of the Open Pinball Devices for the table")


def reacquire() -> None:
    """Read the boards again, for whoever still listens."""
    global _released
    with _lock:
        _released = False
        reader = _start_locked()
    if reader is not None:
        reader.start()


def reset_for_tests() -> None:
    global _reader, _released, _make
    with _lock:
        reader, _reader = _reader, None
        _listeners.clear()
        _released = False
        _make = Reader
    if reader is not None:
        reader.stop()
