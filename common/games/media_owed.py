"""The games whose first media fill is not finished, kept on this device.

A game counts as new only until it has an id, so the fill a new game gets is the only one it
ever gets. This list is what outlives a quit, a crash or a lost connection: a game goes on
before anything can make it stop looking new, and comes off when every kind has had a real
answer.

An entry names a game by its id, or by its folder until the id exists. Kinds are the ones
still owed; none means all of them. A file that cannot be read is an empty list, and a file
that cannot be written is logged and costs only the resumption.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date, datetime
from pathlib import Path
from typing import Any

from common.atomic_write import write_atomic
from common.config import paths

logger = logging.getLogger("vpinfe.common.games.media_owed")

FILE = "media-owed.json"
# Days on which a file failed though its site answered, after which the game is let go.
GIVE_UP_AFTER = 5

_LOCK = threading.RLock()


@dataclass(frozen=True)
class Entry:
    id: str
    folder: str
    kinds: frozenset[str] | None = None
    failed_days: int = 0
    last_failed: str = ""
    last_tried: str = ""

    def failed_today(self) -> bool:
        return self.last_failed == date.today().isoformat()


@dataclass(frozen=True)
class Outcome:
    """What one game's fill left: the kinds still owed, and whether a file failed though its
    site answered or could not be saved."""

    owed: frozenset[str] = frozenset()
    failed: bool = False


def _path() -> Path:
    return paths.STATE_DIR / FILE


def _entry_of(item: Any) -> Entry | None:
    if not isinstance(item, dict):
        return None
    game_id, folder = str(item.get("id") or ""), str(item.get("folder") or "")
    if not game_id and not folder:
        return None
    kinds = item.get("kinds")
    count = item.get("failed_days")
    return Entry(
        game_id, folder,
        frozenset(str(one) for one in kinds) if isinstance(kinds, list) else None,
        count if isinstance(count, int) and not isinstance(count, bool) else 0,
        str(item.get("last_failed") or ""),
        str(item.get("last_tried") or ""))


def _item_of(entry: Entry) -> dict[str, Any]:
    item: dict[str, Any] = {"id": entry.id, "folder": entry.folder}
    if entry.kinds is not None:
        item["kinds"] = sorted(entry.kinds)
    if entry.failed_days:
        item["failed_days"] = entry.failed_days
        item["last_failed"] = entry.last_failed
    if entry.last_tried:
        item["last_tried"] = entry.last_tried
    return item


def _read() -> list[Entry]:
    try:
        found = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    games = found.get("games") if isinstance(found, dict) else None
    if not isinstance(games, list):
        return []
    return [one for one in map(_entry_of, games) if one is not None]


def _write(entries: list[Entry]) -> None:
    text = json.dumps({"games": [_item_of(one) for one in entries]}, indent=1)
    try:
        _path().parent.mkdir(parents=True, exist_ok=True)
        write_atomic(_path(), lambda handle: handle.write(text))
    except OSError:
        logger.warning("Could not keep which games are still owed their media", exc_info=True)


def _where(folder: str) -> str:
    """A folder as one spelling, so a symlinked or mapped location is the same game."""
    try:
        return os.path.normcase(str(Path(folder).resolve()))
    except (OSError, RuntimeError):
        return os.path.normcase(folder)


def _same(entry: Entry, game_id: str, folder: str) -> bool:
    return bool((game_id and entry.id == game_id)
                or (folder and _where(entry.folder) == _where(folder)))


def entries() -> list[Entry]:
    with _LOCK:
        return _read()


def put(folders: Iterable[str | Path]) -> list[str]:
    """Put games on the list by folder, all kinds owed, and say which were not on it already.
    A game already on it keeps its entry."""
    named = [str(one) for one in folders if one]
    if not named:
        return []
    with _LOCK:
        held = _read()
        fresh = [folder for folder in dict.fromkeys(named)
                 if not any(_same(one, "", folder) for one in held)]
        if fresh:
            _write(held + [Entry("", folder) for folder in fresh])
        return fresh


def drop(folders: Iterable[str | Path]) -> None:
    """Take games off the list by folder: the ones that turned out to owe nothing."""
    gone = {_where(str(one)) for one in folders if one}
    if not gone:
        return
    with _LOCK:
        held = _read()
        kept = [one for one in held if _where(one.folder) not in gone]
        if len(kept) != len(held):
            _write(kept)


def link(games: Iterable[Any]) -> None:
    """Name each entry by the id its game now has, and follow a game whose folder moved. Run
    wherever ids have just been given, and at the start of a fill, for a quit between the
    two."""
    from common.games import game_identity

    by_folder: dict[str, str] = {}
    by_id: dict[str, str] = {}
    for game in games:
        folder = str(getattr(game, "full_path_game", "") or "")
        game_id = game_identity.game_id(game)
        if folder and game_id:
            by_folder[_where(folder)] = game_id
            by_id[game_id] = folder
    with _LOCK:
        held = _read()
        moved = [replace(one, id=by_folder[_where(one.folder)])
                 if not one.id and one.folder and _where(one.folder) in by_folder
                 else replace(one, folder=by_id[one.id]) if one.id in by_id
                 and _where(by_id[one.id]) != _where(one.folder) else one
                 for one in held]
        # A game on the list twice, by folder and by id, is one game.
        kept: list[Entry] = []
        for one in moved:
            if one.id and any(other.id == one.id for other in kept):
                continue
            kept.append(one)
        if kept != held:
            _write(kept)


def kinds_of(game_id: str, folder: str = "") -> frozenset[str] | None:
    """The kinds a game still owes, or None where it owes all of them or is not listed."""
    with _LOCK:
        found = next((one for one in _read() if _same(one, game_id, folder)), None)
    return found.kinds if found else None


def _failed_a_day(entry: Entry) -> tuple[int, str]:
    """The entry's failing days and last failing day with today counted, once a day."""
    if entry.failed_today():
        return entry.failed_days, entry.last_failed
    return entry.failed_days + 1, date.today().isoformat()


def _given_up(entry: Entry, days: int) -> bool:
    if days < GIVE_UP_AFTER:
        return False
    logger.warning("Giving up on the media still owed to %s: files failed on %s different "
                   "days", entry.folder or entry.id, days)
    return True


def tried_at(game_id: str, folder: str = "") -> str:
    """When a run last worked on the game, empty if it never has: the order of the next run
    puts the ones tried longest ago first, so a game that keeps failing cannot hold up the
    ones behind it."""
    with _LOCK:
        found = next((one for one in _read() if _same(one, game_id, folder)), None)
    return found.last_tried if found else ""


def settle(game_id: str, folder: str, outcome: Outcome) -> None:
    """Cut a game's entry down to what its fill left owed. An entry with nothing owed goes,
    and so does one whose files failed on `GIVE_UP_AFTER` different days."""
    with _LOCK:
        held = _read()
        position = next((at for at, one in enumerate(held) if _same(one, game_id, folder)),
                        None)
        if position is None:
            return
        entry = held[position]
        if not outcome.owed:
            del held[position]
        else:
            days, last = (_failed_a_day(entry) if outcome.failed
                          else (entry.failed_days, entry.last_failed))
            if _given_up(entry, days):
                del held[position]
            else:
                held[position] = replace(
                    entry, id=game_id or entry.id, kinds=frozenset(outcome.owed),
                    failed_days=days, last_failed=last,
                    last_tried=datetime.now().isoformat(timespec="seconds"))
        _write(held)


def fail_today(game_id: str, folder: str) -> None:
    """Count today as a failing day for a game whose lookups failed while others were
    answered."""
    with _LOCK:
        held = _read()
        position = next((at for at, one in enumerate(held) if _same(one, game_id, folder)),
                        None)
        if position is None:
            return
        entry = held[position]
        days, last = _failed_a_day(entry)
        if _given_up(entry, days):
            del held[position]
        else:
            held[position] = replace(entry, failed_days=days, last_failed=last)
        _write(held)


def forget(gone: Iterable[Entry]) -> None:
    drop = list(gone)
    if not drop:
        return
    with _LOCK:
        held = _read()
        kept = [one for one in held if one not in drop]
        if kept != held:
            _write(kept)


def drop_unlisted(still_held: Iterable[Any]) -> None:
    """Forget every game `still_held` does not hold and whose folder is gone, once every
    library location answers: a folder that is away is not a game that is gone, and a folder
    that is there but unread is not either."""
    from common.games import game_identity, library_folders

    ids = {game_identity.game_id(game) for game in still_held}
    folders = {_where(str(getattr(game, "full_path_game", "") or "")) for game in still_held}
    missing = [one for one in entries()
               if not (one.id and one.id in ids) and _where(one.folder) not in folders
               and not Path(one.folder).exists()]
    if not missing:
        return
    if len(library_folders.answering()) != len(library_folders.configured()):
        return
    forget(missing)
    logger.info("%s game(s) no longer in the library were taken off the media still owed",
                len(missing))


def reset_for_tests() -> None:
    with _LOCK:
        try:
            _path().unlink(missing_ok=True)
        except OSError:
            pass
