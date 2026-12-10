"""The one-time move of VPinMediaDB's DMD art from the DMD slot to the Full DMD slot.

VPinMediaDB's `dmd` and `dmd_video` are the whole score area with its art, which is Full DMD.
A library may hold them under the DMD names, where they were filed as DMD. A file moves only
when it is provably the one VPinMediaDB gave: the ledger records it from there and its hash
still matches, or (no record, as 2.x kept none) its hash is one VPinMediaDB publishes for
that game. A file a person added or changed stays where it is.
"""

from __future__ import annotations

import logging
import os
import threading
from pathlib import Path
from typing import Any

from common.games import asset_origin, info_files, media_placement
from common.games.collection_store import COLLECTIONS_SCHEMA, CollectionStore
from common.games.game_metadata import effective_vps_id, normalize_meta
from common.media.media_specs import MEDIA_SPECS, fixed_page_name, supported_named
from common.online import vpsdb_media

logger = logging.getLogger("vpinfe.common.games.full_dmd_migration")

MIGRATION = "vpinmediadb_dmd_is_full_dmd"

MOVES = {"scoreview": "full_dmd", "scoreview_video": "full_dmd_video"}
_SPEC_BY_KIND = {spec.kind: spec for spec in MEDIA_SPECS}

_lock = threading.Lock()
_ledger_only_ran = False


def _published(manifest: dict, game: Any) -> set[str]:
    """The hashes VPinMediaDB publishes for this game's DMD, in every size."""
    vps_id = effective_vps_id(normalize_meta(game.meta_config or {}))
    if not manifest or not vps_id:
        return set()
    offers = vpsdb_media.offered(manifest, vps_id)
    return {item["md5"] for kind in MOVES.values() for item in offers.get(kind) or []
            if item.get("md5")}


def _ours(path: Path, source: dict | None, published: set[str]) -> bool:
    """Whether the file is, byte for byte, one VPinMediaDB gave."""
    if source is not None:
        if str(source.get("host") or "") != vpsdb_media.PUBLISHER:
            return False
        recorded = str(source.get("hash") or "")
        if recorded:
            return vpsdb_media.file_md5(path) == recorded
    return bool(published) and vpsdb_media.file_md5(path) in published


def _destination(game_dir: Path, path: Path, kind: str, stem: str) -> Path | None:
    """The same file at the same tier under the Full DMD name, or None where that name is
    not one a Full DMD can have."""
    full = MOVES[kind]
    try:
        if stem == media_placement.FIXED:
            name = fixed_page_name(_SPEC_BY_KIND[full], 1, path.suffix.lower())
        else:
            name = media_placement.target_name(full, stem, path.suffix, game_dir=game_dir)
    except media_placement.UnplaceableError:
        return None
    return path.with_name(name)


def _candidates(game_dir: Path) -> list[tuple[Path, str, str]]:
    """Every DMD picture and video at any tier, as `(path, kind, stem)`."""
    found = []
    for folder in (game_dir / "medias", game_dir):
        try:
            entries = sorted(entry for entry in folder.iterdir() if entry.is_file())
        except OSError:
            continue
        for entry in entries:
            named = supported_named(entry.name)
            if named is not None and named.kind in MOVES:
                found.append((entry, named.kind, named.stem))
    return found


def _move_in(game: Any, manifest: dict) -> int:
    game_dir = Path(str(game.full_path_game or ""))
    candidates = _candidates(game_dir)
    if not candidates:
        return 0
    ledger = asset_origin.sources(game_dir)
    published = _published(manifest, game)
    info = info_files.game_info_path(game_dir)
    moved = 0
    for path, kind, stem in candidates:
        key = asset_origin.path_of(game_dir, path)
        if not _ours(path, ledger.get(key), published):
            continue
        target = _destination(game_dir, path, kind, stem)
        if target is None:
            continue
        keeping = media_placement.held(game_dir, MOVES[kind], stem)
        try:
            if keeping is not None:
                path.unlink()
            elif target.exists():
                continue
            else:
                os.replace(path, target)
        except OSError:
            logger.warning("Could not move %s to the Full DMD name", path, exc_info=True)
            continue
        moved += 1
        if not info.is_file():
            continue
        try:
            from common.games.info_file import MetaConfig

            config = MetaConfig(str(info))
            entry = config.asset_entries([key])[key]
            if keeping is not None:
                config.rewrite_assets({key: None})
            elif entry is not None:
                config.rewrite_assets({key: None, asset_origin.path_of(game_dir, target): entry})
            else:
                config.add_asset(str(target), vpsdb_media.PUBLISHER,
                                 vpsdb_media.file_md5(target))
        except Exception:
            logger.warning("Moved %s but could not carry its record across", path,
                           exc_info=True)
    return moved


def move_downloads(manifest: dict) -> tuple[int, bool]:
    """Move every provable VPinMediaDB download across the library. `manifest` is the index
    as held, or empty, in which case only a file the ledger records can be proven. Returns
    how many files moved, and whether every game could be looked through."""
    from common.games import game_repository, media_service

    total, whole = 0, True
    for game in game_repository.all_games():
        if not game.full_path_game:
            continue
        try:
            moved = _move_in(game, manifest)
        except Exception:
            logger.warning("Could not look through %s for DMD art to move",
                           getattr(game, "game_dir_name", "?"), exc_info=True)
            whole = False
            continue
        if moved:
            total += moved
            game_repository.refresh_game(Path(str(game.full_path_game)))
    if total:
        media_service.invalidate_media_cache()
        logger.info("Moved %s downloaded DMD file(s) to Full DMD", total)
    return total, whole


def run_if_due(collections: CollectionStore, manifest: dict) -> int:
    """One wake of the sources watch. Done is recorded only after a pass that had the index,
    since a file with no record cannot be proven without it; until then the passes without
    it are made once per process, with the ledger alone."""
    global _ledger_only_ran
    if collections.has_migrated(MIGRATION):
        return 0
    if collections.schema_version() > COLLECTIONS_SCHEMA:
        logger.warning("Collections file is schema %s, newer than this build's %s; "
                       "leaving downloaded DMD art where it is",
                       collections.schema_version(), COLLECTIONS_SCHEMA)
        return 0
    with _lock:
        if not manifest and _ledger_only_ran:
            return 0
        _ledger_only_ran = not manifest
    moved, whole = move_downloads(manifest)
    if manifest and whole:
        with collections.mutate() as store:
            store.record_migration(MIGRATION)
    return moved
