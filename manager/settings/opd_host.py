"""Hearing an Open Pinball Device for the Input pages.

A browser never hears an Open Pinball Device: VPinFE reads it itself
(`common/host/opd_reader.py`). While an Input page on this device listens, this reads the
board too and hands each button to the page as the selector a binding names it by, so it is
mapped by pressing it, as a key is. While the frontend is up its controller window sends the
board's buttons to every listening page already (`manager/settings/input_relay.py`), so this
stays quiet then rather than hear each press twice.

A page has one `Host`, and a Mac's may already be the pads' (`pad_host`), so `joined` puts
this beside whatever else the page has.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Sequence
from typing import Any

from common.config import input_registry
from common.host import frontend_state, opd_reader

logger = logging.getLogger("vpinfe.manager.settings.opd_host")


class OpdHost:
    """An Open Pinball Device's buttons, as `opd:` selectors. It does not hear pads, so the
    page's own gamepad poll stays on beside it."""

    reads_pads = False

    def __init__(self, *, listen: Callable[..., int] = opd_reader.listen,
                 unlisten: Callable[[int], None] = opd_reader.unlisten,
                 relayed: Callable[[], bool] = lambda: frontend_state.current().running
                 ) -> None:
        self._listen = listen
        self._unlisten = unlisten
        self._relayed = relayed
        self._lock = threading.Lock()
        self._handle: int | None = None
        self._users = 0
        self._presses: list[tuple[str, bool]] = []

    def is_open(self) -> bool:
        return self._handle is not None

    async def open(self) -> bool:
        with self._lock:
            if self._handle is None:
                self._handle = self._listen(self.heard)
            self._users += 1
        return True

    def close(self) -> None:
        with self._lock:
            self._users = max(0, self._users - 1)
            if self._users or self._handle is None:
                return
            handle, self._handle = self._handle, None
            self._presses.clear()
        self._unlisten(handle)

    def owns(self, member: str) -> bool:
        return str(member).startswith(input_registry.OPD_PREFIX)

    def label(self, member: str) -> tuple[str, str]:
        return input_registry.describe(member), ""

    def heard(self, selector: str, down: bool) -> None:
        """One button, from the reader's thread."""
        with self._lock:
            if self._handle is not None:
                self._presses.append((selector, down))

    def poll(self) -> tuple[list[tuple[str, bool]], bool]:
        with self._lock:
            presses, self._presses = self._presses, []
        # The frontend's window relays them while it is up.
        return ([] if self._relayed() else presses), False


class Joined:
    """Several hosts as one: each member is the first host's that owns it."""

    def __init__(self, hosts: Sequence[Any]) -> None:
        self.hosts = tuple(hosts)
        self.reads_pads = any(getattr(one, "reads_pads", True) for one in self.hosts)

    def is_open(self) -> bool:
        return any(one.is_open() for one in self.hosts)

    async def open(self) -> bool:
        opened = False
        for one in self.hosts:
            try:
                opened = await one.open() or opened
            except Exception:  # noqa: BLE001 - one host that cannot listen leaves the others
                logger.warning("Could not listen for %s", type(one).__name__, exc_info=True)
        return opened

    def close(self) -> None:
        for one in self.hosts:
            one.close()

    def owns(self, member: str) -> bool:
        return any(one.owns(member) for one in self.hosts)

    def label(self, member: str) -> tuple[str, str]:
        found = next((one for one in self.hosts if one.owns(member)), None)
        return found.label(member) if found is not None else (
            input_registry.describe(member), "")

    def poll(self) -> tuple[list[tuple[str, bool]], bool]:
        presses: list[tuple[str, bool]] = []
        changed = False
        for one in self.hosts:
            heard, moved = one.poll()
            presses += heard
            changed = changed or moved
        return presses, changed


_shared = OpdHost()


def here() -> OpdHost | None:
    """The host for an Input page on this device, where VPinFE can read the board."""
    return _shared if opd_reader.supported() else None


def joined(host: Any | None) -> Any | None:
    """`host` with this device's Open Pinball Device beside it, where it can be read."""
    mine = here()
    if mine is None:
        return host
    if host is None:
        return mine
    return Joined((host, mine))
