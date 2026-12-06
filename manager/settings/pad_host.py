"""Hearing the controllers on this Mac for the Input page when no table window is open.

A Manager in a browser hears a pad only through the browser, which leaves out the buttons
macOS keeps from it (the Switch Pro's Capture) and every USB pad it does not recognize. The
page's own presses come from the same readers a table uses during play
(`common/host/pad_reader.py`), started while an Input page listens and stopped when the last
one leaves. It is the Input page's `Host`: it needs no frontend window.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Any

from common.config import input_registry
from common.devices import browser_engine
from common.host import pad_reader

logger = logging.getLogger("vpinfe.manager.settings.pad_host")


class PadHost:
    """Pad presses, as the tokens a binding is written in: `pad:standard/button:N` for a pad
    macOS lays out itself and `pad:<number>/button:N` for any other."""

    def __init__(self, make_sources: Callable[[Callable[..., None]], Any] = pad_reader.Sources
                 ) -> None:
        self._make_sources = make_sources
        self._sources: Any = None
        self._users = 0
        self._lock = threading.Lock()
        self._down: dict[tuple[str, int], set[int]] = {}
        self._presses: list[tuple[str, bool]] = []

    def is_open(self) -> bool:
        return self._sources is not None

    async def open(self) -> bool:
        with self._lock:
            if self._sources is None:
                sources = self._make_sources(self.changed)
                sources.start()
                self._sources = sources
            self._users += 1
        return True

    def close(self) -> None:
        with self._lock:
            self._users = max(0, self._users - 1)
            if self._users or self._sources is None:
                return
            sources, self._sources = self._sources, None
            self._down.clear()
            self._presses.clear()
        sources.stop()

    def owns(self, member: str) -> bool:
        return input_registry.is_pad(member)

    def label(self, member: str) -> tuple[str, str]:
        return input_registry.describe(member), ""

    def changed(self, pads: list[dict[str, Any]], kind: str = pad_reader.USB) -> None:
        """Every pad of one kind as it is now, from a reader's thread."""
        layout = input_registry.STANDARD_PAD if kind == pad_reader.SYSTEM else None
        with self._lock:
            if self._sources is None:
                return
            for number, pad in enumerate(pads):
                held = {i for i, down in enumerate(pad.get("buttons") or ()) if down}
                before = self._down.get((kind, number), set())
                self._down[(kind, number)] = held
                name = layout or f"{input_registry.PAD_PREFIX}{number}"
                for button in sorted(held - before):
                    logger.info("Heard %s pad %d button %d go down", kind, number, button)
                    self._presses.append((f"{name}/button:{button}", True))
                for button in sorted(before - held):
                    logger.info("Heard %s pad %d button %d let go", kind, number, button)
                    self._presses.append((f"{name}/button:{button}", False))

    def poll(self) -> tuple[list[tuple[str, bool]], bool]:
        with self._lock:
            presses, self._presses = self._presses, []
        return presses, False


_shared = PadHost()


def here() -> PadHost | None:
    """The host for an Input page on this device, where VPinFE's own readers are the ones a
    table uses: a Mac drawn with WebKit. Anywhere else the browser hears the pads."""
    return _shared if browser_engine.in_use() == browser_engine.WEBKIT else None
