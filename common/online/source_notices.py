"""One notice per cause per source.

A source that is down, needs setup or is busy is said once while that stays true, however
many games are asked about, and again only after it has cleared and returned. The notices
are what a page lists; the log carries each once.
"""

from __future__ import annotations

import logging
import threading

logger = logging.getLogger("vpinfe.common.online.source_notices")

UNREACHABLE = "unreachable"
NEEDS_SETUP = "needs_setup"
BUSY = "busy"

_lock = threading.Lock()
_held: dict[tuple[str, str], str] = {}


def say(source_id: str, cause: str, text: str) -> bool:
    """Record the notice, and say whether it is new: False while the same cause already
    stands for this source. A changed text under the same cause replaces the old one."""
    with _lock:
        was = _held.get((source_id, cause))
        _held[(source_id, cause)] = text
    if was is None:
        logger.warning("%s: %s", source_id, text)
    return was is None


def clear(source_id: str, cause: str | None = None) -> None:
    """The cause has passed, so it is said again if it returns. With no `cause`, all of the
    source's."""
    with _lock:
        for held in [one for one in _held if one[0] == source_id
                     and (cause is None or one[1] == cause)]:
            _held.pop(held, None)


def current() -> list[tuple[str, str, str]]:
    """Every standing notice as (source id, cause, text)."""
    with _lock:
        return sorted((source_id, cause, text) for (source_id, cause), text in _held.items())


def reset() -> None:
    """For tests."""
    with _lock:
        _held.clear()
