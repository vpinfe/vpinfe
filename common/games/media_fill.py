"""Getting a game the art it has no file for, and noting when a source has a newer version.

A slot is filled only when nothing serves it. What counts as wanted is Kinds and the
online sources that are on; the size is the one the display settings name. A backglass
picture is also drawn from the game's own backglass file, which needs no match and no
network, and is tried before anything is downloaded.
"""

from __future__ import annotations

import logging
import tempfile
import threading
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple
from urllib.parse import urlencode

from common import service_errors
from common.config.config_access import MediaConfig, cfg_bool
from common.config.config_store import ConfigStore
from common.config.paths import get_ini_config
from common.games.game_metadata import effective_vps_id, game_label, normalize_meta
from common.i18n import t
from common.media.media_specs import MEDIA_SPECS, media_family, media_label_map
from common.runtime import jobs, shutdown
from common.runtime.jobs import JobReporter
from common.security.http_client import CEILINGS

if TYPE_CHECKING:
    from common.online.sources import Offer

logger = logging.getLogger("vpinfe.common.games.media_fill")

_SPECS = {spec.kind: spec for spec in MEDIA_SPECS}

_lock = threading.Lock()
_pending: list[str] = []
# The job that asked for each pending folder's fill, where one did.
_askers: dict[str, str] = {}
_running = False
# Whether a game that is new has asked for the run in hand, which then says what it did even
# where that is nothing; a run for games already half done says nothing when it finds none.
_loud = False
_run_job: jobs.Job | None = None


def enabled() -> bool:
    return cfg_bool(get_ini_config(), "automatic", "get_media_for_new_games", True)


def _hidden_kinds() -> set[str]:
    """The kinds not in use, whether switched off or never chosen: a bulk download never
    switches a kind on."""
    from common.games import library_policy
    from common.media.media_specs import media_label_map

    return set(media_label_map()) - library_policy.kept_kinds()["media"]


def kept_kinds() -> set[str]:
    """The kinds this library collects that some enabled source publishes."""
    from common.online import sources

    hidden = _hidden_kinds()
    offered: set[str] = set()
    for source in sources.catalogs(sources.filling_ids()):
        offered |= source.kinds
    return {kind for kind in _SPECS if kind not in hidden and kind in offered}


def fillable_kinds() -> set[str]:
    """The kinds a fill may put in an empty slot: the kept kinds, and the kinds a game's
    own files can supply where no online source is on."""
    return kept_kinds() | (set(_LOCAL) - _hidden_kinds())


def _file_offers(game_id: str) -> bool:
    """Whether the game has a backglass file of either kind that can be drawn."""
    from common.games import backglass_ops

    return bool(backglass_ops.unpicked(game_id))


def _file_draws(game_id: str) -> None:
    from common.games import backglass_ops

    kind = backglass_ops.unpicked(game_id) or backglass_ops.KIND
    backglass_ops.place_picture(game_id, kind=kind)


# A kind a game's own file can supply: whether it has one, and putting its picture in the
# slot. A game with no VPS match has these as much as any other.
_LOCAL: dict[str, tuple[Callable[[str], bool], Callable[[str], None]]] = {
    "backglass": (_file_offers, _file_draws),
}


def _from_file(kind: str, game_id: str, name: str) -> bool:
    """Whether the game's own file filled the slot. A file that offered a picture and
    then failed to draw it leaves the slot to the online sources."""
    offers, draws = _LOCAL.get(kind, (None, None))
    if offers is None or draws is None or not offers(game_id):
        return False
    try:
        draws(game_id)
    except Exception as exc:  # noqa: BLE001 - the online sources are still asked
        logger.warning("Getting art: could not draw %s for %s from its file: %s",
                       kind, name, exc)
        return False
    return True


def _survey(*, quiet: bool = False) -> tuple[tuple[str, ...], list[str], bool]:
    """The ids of the filling sources that answer now, the names of the enabled ones that
    cannot be reached, and whether one of the filling sources is among them, asking each
    source once."""
    from common.online import sources

    filling = set(sources.filling_ids())
    live: list[str] = []
    down: list[str] = []
    filler_down = False
    for source in sources.catalogs(sources.enabled_ids()):
        state = source.status()
        if state == sources.READY and source.id in filling:
            live.append(source.id)
        elif state == sources.UNREACHABLE:
            down.append(source.name)
            filler_down = filler_down or source.id in filling
            if not quiet:
                logger.warning("%s could not be reached, so nothing is fetched from it "
                               "this time", source.name)
    return tuple(live), down, filler_down


def _answers(*, quiet: bool = False) -> tuple[tuple[str, ...], list[str]]:
    """The ids of the filling sources that answer now and the names of the enabled ones that
    cannot be reached, asking each source once."""
    live, down, _ = _survey(quiet=quiet)
    return live, down


def _reachable() -> tuple[str, ...]:
    return _answers()[0]


def _size(kind: str, media: MediaConfig) -> str:
    group = _SPECS[kind].asset_group or ""
    return {"table_resolution": media.playfield_resolution,
            "table_video_resolution": media.playfield_video_resolution}.get(group, group)


def is_gap(row: dict[str, Any]) -> bool:
    """A media row the fill would fetch for: no file serves the game's tables, and no
    set someone chose answers the slot."""
    return (not row.get("table") and not row.get("present")
            and not str(row.get("standing_in") or "").startswith("set:"))


def _gaps(game_id: str) -> list[str]:
    from common.games import media_lens

    return [row["kind"] for row in media_lens.listing(game=game_id)["media"]
            if is_gap(row)]


def _held_as_another_kind(game: Any, kind: str, offer: Offer) -> bool:
    """Whether a file that is this offer's is in the game's folder under a kind other than
    `kind`: by the source's own version where that source placed it, else by hash."""
    from common.games import asset_origin, file_move, media_placement
    from common.games.tables import SOURCE_VERSION_KEY

    game_dir = Path(str(game.full_path_game))
    stems = {*(one.stem for one in file_move.tables_of(game)), game_dir.name,
             media_placement.FIXED}
    own = {str(piece.path).lower() for stem in stems
           for piece in media_placement.pieces(game_dir, kind, stem)}
    return any(
        offer.matches(str(source.get(SOURCE_VERSION_KEY) or "")
                      if source.get("host") == offer.source else "",
                      str(source.get("hash") or ""))
        and (game_dir / path).is_file() and str(game_dir / path).lower() not in own
        for path, source in asset_origin.sources(game_dir).items())


class Waiting(NamedTuple):
    """The slot is held for a source above the ones that answered, which could not be asked
    now. Nothing lower is used until it answers."""

    source: str
    id: str


def _pause(waiting: Waiting, reporter: JobReporter | None, proceed: Callable[[], bool],
           at: int, of: int) -> bool:
    """Wait inside the job for the source a slot is held for, where it will answer within
    the hour: its limit is spent or it said to wait. True once it may be asked again, false
    where it cannot be reached, will not answer within `source_limits.WINDOW`, or the job
    was stopped."""
    import time

    from common.online import source_limits, sources

    source = sources.get(waiting.id)
    if source is None or source.status() != sources.READY:
        return False
    seconds = source_limits.seconds_to_wait(source.id, source.limits, automatic=True)
    if not 0 < seconds <= source_limits.WINDOW:
        return False
    if reporter:
        reporter.progress(at, of, t("said.media_fill.busy", source=source.name,
                                    minutes=max(1, -(-seconds // 60))))
    until = time.monotonic() + seconds
    while proceed() and time.monotonic() < until:
        time.sleep(min(1.0, max(0.0, until - time.monotonic())))
    return proceed()



def _chosen(offers: list[Any], size: str) -> Any:
    """The file a fill takes of one source's offers: the one at the size asked for, else the
    source's own first choice, else the first listed."""
    return (next((one for one in offers if size and one.size == size), None)
            or next((one for one in offers if one.main), offers[0]))


def _fits(kind: str) -> Callable[[Any], bool]:
    """Whether a fill may take an offer: a folder file over the family's size ceiling is
    passed over, and a slot then passes down to the next source."""
    ceiling = CEILINGS.get(media_family(kind), CEILINGS["video"])
    return lambda one: not (one.index_key and one.length > ceiling)

def _fetch(game_id: str, kind: str, vps_id: str, size: str, game: Any = None,
           ) -> bool | None | Waiting:
    """Put the file of the first source in order that has one in the slot. False when no
    source has one, `Waiting` where a source above the first answer could not be asked, and
    None where the game already holds that file under another kind (nothing is downloaded)
    or the slot was filled while this downloaded (nothing is placed). The hash a ledger
    entry records is a check here, not a store."""
    from common.games import media_journal, media_places
    from common.online import offer_files, sources

    fits = _fits(kind)
    found, held = sources.first_offers(kind, vps_id, sources.filling_ids(),
                                       who={"game_id": game_id}, usable=fits, automatic=True)
    if held is not None:
        return Waiting(held.name, held.id)
    offers = [one for one in found if one.fillable and fits(one)]
    if not offers:
        return False
    offer = _chosen(offers, size)
    caller = jobs.current()
    pressed = caller is not None and caller.started_by.get("by") == jobs.BY_PERSON
    if not pressed and media_journal.passed_over(game_id, kind, offer.source, offer.ident):
        return None
    if game is not None and _held_as_another_kind(game, kind, offer):
        return None
    source = sources.get(offer.source)
    assert source is not None
    with tempfile.TemporaryDirectory() as staging:
        staged, done = offer_files.bring(source, offer, Path(staging), media_family(kind))
        # Another tool may have filled the slot while this downloaded: it is theirs, and
        # the list is checked again under the game's lock before it is written.
        placed = media_places.apply(game_id, [media_places.Place(
            kind, "", staged, offer.source, done.md5, offer.ident,
            sources.is_alternate(offer, offers))])[0]
    return None if placed.skipped else True


def _asks_by_name(live: Iterable[str]) -> bool:
    """Whether a source that answers by the game's own name is among `live`, so a game with
    no VPS entry can still be asked about."""
    from common.online import sources

    return any(one is not None and one.by_name for one in map(sources.get, live))


def _folders_to_games() -> dict[str, tuple[str, Any]]:
    from common.games import game_repository

    return {str(Path(str(game.full_path_game)).resolve()): (game_id, game)
            for game_id, game in game_repository.catalog().items()}


# A game, and the kinds to fill for it.
Target = tuple[str, Any, set[str]]


def _locked(games: list[Any]) -> dict[int, str]:
    """The games whose folders cannot be written to, each with why, and each named once in
    the log. Asked of every folder at once, so one that does not answer costs one wait and
    not one per file."""
    from common.games import library_folders

    held = {}
    for game, said in library_folders.blocked_games(games):
        logger.warning("Art: left %s alone: %s", game.game_dir_name, said)
        held[id(game)] = str(said)
    return held


# How a kind that was asked for and not placed is owed again.
SILENT = "silent"      # nothing answered: the network, or a source, did not respond
HELD = "held"          # a source said to wait, or its limit is spent
ANSWERED = "answered"  # a site answered and the file still could not be had or saved
LOOKUP = "lookup"      # a source that is up and has asks left failed to answer an ask

# Games in a row nothing answered for, after which an automatic run stops and leaves the rest.
SILENT_STOP = 3


def _how_it_failed(exc: BaseException) -> str:
    """Whether a failed fetch was for want of an answer. An HTTP error with a status is an
    answer, and so is a file that arrived damaged or was not a file; a timeout, a refused or
    dropped connection and an unknown host are not."""
    from urllib.error import HTTPError

    import requests

    from common import failures
    from common.security.http_client import DamagedDownloadError, HostQuietError

    if isinstance(exc, HostQuietError):
        return HELD
    if isinstance(exc, (HTTPError, DamagedDownloadError, service_errors.NotAFileError)) or (
            isinstance(exc, requests.RequestException)
            and getattr(exc, "response", None) is not None):
        return ANSWERED
    return SILENT if failures.upstream(exc) else ANSWERED


def _how_it_waits(waiting: Waiting) -> str | None:
    """Why a slot is held for a source above the ones that answered: `SILENT` where that
    source is down, `LOOKUP` where it is up with asks left and its ask failed, `HELD` where
    its limit is spent or it said to wait, None where it needs setup, which no wait will
    change."""
    from common.online import source_limits, sources

    source = sources.get(waiting.id)
    if source is None:
        return None
    state = source.status()
    if state == sources.UNREACHABLE:
        return SILENT
    if state != sources.READY:
        return None
    return HELD if source_limits.seconds_to_wait(
        source.id, source.limits, automatic=True) else LOOKUP


def _fill_games(targets: list[Target], live: tuple[str, ...],
                reporter: JobReporter | None,
                proceed: Callable[[], bool], job: jobs.Job | None = None,
                caused: Mapping[str, str] | None = None, pace: str = "",
                automatic: bool = False, unreachable: bool = False) -> dict[str, int]:
    """Fetch each target's gaps. `filled` and `failed` count files; `unmatched` counts
    games with no VPS id, which nothing can be looked up for; `skipped` counts games whose
    folder cannot be written to. With no source reachable only the kinds a game's own
    file can supply are filled.

    With a `job`, each game is a target and each game with a gap gets an item: done with the
    kinds added, skipped with the kinds no source had, or failed. `caused` is the job that
    asked for a game's fill, by game id.

    `automatic` is the fill nobody asked for: each game's `media_owed` entry is cut down to
    the kinds it still owes, and the run stops after `SILENT_STOP` games in a row that
    nothing answered for. `unreachable` is whether a source that fills could not be reached,
    which is why no kind of a game can be asked. A game the run does not reach, one whose
    folder is locked and one whose gaps cannot be read keep their entry as it was."""
    counts = {"games": len(targets), "filled": 0, "unmatched": 0, "failed": 0, "skipped": 0}
    if not targets:
        return counts
    media = MediaConfig.from_config(get_ini_config())
    by_name = _asks_by_name(live)
    from common.online import sources

    any_by_name = unreachable and _asks_by_name(sources.filling_ids())
    locked = _locked([game for _, game, _ in targets])
    kinds = media_label_map()
    labels: dict[str, str] = {}
    if job:
        labels = {game_id: game_label(game) for game_id, game, _ in targets}
        for game_id, label in labels.items():
            job.add_target("game", label, id=game_id)
    silent_games = 0
    proved = False
    stuck: list[tuple[str, str]] = []
    for index, (game_id, game, wanted) in enumerate(targets):
        if not proceed():
            break
        if automatic and silent_games >= SILENT_STOP:
            logger.info("Art for new games: nothing answered for %s games in a row, so the "
                        "rest wait for the next run", silent_games)
            break
        because = (caused or {}).get(game_id, "")
        if id(game) in locked:
            counts["skipped"] += 1
            if job:
                job.add_item("game", labels[game_id], id=game_id, state=jobs.ITEM_SKIPPED,
                             note=locked[id(game)], caused_by=because)
            continue
        name = str(game.game_dir_name or "")
        if reporter:
            reporter.progress(index, len(targets),
                              t("said.media_fetch_paced", game=name, pace=pace) if pace
                              else t("said.media_fetch", game=name))
        vps_id = effective_vps_id(normalize_meta(game.meta_config or {}))
        counts["unmatched"] += bool(live and not vps_id)
        askable = bool(live) and (bool(vps_id) or by_name)
        reach = wanted if askable else wanted & set(_LOCAL)
        dark = automatic and unreachable and not askable and bool(vps_id or any_by_name)
        owed: set[str] = set()
        heard: set[str] = set()
        added: list[str] = []
        nothing: list[str] = []
        waiting: dict[str, list[str]] = {}
        broke: list[Exception] = []
        try:
            gaps = _gaps(game_id) if reach or dark else []
        except Exception as exc:
            logger.exception("Getting art: could not read what %s has", name)
            if job:
                job.add_item("game", labels[game_id], id=game_id, state=jobs.ITEM_FAILED,
                             error=jobs.failure_of(exc), caused_by=because)
            continue
        for at, kind in enumerate(gaps):
            if automatic and not proceed():
                owed.update(one for one in gaps[at:] if one in wanted)
                break
            if kind not in reach:
                if dark and kind in wanted:
                    owed.add(kind)
                    heard.add(SILENT)
                continue
            word = kinds.get(kind, kind)
            try:
                if _from_file(kind, game_id, name):
                    added.append(word)
                    continue
                if not askable:
                    if dark:
                        owed.add(kind)
                        heard.add(SILENT)
                    continue
                fetched = _fetch(game_id, kind, vps_id, _size(kind, media), game)
                while isinstance(fetched, Waiting) and _pause(
                        fetched, reporter, proceed, index, len(targets)):
                    fetched = _fetch(game_id, kind, vps_id, _size(kind, media), game)
                if isinstance(fetched, Waiting):
                    waiting.setdefault(fetched.source, []).append(word)
                    why = _how_it_waits(fetched)
                    if why:
                        owed.add(kind)
                        heard.add(why)
                    continue
                heard.add(ANSWERED)
                if fetched:
                    added.append(word)
                elif fetched is False:
                    nothing.append(word)
            except Exception as exc:
                counts["failed"] += 1
                broke.append(exc)
                owed.add(kind)
                heard.add(_how_it_failed(exc))
                logger.warning("Getting art: could not get %s for %s: %s", kind, name, exc)
        counts["filled"] += len(added)
        if automatic:
            from common.games import media_owed

            media_owed.settle(game_id, str(game.full_path_game or ""), media_owed.Outcome(
                frozenset(owed), any(_how_it_failed(one) == ANSWERED for one in broke)))
            if ANSWERED in heard:
                silent_games = 0
                proved = True
            elif heard & {SILENT, LOOKUP}:
                silent_games += 1
            if LOOKUP in heard:
                stuck.append((game_id, str(game.full_path_game or "")))
        if job:
            _record(job, game_id, labels[game_id], added, nothing, waiting, broke, because)
    if automatic and proved:
        from common.games import media_owed

        for game_id, folder in stuck:
            media_owed.fail_today(game_id, folder)
    return counts


def _record(job: jobs.Job, game_id: str, label: str, added: list[str], nothing: list[str],
            waiting: Mapping[str, list[str]], broke: list[Exception], because: str) -> None:
    """One game's item for a fill: what went wrong (with whatever was added before it), else
    what was added, else what was looked for and not found. `waiting` is what a source above
    the others could not be asked for, by source name, each its own item. A game with no gap
    has none."""
    show = [{"label": t("media_fill.action.open_media"),
             "link": "?" + urlencode({"view": "media", "game": game_id})}]
    if broke:
        job.add_item("game", label, id=game_id, state=jobs.ITEM_FAILED, note=added,
                     error=jobs.failure_of(broke[0]), actions=show, caused_by=because)
    elif added:
        job.add_item("game", label, id=game_id, section=t("media_fill.section.added"),
                     note=added, actions=show, caused_by=because)
    elif nothing:
        job.add_item("game", label, id=game_id, state=jobs.ITEM_SKIPPED,
                     section=t("media_fill.section.nothing_found"), note=nothing,
                     actions=show, caused_by=because)
    if not broke:
        for source, words in waiting.items():
            job.add_item("game", label, id=game_id, state=jobs.ITEM_SKIPPED,
                         section=t("media_fill.section.waiting", source=source), note=words,
                         actions=show, caused_by=because)


def _fill(folders: list[str], wanted: set[str], live: tuple[str, ...],
          reporter: JobReporter | None, proceed: Callable[[], bool],
          job: jobs.Job | None = None,
          caused: Mapping[str, str] | None = None, automatic: bool = False,
          unreachable: bool = False) -> dict[str, int]:
    """`automatic` is for the fill nobody asked for: a game listed in `media_owed` as owing
    only some kinds is filled for those alone."""
    from common.games import media_owed

    games = _folders_to_games()
    found = [games.get(str(Path(folder).resolve())) for folder in folders]
    by_id = {game_id: (caused or {}).get(folder, "")
             for folder, one in zip(folders, found, strict=True) if one
             for game_id in (one[0],)}
    only = {one.id: one.kinds for one in media_owed.entries() if one.id and one.kinds} \
        if automatic else {}
    targets = [(game_id, game, wanted & only[game_id] if game_id in only else wanted)
               for game_id, game in filter(None, found)]
    if automatic:
        targets.sort(key=lambda one: media_owed.tried_at(one[0]))
    return _fill_games(
        targets,
        live, reporter, proceed, job, by_id, automatic=automatic, unreachable=unreachable)


def fill(folders: Iterable[str | Path], kinds: Iterable[str] | None = None,
         reporter: JobReporter | None = None) -> dict[str, int]:
    """Fetch what each game in `folders` is missing, of `kinds` or else the fillable kinds.
    Never replaces a file, and never fetches a kind the library does not keep."""
    wanted = fillable_kinds() if kinds is None else fillable_kinds() & set(kinds)
    return _fill([str(folder) for folder in folders], wanted, _reachable(), reporter,
                 lambda: True)


def _scope(game_ids: Iterable[str] | None) -> dict[str, Any]:
    """The library's games named by `game_ids`, or all of them. Ids it does not hold
    are left out."""
    from common.games import game_repository

    held = game_repository.catalog()
    if game_ids is None:
        return dict(held)
    return {one: held[one] for one in dict.fromkeys(game_ids) if one in held}


def plan(game_ids: Iterable[str] | None = None) -> dict[str, Any]:
    """What getting missing art for these games would do, fetching nothing.

    Per kind the library keeps: how many games have no file for it, how many of those
    an enabled source or the game's own file has one for, and how many of that is the
    game's own file. Reads the catalog index, and the backglass file of a game that has
    a backglass gap.
    """
    from common.games import game_repository
    from common.online import sources

    with sources.settled(), game_repository.catalog_held():
        return _plan(game_ids)


def _plan(game_ids: Iterable[str] | None) -> dict[str, Any]:
    from common.games import media_lens
    from common.online import sources

    scope = _scope(game_ids)
    kept = fillable_kinds()
    kinds = [kind for kind in _SPECS if kind in kept]
    filling = sources.filling_ids()
    enabled = sources.catalogs(filling)
    live, unreachable = _answers(quiet=True)
    by_name = _asks_by_name(live)
    only = next(iter(scope)) if len(scope) == 1 else ""
    gaps: dict[str, list[str]] = {}
    for row in media_lens.listing(game=only)["media"] if scope else []:
        if row["game_id"] in scope and is_gap(row):
            gaps.setdefault(row["game_id"], []).append(row["kind"])
    missing = dict.fromkeys(kinds, 0)
    available = dict.fromkeys(kinds, 0)
    local = dict.fromkeys(kinds, 0)
    unmatched = 0
    for game_id, game in scope.items():
        vps_id = effective_vps_id(normalize_meta(game.meta_config or {}))
        unmatched += not vps_id
        for kind in gaps.get(game_id, []):
            if kind not in missing:
                continue
            missing[kind] += 1
            if kind in _LOCAL and _LOCAL[kind][0](game_id):
                available[kind] += 1
                local[kind] += 1
                continue
            if (vps_id or by_name) and live and sources.first_offers(
                    kind, vps_id, filling, who={"game_id": game_id},
                    usable=_fits(kind))[0]:
                available[kind] += 1
    return {"games": len(scope), "unmatched": unmatched,
            "sources": [source.name for source in enabled],
            "unreachable": unreachable,
            "kinds": [{"kind": kind, "missing": missing[kind],
                       "available": available[kind], "local": local[kind]}
                      for kind in kinds]}


class _Gap(NamedTuple):
    """A game with no file for a slot that a source has one for: its VPS entry, how many
    files the sources offer, its name and the file `_fetch` would take."""

    vps_id: str
    available: int
    name: str
    offer: Offer


def _offered() -> dict[str, dict[str, _Gap]]:
    """Per kind the library keeps, the games with no file for it that an enabled source has
    one for, by game id.

    Makes no request: a source answers from the index it already holds, and one that holds
    none yet offers nothing, so every gap reads as one no source fills. A backglass the
    game's own file could draw is not offered by a source, and a game with no VPS match has
    nothing a source can be asked for. With no source reachable the answer is empty.
    """
    from common.games import game_repository, media_lens
    from common.online import sources

    scope = _scope(None)
    kept = fillable_kinds()
    media = MediaConfig.from_config(get_ini_config())
    out: dict[str, dict[str, _Gap]] = {}
    with sources.settled(), game_repository.catalog_held(), sources.cached_only():
        live = _answers(quiet=True)[0]
        if not live or not scope:
            return {}
        filling = sources.filling_ids()
        by_name = _asks_by_name(live)
        matched: dict[str, str] = {}
        for row in media_lens.library_rows():
            game = scope.get(row["game_id"])
            if game is None or row["kind"] not in kept or not is_gap(row):
                continue
            if row["game_id"] not in matched:
                matched[row["game_id"]] = effective_vps_id(normalize_meta(game.meta_config or {}))
            vps_id = matched[row["game_id"]]
            if not vps_id and not by_name:
                continue
            fits = _fits(row["kind"])
            offers, _ = sources.first_offers(row["kind"], vps_id, filling,
                                             who={"game_id": row["game_id"]}, usable=fits)
            if offers := [one for one in offers if one.fillable and fits(one)]:
                first = sources.of_first(offers)
                out.setdefault(row["kind"], {})[row["game_id"]] = _Gap(
                    vps_id, len(offers), str(row.get("game") or ""),
                    _chosen(first, _size(row["kind"], media)))
    return out


def offered_listing() -> dict[str, list[dict[str, Any]]]:
    """`_offered` for a page that names the games: per kind, one record for each game a
    source can fill the slot of, with its id, its VPS entry, its name and how many files
    the sources offer. The records Needs You leaves out of its counts are exactly these.

    `source` and `size` name the file that filling the slot would take, and `picture` its
    address where it is a picture."""
    return {kind: [{"game_id": game_id, "vps_id": gap.vps_id, "name": gap.name,
                    "available": gap.available, "kind": kind, "source": gap.offer.source,
                    "size": gap.offer.size,
                    "picture": gap.offer.url if media_family(kind) == "image" else ""}
                   for game_id, gap in games.items()]
            for kind, games in _offered().items()}


def holders() -> dict[str, list[str]]:
    """The library's games by the VPS entry each is matched to: entry id to game ids. Makes
    no request. A game with no match is not in it."""
    out: dict[str, list[str]] = {}
    for game_id, game in sorted(_scope(None).items()):
        if vps_id := effective_vps_id(normalize_meta(game.meta_config or {})):
            out.setdefault(vps_id, []).append(game_id)
    return out


def offered_games() -> dict[str, list[str]]:
    """`_offered` by game: per kind, the ids of the games a source can fill the slot of."""
    return {kind: sorted(games) for kind, games in _offered().items()}


def offered_by_source() -> dict[str, list[tuple[str, str]]]:
    """`_offered` by the source whose file filling the slot would take: source id to the
    (game id, kind) slots it fills, in the order the games are held. Makes no request.
    A slot the game's own file fills is not counted, since the fill passes it over."""
    out: dict[str, list[tuple[str, str]]] = {}
    for kind, games in _offered().items():
        for game_id, gap in games.items():
            if kind in _LOCAL and _LOCAL[kind][0](game_id):
                continue
            out.setdefault(gap.offer.source, []).append((game_id, kind))
    return out


def fillable_games() -> dict[str, int]:
    """How many games each source would fill, or nothing where that cannot be worked out,
    so a failed count never hides the list it decorates."""
    try:
        return {one: len({game for game, _ in slots})
                for one, slots in offered_by_source().items()}
    except Exception:
        logger.warning("Could not count what the sources would fill", exc_info=True)
        return {}


def _slots_for_source(source_id: str) -> list[tuple[str, str]]:
    """The slots this source would fill, less those of games whose folders cannot be written
    to, which the fill leaves alone. Makes no request."""
    slots = offered_by_source().get(source_id, [])
    scope = _scope(None)
    held = _locked([scope[one] for one in {game for game, _ in slots} if one in scope])
    return [(game, kind) for game, kind in slots
            if game not in scope or id(scope[game]) not in held]


def plan_for_source(source_id: str) -> dict[str, Any]:
    """What `start_for_source` would fill, before it does: per kind the source gives, how
    many games lack it and how many of those it has a file for. `unmatched` counts the games
    nothing can be looked up for, which is none for a source that matches by name or folder."""
    from common.games import game_repository
    from common.online import sources

    with sources.settled(), game_repository.catalog_held():
        slots = _slots_for_source(source_id)
        whole = plan()
    offered = Counter(kind for _, kind in slots)
    source = sources.get(source_id)
    own = source.kinds if source is not None else frozenset(offered)
    by_name = source is not None and (source.by_name or source.files is not None)
    return {"games": whole["games"], "files": len(slots),
            "unmatched": 0 if by_name else whole["unmatched"],
            "kinds": [{"kind": row["kind"], "missing": row["missing"],
                       "available": offered.get(row["kind"], 0)}
                      for row in whole["kinds"] if row["kind"] in own]}


def start_for_source(source_id: str, kinds: Iterable[str] | None = None) -> jobs.Job:
    """Fill every slot this source has the file for now, of `kinds` where given, as one job
    with one Undo. Raises NotFoundError where it has none, since an empty slot list would
    fill the library."""
    chosen = None if kinds is None else set(kinds)
    slots = [(game, kind) for game, kind in offered_by_source().get(source_id, [])
             if chosen is None or kind in chosen]
    if not slots:
        raise service_errors.NotFoundError(t("error.media_fill.nothing_from_source"))
    return start(slots=slots, only=source_id)


def from_sources(job: jobs.Job | None, only: str | None = None) -> None:
    """Name the sources a fill draws from on the job, in the order they are asked, with the
    first one's address as its link. `only` names just that source."""
    from common.online import sources

    if job is None:
        return
    asked = [one for one in sources.catalogs(sources.filling_ids())
             if one.status() not in sources.WAITING and only in (None, one.id)]
    if asked:
        job.source = {"name": ", ".join(one.name for one in asked), "link": asked[0].url}


def time_left(targets: list[Target], live: tuple[str, ...]) -> str:
    """How long this fill takes where a source that is asked game by game limits how often it
    may be asked, as a sentence; "" where no wait is worth saying. Counts the gaps there are.
    A source answering many games at once, or one with no limit, is not slow."""
    import math

    from common.online import source_limits, sources

    slow = [source for source in sources.catalogs(sources.filling_ids())
            if source.limits > 0 and source.catalog is None and source.id in live]
    if not slow:
        return ""
    asks: dict[str, int] = {source.id: 0 for source in slow}
    games = 0
    for game_id, game, wanted in targets:
        if not effective_vps_id(normalize_meta(game.meta_config or {})):
            continue
        try:
            gaps = set(_gaps(game_id)) & wanted
        except Exception:
            continue
        games += bool(gaps)
        for source in slow:
            served = len(source.kinds & gaps)
            asks[source.id] += min(served, 1) if source.offers_all is not None else served
    longest, named = 0, None
    for source in slow:
        per_hour = max(1, int(source.limits * source_limits.AUTOMATIC_SHARE))
        hours = math.ceil(asks[source.id] / per_hour)
        if hours > longest:
            longest, named = hours, source
    if named is None or longest < 2:
        return ""
    return t("said.media_fill.time", games=games, source=named.name, count=longest)


def start(game_ids: Iterable[str] | None = None, kinds: Iterable[str] | None = None,
          slots: Iterable[tuple[str, str]] = (), only: str | None = None) -> jobs.Job:
    """Get missing art as a job: these games' gaps of `kinds`, or exactly `slots`.

    `only` is a source id: the job names that source alone, and is called Copy Missing Media
    where that source copies files from folders.

    `game_ids` None is the whole library and `kinds` None every kept kind. A kind the
    library does not keep is never fetched. Raises BlockedError while a fill runs.
    """
    kept = fillable_kinds()
    picked: dict[str, set[str]] = {}
    for game_id, kind in slots:
        picked.setdefault(game_id, set()).add(kind)
    if picked:
        targets = [(game_id, game, picked[game_id] & kept)
                   for game_id, game in _scope(picked).items()]
    else:
        chosen = kept if kinds is None else kept & set(kinds)
        targets = [(game_id, game, chosen) for game_id, game in _scope(game_ids).items()]

    def work(job: jobs.Job) -> dict[str, Any]:
        from_sources(job, only)
        live, unreachable = _answers()
        return {**_fill_games(targets, live, job.reporter(), lambda: not shutdown.requested(),
                              job, pace=time_left(targets, live)),
                "unreachable": unreachable}

    from common.online import sources

    one = sources.get(only) if only else None
    title = t("manager.media_fill.job_copy") if one is not None and one.files is not None else ""
    return jobs.submit(jobs.KIND_MEDIA_FILL, work, title=title)


def owe(folders: Iterable[str | Path]) -> list[str]:
    """Put games on the list of those owed their media, when the switch is on, and say which
    were not on it already. Nothing is put on it while the switch is off, and what is on it
    waits."""
    from common.games import media_owed

    return media_owed.put(str(folder) for folder in folders if folder) if enabled() else []


def request(folders: Iterable[str | Path], *, quiet: bool = False) -> None:
    """Queue these game folders for a fill, starting the job if none is running.

    A request while one runs joins that run. Does nothing when the switch is off. A game is
    put on the list of those owed their media before it is queued, so a quit or a lost
    connection does not end its only first fill. `quiet` is for games already on that list.
    """
    global _running, _loud
    if not enabled():
        return
    wanted = [str(folder) for folder in folders if folder]
    if not wanted:
        return
    if not quiet:
        from common.games import media_owed

        media_owed.put(wanted)
    asker = jobs.current()
    with _lock:
        if not quiet:
            _loud = True
            if _run_job is not None:
                _run_job.quiet_if_empty = False
        _pending.extend(folder for folder in wanted if folder not in _pending)
        if asker is not None:
            _askers.update((folder, asker.id) for folder in wanted)
        if _running:
            return
        _running = True
    _start()


def _start() -> None:
    try:
        jobs.submit(jobs.KIND_MEDIA_FILL, _work,
                    started_by={"by": jobs.BY_SETTING,
                                "setting": "automatic.get_media_for_new_games"})
    except jobs.JobBusyError:
        # The run that just emptied the queue is still finishing, and holds the kind
        # until it does.
        retry = threading.Timer(1.0, _start)
        retry.daemon = True
        retry.start()


def _proceed() -> bool:
    return enabled() and not shutdown.requested()


def _link_ids() -> None:
    from common.games import game_repository, media_owed

    try:
        media_owed.link(game_repository.catalog().values())
    except Exception:
        logger.warning("Art for new games: could not match the games still owed their art "
                       "to the library", exc_info=True)


def _work(job: jobs.Job) -> dict[str, int]:
    """Drain the queue. Kinds and the sources are read once for the whole run."""
    global _running, _loud, _run_job
    from_sources(job)
    with _lock:
        _run_job = job
        job.quiet_if_empty = not _loud
    reporter = job.reporter()
    wanted = fillable_kinds()
    live, _, unreachable = _survey()
    _link_ids()
    totals = {"games": 0, "filled": 0, "unmatched": 0, "failed": 0, "skipped": 0}
    while True:
        with _lock:
            batch = list(_pending)
            _pending.clear()
            caused = dict(_askers)
            _askers.clear()
            if not batch or not _proceed():
                _running = False
                _loud = False
                _run_job = None
                logger.info("Art for new games: %s file(s) for %s game(s), %s not "
                            "matched, %s failed, %s left alone", totals["filled"],
                            totals["games"], totals["unmatched"], totals["failed"],
                            totals["skipped"])
                return totals
        for key, value in _fill(batch, wanted, live, reporter, _proceed, job, caused,
                                True, unreachable).items():
            totals[key] += value


def request_owed(*, wake: bool = False) -> int:
    """Queue the games whose first fill is not finished, quietly, and say how many. A game
    the library no longer holds is taken off the list once every library location answers;
    a game on a folder that is away or cannot be written to waits. On the hourly `wake` a
    game that failed today waits for tomorrow."""
    from common.games import game_repository, library_folders, media_owed

    if not enabled() or not media_owed.entries():
        return 0
    held = game_repository.catalog()
    media_owed.link(held.values())
    media_owed.drop_unlisted(held.values())
    games = {one.id: held[one.id] for one in media_owed.entries()
             if one.id in held and not (wake and one.failed_today())}
    away = {id(game) for game, _ in library_folders.blocked_games(games.values())}
    folders = [str(game.full_path_game) for game in games.values() if id(game) not in away]
    request(folders, quiet=True)
    return len(folders)


def finish_owed() -> int:
    """The hourly wake: finish the games still owed their media, when something can be
    asked. Only after the startup read has ended and no library read is running, and only
    while every source that fills is answering and has asks left."""
    from common.games import library_refresh, media_owed
    from common.online import source_limits, sources

    if not enabled() or not media_owed.entries():
        return 0
    if not library_refresh.startup_read_ended() or jobs.active(jobs.KIND_LIBRARY_SCAN):
        return 0
    live, _, _ = _survey(quiet=True)
    filling = sources.filling_ids()
    if not live or set(live) != set(filling):
        return 0
    if any(source_limits.seconds_to_wait(one.id, one.limits, automatic=True)
           for one in map(sources.get, live) if one is not None):
        return 0
    return request_owed(wake=True)


NEWER = "newer"
WITHDRAWN = "withdrawn"

UNUSUAL_AT_LEAST = 20


@dataclass(frozen=True)
class Stale:
    """A picture VPinFE placed and has not seen altered that its source has since moved on
    from: the slot, the file in the game's folder, who placed it and the hash it had, the
    file that takes its place, and why it is flagged - `NEWER`, or `WITHDRAWN` where the
    person's pick among the source's alternates is no longer offered."""

    kind: str
    path: str
    name: str
    host: str
    have: str
    offer: Offer
    reason: str = NEWER


@dataclass
class Look:
    """What one game's check found. `unjudged` is the (source, kind) pairs it could not get
    a complete answer for, so what an earlier check flagged there stands. `held` is each
    source's files in this game's folder, which is what a mass change is counted against."""

    stale: list[Stale] = field(default_factory=list)
    unjudged: set[tuple[str, str]] = field(default_factory=set)
    held: dict[str, int] = field(default_factory=dict)


def _stale(game_id: str, game: Any, vps_id: str, wanted: set[str],
           live: tuple[str, ...], media: MediaConfig) -> Look:
    """This game's art that its own source has moved on from. A file is flagged only when the
    source that placed it answered completely for the kind and offers none of that file, and
    the file is still the bytes that were placed. No other source is asked about it. Files
    are hashed only where the source no longer offers what was recorded."""
    from common.file_md5 import file_md5
    from common.games import asset_origin, media_lens
    from common.games.tables import ALTERNATE_KEY, SOURCE_VERSION_KEY
    from common.online import sources

    game_dir = Path(str(game.full_path_game))
    # A folder that cannot be listed is unread, not a game with nothing recorded.
    if not game_dir.is_dir():
        raise NotADirectoryError(game_dir)
    recorded = {path: source for path, source in asset_origin.sources(game_dir).items()
                if source.get("hash") and source.get("host") in live
                and (source_of := sources.get(str(source["host"]))) is not None
                and source_of.offers is not None and source_of.newer}
    look = Look()
    # An empty id would list every game's rows against this folder's ledger.
    if not vps_id or not game_id or not recorded:
        return look
    for path, source in recorded.items():
        if (game_dir / path).is_file():
            host = str(source["host"])
            look.held[host] = look.held.get(host, 0) + 1
    who = {"game_id": game_id, "vps_id": vps_id}
    answers: dict[tuple[str, str], list[Offer] | None] = {}

    def answer(host: str, kind: str) -> list[Offer] | None:
        if (host, kind) not in answers:
            held_by = sources.get(host)
            answers[host, kind] = (
                sources.answer_for(held_by, kind, who, automatic=True)
                if held_by is not None and kind in held_by.kinds else None)
        return answers[host, kind]

    def verdict(source: Mapping[str, Any], offers: Iterable[Offer]) -> bool | None:
        """True where the source still offers the file, False where it offers none of it,
        and None where an offer says too little to tell, so the file is neither flagged
        nor cleared."""
        version, held = str(source.get(SOURCE_VERSION_KEY) or ""), str(source["hash"])
        offers = list(offers)
        if any(offer.matches(version, held) for offer in offers):
            return True
        return None if any(not offer.comparable(version, held) for offer in offers) else False

    # One look at everything each source offers rules out the files it still offers, so the
    # folder is listed only for a game with something the source no longer has.
    published = {host: [offer for kind in _SPECS for offer in answer(host, kind) or []]
                 for host in {str(source["host"]) for source in recorded.values()}}
    gone = {path for path, source in recorded.items()
            if verdict(source, published[str(source["host"])]) is not True}
    if not gone:
        return look
    for row in media_lens.listing(game=game_id)["media"]:
        path = row.get("path") or ""
        kind = row["kind"]
        if path not in gone or not row["present"] or kind not in wanted:
            continue
        gone.discard(path)
        source = recorded[path]
        host, held = str(source["host"]), str(source["hash"])
        mine = answer(host, kind)
        if mine is None:
            look.unjudged.add((host, kind))
            continue
        found = verdict(source, mine)
        if found is None:
            look.unjudged.add((host, kind))
            continue
        if found or file_md5(game_dir / path) != held:
            continue
        size = _size(kind, media)
        take = (next((one for one in mine if size and one.size == size), None)
                or next((one for one in mine if one.main), mine[0]))
        look.stale.append(Stale(
            kind, path, str(row.get("game") or ""), host, held, take,
            WITHDRAWN if source.get(ALTERNATE_KEY) else NEWER))
    return look


def _change(game_id: str, game: Any, vps_id: str, stale: Stale) -> dict[str, Any]:
    """`picture_changes.record`'s entry for one stale picture."""
    from common.online import picture_changes

    return {"game_id": game_id, "vps_id": vps_id,
            "name": stale.name or str(game.game_dir_name or ""), "kind": stale.kind,
            "source": stale.offer.source, "size": stale.offer.size, "md5": stale.offer.md5,
            "version": stale.offer.ident, "reason": stale.reason,
            "folder": str(game.full_path_game), "path": stale.path, "have": stale.have,
            "stamp": picture_changes.signature(Path(str(game.full_path_game)) / stale.path)}


def _art_scope(config: ConfigStore) -> tuple[tuple[str, ...], set[str], MediaConfig] | None:
    """The sources that answer, the kinds to keep current and the display settings, with each
    source's own list brought up to date first. None when nothing can be asked."""
    from common.online import sources

    checked = sources.filling_ids()
    if not checked:
        return None
    for one in sources.all_sources():
        if one.id in checked and one.refresh is not None:
            try:
                sources.refresh_source(one, config)
            except Exception:  # noqa: BLE001 - a list that cannot be read stays as held
                logger.warning("Could not bring %s up to date", one.name, exc_info=True)
    live = tuple(one for one in _reachable() if one in checked)
    wanted = kept_kinds()
    if not live or not wanted:
        return None
    return live, wanted, MediaConfig.from_config(config)


def look_for_newer(reporter: JobReporter | None = None,
                   proceed: Callable[[], bool] = lambda: True,
                   job: jobs.Job | None = None) -> dict[str, int]:
    """Keep, as the answer `picture_changes` reads, the art a source placed that the same
    source has since moved on from. No file is touched: replacing is the person's to do.

    Only a file whose recorded hash still matches it, of a kind the library keeps, from a
    source that is on and answered completely. `found` counts the pictures kept and `unread`
    the games that could not be read. The answer is replaced only by a run that reached every
    game, and what a run could not check stands: a game it could not read, a source that
    could not be reached and a kind a source gave no complete answer for keep what the last
    run said of them.
    """
    from common.games import game_repository
    from common.online import picture_changes, sources

    from_sources(job)
    counts = {"games": 0, "found": 0, "unread": 0}
    kinds = media_label_map()
    scope = _art_scope(get_ini_config())
    if scope is None:
        return counts
    live, wanted, media = scope
    games = list(game_repository.catalog().items())
    before = picture_changes.held()
    seen: list[dict[str, Any]] = []
    unread: set[str] = set()
    unjudged: set[tuple[str, str, str]] = set()
    held: dict[str, int] = {}
    changed: dict[str, int] = {}
    finished = True
    for index, (game_id, game) in enumerate(games):
        if not proceed():
            finished = False
            break
        name = str(game.game_dir_name or "")
        if reporter:
            reporter.progress(index, len(games), t("said.media_look", game=name))
        vps_id = effective_vps_id(normalize_meta(game.meta_config or {}))
        try:
            look = _stale(game_id, game, vps_id, wanted, live, media)
        except Exception:
            logger.exception("Checking art: could not read what %s has", name)
            counts["unread"] += 1
            unread.add(game_id)
            continue
        counts["games"] += 1
        for host, files in look.held.items():
            held[host] = held.get(host, 0) + files
        unjudged |= {(game_id, host, kind) for host, kind in look.unjudged}
        for one in look.stale:
            seen.append(_change(game_id, game, vps_id, one))
            changed[one.host] = changed.get(one.host, 0) + 1
        if job and look.stale:
            job.add_item("game", game_label(game), id=game_id,
                         note=[kinds.get(one.kind, one.kind) for one in look.stale])
    counts["found"] = len(seen)
    if finished:
        out_of_reach = {source.id for source in sources.catalogs(sources.enabled_ids())
                        if source.id not in live}
        seen += [one for one in before
                 if one["game_id"] in unread or one["source"] in out_of_reach
                 or (one["game_id"], one["source"], one["kind"]) in unjudged]
        picture_changes.record(seen, unusual=_unusual(changed, held))
        _told(_moved(before, seen))
    logger.info("Checking art: %s file(s) newer across %s game(s)", counts["found"],
                counts["games"])
    return counts


def _unusual(changed: Mapping[str, int], held: Mapping[str, int]) -> dict[str, dict[str, int]]:
    """The sources one check flagged more than a quarter of the library's files from, when
    that is at least `UNUSUAL_AT_LEAST`: how many were flagged, out of how many."""
    return {host: {"changed": count, "of": held.get(host, 0)}
            for host, count in changed.items()
            if count >= UNUSUAL_AT_LEAST and count * 4 > held.get(host, 0)}


def _moved(before: Iterable[Mapping[str, Any]], after: Iterable[Mapping[str, Any]]) -> set[str]:
    """The entries whose answer differs between two runs: a picture that appeared, went or
    was replaced by yet another."""
    from common.online import picture_changes

    def held(changes: Iterable[Mapping[str, Any]]) -> set[tuple[str, str, str]]:
        return {(str(one["vps_id"]), str(one["kind"]), picture_changes.identity(one))
                for one in changes}

    return {vps_id for vps_id, _, _ in held(before) ^ held(after)}


def _told(vps_ids: Iterable[str]) -> None:
    """Tell an open pane that what a source would offer for these entries has moved."""
    from common.online import sources

    for vps_id in sorted(set(vps_ids)):
        sources.changed(vps_id)


# The look is not blocked by these kinds, so the redraw it begins with stands down while one
# runs: a file rewritten under a convert, a capture or a fill is overwritten by that job's result.
_WRITES_MEDIA = (jobs.KIND_MEDIA_FILL, jobs.KIND_MEDIA_UPDATE, jobs.KIND_MEDIA_SYNC,
                 jobs.KIND_MEDIA_CAPTURE, jobs.KIND_MEDIA_CONVERT, jobs.KIND_MEDIA_ROTATE)


def start_update() -> bool:
    """Run `look_for_newer` as a job, after drawing again the backglass pictures made from a
    backglass file that has since changed. False, and nothing asked of the network, while
    no source that fills is on; false too when a job of that kind is running."""
    from common.online import sources

    if not sources.filling_ids():
        return False

    def work(job: jobs.Job) -> dict[str, int]:
        from common.games import backglass_ops

        def proceed() -> bool:
            return not shutdown.requested()

        if not any(jobs.active(kind) for kind in _WRITES_MEDIA):
            redrawn = backglass_ops.redraw_all(proceed)
            if redrawn:
                logger.info("Checking art: %s backglass picture(s) drawn again", redrawn)
        return look_for_newer(job.reporter(), proceed, job)

    try:
        jobs.submit(jobs.KIND_MEDIA_LOOK, work, started_by=jobs.BY_SCHEDULE)
    except jobs.JobBusyError:
        return False
    return True


def reset_for_tests() -> None:
    global _running, _loud, _run_job
    with _lock:
        _pending.clear()
        _askers.clear()
        _running = False
        _loud = False
        _run_job = None
