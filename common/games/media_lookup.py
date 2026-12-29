"""Find the media file behind /media/<table_id>/<kind>.

Addressed by table because tier 1 of the chain keys off the table, and resolved that way
too: the scan records one resolution per .vpx, so two builds in a folder can differ.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from common.games import game_identity
from common.games.game import GameRecord
from common.games.game_metadata import normalize_meta
from common.games.tables import entry_filename, table_entries
from common.media.media_specs import (
    MEDIA_SPECS,
    PLAYFIELD_KINDS,
    canonical_kind,
    playfield_pick,
    playfield_source,
)

_ATTR_BY_KIND = {spec.kind: spec.attr for spec in MEDIA_SPECS}
_PAGED = {spec.kind: spec.pages for spec in MEDIA_SPECS}
_PAYLOAD_KEY = {spec.kind: spec.payload_key for spec in MEDIA_SPECS}

SCORE_VIEW = "scoreview"
FULL_DMD = "full_dmd"
REAL_DMD = "real_dmd"
NOTHING = "nothing"

# The kinds a theme asking for the score view's media gets what the screen shows for, and
# for each the kind that holds the same medium under Full DMD and the pair (standard,
# color) that holds it under Real DMD.
SCORE_VIEW_FULL_KIND = {"scoreview": "full_dmd", "scoreview_video": "full_dmd_video"}
_REAL_KINDS = {"scoreview": ("real_dmd", "real_dmd_color"),
               "scoreview_video": ("real_dmd_video", "real_dmd_color_video")}


# The kinds whose answer depends on what this device shows.
SHOWN_KINDS = frozenset(SCORE_VIEW_FULL_KIND) | frozenset(PLAYFIELD_KINDS)


@dataclass(frozen=True)
class Shows:
    """What the score view screen shows, which Real DMD art comes first under it, and
    what the playfield plays."""

    shows: str = SCORE_VIEW
    real_dmd_priority: str = "color"
    playfield: str = "table"


DEFAULT_SHOWS = Shows()


def _resolved(game: GameRecord, table_id: str, kind: str) -> str:
    """What the scan resolved for one kind of one table, or "" for nothing."""
    by_table = getattr(game, "media_by_table", None)
    filename = table_filename(game, table_id).lower()
    if by_table is not None and filename in by_table:
        # No fallback: dropping through would hand this table whatever the *default*
        # table resolved.
        return str(by_table[filename].get(kind, "") or "").strip()
    # Nothing per-table to consult, so the default table's answer is the honest one.
    return str(getattr(game, _ATTR_BY_KIND[kind], "") or "").strip()


def screen_file(game: GameRecord, table_id: str, kind: str, shows: Shows) -> str:
    """The file a theme gets for `kind` on a device that shows `shows`.

    The one place the choice is decided. A kind that is neither the score view's nor the
    playfield's is its own file. Full DMD falls back to the Score View file; Real DMD
    never falls back to art.
    """
    if kind in PLAYFIELD_KINDS:
        return str(playfield_pick(shows.playfield, kind,
                                  lambda one: _resolved(game, table_id, one)) or "")
    full = SCORE_VIEW_FULL_KIND.get(kind)
    if not full or shows.shows == SCORE_VIEW:
        return _resolved(game, table_id, kind)
    if shows.shows == FULL_DMD:
        return _resolved(game, table_id, full) or _resolved(game, table_id, kind)
    if shows.shows == REAL_DMD:
        standard, color = _REAL_KINDS[kind]
        ordered = (standard, color) if shows.real_dmd_priority == "standard" \
            else (color, standard)
        return next((found for one in ordered
                     if (found := _resolved(game, table_id, one))), "")
    return ""


def playfield_views(game: GameRecord, table_id: str, shows: Shows) -> dict[str, str]:
    """Which view each playfield kind a table has is a file of: `standard`, `fss` or
    `desktop`. A kind with no file is absent."""
    out: dict[str, str] = {}
    for kind in PLAYFIELD_KINDS:
        got, view = playfield_source(shows.playfield, kind,
                                     lambda one: _resolved(game, table_id, one))
        if got:
            out[kind] = view
    return out


def screen_payload(game: GameRecord, shows: Shows) -> dict[str, str | None]:
    """The fields of a contract 1 row that follow what the device shows, for the table the
    row stands for."""
    return {_PAYLOAD_KEY[kind]: screen_file(game, "", kind, shows) or None
            for kind in (*SCORE_VIEW_FULL_KIND, *PLAYFIELD_KINDS)}


def _resolved_pages(game: GameRecord, table_id: str, kind: str) -> list[str]:
    """Every page the scan resolved for one paged kind of one table, page 1 first.

    A kind with a single page has no entry in the pages map, so its one file stands in.
    """
    by_table = getattr(game, "media_pages_by_table", None)
    filename = table_filename(game, table_id).lower()
    if by_table is not None and filename in by_table:
        pages = by_table[filename].get(kind)
    else:
        pages = (getattr(game, "media_pages", None) or {}).get(kind)
    if pages:
        return [str(page) for page in pages]
    first = _resolved(game, table_id, kind)
    return [first] if first else []


def resolved_kinds(game: GameRecord, table_id: str = "",
                   shows: Shows | None = None) -> list[str]:
    """The kinds a table has a file for, in spec order. Names, never paths.

    With `shows`, the score view's and the playfield's kinds are listed by what the device
    would play.
    """
    if shows is None:
        return [kind for kind in _ATTR_BY_KIND if _resolved(game, table_id, kind)]
    return [kind for kind in _ATTR_BY_KIND if screen_file(game, table_id, kind, shows)]


def page_counts(game: GameRecord, table_id: str = "") -> dict[str, int]:
    """How many pages each kind has for a table, for the kinds with two or more."""
    return {kind: len(pages) for kind in _PAGED
            if _PAGED[kind] and len(pages := _resolved_pages(game, table_id, kind)) > 1}


def game_for_table(games: Sequence[Any], table_id: str) -> Any | None:
    """The game that owns a table id, or the game with that id.

    A folder no build has touched has no table ids yet but still has art, so its entry
    addresses media by the game's id.
    """
    wanted = str(table_id or "").strip()
    if not wanted:
        return None
    for game in games:
        if wanted in table_entries(normalize_meta(getattr(game, "meta_config", {}))):
            return game
    return game_identity.find_by_id(games, wanted)


def table_filename(game: GameRecord, table_id: str) -> str:
    """The .vpx the id names, or "" when the id named the game rather than a table."""
    entries = table_entries(normalize_meta(getattr(game, "meta_config", {})))
    return entry_filename(entries.get(str(table_id or "").strip()))


def media_path(games: Sequence[Any], table_id: str, kind: str, page: int = 1,
               shows: Shows | None = None) -> Path | None:
    """The file behind /media/<table_id>/<kind>, or None if there is not one.

    `page` counts from 1 and means something only for a paged kind; page 1 is the file
    the kind has always answered with. `shows` is what the device shows, for a
    caller that is a theme; without it every kind is its own file.
    """
    # A theme built against an older kind name still addresses media by it.
    kind = canonical_kind(kind)
    if kind not in _ATTR_BY_KIND:
        return None
    game = game_for_table(games, table_id)
    if game is None:
        return None

    if page == 1:
        resolved = (_resolved(game, table_id, kind) if shows is None
                    else screen_file(game, table_id, kind, shows))
    else:
        pages = _resolved_pages(game, table_id, kind) if _PAGED.get(kind) else []
        resolved = pages[page - 1] if 1 <= page <= len(pages) else ""
    if not resolved:
        return None
    path = Path(resolved)
    return path if path.is_file() else None


def media_pages(games: Sequence[Any], table_id: str, kind: str) -> list[Path]:
    """The files a paged kind has for a table, in page order. One for a kind with a single
    page, none for a kind with nothing, and the one file for a kind that does not page."""
    kind = canonical_kind(kind)
    if kind not in _ATTR_BY_KIND:
        return []
    game = game_for_table(games, table_id)
    if game is None:
        return []
    pages = _resolved_pages(game, table_id, kind)
    return [path for path in map(Path, pages) if path.is_file()]
