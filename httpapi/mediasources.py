"""The online sources, and what the catalogs among them have for a game.

A source declares what it can serve and answers what it holds for one game; this reports
all of them together, the ones that ship and the ones extensions contribute, so a client
picks a picture rather than picking a website.

Which sources are asked is a setting. Which exist is not - a source is always listed, so
an install that turned one off can see that it did.
"""

from __future__ import annotations

from fastapi import APIRouter, Query, Request, Response
from starlette.responses import FileResponse

from common import extensions, service_errors
from common.games import media_fill
from common.i18n import t
from common.media import folder_browse
from common.online import offer_files, source_notices, sources

from . import jobs as jobs_api
from . import models, scopes
from .auth import ForbiddenError, caller_is_local, requires
from .responses import LIBRARY_FILE

router = APIRouter(prefix="/media-sources", tags=["media-sources"])


def _trouble(source: sources.Source) -> tuple[str, str]:
    """What stands in the way of the source now, as its state and the sentence that says it:
    what it declares, else what has been said about it. Asks nothing, so a page that lists
    every source never waits on one."""
    said = {cause: text for who, cause, text in source_notices.current() if who == source.id}
    declared = source.state() if source.state is not None else sources.READY
    if declared in sources.WAITING:
        return declared, (source.reason() if source.reason is not None else "") \
            or said.get(sources.NEEDS_SETUP, "")
    if declared in (sources.NO_FOLDERS, sources.FOLDER_NOT_FOUND):
        return declared, t(f"said.source.{declared}", source=source.name)
    if declared == sources.SOME_FOLDERS_MISSING:
        return sources.FOLDER_NOT_FOUND, t(f"said.source.{declared}", source=source.name)
    if sources.UNREACHABLE in said or declared == sources.UNREACHABLE:
        return sources.UNREACHABLE, said.get(sources.UNREACHABLE, "")
    return sources.READY, ""


def _switched_off(source: sources.SwitchedOff) -> dict:
    extension, key = ("", "") if source.ships else (source.extension, source.key)
    return {"id": source.id, "name": source.name, "url": source.url, "enabled": False,
            "kinds": sorted(source.kinds), "extension": extension, "key": key,
            "contributor": source.extension, "always_on": False, "versions": source.versions,
            "catalog": source.hands_files, "status": sources.READY, "notice": "",
            "folders": source.folders, "fillable_games": 0, "key_setting": ""}


def _entry(source: sources.Source, fillable: int = 0) -> dict:
    status, notice = _trouble(source)
    # A source that comes with VPinFE is shown as its own, except while it waits for
    # something only its extension's page can take.
    extension, key = ((source.extension, source.key) if status in sources.WAITING
                      else source.offered_by)
    return {"id": source.id, "name": source.name, "url": source.url,
            "enabled": sources.enabled(source), "kinds": sorted(source.kinds),
            "extension": extension, "key": key, "contributor": source.extension,
            "always_on": source.always_on, "versions": source.versions,
            "catalog": source.hands_files, "status": status, "notice": notice,
            "folders": source.files is not None, "fillable_games": fillable,
            "key_setting": source.key_setting}


@router.get("", summary="The online sources this install knows",
            dependencies=[requires(scopes.VPS_READ)])
def list_sources(fillable: bool = Query(False)) -> models.MediaSourceList:
    """Every source, and whether it is one of the ones being asked. The ones core fetches
    from come first, in the order they are asked.

    Disabled ones are listed rather than hidden, because "why is that catalog not
    coming up" is answered by seeing it sitting there switched off. That goes for one whose
    extension is switched off.
    """
    counts = media_fill.fillable_games() if fillable else {}
    found = sources.listed(extensions.switched_off_sources())
    return models.MediaSourceList.model_validate(
        {"sources": [_switched_off(one) if isinstance(one, sources.SwitchedOff)
                     else _entry(one, counts.get(one.id, 0)) for one in found]})


@router.get("/{source_id}/fill", summary="What filling from one source would get",
            dependencies=[requires(scopes.GAMES_READ)])
def get_fill_plan(source_id: str) -> models.MediaFillPlan:
    """The count the fill is asked to confirm: games and files, by kind. Nothing is
    fetched or placed."""
    return models.MediaFillPlan.model_validate(media_fill.plan_for_source(source_id))


@router.post("/{source_id}/fill", summary="Fill what one source has for games already here",
             status_code=202, dependencies=[requires(scopes.GAMES_WRITE)])
def fill_from_source(response: Response, source_id: str,
                     body: models.MediaSourceFillRequest | None = None) -> models.JobResource:
    """Accepted, not done. One job fills every empty slot the source has a file for, of the
    kinds asked where given, from what it holds now, and never replaces a file. The job can
    be undone as a whole."""
    job = media_fill.start_for_source(source_id, body.kinds if body else None)
    response.headers["Location"] = f"/api/v1/jobs/{job.id}"
    return models.JobResource(**jobs_api.resource(job))


@router.get("/changes", summary="Which games' online offers have moved since a version",
            dependencies=[requires(scopes.VPS_READ)])
def get_changes(since: int = Query(0, ge=0)) -> models.MediaSourceChanges:
    """What an open Discovery pane asks about on a timer: an extension's download began,
    finished or needs the person, so the rows it drew for that game are stale."""
    version, moved = sources.changes_since(since)
    return models.MediaSourceChanges(version=version, vps_ids=moved)


@router.get("/offers", summary="What the catalogs have for one game and kind",
            dependencies=[requires(scopes.VPS_READ)])
def get_offers(vps_id: str = Query(...),
               kind: str = Query(...)) -> models.MediaOfferList:
    """Asked per kind, because that is the question a slot has.

    VPS_READ rather than a scope of its own: that scope exists because the call goes
    out to a catalog on the caller's behalf, which is exactly what this is.
    """
    found = sources.offers(kind, vps_id, sources.enabled_ids())
    return models.MediaOfferList.model_validate(
        {"offers": [{"source": offer.source, "name": offer.name, "url": offer.url,
                     "kind": offer.kind, "size": offer.size, "md5": offer.md5,
                     "page": offer.page}
                    for offer in found if offer.url]})


@router.get("/preview", summary="One file of a source that reads this device's folders",
            dependencies=[requires(scopes.CONFIG_WRITE)])
def get_preview(request: Request, source: str = Query(...),
                key: str = Query(...)) -> FileResponse:
    """The file an offer's `index_key` stands for, so a picker can show it before it is
    taken. The source turns the key into a file and core serves it only from inside the
    folders the source declared; a path is never read from the caller. This device's own
    Manager only."""
    if not caller_is_local(request):
        raise ForbiddenError(t("error.folders.this_device_only"))
    try:
        found = offer_files.preview_path(source, key)
    except offer_files.FolderFileError:
        raise service_errors.NotFoundError(t("error.folders.no_file")) from None
    return FileResponse(folder_browse.media_file(str(found)), headers=LIBRARY_FILE)
