"""Every game's pictures at once: listed, zipped and deleted.

A game's own pictures, and putting one back, are under `/games/{id}/pictures`.
"""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Query
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response

from common.games import picture_ops

from . import models, scopes
from .auth import requires

router = APIRouter(prefix="/pictures", tags=["pictures"])


def _selected(payload: models.PictureSelectionRequest) -> list[dict[str, str]]:
    return [{"game_id": one.game_id, "name": one.name} for one in payload.pictures]


@router.get("", summary="Every game's pictures",
            dependencies=[requires(scopes.GAMES_READ)])
def get_pictures(q: str = Query("")) -> models.PictureList:
    """Newest first. `q` keeps the pictures of games whose name holds it."""
    return models.PictureList.model_validate(picture_ops.library_listing(q))


@router.post("/archive", summary="Several pictures as one zip",
             dependencies=[requires(scopes.GAMES_READ)], response_class=Response)
async def post_archive(payload: models.PictureSelectionRequest) -> Response:
    """A POST so a long selection fits: it reads and changes nothing. Pictures of more than
    one game come in a folder for each."""
    name, data = await run_in_threadpool(picture_ops.archive, _selected(payload))
    fallback = name.encode("ascii", "replace").decode().replace('"', "'")
    return Response(data, media_type="application/zip", headers={
        "Content-Disposition":
            f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(name)}"})


@router.post("/delete", summary="Delete several pictures",
             dependencies=[requires(scopes.GAMES_WRITE)])
async def post_delete(payload: models.PictureSelectionRequest) -> models.PicturesRemoved:
    """A POST so a long selection fits. A picture that cannot be deleted is named in
    `failed` and the rest are deleted anyway. There is no way to bring them back."""
    return models.PicturesRemoved.model_validate(
        await run_in_threadpool(picture_ops.remove_many, _selected(payload)))
