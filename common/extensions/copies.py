"""The copies an extension keeps of what it changed, which Backups lists with the rest.

The extension holds the files and answers three calls; core lists, words and asks, and
never touches a path of the extension's. An id is the extension's own and is believed only
while the extension's latest listing holds it.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

logger = logging.getLogger("vpinfe.common.extensions.copies")

KIND_PROGRAM = "program"
KIND_PLUGIN = "plugin"
KINDS = (KIND_PROGRAM, KIND_PLUGIN)
REASONS = ("update", "restore", "yours")

COPY_KEYS = frozenset({"id", "kind", "name", "taken", "size", "reason", "note", "subject",
                       "kept"})


@dataclass(frozen=True)
class Keeper:
    extension: str
    listed: Callable[[], list[dict]]
    restore: Callable[[str], Any]
    delete: Callable[[str], None]
    dialog: str = ""


@dataclass(frozen=True)
class Kept:
    """One copy as an extension described it, checked."""

    extension: str
    id: str
    kind: str
    name: str
    taken: str
    size: int
    reason: str
    note: str
    subject: str
    kept: str
    dialog: str = ""


_lock = threading.RLock()
_keepers: dict[str, Keeper] = {}


def register(extension: str, listed: Callable[[], list[dict]], restore: Callable[[str], Any],
             delete: Callable[[str], None], dialog: str = "") -> None:
    with _lock:
        _keepers[extension] = Keeper(extension, listed, restore, delete, dialog)
    logger.info("%s keeps copies Backups can list", extension)


def forget(extension: str) -> None:
    with _lock:
        _keepers.pop(extension, None)


def clear() -> None:
    """For tests."""
    with _lock:
        _keepers.clear()


def _text(copy: dict, key: str, *, keep: bool = False) -> str:
    """The text under `key`; `keep` leaves it exactly as given, for an id the extension
    reads back."""
    value = copy.get(key, "")
    if not isinstance(value, str):
        raise ValueError(f"{key} must be text")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError(f"{key} is not text that can be shown") from exc
    return value if keep else value.strip()


def _moment(said: str) -> str:
    try:
        at = datetime.fromisoformat(said.replace("Z", "+00:00"))
        return (at if at.tzinfo else at.replace(tzinfo=UTC)).astimezone(UTC).strftime(
            "%Y-%m-%dT%H:%M:%SZ")
    except (ValueError, OverflowError) as exc:
        raise ValueError("taken must be an ISO date and time") from exc


def checked(extension: str, copy: Any) -> Kept:
    """One copy an extension listed, or ValueError saying what is wrong with it."""
    if not isinstance(copy, dict):
        raise ValueError("a copy must be a dict")
    unknown = sorted(str(each) for each in set(copy) - COPY_KEYS)
    if unknown:
        raise ValueError(f"a copy has {', '.join(unknown)}, which is not read; read: "
                         f"{', '.join(sorted(COPY_KEYS))}")
    own, name = _text(copy, "id", keep=True), _text(copy, "name")
    if not own.strip() or not name:
        raise ValueError("a copy needs an id and a name")
    kind = _text(copy, "kind")
    if kind not in KINDS:
        raise ValueError(f"kind {kind!r} is not one of {', '.join(KINDS)}")
    reason = _text(copy, "reason")
    if reason and reason not in REASONS:
        raise ValueError(f"reason {reason!r} is not one of {', '.join(REASONS)}")
    size = copy.get("size", 0)
    if isinstance(size, bool) or not isinstance(size, int) or size < 0:
        raise ValueError("size must be a number of bytes")
    return Kept(extension, own, kind, name, _moment(_text(copy, "taken")), size, reason,
                _text(copy, "note"), _text(copy, "subject", keep=True), _text(copy, "kept"))


def listing(extension: str = "", subject: str | None = None) -> list[Kept]:
    """What the extensions hold, or one extension, or one thing of its. A listing that
    fails, or a copy that is not as the contract says, costs only itself."""
    with _lock:
        held = [one for one in _keepers.values() if not extension or one.extension == extension]
    found = []
    for keeper in held:
        try:
            said = list(keeper.listed() or [])
        except Exception:
            logger.exception("%s could not list its copies", keeper.extension)
            continue
        seen: set[str] = set()
        for each in said:
            try:
                one = checked(keeper.extension, each)
            except Exception as exc:  # noqa: BLE001 - one bad copy never takes the page down
                logger.warning("%s listed a copy that is left out: %s", keeper.extension, exc)
                continue
            if one.id in seen:
                logger.warning("%s listed the id %r twice; the second is left out",
                               keeper.extension, one.id)
                continue
            seen.add(one.id)
            if subject is None or one.subject == subject:
                found.append(replace(one, dialog=keeper.dialog))
    return found


def keeper_of(extension: str) -> Keeper | None:
    with _lock:
        return _keepers.get(extension)
