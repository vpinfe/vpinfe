"""Undo a job that placed media: put back what it displaced and take away what it placed.

A file is put back only where it is still the file the job wrote, and only where nothing has
been put at the name it is going back to. A file someone changed or replaced since is left
exactly as it is and counted, and its ledger entry is not touched either. A file that could
not be put back for another reason (a game folder that cannot be written to, a Backups copy
that cannot be read) is not counted as either: Undo stops short of closing the job and says
how many, and pressing it again deals with those.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path, PurePosixPath
from typing import Any

from common import service_errors
from common.file_md5 import file_md5
from common.games import game_lens, info_files, media_journal, media_places
from common.i18n import t
from common.online import sources
from common.runtime import jobs

logger = logging.getLogger("vpinfe.common.games.media_undo")

_ONE_AT_A_TIME = threading.Lock()

BACK = "back"
LEFT = "left"
FAILED = "failed"


def can_undo(job_id: str) -> bool:
    """Whether this job placed files and has not been undone."""
    return media_journal.has_journal(job_id) and media_journal.undone(job_id) is None


def _restore(copy: str) -> bool:
    from common.backups import ops
    from common.backups.copies import PLACE_MEDIA, make_id

    try:
        ops.restore(make_id(PLACE_MEDIA, copy))
    except (service_errors.ServiceError, OSError):
        logger.warning("Undo: could not put %s back", copy, exc_info=True)
        return False
    return True


def _ledger(game_dir: Path, entries: dict[str, dict | None]) -> None:
    from common.games.info_file import MetaConfig

    info = info_files.game_info_path(game_dir)
    if entries and info.is_file():
        MetaConfig(str(info)).rewrite_assets(entries)


def _at(game_dir: Path, key: Any) -> Path:
    return game_dir.joinpath(*PurePosixPath(str(key)).parts)


def _undo_one(game_dir: Path, entry: dict[str, Any]) -> str:
    """Put one placed file back: `BACK`, `LEFT` where it has changed since, or `FAILED`."""
    placed = _at(game_dir, entry["path"])
    if entry.get("lost") or not placed.is_file() or file_md5(placed) != entry["hash"]:
        return LEFT
    displaced = entry.get("displaced") or []
    if any(_at(game_dir, one["path"]).exists() and _at(game_dir, one["path"]) != placed
           for one in displaced):
        return LEFT
    for one in displaced:
        if not _restore(str(one["copy"])):
            return FAILED
    if placed.is_file() and not any(_at(game_dir, one["path"]) == placed for one in displaced):
        placed.unlink()
    before = entry.get("before")
    if before is not None:
        _ledger(game_dir, dict(before))
    return BACK


def _settle(entry: dict[str, Any]) -> tuple[str, bool]:
    """Undo one entry: how it went, and whether its game was changed."""
    game_id = str(entry["game_id"])
    with media_places.game_lock(game_id):
        try:
            game = game_lens.game_for_writing(game_id)
            done = _undo_one(Path(str(game.full_path_game)), entry)
        except service_errors.NotFoundError:
            return LEFT, False
        except (service_errors.ServiceError, OSError):
            logger.warning("Undo: could not undo a file of %s", game_id, exc_info=True)
            return FAILED, False
    if done == BACK and not entry.get("displaced") and sources.get(str(entry["source"])):
        media_journal.pass_over(game_id, str(entry["kind"]), str(entry["source"]),
                                str(entry.get("version") or ""))
    return done, done == BACK


def undo(job_id: str) -> dict[str, int]:
    """Undo what a finished job placed, newest first. Answers with how many files went back
    and how many changed since and were left. A fill that is undone is not tried again, by
    what asks on its own, for the same file. Raises when any file could not be put back, with
    the others done and the job still open to Undo."""
    if not media_journal.has_journal(job_id):
        raise service_errors.NotFoundError(t("error.media_undo.none"))
    running = jobs.get(job_id)
    if running is not None and running.state == jobs.RUNNING:
        raise service_errors.BlockedError(t("error.media_undo.running"))
    with _ONE_AT_A_TIME:
        if media_journal.undone(job_id) is not None:
            raise service_errors.RefusedError(t("error.media_undo.done"))
        failed = 0
        touched: set[str] = set()
        for index, entry in media_journal.unsettled(job_id):
            done, changed = _settle(entry)
            if done == FAILED:
                failed += 1
                continue
            media_journal.settle(job_id, index, done == BACK)
            if changed:
                touched.add(str(entry["game_id"]))
        _refresh(touched)
        if failed:
            raise service_errors.BlockedError(t("error.media_undo.failed", count=failed))
        return media_journal.mark_undone(job_id)


def _refresh(game_ids: set[str]) -> None:
    from common.games import media_ops

    for game_id in game_ids:
        try:
            media_ops.reread(Path(str(game_lens.game_or_refuse(game_id).full_path_game)))
            sources.game_changed(game_id)
        except (service_errors.ServiceError, OSError):
            logger.debug("Undo: could not refresh %s", game_id, exc_info=True)
