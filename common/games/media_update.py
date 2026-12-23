"""Update: take the newer file a source now publishes over the one it placed.

Only a file still exactly as VPinFE placed it is offered, and `media_places.apply` checks that
again under the game's lock before it writes. The old file goes to Backups and the job keeps
a journal, so one Undo puts the whole batch back.
"""

from __future__ import annotations

import logging
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from common import service_errors
from common.config.paths import get_ini_config
from common.games import media_places
from common.games.game_metadata import game_label
from common.i18n import t
from common.media.media_specs import media_family, media_label_map
from common.online import picture_changes, sources
from common.runtime import jobs, shutdown

logger = logging.getLogger("vpinfe.common.games.media_update")


def _update_one(record: dict[str, Any]) -> str:
    """Take one change over its file: "updated", or "left" where the source no longer
    publishes it, the file moved on, or a person changed it since."""
    from common.security.http_client import CEILINGS, download_checked

    if record.get("reason") == "withdrawn":
        return "left"
    kind = str(record["kind"])
    offer = sources.url_for(str(record["source"]), kind, str(record["vps_id"]),
                            str(record["size"]), who={"game_id": record["game_id"]},
                            version=str(record.get("version") or ""))
    source = sources.get(str(record["source"]))
    if offer is None or not offer.url or source is None:
        return "left"
    algorithm, wanted = offer.check
    with tempfile.TemporaryDirectory() as staging:
        staged = Path(staging) / Path(urlsplit(offer.url).path).name
        done = download_checked(
            offer.url, staged, hosts=source.hosts, size=offer.length,
            ceiling=CEILINGS.get(media_family(kind), CEILINGS["video"]), digest=wanted,
            algorithm=algorithm)
        placed = media_places.apply(str(record["game_id"]), [media_places.Place(
            kind, "", staged, offer.source, done.md5, offer.ident, False,
            (media_places.Replace(Path(str(record["path"])).as_posix(),
                                  str(record["have"])),))])[0]
    return "left" if placed.skipped else "updated"


def _run(job: jobs.Job, records: list[dict[str, Any]]) -> dict[str, int]:
    from common.games import game_repository, media_fill

    media_fill.from_sources(job)
    for source in sources.watched():
        if source.refresh is not None and source.id in sources.filling_ids():
            try:
                sources.refresh_source(source, get_ini_config())
            except Exception:
                logger.warning("Updating art: %s could not be refreshed", source.id,
                               exc_info=True)
    words = media_label_map()
    catalog = game_repository.catalog()
    by_game: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for one in records:
        by_game[str(one["game_id"])].append(one)
    counts = {"games": len(by_game), "updated": 0, "skipped": 0, "failed": 0}
    reporter = job.reporter()
    for index, (game_id, changes) in enumerate(by_game.items(), 1):
        if shutdown.requested():
            break
        game = catalog.get(game_id)
        label = game_label(game) if game is not None else str(changes[0]["name"])
        reporter.progress(index, len(by_game), t("said.media_fetch", game=label))
        done: list[str] = []
        left: list[str] = []
        broke: list[Exception] = []
        for change in changes:
            word = words.get(str(change["kind"]), str(change["kind"]))
            try:
                (done if _update_one(change) == "updated" else left).append(word)
            except Exception as exc:
                counts["failed"] += 1
                broke.append(exc)
                logger.warning("Updating art: could not update %s for %s: %s",
                               change["kind"], label, exc)
        counts["updated"] += len(done)
        counts["skipped"] += len(left)
        _record(job, game_id, label, done, left, broke)
    return counts


def _record(job: jobs.Job, game_id: str, label: str, done: list[str], left: list[str],
            broke: list[Exception]) -> None:
    if broke:
        job.add_item("game", label, id=game_id, state=jobs.ITEM_FAILED, note=done,
                     error=jobs.failure_of(broke[0]))
    elif done:
        job.add_item("game", label, id=game_id, section=t("media_update.section.updated"),
                     note=done)
    if left and not broke:
        job.add_item("game", label, id=game_id, state=jobs.ITEM_SKIPPED,
                     section=t("media_update.section.left"), note=left)


def _start(records: list[dict[str, Any]]) -> jobs.Job:
    if not records:
        raise service_errors.RefusedError(t("error.media_update.nothing"))
    return jobs.submit(jobs.KIND_MEDIA_UPDATE, lambda job: _run(job, records))


def start_update(game_id: str) -> jobs.Job:
    """Update every changed file of one game. Never asks: the person pressed Update on it."""
    return _start(picture_changes.unchanged(game_id))


def start_update_all(confirmed: bool = False) -> jobs.Job:
    """Update every changed file in the library as one job with one Undo.

    Refuses until `confirmed` while the last check listed a source whose files all changed at
    once: the refusal carries that batch in its details, so the person is asked first.
    """
    records = picture_changes.unchanged()
    batch = picture_changes.unusual()
    if batch and records and not confirmed:
        count = len(records)
        raise service_errors.BlockedError(
            t("error.media_update.unusual", count=count, source=", ".join(sorted(batch))),
            details={"unusual": batch, "count": count})
    return _start(records)
