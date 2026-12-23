"""The run journal: what a job wrote into the library and what it took away, so Undo can put
it back.

One file of lines per job, appended as the job goes. A line is one placed file: where, the
hash it was written with, each file it displaced with the Backups copy that holds it, and the
ledger entries before and after. A last line says the job was undone and how it went.

A journal lives as long as the job does, and a job is forgotten by Keep Jobs For. The file
is not under the jobs folder, which reads every file there as a finished job.
"""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Any

from common.atomic_write import write_atomic
from common.config import paths
from common.runtime import jobs

logger = logging.getLogger("vpinfe.common.games.media_journal")

# The jobs whose placements are journalled: the ones that write a person's media on their own.
JOURNALLED = (jobs.KIND_MEDIA_FILL, jobs.KIND_MEDIA_UPDATE, jobs.KIND_MEDIA_SYNC)

_LOCK = threading.RLock()
_PASSED_OVER = "passed-over.json"


def _folder() -> Path:
    return paths.STATE_DIR / "journals"


def _file(job_id: str) -> Path:
    return _folder() / f"{Path(job_id).name}.jsonl"


def active() -> jobs.Job | None:
    """The job placing files on this thread when it is one that keeps a journal."""
    job = jobs.current()
    return job if job is not None and job.kind in JOURNALLED else None


def note(job_id: str, entry: dict[str, Any]) -> None:
    """Add one placed file to a job's journal. A journal that cannot be written costs the
    job its Undo and nothing else, so it is logged and the placement stands."""
    try:
        with _LOCK:
            _folder().mkdir(parents=True, exist_ok=True)
            with _file(job_id).open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, separators=(",", ":")) + "\n")
    except OSError:
        logger.warning("Could not journal a placed file for job %s", job_id, exc_info=True)


def _lines(job_id: str) -> list[dict[str, Any]]:
    try:
        text = _file(job_id).read_text(encoding="utf-8")
    except OSError:
        return []
    found = []
    for line in text.splitlines():
        try:
            one = json.loads(line)
        except ValueError:
            continue
        if isinstance(one, dict):
            found.append(one)
    return found


def entries(job_id: str) -> list[dict[str, Any]]:
    """The files a job placed, in the order it placed them."""
    return [one for one in _lines(job_id) if "path" in one]


def undone(job_id: str) -> dict[str, int] | None:
    """How Undo went for this job, or None while it has not been undone."""
    for one in reversed(_lines(job_id)):
        if "undone" in one:
            return {"put_back": int(one.get("put_back", 0)), "left": int(one.get("left", 0))}
    return None


def unsettled(job_id: str) -> list[tuple[int, dict[str, Any]]]:
    """The placed files Undo has not dealt with yet, newest first, each with its position."""
    done = {int(one["settled"]) for one in _lines(job_id) if "settled" in one}
    return [(index, one) for index, one in reversed(list(enumerate(entries(job_id))))
            if index not in done]


def settle(job_id: str, index: int, put_back: bool) -> None:
    """Record that Undo dealt with this placed file: put back, or left as it was."""
    note(job_id, {"settled": index, "back": put_back})


def mark_undone(job_id: str) -> dict[str, int]:
    """Close the journal once every file is settled, and answer how it went."""
    settled = [one for one in _lines(job_id) if "settled" in one]
    back = sum(1 for one in settled if one.get("back"))
    found = {"put_back": back, "left": len(settled) - back}
    note(job_id, {"undone": True, **found})
    return found


def has_journal(job_id: str) -> bool:
    return _file(job_id).is_file()


def forget(job_id: str) -> None:
    try:
        _file(job_id).unlink(missing_ok=True)
    except OSError:
        logger.debug("Could not remove the journal of job %s", job_id, exc_info=True)


jobs.on_forgotten(forget)


def _offer(game_id: str, kind: str, source: str, version: str) -> list[str]:
    return [game_id, kind, source, version]


def _passed() -> list[list[str]]:
    try:
        found = json.loads((_folder() / _PASSED_OVER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [one for one in found if isinstance(one, list)] if isinstance(found, list) else []


def pass_over(game_id: str, kind: str, source: str, version: str) -> None:
    """Remember that the person took this file back, so a fill leaves it in the slot's gap
    instead of fetching it again."""
    with _LOCK:
        held = _passed()
        one = _offer(game_id, kind, source, version)
        if one in held:
            return
        try:
            _folder().mkdir(parents=True, exist_ok=True)
            write_atomic(_folder() / _PASSED_OVER,
                         lambda handle: handle.write(json.dumps([*held, one])))
        except OSError:
            logger.warning("Could not keep that %s was taken back", kind, exc_info=True)


def passed_over(game_id: str, kind: str, source: str, version: str) -> bool:
    """Whether Undo took exactly this file out of this slot of this game."""
    return _offer(game_id, kind, source, version) in _passed()
