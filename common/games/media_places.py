"""Placing files in a game's slots under one lock, with the checks a list of placements needs.

A place-list is what a download or an update hands to `apply`: the files, each with the
files it replaces and the hash each had when the list was made. Between making the list and
writing it another tool may have changed the folder, so `apply` looks again under the game's
lock and writes only what is still as it was.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Iterable
from pathlib import Path, PurePosixPath
from typing import Any, NamedTuple

from common.file_md5 import file_md5
from common.games import asset_origin, info_files, media_journal, media_placement

logger = logging.getLogger("vpinfe.common.games.media_places")

# Why a placement was left out.
FILLED = "filled"
CHANGED = "changed"

_LOCKS = tuple(threading.RLock() for _ in range(64))


def game_lock(game_id: str) -> threading.RLock:
    """The lock placing, updating and undoing hold for one game's media files and ledger.
    Two games can share one."""
    return _LOCKS[hash(game_id) % len(_LOCKS)]


class Replace(NamedTuple):
    """A file a placement takes over: its path in the game's folder, with forward slashes,
    and the hash it had when the list was made."""

    path: str
    hash: str


class Place(NamedTuple):
    """One file to put in a slot. With no `replaces` it fills an empty slot; with some it
    takes over the first and removes the rest."""

    kind: str
    table_id: str
    staged: Path
    source: str
    hash: str
    version: str = ""
    alternate: bool = False
    replaces: tuple[Replace, ...] = ()


class Outcome(NamedTuple):
    """What became of a placement: what now resolves where it was written, else why not."""

    place: Place
    written: dict[str, Any] | None
    skipped: str = ""


def _ledger(game_dir: Path) -> dict[str, dict | None] | None:
    """Every ledger entry of the folder, by key, copied. None where it cannot be read, so a
    journal never records an unreadable ledger as an empty one."""
    info = info_files.game_info_path(game_dir)
    if not info.is_file():
        return {}
    try:
        from common.games.info_file import MetaConfig

        meta = MetaConfig(str(info))
        return meta.asset_entries(list(meta.data.get("assets") or {}))
    except Exception:  # noqa: BLE001 - a journal without its ledger half still undoes the files
        logger.warning("Could not read the ledger of %s", game_dir, exc_info=True)
        return None


def _entries(game_dir: Path, keys: Iterable[str]) -> dict[str, dict | None]:
    info = info_files.game_info_path(game_dir)
    if not info.is_file():
        return {}
    try:
        from common.games.info_file import MetaConfig

        return MetaConfig(str(info)).asset_entries(list(keys))
    except Exception:  # noqa: BLE001
        logger.warning("Could not read the ledger of %s", game_dir, exc_info=True)
        return {}


def put(game_dir: Path, game_id: str, kind: str, stem: str, source: Path, *,
        origin: str = "user", md5: str = "", page: int = 1, version: str = "",
        alternate: bool = False, over: Path | None = None,
        also: Iterable[Path] = ()) -> media_placement.Placed:
    """Install `source`, record who placed it and, when a job that keeps a journal is
    placing, journal it. `over` is a file to take over: the new file takes its name.

    The caller holds `game_lock(game_id)`.
    """
    journal = media_journal.active()
    before = _ledger(game_dir) if journal else None
    placed = (media_placement.place_over(game_dir, over, source, also) if over is not None
              else media_placement.place_detailed(game_dir, kind, stem, source, page))
    media_placement.record_origin(game_dir, placed.path, origin, md5, version, alternate)
    if journal:
        _journal(journal.id, game_dir, game_id, kind, placed, origin,
                 md5 or file_md5(placed.path), version, before, over is not None)
    return placed


def _journal(job_id: str, game_dir: Path, game_id: str, kind: str,
             placed: media_placement.Placed, origin: str, hashed: str, version: str,
             before: dict[str, dict | None] | None, replaced: bool) -> None:
    if not hashed:
        return
    key = asset_origin._key  # noqa: SLF001 - the ledger's own key shape
    keys = {key(game_dir, placed.path), *(key(game_dir, one) for one in placed.gone),
            *(key(game_dir, one.original) for one in placed.kept)}
    media_journal.note(job_id, {
        "game_id": game_id, "kind": kind, "source": origin, "version": version,
        "path": key(game_dir, placed.path), "hash": hashed,
        "displaced": [{"path": key(game_dir, one.original), "copy": str(one.copy)}
                      for one in placed.kept],
        "lost": len(placed.kept) < len(placed.gone) or (replaced and not placed.kept),
        "before": None if before is None else {name: before.get(name) for name in keys},
        "after": _entries(game_dir, keys)})


def _check(game_id: str, game_dir: Path, place: Place) -> str:
    """Why this placement must not be written now, or empty: the slot has been filled since
    the list was made, or a file it replaces is not the file the list saw."""
    if not place.replaces:
        from common.games import media_fill

        return "" if place.kind in media_fill._gaps(game_id) else FILLED  # noqa: SLF001
    for one in place.replaces:
        path = game_dir.joinpath(*PurePosixPath(one.path).parts)
        if not path.is_file() or file_md5(path) != one.hash:
            return CHANGED
    return ""


def apply(game_id: str, places: Iterable[Place]) -> list[Outcome]:
    """Write each placement that is still right, in order, under the game's lock. A
    placement that is not is left out with the reason, and the rest are written."""
    from common.games import game_lens, media_ops

    outcomes = []
    with game_lock(game_id):
        game = game_lens.game_for_writing(game_id)
        game_dir = Path(game.full_path_game or "")
        for place in places:
            if reason := _check(game_id, game_dir, place):
                outcomes.append(Outcome(place, None, reason))
                continue
            if place.replaces:
                written = media_ops.replace_file(game_id, place)
            else:
                written = media_ops.place_file(
                    game_id, place.kind, place.table_id, place.staged, place.source,
                    place.hash, version=place.version, alternate=place.alternate)
            outcomes.append(Outcome(place, written))
    return outcomes
