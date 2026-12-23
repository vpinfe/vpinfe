"""How often a source may be asked, against the limit its service declares.

A source that declares `limits` allows that many asks an hour. A person's own ask may use
all of them; an automatic one (a fill, an update check) stops at two-thirds, so what the
service allows is never spent before the person gets to it. A service that says how long to
wait is believed: nothing is asked of it until then. The counts are in memory and start empty
with the process.
"""

from __future__ import annotations

import threading
import time
from collections import deque

WINDOW = 3600.0
AUTOMATIC_SHARE = 2 / 3

_lock = threading.Lock()
_asked: dict[tuple[str, str], deque[float]] = {}
_waiting: dict[str, float] = {}


def allow(source_id: str, limit: int, *, automatic: bool = False, key: str = "",
          record: bool = True) -> bool:
    """Say whether an ask may be made, and record it when `record`. A `limit` of 0 is no
    limit. A refused ask is not recorded."""
    now = time.monotonic()
    with _lock:
        if _waiting.get(source_id, 0.0) > now:
            return False
        if limit <= 0:
            return True
        held = _asked.setdefault((source_id, key), deque())
        while held and now - held[0] >= WINDOW:
            held.popleft()
        allowed = int(limit * AUTOMATIC_SHARE) if automatic else limit
        if len(held) >= allowed:
            return False
        if record:
            held.append(now)
        return True


def wait_until(source_id: str, seconds: float) -> None:
    """The service said to wait `seconds`, such as a Retry-After. A later, longer wait wins."""
    until = time.monotonic() + max(0.0, float(seconds))
    with _lock:
        _waiting[source_id] = max(_waiting.get(source_id, 0.0), until)


def seconds_to_wait(source_id: str, limit: int = 0, *, key: str = "",
                    automatic: bool = False) -> int:
    """Whole seconds before an ask may be made again: what the service said, or when the
    oldest ask this hour leaves the window. 0 where one may be made now."""
    now = time.monotonic()
    with _lock:
        told = _waiting.get(source_id, 0.0) - now
        held = _asked.get((source_id, key))
        spent = 0.0
        allowed = int(limit * AUTOMATIC_SHARE) if automatic else limit
        if limit > 0 and held and len(held) >= allowed:
            spent = held[0] + WINDOW - now
    wait = max(told, spent)
    return int(wait) + 1 if wait > 0 else 0


def clear() -> None:
    """For tests."""
    with _lock:
        _asked.clear()
        _waiting.clear()
