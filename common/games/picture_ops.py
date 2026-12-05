"""A game's Pictures by its id, and every game's: listed, served, kept, removed and put back."""

from __future__ import annotations

import zipfile
from collections.abc import Callable
from io import BytesIO
from pathlib import Path
from typing import Any

from common import service_errors
from common.failures import why
from common.games import game_lens, game_repository, pictures
from common.games.game_metadata import game_title
from common.i18n import t
from common.media import sized_media


def _folder(game_id: str) -> Path:
    return Path(game_lens.game_or_refuse(game_id).full_path_game or "")


def _folder_for_writing(game_id: str) -> Path:
    return Path(game_lens.game_for_writing(game_id).full_path_game or "")


def _named(name: str) -> str:
    if not pictures.is_name(name):
        raise service_errors.RefusedError(t("error.games.not_png", name=name))
    return name


def _found(game_id: str, name: str) -> Path:
    path = pictures.folder_of(_folder(game_id)) / _named(name)
    if not path.is_file():
        raise service_errors.NotFoundError(t("error.games.no_picture", name=name))
    return path


def _named_rows(game: Any, game_id: str) -> list[dict[str, Any]]:
    """The game's pictures, each with the game it is of and the name a download gets."""
    name = game_title(game)
    return [{**row, "game_id": game_id, "game_name": name,
             "download_name": pictures.download_name(name, row["taken"])}
            for row in pictures.listed(game.full_path_game or "")]


def listing(game_id: str, table_id: str = "") -> dict:
    """Newest first. Only `table_id`'s where one is named."""
    rows = _named_rows(game_lens.game_or_refuse(game_id), game_id)
    if table_id:
        rows = [row for row in rows if row["table_id"] == table_id]
    return {"pictures": rows}


def library_listing(q: str = "") -> dict:
    """Every game's pictures, newest first. Only those of games whose name holds `q` where
    one is given."""
    needle = q.strip().lower()
    rows: list[dict[str, Any]] = []
    for game_id, game in game_repository.catalog().items():
        if not game.full_path_game:
            continue
        if needle and needle not in game_title(game).lower():
            continue
        rows.extend(_named_rows(game, game_id))
    rows.sort(key=lambda row: row["taken"], reverse=True)
    return {"pictures": rows}


def picture_file(game_id: str, name: str, size: int | None = None) -> sized_media.Served:
    size = sized_media.size_or_refuse(size, "image")
    return sized_media.served(_found(game_id, name), size)


def remove(game_id: str, name: str) -> dict:
    folder = _folder_for_writing(game_id)
    _found(game_id, name)
    pictures.delete(folder, name)
    return {"removed": name}


def remove_many(items: list[dict[str, str]], *, skip_kept: bool = False,
                stop: Callable[[], bool] | None = None) -> dict:
    """Delete each picture named by `game_id` and `name`. One that cannot be deleted does
    not stop the rest: `failed` names it with the reason. With `skip_kept` a picture
    marked kept when its turn comes is left, and one whose game's marks cannot be read
    is failed rather than deleted. `stop` is asked before each, and ends the run."""
    removed, size, failed = 0, 0, []
    for item in items:
        if stop is not None and stop():
            break
        game_id, name = str(item.get("game_id") or ""), str(item.get("name") or "")
        try:
            if skip_kept and name in pictures.read_kept(_folder(game_id)):
                continue
            weight = _found(game_id, name).stat().st_size
            remove(game_id, name)
        except (service_errors.ServiceError, OSError, ValueError) as exc:
            failed.append({"game_id": game_id, "name": name, "reason": why(exc)})
            continue
        removed += 1
        size += weight
    return {"removed": removed, "size_bytes": size, "failed": failed}


def set_kept(game_id: str, name: str, kept: bool) -> dict:
    """Mark the picture as kept, or clear the mark. Kept pictures are left by the
    automatic cleanup."""
    folder = _folder_for_writing(game_id)
    _found(game_id, name)
    try:
        pictures.set_kept(folder, name, kept)
    except OSError as exc:
        raise service_errors.BlockedError(t("error.games.picture_kept_unwritten")) from exc
    return {"name": name, "kept": kept}


def archive(items: list[dict[str, str]]) -> tuple[str, bytes]:
    """The pictures named by `game_id` and `name` in one zip, a folder to each game where
    they come from more than one. Answers the zip's file name and its bytes."""
    found = []
    for item in items:
        game_id = str(item.get("game_id") or "")
        found.append((game_title(game_lens.game_or_refuse(game_id)),
                      _found(game_id, str(item.get("name") or ""))))
    several = len({path.parent for _title, path in found}) > 1
    used: set[str] = set()
    out = BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as zipped:
        for title, path in found:
            inside = pictures.download_name(title, pictures.row(path)["taken"])
            if several:
                inside = f"{pictures.clean(title)}/{inside}"
            stem, count = inside.removesuffix(pictures.SUFFIX), 2
            while inside in used:
                inside = f"{stem} {count}{pictures.SUFFIX}"
                count += 1
            used.add(inside)
            zipped.write(path, inside)
    called = found[0][0] if found and not several else ""
    return f"{pictures.clean(called)}.zip", out.getvalue()


def put(game_id: str, name: str, data: bytes, kept: bool = False) -> dict:
    """Write `data` as the picture `name`, where no picture has that name. `kept` marks it
    kept, which is how a deleted one comes back."""
    folder = _folder_for_writing(game_id)
    try:
        path = pictures.put(folder, _named(name), data)
    except ValueError as exc:
        raise service_errors.RefusedError(t("error.games.picture_not_png")) from exc
    except FileExistsError as exc:
        raise service_errors.BlockedError(t("error.games.file_exists"),
                                          details={"name": name}) from exc
    if kept:
        try:
            pictures.set_kept(folder, name, True)
        except OSError as exc:
            raise service_errors.BlockedError(t("error.games.picture_kept_unwritten")) from exc
    return pictures.row(path)


__all__ = ["archive", "library_listing", "listing", "picture_file", "put", "remove",
           "remove_many", "set_kept"]
