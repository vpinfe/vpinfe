"""Putting the files VPX finds by name in a game's folder, and taking one out.

`asset_lens` lists them; this writes.
"""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

from common import service_errors
from common.atomic_write import staged_for
from common.games import asset_lens, game_lens, media_ops, media_placement, table_lens
from common.games.asset_registry import (
    BACKGLASS_FILES,
    backglass_file_kind,
    is_readme,
    spec_for,
)
from common.games.asset_resolver import ROMS_FOLDER, VPX_ASSET_KINDS, AssetKind
from common.games.game import Game
from common.games.game_repository import game_to_row
from common.i18n import t

logger = logging.getLogger("vpinfe.common.games.asset_ops")

_KINDS = {kind.key: kind for kind in VPX_ASSET_KINDS}
_EXTENSIONS = frozenset(kind.extension for kind in VPX_ASSET_KINDS)


def kind_or_refuse(kind: str) -> AssetKind:
    found = _KINDS.get(str(kind or ""))
    if found is None:
        raise service_errors.RefusedError(
            t("error.assets.unknown_kind"),
            details={"unknown": kind, "known": sorted(_KINDS)})
    return found


def _folder(game: Game) -> Path:
    return Path(game.full_path_game or "")


def _stem(game: Game, kind: AssetKind, table_id: str) -> str:
    """The name a file of this kind takes at this tier: the table's, or the folder's."""
    if table_id:
        return media_ops.stem_or_refuse(game, table_id)
    if not kind.folder_fallback:
        raise service_errors.RefusedError(
            t("error.assets.table_only", label=spec_for(kind.key).label),
            details={"kind": kind.key})
    return _folder(game).name


def _here(game_dir: Path, name: str) -> list[str]:
    """The file already at this name, matched without case as VPX matches it."""
    wanted = name.lower()
    try:
        return sorted(entry.name for entry in game_dir.iterdir()
                      if entry.is_file() and entry.name.lower() == wanted)
    except OSError:
        return []


def placements(game_id: str, kind: str) -> dict:
    """Every name this kind can take in this folder, with what each would replace."""
    found_kind = kind_or_refuse(kind)
    game = game_lens.game_or_refuse(game_id)
    game_dir = _folder(game)
    found = []
    if found_kind.folder_fallback:
        found.append({"table": "", "label": "", "base": game_dir.name,
                      "displaces": _here(game_dir, game_dir.name + found_kind.extension)})
    for table in table_lens.table_rows(game, game_to_row(game)):
        stem = Path(str(table.get("filename") or "")).stem
        if not table.get("id") or not stem or stem.lower() in {
                str(item["base"]).lower() for item in found}:
            continue
        found.append({"table": table["id"], "label": table["filename"], "base": stem,
                      "displaces": _here(game_dir, stem + found_kind.extension)})
    return {"placements": found, "extensions": [found_kind.extension]}


def _extension_or_refuse(kind: AssetKind, filename: str) -> None:
    if Path(filename).suffix.lower() != kind.extension:
        raise service_errors.RefusedError(
            t("error.assets.wrong_extension", label=spec_for(kind.key).label,
              extension=kind.extension),
            details={"kind": kind.key, "file": filename})


def displaced(game_id: str, kind: str, filename: str, table_id: str = "") -> dict:
    """What placing `filename` at this tier would replace, before the bytes are sent."""
    found_kind = kind_or_refuse(kind)
    _extension_or_refuse(found_kind, filename)
    game = game_lens.game_or_refuse(game_id)
    return {"displaced": _here(_folder(game),
                               _stem(game, found_kind, table_id) + found_kind.extension)}


def _redraw_picture(game_id: str) -> None:
    """A new backglass file draws again the picture it made before. The file is already
    written, so a failure costs the redraw, not the write."""
    from common.games import backglass_ops

    try:
        backglass_ops.redraw(game_id)
    except Exception:  # noqa: BLE001
        logger.exception("Could not redraw the backglass picture of %s", game_id)


def _settle_order(game_id: str) -> None:
    """The tables of the game draw in the order its backglass files now call for."""
    from common.games import backglass_order

    backglass_order.settle(game_id)


def refresh_backglass(game_id: str, kind: str = "backglass") -> None:
    """The game's backglass files of `kind` changed under it: draw their picture again,
    and where they are the kind that places an order, settle the tables for the order the
    files now call for."""
    _redraw_picture(game_id)
    if kind == "backglass":
        _settle_order(game_id)


def refresh_if_backglass(game_id: str, *paths: Path) -> None:
    """`refresh_backglass` where one of `paths` is a backglass file of either kind."""
    kinds = {backglass_file_kind(path) for path in paths} - {""}
    if kinds:
        refresh_backglass(game_id, "backglass" if "backglass" in kinds else kinds.pop())


def place_file(game_id: str, kind: str, table_id: str, source: Path,
               filename: str = "") -> dict:
    """Copy `source` in under this tier's name, replacing what was there.

    `filename` is the name the file arrived with, where `source` is a staging copy whose
    own name says nothing.
    """
    found_kind = kind_or_refuse(kind)
    _extension_or_refuse(found_kind, filename or Path(source).name)
    if not Path(source).is_file():
        raise service_errors.RefusedError(t("error.games.not_file"),
                                          details={"path": str(source)})
    game = game_lens.game_for_writing(game_id)
    game_dir = _folder(game)
    target = game_dir / (_stem(game, found_kind, table_id) + found_kind.extension)
    going = _here(game_dir, target.name)
    with staged_for(target) as staged:
        shutil.copyfile(source, staged)
        for other in going:
            if other != target.name:
                (game_dir / other).unlink()
    media_placement.record_origin(game_dir, target)
    if found_kind.key in BACKGLASS_FILES:
        refresh_backglass(game_id, found_kind.key)
    return {"written": target.name, "displaced": going}


def remove(game_id: str, path: str, *, keep_copy: bool = True) -> dict:
    """Delete one asset file, one kind's folder, a file directly in the ROM folder, or a
    readme directly in the game's folder, named by its path in the game's folder.

    A file goes to Backups first and the answer carries an `undo` token, unless
    `keep_copy` is off. A folder is taken whole, with no copy and no way back."""
    game = game_lens.game_for_writing(game_id)
    root = _folder(game).resolve()
    found = asset_lens.inside(root, path)
    folders = {name.lower() for name in asset_lens.whole_folders(root)} \
        | asset_lens.pup_pack_folders(root)
    if found.is_dir() and found.relative_to(root).as_posix().lower() in folders:
        shutil.rmtree(found)
        return {"removed": [path], "undo": ""}
    one_file = (
        (found.suffix.lower() in _EXTENSIONS and found.is_file())
        or (found.is_file() and found.parent.relative_to(root).as_posix().lower() == ROMS_FOLDER)
        or (found.is_file() and found.parent == root and is_readme(found.name)))
    if not one_file:
        raise service_errors.RefusedError(t("error.assets.not_removable"),
                                          details={"path": path})
    glass = backglass_file_kind(found)
    if keep_copy:
        from common.games import file_move

        taken = file_move.take_out(game_id, root, file_move.ASSET, glass, [found])
        return {"removed": [path], "undo": str(taken["undo"])}
    found.unlink()
    refresh_if_backglass(game_id, found)
    return {"removed": [path], "undo": ""}


__all__ = ["displaced", "kind_or_refuse", "place_file", "placements",
           "refresh_backglass", "refresh_if_backglass", "remove"]
