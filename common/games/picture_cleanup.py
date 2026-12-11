"""The automatic cleanup of Pictures: the two rules under Settings > Library > Automatic.

A picture goes when either rule says so. A picture marked Keep is never listed here, so it
neither goes nor counts toward the per-game limit.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from common.config.config_access import cfg_int
from common.config.paths import get_ini_config
from common.games import game_repository, picture_ops, pictures
from common.runtime import jobs, shutdown

logger = logging.getLogger("vpinfe.common.games.picture_cleanup")

SECTION = "automatic"
OLDER_THAN = "delete_pictures_older_than"
KEPT_PER_GAME = "pictures_kept_per_game"

_EVERY_SECONDS = 24 * 60 * 60

_lock = threading.Lock()
_last: float | None = None


def rules(config: Any = None) -> tuple[int, int]:
    """(days, count): delete what is older than `days`, keep the newest `count` of a game.
    Zero is off for each."""
    config = config or get_ini_config()
    return (max(0, cfg_int(config, SECTION, OLDER_THAN, 0)),
            max(0, cfg_int(config, SECTION, KEPT_PER_GAME, 0)))


def doomed(rows: list[dict[str, Any]], days: int, count: int,
           now: datetime | None = None) -> list[dict[str, Any]]:
    """Of one game's pictures, newest first, the ones the rules delete."""
    now = now or datetime.now(UTC)
    unkept = [row for row in rows if not row["kept"]]
    gone: dict[str, dict[str, Any]] = {}
    if days:
        cutoff = now - timedelta(days=days)
        for row in unkept:
            if datetime.fromisoformat(row["taken"].replace("Z", "+00:00")) < cutoff:
                gone[row["name"]] = row
    if count:
        for row in unkept[count:]:
            gone[row["name"]] = row
    return list(gone.values())


def pending(config: Any = None, now: datetime | None = None) -> list[dict[str, Any]]:
    """What the rules delete across the library, as `{game_id, name, size_bytes}`."""
    days, count = rules(config)
    if not days and not count:
        return []
    items: list[dict[str, Any]] = []
    for game_id, game in game_repository.catalog().items():
        if not game.full_path_game:
            continue
        try:
            pictures.read_kept(game.full_path_game)
        except (OSError, ValueError) as exc:
            logger.warning("pictures: left %s alone, its kept marks cannot be read: %s",
                           game_id, exc)
            continue
        items.extend({"game_id": game_id, "name": row["name"], "size_bytes": row["size_bytes"]}
                     for row in doomed(pictures.listed(game.full_path_game), days, count, now))
    return items


def start(config: Any = None) -> bool:
    """Delete what the rules say, as a job. False, and no job, where there is nothing to
    delete: a clean day leaves nothing in the Jobs list. Raises `jobs.JobBusyError` while
    another job runs. A game whose kept marks cannot be read is left alone, and a picture
    marked kept after this was called is left when its turn comes."""
    items = pending(config)
    if not items:
        return False

    def work(_job: jobs.Job) -> dict[str, Any]:
        done = picture_ops.remove_many(items, skip_kept=True, stop=shutdown.requested)
        return {"removed": done["removed"], "size_bytes": done["size_bytes"],
                "failed": len(done["failed"])}

    jobs.submit(jobs.KIND_PICTURES_CLEAN, work, started_by=jobs.BY_SCHEDULE)
    return True


def due(now: float | None = None) -> bool:
    """Whether the cleanup is owed: at the start of the process, then a day after the last."""
    moment = time.time() if now is None else now
    with _lock:
        return _last is None or moment - _last >= _EVERY_SECONDS


def run_if_due(config: Any = None) -> None:
    """One wake of the sources watch. With both rules off nothing is stamped, so switching
    one on is acted on at the next wake; otherwise the library is not walked again until
    tomorrow, whether or not anything was deleted."""
    global _last
    if not due() or rules(config) == (0, 0):
        return
    with _lock:
        before, _last = _last, time.time()
    try:
        start(config)
    except jobs.JobBusyError:
        with _lock:
            _last = before
