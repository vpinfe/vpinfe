"""A game's file records, kept in step with its folder by the library scan.

Nothing is downloaded and no file on disk changes. A scan makes no request: only the sources
that ship are asked, and only for what they already hold. A file never has two sources, so a
file whose recorded source is on keeps its record.
"""

from __future__ import annotations

import hashlib
import logging
import os
from collections.abc import Collection, Mapping, MutableMapping
from pathlib import Path
from typing import Any

from common.file_md5 import file_md5
from common.games.tables import (
    ALTERNATE_KEY,
    MODIFIED_KEY,
    SIZE_KEY,
    SOURCE_VERSION_KEY,
)

logger = logging.getLogger("vpinfe.common.games.media_records")

SOURCE_KEY = "source"

# What a placement writes into a source block. A block also carries what a person said about
# the file (a match, a decline), and that stays when the placement goes.
PLACED_KEYS = ("host", "hash", SOURCE_VERSION_KEY, ALTERNATE_KEY, "added", SIZE_KEY, MODIFIED_KEY)

# What a file hashed under one algorithm was, by path and stamp, so a file that matches no
# source is not read again on every scan of a process. Cleared whole when it grows past this.
_DIGESTS_KEPT = 20000
_digests: dict[tuple[str, str, int, int], str] = {}


def stat_of(path: str | Path) -> tuple[int, int] | None:
    """The file's size and modified time in nanoseconds, or None where it is not a file."""
    try:
        found = os.stat(path)
    except OSError:
        return None
    return (found.st_size, found.st_mtime_ns) if os.path.isfile(path) else None


def stamp_for(path: str | Path, host: str) -> tuple[int, int] | None:
    """`stat_of`, for a file a source placed. Another host's files carry none, because the
    scan does not follow them."""
    from common.online import sources

    return stat_of(path) if host in sources.reserved_ids() else None


def _digest(path: Path, algorithm: str, stamp: tuple[int, int]) -> str:
    name = (algorithm or "md5").lower()
    key = (str(path), name, *stamp)
    if key not in _digests:
        if len(_digests) >= _DIGESTS_KEPT:
            _digests.clear()
        _digests[key] = file_md5(path) if name == "md5" else _hashed(path, name)
    return _digests[key]


def _hashed(path: Path, algorithm: str) -> str:
    try:
        hasher = hashlib.new(algorithm)
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                hasher.update(chunk)
        return hasher.hexdigest()
    except (OSError, ValueError):
        logger.debug("Could not hash %s as %s", path, algorithm, exc_info=True)
        return ""


def _file_at(folder: Path, key: str) -> Path:
    return folder.joinpath(*key.split("/"))


def _live(host: str) -> bool:
    from common.online import sources

    one = sources.get(host)
    return one is not None and sources.enabled(one)


def follow(assets: MutableMapping[str, Any], folder: str | Path, who: Mapping[str, Any],
           listing: Collection[str] | None) -> dict[str, int]:
    """Bring `assets`, a game's ledger, in step with what is in `folder`; the entries are
    changed in place. `who` is the game's `game_id` and `vps_id`, which adoption needs and
    the rest does not. A `listing` of None is a folder that could not be read: nothing is
    concluded from it. Returns how many records were dropped, stamped and adopted."""
    news = {"dropped": 0, "stamped": 0, "adopted": 0}
    if listing is None:
        return news
    folder = Path(folder)
    from common.online import sources

    known = sources.reserved_ids()
    _follow_recorded(assets, folder, known, news)
    if who.get("vps_id") and who.get("game_id"):
        _adopt(assets, folder, who, known, news)
    return news


def _follow_recorded(assets: MutableMapping[str, Any], folder: Path, known: frozenset[str],
                     news: dict[str, int]) -> None:
    for key, entry in assets.items():
        source = entry.get(SOURCE_KEY) if isinstance(entry, dict) else None
        if not isinstance(source, dict) or not source.get("hash") \
                or str(source.get("host") or "") not in known:
            continue
        path = _file_at(folder, key)
        stamp = stat_of(path)
        if stamp is None or stamp == (source.get(SIZE_KEY), source.get(MODIFIED_KEY)):
            continue
        now = file_md5(path)
        if not now:
            continue
        if now.lower() == str(source["hash"]).lower():
            source[SIZE_KEY], source[MODIFIED_KEY] = stamp
            news["stamped"] += 1
        else:
            _unplace(entry)
            news["dropped"] += 1


def _unplace(entry: dict) -> None:
    """Take the placement out of the entry's source block and leave what a person said."""
    kept = {name: value for name, value in entry[SOURCE_KEY].items() if name not in PLACED_KEYS}
    if kept:
        entry[SOURCE_KEY] = kept
    else:
        del entry[SOURCE_KEY]


def _adoptable(entry: Any, known: frozenset[str]) -> bool:
    """Whether a file's entry leaves it open to be recorded as a source's: it names no
    source, or names one that is not on. A block with no host is a person's match, which
    the placement is merged beside."""
    source = entry.get(SOURCE_KEY) if isinstance(entry, dict) else None
    if source is None or source == {}:
        return isinstance(entry, dict)
    if not isinstance(source, dict):
        return False
    host = str(source.get("host") or "")
    return not host or (host in known and not _live(host))


def _adopt(assets: MutableMapping[str, Any], folder: Path, who: Mapping[str, Any],
           known: frozenset[str], news: dict[str, int]) -> None:
    from common.games.asset_registry import match_media_kind
    from common.online import sources

    offered: dict[str, list[sources.Offer]] = {}

    def offers(kind: str) -> list[sources.Offer]:
        if kind not in offered:
            found: list[sources.Offer] = []
            with sources.cached_only():
                # An extension's own `offers` cannot be told to hold back, so only the
                # sources that come with VPinFE are asked.
                for catalog in (one for one in sources.catalogs(sources.enabled_ids())
                                if one.ships):
                    found.extend(sources.answer_for(catalog, kind, who, automatic=True) or [])
            offered[kind] = found
        return offered[kind]

    for key, entry in assets.items():
        if not _adoptable(entry, known):
            continue
        kind = match_media_kind(key.rsplit("/", 1)[-1])
        path = _file_at(folder, key)
        stamp = stat_of(path) if kind else None
        if kind is None or stamp is None or not offers(kind):
            continue
        for offer in offers(kind):
            algorithm, digest = offer.check
            if not digest or (offer.length and offer.length != stamp[0]):
                continue
            if _digest(path, algorithm, stamp).lower() != digest.lower():
                continue
            said = entry.get(SOURCE_KEY)
            kept = {name: value for name, value in (said if isinstance(said, dict) else {}).items()
                    if name not in PLACED_KEYS}
            entry[SOURCE_KEY] = {**kept, **_recorded(offer, path, stamp, sources.is_alternate(
                offer, offers(kind)))}
            news["adopted"] += 1
            break


def _recorded(offer: Any, path: Path, stamp: tuple[int, int], alternate: bool) -> dict[str, Any]:
    """The record a source gets for a file it did not place: no `added`, so the file's own
    date stays the day it came to the folder."""
    held = _digest(path, "md5", stamp)
    block: dict[str, Any] = {"host": offer.source, "hash": held}
    if offer.version and offer.version.lower() != held.lower():
        block[SOURCE_VERSION_KEY] = offer.version
    if alternate:
        block[ALTERNATE_KEY] = True
    block[SIZE_KEY], block[MODIFIED_KEY] = stamp
    return block
