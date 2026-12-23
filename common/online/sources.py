"""Every place that offers files, behind one contract and one registry.

A source is something online that lists, offers or hands over files for the games VPS
knows: the spreadsheet itself, a catalog of pictures, an extension's own site. They share
seven answers, and only the first is required - a shelf reads what a source declares, so
a source that declares no `upgrades` simply has none:

- **what it is:** `id`, `name`, the `kinds` it serves, whether it names `versions`;
- **refresh:** `refresh(config)` fetches when it is due, on its own schedule, and says
  whether anything changed;
- **listing:** `listing()` is what it holds now, by id and the date it gives;
- **offers for a game:** `offers(who, kind)`, what it would give that you lack;
- **upgrades for a game:** `upgrades(who, kind)`, what is later than what you hold;
- **take:** `take(who, kind, row)` fetches the file and places it, the source's own doing.
  A source with no `take` answers `offers` with `Offer`s and core fetches each address;
- **acting on its own:** `automatic` names the settings by which it may fill an empty
  slot without being asked. No source replaces a file on its own: a newer version is
  something the person takes.

A source also declares the `roles` it plays, the `hosts` core may download from for it, the
`limits` of its service, its `state` and what it `sends`. A source that answers every kind
in one search declares `offers_all`; core keeps its answer for a game for an hour.

Built-in sources register here the way an extension's do. A new source costs the code that
talks to its site and one `register`; the pane, Settings and the API read this registry and
nothing else changes. A kind of file with no slot needs the slot added in core first, which
is why `register` refuses a kind core has none for.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import re
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from common.config.config_store import ConfigStore
from common.security.http_client import HostQuietError

logger = logging.getLogger("vpinfe.common.online.sources")

KEY_PATTERN = re.compile(r"[a-z][a-z0-9_]*")
# The slot a pick fills when a kind of file has no slot of its own: a table is added.
TABLE = "table"
# `backglass` is also the picture, so the file a game keeps is asked for under its own name.
BACKGLASS_FILE = "backglass_file"
# Asset kinds no Add or Replace dialog is opened for, so no source is ever asked for one.
NO_DIALOG = frozenset({"game_info", "patch", "media"})


@dataclass(frozen=True)
class Offer:
    """One file a source will hand over for a slot.

    `size` is that source's own word for a variant - "4k" against a catalog that files art
    by resolution, empty for a source that publishes one of a thing - and only it has to
    understand it.
    `length` is the file's size in bytes where the source says it. A file core fetches is
    at `url` on a declared host; a folder source's file has an `index_key` that only that
    source can turn into a file, never a path. `version` is the source's own id for the
    file, `digest` and `algorithm` the hash it publishes, `main` its own first choice
    among several of a kind and `label` a short name for an alternate.
    """

    source: str
    name: str
    url: str
    kind: str
    size: str = ""
    md5: str = ""
    length: int = 0
    version: str = ""
    digest: str = ""
    algorithm: str = ""
    main: bool = False
    label: str = ""
    index_key: str = ""
    # A match by another form of the game's name, which is offered to a person and never
    # filled in on its own.
    name_match: bool = False
    # A web page a person can open to see the file where it comes from.
    page: str = ""

    @property
    def fillable(self) -> bool:
        """Whether a fill may take it without being asked."""
        return bool(self.url or self.index_key) and not self.name_match

    @property
    def check(self) -> tuple[str, str]:
        """The algorithm and hash to check the bytes against: the published one, else the
        md5, else none."""
        if self.digest:
            return self.algorithm or "md5", self.digest
        return ("md5", self.md5) if self.md5 else ("", "")

    @property
    def ident(self) -> str:
        """The id this file is held under in the ledger: the source's own version, else the
        hash it publishes."""
        return self.version or self.digest or self.md5

    def matches(self, version: str, hashed: str = "") -> bool:
        """Whether this is the file a ledger entry holds, by its version first and then its
        hash. The same bytes under a new id are the same file, so a hash also matches."""
        ids = {one.lower() for one in (self.ident, self.md5, self.digest) if one}
        return any(one and one.lower() in ids for one in (version, hashed))

    def comparable(self, version: str, hashed: str = "") -> bool:
        """Whether this offer says enough to tell whether a ledger entry holds it: it names
        a version and the entry has one, or it publishes an md5 the entry's hash can be
        read against."""
        return bool((version and self.version) or (hashed and self.md5)
                    or (hashed and self.digest and self.algorithm.lower() in ("", "md5")))


@dataclass(frozen=True)
class Listed:
    """One thing a source holds now. `id` is the source's own and stays the same for the
    same thing; `version` and `date` are empty where the source gives none, and then
    nothing about it is dated by the source."""

    id: str
    vps_id: str
    kind: str
    version: str = ""
    date: str = ""


# What a source can do for the person. None of them replaces a file: that is the person's.
SEARCH = "search"
FILL = "fill"
SYNC = "sync"
ROLES = frozenset({SEARCH, FILL, SYNC})

# Ids a ledger may hold from a catalog that has since gone. An extension of the same name that
# comes with VPinFE may register one as its source's whole id; no other extension can take it
# and be mistaken for that source.
KEPT_IDS = frozenset({"vpinmediadb", "vpxmedia"})

READY = "ready"
NEEDS_SETUP = "needs_setup"
# Waiting for a key its extension's page takes, which is what Needs Setup is for a source
# with no key to give.
NEEDS_KEY = "needs_key"
UNREACHABLE = "unreachable"
# A folder source with nothing to read yet, and one whose every folder cannot be read now.
NO_FOLDERS = "no_folders"
FOLDER_NOT_FOUND = "folder_not_found"
# Only a list of sources says this one; anything asking the source is told it is ready.
SOME_FOLDERS_MISSING = "some_folders_missing"
STATES = frozenset({READY, NEEDS_SETUP, NEEDS_KEY, UNREACHABLE, NO_FOLDERS, FOLDER_NOT_FOUND,
                    SOME_FOLDERS_MISSING})
# The states in which a source offers nothing and holds nobody else back.
PASSED_OVER = frozenset({NEEDS_SETUP, NEEDS_KEY, NO_FOLDERS, FOLDER_NOT_FOUND})
# The states in which a source waits for something a person gives it.
WAITING = frozenset({NEEDS_SETUP, NEEDS_KEY})


def _reachable() -> bool:
    return True


_cached_only: ContextVar[bool] = ContextVar("sources_cached_only", default=False)


@contextmanager
def cached_only() -> Iterator[None]:
    """Within this block a source answers from what it already holds and makes no request.
    For a page that is read on every visit: a source with nothing held yet answers as one
    with nothing to offer, and whatever loads it for real (a fill, an update) fills it."""
    token = _cached_only.set(True)
    try:
        yield
    finally:
        _cached_only.reset(token)


_settled: ContextVar[dict[str, Any] | None] = ContextVar("sources_settled", default=None)


@contextmanager
def settled() -> Iterator[None]:
    """Within this block the install's order, its switched-off sources and its preferred
    sizes are read once. For a walk that asks every game: each ask would otherwise read the
    settings file again. A change made while the block runs is not seen until it ends."""
    if _settled.get() is not None:
        yield
        return
    token = _settled.set({})
    try:
        yield
    finally:
        _settled.reset(token)


def _read_once(key: str, read: Callable[[], Any]) -> Any:
    held = _settled.get()
    if held is None:
        return read()
    if key not in held:
        held[key] = read()
    return held[key]


def may_fetch() -> bool:
    """False inside `cached_only`. A source that fetches its index on demand checks this
    before it does."""
    return not _cached_only.get()


@dataclass(frozen=True)
class Source:
    id: str
    name: str
    kinds: frozenset[str] = field(default_factory=frozenset)
    versions: bool = False
    url: str = ""
    # Who contributed it, and the key it has there. Empty for one that ships.
    extension: str = ""
    key: str = ""
    # No switch: every shelf starts from it.
    always_on: bool = False
    refresh: Callable[[ConfigStore], bool] | None = None
    listing: Callable[[], Iterable[Listed]] | None = None
    offers: Callable[[dict, str], Any] | None = None
    upgrades: Callable[[dict, str], Any] | None = None
    # The kinds `upgrades` is asked about, where they are not the `kinds` it serves: a source
    # that offers no file of a kind can still say a later one exists.
    upgrades_for: frozenset[str] = field(default_factory=frozenset)
    take: Callable[[dict, str, str], Any] | None = None
    take_many: Callable[[dict, list[dict]], Any] | None = None
    act: Callable[[dict, str, str, str], Any] | None = None
    look: Callable[[dict, str, str], Any] | None = None
    # (section, key) of each setting by which it may act without being asked.
    automatic: tuple[tuple[str, str], ...] = ()
    # Whether asking now can get an answer, for a caller about to ask about many games, so
    # a source that is down costs one failed request rather than one each.
    reachable: Callable[[], bool] = _reachable
    # The roles it declares; none declared means the ones its verbs imply.
    roles: frozenset[str] = field(default_factory=frozenset)
    # The hosts core may download from for it, and every redirect hop must be on one.
    hosts: frozenset[str] = field(default_factory=frozenset)
    # Asks an hour its service allows, 0 where it declares none.
    limits: int = 0
    # READY, NEEDS_SETUP, NEEDS_KEY or UNREACHABLE. Takes over `reachable` where declared.
    state: Callable[[], str] | None = None
    # The setting of its extension that holds the key NEEDS_KEY waits for, and why the key is
    # not enough now in the source's own words.
    key_setting: str = ""
    reason: Callable[[], str] | None = None
    # One plain sentence on what it sends and to whom.
    sends: str = ""
    # A source whose files are in folders on this device: `files(index_key)` turns a key of
    # its own index into the file's path, and `roots()` are the folders it says it reads. Core
    # reads a file only if it resolves inside one, and never takes a path from anyone else.
    files: Callable[[str], str | None] | None = None
    roots: Callable[[], Iterable[str]] | None = None
    # Answers for a game that has no VPS entry, by the game's own name.
    by_name: bool = False
    # Whether a later version of a file it placed can be flagged.
    newer: bool = True
    # Asked about many games at once: `catalog(whos)` answers {vps_id: {kind: [Offer]}}.
    catalog: Callable[[list[dict]], Mapping[str, Mapping[str, list[Offer]]]] | None = None
    # Answers every kind for a game in one ask: {kind: [Offer]}.
    offers_all: Callable[[dict], Mapping[str, list[Offer]]] | None = None

    @property
    def built_in(self) -> bool:
        return not self.extension

    @property
    def ships(self) -> bool:
        """Whether it comes with VPinFE: core's own, or the kept id of the extension that
        comes with it. Such a source is asked as core is, without an extension's gates."""
        return not self.extension or self.id in KEPT_IDS

    @property
    def offered_by(self) -> tuple[str, str]:
        """The extension and key a person is told it comes from: empty for a source that comes
        with VPinFE, which is shown as VPinFE's own."""
        return ("", "") if self.ships else (self.extension, self.key)

    @property
    def hands_files(self) -> bool:
        """Whether core fetches what it offers: its `offers` answer `Offer`s and it has no
        `take` of its own."""
        return self.offers is not None and self.take is None

    @property
    def plays(self) -> frozenset[str]:
        """The roles it plays: those it declares, else search where it offers and fill where
        core fetches its files."""
        if self.roles:
            return self.roles
        return frozenset({*((SEARCH,) if self.offers is not None else ()),
                          *((FILL,) if self.hands_files else ())})

    def status(self) -> str:
        """Whether asking it can get an answer now."""
        if self.state is not None:
            found = self.state()
            return READY if found == SOME_FOLDERS_MISSING else found
        return READY if self.reachable() else UNREACHABLE


_lock = threading.RLock()
_sources: dict[str, Source] = {}
_built_in_loaded = False
# The name every source id has been registered under, kept past the source, so a file a
# source placed is still credited to it by name after it is gone.
_names: dict[str, str] = {}
_names_loaded = False


def slot_kinds() -> frozenset[str]:
    """Every kind a dialog is opened for, by the name it is opened with: a media kind, an
    asset kind, the name the asset lens gives a kind that is a folder of files, and
    `table`."""
    from common.games import asset_registry
    from common.media.media_specs import MEDIA_SPECS

    asked = [spec for spec in asset_registry.ASSET_SPECS if spec.kind not in NO_DIALOG]
    return frozenset({TABLE, BACKGLASS_FILE, *(spec.kind for spec in MEDIA_SPECS),
                      *(spec.kind for spec in asked),
                      *(asset_registry.lens_kind(spec.kind) for spec in asked)})


def file_kind(kind: str) -> str:
    """The name a source knows an asset slot by: the registry's, except where a media kind
    shares it."""
    return BACKGLASS_FILE if kind == "backglass" else kind


def names_for(kind: str) -> frozenset[str]:
    """Every name a source may have offered a dialog opened for `kind` under: the name the
    dialog was opened with, the registry's kind behind it and the name the lens gives it."""
    from common.games import asset_registry
    from common.media.media_specs import canonical_kind

    # `table` is also an old spelling of the playfield picture, which is not what a
    # table is here.
    names = {kind} if kind in (TABLE, BACKGLASS_FILE) else {kind, canonical_kind(kind)}
    try:
        for spec in asset_registry.specs_named(kind):
            names |= {spec.kind, asset_registry.lens_kind(spec.kind)}
    except KeyError:
        pass
    return frozenset(names)


def _names_path() -> Path:
    from common.config.paths import STATE_DIR

    return STATE_DIR / "source-names.json"


def _load_names() -> None:
    global _names_loaded
    with _lock:
        if _names_loaded:
            return
        _names_loaded = True
        try:
            held = json.loads(_names_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(held, dict):
            for source_id, name in held.items():
                if isinstance(source_id, str) and isinstance(name, str):
                    _names.setdefault(source_id, name)


def _remember_names() -> None:
    from common.atomic_write import write_atomic

    with _lock:
        snapshot = dict(_names)
    try:
        if json.loads(_names_path().read_text(encoding="utf-8")) == snapshot:
            return
    except (OSError, ValueError):
        pass
    try:
        _names_path().parent.mkdir(parents=True, exist_ok=True)
        write_atomic(_names_path(), lambda handle: json.dump(snapshot, handle, indent=1,
                                                              sort_keys=True))
    except OSError:
        logger.warning("The names of sources could not be kept", exc_info=True)


def name_of(source_id: str) -> str:
    """The name of the source with this id: its own while it is registered, else the one it
    was last registered under, else the id."""
    _load_names()
    with _lock:
        live = _sources.get(source_id)
        return live.name if live else _names.get(source_id, source_id)


def reserved_ids() -> frozenset[str]:
    """Every id an origin may not be recorded under: the registered sources' and the kept
    ones, remembered ones included."""
    _load_names()
    with _lock:
        return frozenset({*KEPT_IDS, *_sources, *_names})


def size_preferences() -> dict[str, str]:
    """The sizes the person asked for, which a source that answers by size may use."""
    return dict(_read_once("sizes", _read_sizes))


def _read_sizes() -> dict[str, str]:
    from common.config.config_access import MediaConfig
    from common.config.paths import get_ini_config

    media = MediaConfig.from_config(get_ini_config())
    return {"playfield_resolution": media.playfield_resolution,
            "playfield_video_resolution": media.playfield_video_resolution}


# What a source that answers every kind at once said for a game, kept an hour.
ANSWER_KEPT_FOR = 3600.0
ANSWERS_KEPT = 500
_answers: OrderedDict[tuple[str, str, str, str, str], tuple[float, Mapping]] = OrderedDict()


def _answer_key(source_id: str, who: Mapping[str, Any]) -> tuple[str, str, str, str, str]:
    return (source_id, str(who.get("game_id") or ""), str(who.get("vps_id") or ""),
            str(who.get("playfield_resolution") or ""),
            str(who.get("playfield_video_resolution") or ""))


def _asking(source: Source) -> Callable[[dict, str], list[Offer]]:
    """`offers` for a source that declares only `offers_all`: its answer for the game, held
    for an hour, cut to the kind.  Inside `cached_only` the source is still asked, since only
    it knows what it holds, and the answer is not kept."""
    ask = source.offers_all
    assert ask is not None

    def offers_of(who: dict, kind: str) -> list[Offer]:
        key = _answer_key(source.id, who)
        now = time.monotonic()
        with _lock:
            held = _answers.get(key)
            if held is not None and now - held[0] < ANSWER_KEPT_FOR:
                _answers.move_to_end(key)
                return list(held[1].get(kind) or [])
            _answers.pop(key, None)
        if not may_fetch():
            return list(ask(dict(who)).get(kind) or [])
        answer = ask(dict(who))
        with _lock:
            _answers[key] = (now, answer)
            while len(_answers) > ANSWERS_KEPT:
                _answers.popitem(last=False)
        return list(answer.get(kind) or [])

    return offers_of


def _drop_answers(*, source_id: str = "", vps_id: str | None = None,
                  game_id: str = "") -> None:
    with _lock:
        for key in [one for one in _answers
                    if (source_id and one[0] == source_id)
                    or (game_id and one[1] == game_id)
                    or (vps_id is not None and (not vps_id or one[2] == vps_id))]:
            _answers.pop(key, None)


def refresh_source(source: Source, config: ConfigStore) -> bool:
    """Bring a source's own list up to date. True when it changed, which also drops what the
    source said before, so no ask answers from the list it replaced."""
    changed = bool(source.refresh(config)) if source.refresh else False
    if changed:
        _drop_answers(source_id=source.id)
    return changed


def game_changed(game_id: str, vps_id: str = "") -> None:
    """The media a game holds has changed, so what a source said it lacks is asked again.
    Asks made by a VPS id alone are dropped too, where it is given."""
    if game_id:
        _drop_answers(game_id=game_id)
    if vps_id:
        _drop_answers(vps_id=vps_id)


def _hostname(value: str) -> bool:
    return bool(value) and value == value.lower() and re.fullmatch(
        r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*", value) is not None


def register(source: Source) -> None:
    """Add a source, or replace the one with its id. Refuses one that serves a kind core has
    no slot for, one that lists kinds and cannot offer them, one that offers none, a role
    that is not one, a host that is not a plain name, and a kept id that is not its own."""
    if not source.id or not source.name:
        raise ValueError("a source has an id and a name")
    if source.id in KEPT_IDS and source.extension and source.extension != source.id:
        raise ValueError(f"{source.id!r} is reserved")
    if source.offers is None and source.offers_all is not None:
        source = dataclasses.replace(source, offers=_asking(source))
    if source.kinds and source.offers is None:
        raise ValueError(f"{source.id!r} serves {', '.join(sorted(source.kinds))} and "
                         "cannot offer them")
    if source.offers is not None and not source.kinds:
        raise ValueError(f"{source.id!r} offers no kind of file")
    if source.roles - ROLES:
        raise ValueError(f"{source.id!r} plays {', '.join(sorted(source.roles - ROLES))}, "
                         f"which is none of {', '.join(sorted(ROLES))}")
    if any(not _hostname(host) for host in source.hosts):
        raise ValueError(f"{source.id!r} names a host that is not a bare host name")
    if source.limits < 0:
        raise ValueError(f"{source.id!r} has a negative limit")
    if (source.files is None) != (source.roots is None):
        raise ValueError(f"{source.id!r} declares files without roots, or roots without files")
    if source.files is not None and (source.take is not None or source.hosts):
        raise ValueError(f"{source.id!r} reads folders, so it takes no `take` and no hosts")
    unknown = sorted(source.kinds - slot_kinds())
    if unknown:
        raise ValueError(f"{source.id!r} offers {', '.join(unknown)}, which core has no slot "
                         f"for: {', '.join(sorted(slot_kinds()))}")
    _load_names()
    with _lock:
        _sources[source.id] = source
        _names[source.id] = source.name
    _drop_answers(source_id=source.id)
    _remember_names()
    logger.info("%s is a source of %s", source.name, ", ".join(sorted(source.kinds)) or "nothing")


def contribute(extension: str, key: str, name: str, kinds: frozenset[str],
               offers: Callable[[dict, str], Any] | None = None,
               take: Callable[[dict, str, str], Any] | None = None,
               take_many: Callable[[dict, list[dict]], Any] | None = None,
               act: Callable[[dict, str, str, str], Any] | None = None,
               look: Callable[[dict, str, str], Any] | None = None, *,
               refresh: Callable[[ConfigStore], bool] | None = None,
               listing: Callable[[], Iterable[Listed]] | None = None,
               upgrades: Callable[[dict, str], Any] | None = None,
               upgrades_for: Iterable[str] = (),
               automatic: Iterable[tuple[str, str]] = (),
               roles: Iterable[str] = (), hosts: Iterable[str] = (), limits: int = 0,
               state: Callable[[], str] | None = None, sends: str = "",
               offers_all: Callable[[dict], Mapping[str, list[Offer]]] | None = None,
               kept: bool = False, url: str = "",
               files: Callable[[str], str | None] | None = None,
               roots: Callable[[], Iterable[str]] | None = None, by_name: bool = False,
               newer: bool = True, key_setting: str = "",
               reason: Callable[[], str] | None = None) -> None:
    """Add the source an extension offers. Its id is namespaced by the extension, so two
    may name a source the same and a built-in id never collides with either. With `kept`,
    which only the extension named for a kept id may be given, the id is that name alone.

    A source with no `take` is a catalog: its `offers` answer `Offer`s and core fetches
    each from a host the source declares."""
    if not KEY_PATTERN.fullmatch(key):
        raise ValueError(f"{key!r} is not a key: it is lower-case words joined by underscores")
    if kept and not (extension == key and key in KEPT_IDS):
        raise ValueError(f"{extension}.{key} is not a kept id")
    if not kinds:
        raise ValueError(f"{key!r} offers no kind of file")
    if offers is None and offers_all is None:
        raise ValueError(f"{key!r} has neither offers nor offers_all")
    register(Source(id=key if kept else f"{extension}.{key}", name=name, kinds=frozenset(kinds),
                    extension=extension, key=key, offers=offers, take=take,
                    take_many=take_many, act=act, look=look, refresh=refresh,
                    listing=listing, upgrades=upgrades, upgrades_for=frozenset(upgrades_for),
                    automatic=tuple(automatic), roles=frozenset(roles),
                    hosts=frozenset(hosts), limits=int(limits), state=state, sends=sends,
                    offers_all=offers_all, url=url, files=files, roots=roots,
                    by_name=by_name, newer=newer, key_setting=key_setting, reason=reason))


def unregister(source_id: str) -> None:
    with _lock:
        _sources.pop(source_id, None)
    _drop_answers(source_id=source_id)


@dataclass(frozen=True)
class SwitchedOff:
    """A source of an extension that is switched off, as last declared. It can be listed and
    not asked."""

    id: str
    name: str
    extension: str
    key: str = ""
    url: str = ""
    kinds: tuple[str, ...] = ()
    ships: bool = False
    versions: bool = False
    hands_files: bool = False
    folders: bool = False
    built_in = False

    @classmethod
    def read(cls, extension: str, held: object) -> SwitchedOff | None:
        """`held` as `describe` wrote it, None where it is not that."""
        if not isinstance(held, dict) or not held.get("id") or not held.get("name"):
            return None
        return cls(id=str(held["id"]), name=str(held["name"]), extension=extension,
                   key=str(held.get("key") or ""), url=str(held.get("url") or ""),
                   kinds=tuple(str(one) for one in held.get("kinds") or ()),
                   ships=bool(held.get("ships")), versions=bool(held.get("versions")),
                   hands_files=bool(held.get("catalog")), folders=bool(held.get("folders")))


def describe(extension: str) -> list[dict[str, Any]]:
    """What a list needs of each source `extension` contributed, to keep for while it is
    switched off."""
    return [{"id": one.id, "name": one.name, "key": one.key, "url": one.url,
             "kinds": sorted(one.kinds), "ships": one.ships, "versions": one.versions,
             "catalog": one.hands_files, "folders": one.files is not None}
            for one in all_sources() if one.extension == extension]


def listed(off: Iterable[SwitchedOff] = ()) -> list[Source | SwitchedOff]:
    """Every source as a list shows them: the catalogs in the install's order, then the rest.
    One that is switched off keeps the place it had."""
    found: list[Source | SwitchedOff] = _by_extension([*all_sources(), *off])
    return [*_ranked([one for one in found if one.hands_files]),
            *(one for one in found if not one.hands_files)]


def _by_extension(found: list[Any]) -> list[Any]:
    """`found` in the order a source the install has not placed takes. By extension, not by
    load order, so one that is switched off has a place too."""
    return sorted(found, key=lambda one: (not one.built_in, not one.ships, one.extension))


def forget(extension: str) -> None:
    """Drop every source an extension contributed."""
    with _lock:
        gone = [one for one in _sources.values() if one.extension == extension]
        for one in gone:
            _sources.pop(one.id, None)
    for one in gone:
        _drop_answers(source_id=one.id)


def _load_built_in() -> None:
    """Register the sources that ship, once, through `register` like any other. The lock is
    held throughout and the flag set last, so no caller sees a half-loaded registry and an
    import that fails is tried again by the next call."""
    global _built_in_loaded
    with _lock:
        if _built_in_loaded:
            return
        from common.online import vps_source

        register(vps_source.SOURCE)
        _built_in_loaded = True


def all_sources() -> list[Source]:
    """Every source: the ones built into core, then the other ones that ship, then the ones
    extensions contributed, each in the order they came."""
    _load_built_in()
    with _lock:
        held = list(_sources.values())
    return [*(one for one in held if one.built_in),
            *(one for one in held if one.ships and not one.built_in),
            *(one for one in held if not one.ships and not one.built_in)]


def contributed() -> list[Source]:
    return [one for one in all_sources() if not one.built_in]


def get(source_id: str) -> Source | None:
    _load_built_in()
    with _lock:
        return _sources.get(source_id)


def named(extension: str, key: str) -> Source | None:
    """The source `extension` contributed under `key`, whatever id it was given."""
    return next((one for one in all_sources()
                 if one.extension == extension and one.key == key), None)


def _switched_off() -> set[str]:
    from common.games.library_policy import get_library_policy

    return set(_read_once("off", lambda: {
        name.lower() for name in get_library_policy().get("hidden_sources")}))


def enabled(source: Source) -> bool:
    """Whether this install has not switched the source off in Settings."""
    return source.always_on or source.id.lower() not in _switched_off()


def forget_answers(extension: str) -> None:
    """Drop what the sources of `extension` said, so a changed setting is asked again."""
    for one in all_sources():
        if one.extension == extension:
            _drop_answers(source_id=one.id)


def needing_setup(extension: str) -> frozenset[str]:
    """The ids of the sources of `extension` that come with VPinFE and are waiting to be set
    up, read before a change to the extension's settings."""
    return frozenset(one.id for one in all_sources()
                     if one.extension == extension and one.ships
                     and one.status() in WAITING)


def welcome(extension: str, waiting: frozenset[str]) -> list[str]:
    """Switch on, and put first in the install's order, each source in `waiting` that is no
    longer waiting to be set up: it was off only because it had no key. Answers the ids
    welcomed. One that is still waiting, or that the person has hidden or ordered, is left
    as it is."""
    from common.games.library_policy import get_library_policy
    from common.settings import config_service

    policy = get_library_policy()
    placed = {name.lower() for name in (*policy.get("hidden_sources"), *policy.get("source_order"))}
    ready = [one.id for one in all_sources()
             if one.extension == extension and one.id in waiting
             and one.status() not in WAITING and one.id.lower() not in placed]
    if not ready:
        return []
    gone = {name.lower() for name in ready}
    hidden = [name for name in policy.get("hidden_sources") if name.lower() not in gone]
    order = [name for name in policy.get("source_order") if name.lower() not in gone]
    config_service.apply({config_service.SETTINGS: {"library": {
        "hidden_sources": hidden, "source_order": [*ready, *order]}}})
    return ready


# What hands files over directly: the catalogs core fetches from.

def _ranked(found: list[Any]) -> list[Any]:
    """`found` in the order the install set in `source_order`. A source it does not name
    follows those it does, in the order it was declared; an id that names no source is
    ignored."""
    rank = _read_once("rank", _read_rank)
    return sorted(found, key=lambda one: rank.get(one.id.lower(), len(rank)))


def _read_rank() -> dict[str, int]:
    from common.games.library_policy import get_library_policy

    rank: dict[str, int] = {}
    for name in get_library_policy().get("source_order"):
        rank.setdefault(name.strip().lower(), len(rank))
    return rank


def catalogs(enabled_ids: tuple[str, ...] | None = None) -> list[Source]:
    """The sources core fetches from, in the install's `source_order`. None means all of
    them."""
    found = _ranked(_by_extension([one for one in all_sources() if one.hands_files]))
    if enabled_ids is None:
        return found
    wanted = {name.strip().lower() for name in enabled_ids if name.strip()}
    return [one for one in found if one.id.lower() in wanted]


def enabled_ids() -> tuple[str, ...]:
    """The catalogs this install has not switched off. Empty asks none."""
    off = _switched_off()
    return tuple(one.id for one in catalogs() if one.id.lower() not in off)


def filling_ids() -> tuple[str, ...]:
    """The catalogs a fill and the newer-version check use: on, and playing the fill role.
    In the install's order."""
    return tuple(one.id for one in catalogs(enabled_ids()) if FILL in one.plays)


def offer_from(source_id: str, kind: str, one: Mapping[str, Any]) -> Offer | None:
    """The `Offer` an extension's answer describes, or None where it is not one: it names
    neither a `url` nor an `index_key`, or a field is not the kind of thing it should be."""
    words: dict[str, str] = {}
    for field_name in ("url", "index_key", "name", "size", "version", "hash", "hash_algorithm",
                       "label", "page"):
        found = one.get(field_name, "")
        if not isinstance(found, str):
            return None
        words[field_name] = found.strip()
    length, main = one.get("bytes", 0), one.get("main", False)
    name_match = one.get("name_match", False)
    if (isinstance(length, bool) or not isinstance(length, int) or length < 0
            or not isinstance(main, bool) or not isinstance(name_match, bool)
            or not (words["url"] or words["index_key"])):
        return None
    shown = words["name"] or words["url"].rsplit("/", 1)[-1] or words["index_key"]
    # Imported here: the extensions package imports this module as it loads.
    from common.extensions import pictures

    page = words["page"] if pictures.is_openable(words["page"]) else ""
    md5 = words["hash"].lower() if words["hash_algorithm"].lower() in ("", "md5") else ""
    return Offer(source=source_id, name=shown, url=words["url"], kind=kind, size=words["size"],
                 md5=md5, length=length, version=words["version"], digest=words["hash"],
                 algorithm=words["hash_algorithm"].lower(), main=main, label=words["label"],
                 index_key=words["index_key"], name_match=name_match, page=page)


def _declared(source: Source, offer: Offer) -> bool:
    if offer.index_key and (source.files is None or offer.url):
        return False
    return not offer.url or (urlsplit(offer.url).hostname or "").lower() in source.hosts


def passed_over(source: Source, *, automatic: bool = False) -> str:
    """Why the source is not asked now, as a person reads it, or "" where it is: it needs
    setup, it cannot be reached or its limit is spent. Each cause is said once through
    `source_notices`. Nothing is counted here: `ask` counts the asks it makes."""
    from common.i18n import t
    from common.online import source_limits, source_notices

    if not may_fetch():
        return ""
    state = source.status()
    if state in WAITING:
        said = ((source.reason() if source.reason is not None else "")
                or t(f"said.source.{state}", source=source.name))
        source_notices.say(source.id, source_notices.NEEDS_SETUP, said)
        return said
    source_notices.clear(source.id, source_notices.NEEDS_SETUP)
    if state in (NO_FOLDERS, FOLDER_NOT_FOUND):
        return t(f"said.source.{state}", source=source.name)
    if state == UNREACHABLE:
        said = t("said.source.unreachable", source=source.name)
        source_notices.say(source.id, source_notices.UNREACHABLE, said)
        return said
    source_notices.clear(source.id, source_notices.UNREACHABLE)
    if not source_limits.allow(source.id, source.limits, automatic=automatic, record=False):
        minutes = max(1, -(-source_limits.seconds_to_wait(
            source.id, source.limits, automatic=automatic) // 60))
        said = t("said.source.busy", source=source.name, minutes=minutes)
        # A pause only automatic asks observe is not the person's to hear about.
        if not automatic or not source_limits.allow(source.id, source.limits, record=False):
            source_notices.say(source.id, source_notices.BUSY, said)
        return said
    source_notices.clear(source.id, source_notices.BUSY)
    return ""


def _held(source: Source, who: Mapping[str, Any]) -> bool:
    """Whether the source's answer for this game is already kept, so asking costs it nothing."""
    with _lock:
        held = _answers.get(_answer_key(source.id, who))
    return held is not None and time.monotonic() - held[0] < ANSWER_KEPT_FOR


def ask(source: Source, kind: str, who: Mapping[str, Any], *,
        automatic: bool = False) -> list[Offer]:
    """What the source offers for `kind`, with `who` plus the sizes the person prefers. An
    offer whose address is on a host the source did not declare is dropped. An ask that
    reaches the source is counted against its limit, and one its limit refuses is empty."""
    return _ask(source, kind, who, automatic=automatic) or []


def _ask(source: Source, kind: str, who: Mapping[str, Any], *,
         automatic: bool) -> list[Offer] | None:
    """`ask`, but None where the source's limit refused the ask."""
    from common.online import source_limits

    asked = {**size_preferences(), **who}
    if may_fetch() and not (source.offers_all is not None and _held(source, asked)) \
            and not source_limits.allow(source.id, source.limits, automatic=automatic):
        return None
    found = []
    for offer in (source.offers(asked, kind) if source.offers else []):
        if _declared(source, offer):
            found.append(offer)
        else:
            logger.warning("Source %s offered a file it does not declare",
                           source.id)
    return found


def is_alternate(offer: Offer, among: Iterable[Offer]) -> bool:
    """Whether the source offers this file as one of several, not as its own first choice.
    Only that source's own offers are weighed."""
    return not offer.main and any(one.main for one in among if one.source == offer.source)


def reply_for(source: Source, kind: str, who: Mapping[str, Any], *,
              automatic: bool = False) -> list[Offer] | None:
    """What the source offers for `kind`: empty where it has none, or serves no such kind,
    or needs setting up and so is passed over; None where it could not be asked now, because
    it cannot be reached, its limit is spent, it said to wait or the ask failed."""
    from common.online import source_limits

    if source.offers is None or kind not in source.kinds:
        return []
    if passed_over(source, automatic=automatic):
        # An answer already kept costs the source nothing, so its limit does not hold it.
        kept = source.offers_all is not None and _held(source, {**size_preferences(), **who})
        if source.status() in PASSED_OVER:
            return []
        if not (kept and source.status() == READY):
            return None
    try:
        return _ask(source, kind, who, automatic=automatic)
    except HostQuietError as exc:
        source_limits.wait_until(source.id, exc.until - time.time())
        logger.warning("Source %s said to wait", source.id)
        return None
    except Exception:
        logger.warning("Source %s could not be asked for %s", source.id, kind,
                       exc_info=True)
        return None


def answer_for(source: Source, kind: str, who: Mapping[str, Any], *,
               automatic: bool = False) -> list[Offer] | None:
    """What the source offers for `kind`, or None unless that is a complete answer. An ask
    that failed, timed out, was passed over, was told to wait, was held back by the
    source's limit, or came back empty is not one, so nothing is concluded from it."""
    return reply_for(source, kind, who, automatic=automatic) or None


def first_offers(kind: str, vps_id: str, enabled_ids: tuple[str, ...] | None = None, *,
                 who: Mapping[str, Any] | None = None,
                 usable: Callable[[Offer], bool] | None = None,
                 automatic: bool = False) -> tuple[list[Offer], Source | None]:
    """The offers of the first catalog in order that has a file for this kind, and the
    catalog that could not be asked where one above the answer could not.

    A catalog with none passes the slot down. One that could not be asked holds it: the
    walk stops there and nothing lower is asked, so a lower source never fills what a higher
    one may yet have. With no VPS id only a source that answers by the game's own name is
    asked. A file `usable` refuses is not one: the slot passes down past a source whose only
    files are such."""
    for source in catalogs(enabled_ids):
        if not vps_id and not source.by_name:
            continue
        reply = reply_for(source, kind, {**(who or {}), "vps_id": vps_id}, automatic=automatic)
        if reply is None:
            return [], source
        if any(one.fillable and (usable is None or usable(one)) for one in reply):
            return reply, None
    return [], None


def of_first(found: list[Offer]) -> list[Offer]:
    """The offers of the source `found` leads with, `found` being in catalog order."""
    return [one for one in found if one.source == found[0].source] if found else []


def offers(kind: str, vps_id: str, enabled_ids: tuple[str, ...] | None = None, *,
           who: Mapping[str, Any] | None = None, automatic: bool = False) -> list[Offer]:
    """What every enabled catalog has for this kind, for this game.

    One source being down is not the others failing: a source that raises is logged
    and skipped, because a catalog that cannot be reached should cost its own results
    and nothing else. A source that `passed_over` is skipped. `automatic` is for an ask
    nobody made: it stops short of the source's limit.
    """
    found: list[Offer] = []
    for source in catalogs(enabled_ids):
        found.extend(answer_for(source, kind, {**(who or {}), "vps_id": vps_id},
                                automatic=automatic) or [])
    return found


def url_for(source_id: str, kind: str, vps_id: str, size: str = "",
            enabled_ids: tuple[str, ...] | None = None, *,
            who: Mapping[str, Any] | None = None, index_key: str = "",
            version: str = "") -> Offer | None:
    """The offer a named catalog publishes, or None. The only way a URL is produced. Only
    that catalog is asked. With `index_key`, only the offer carrying that key, so a key the
    source no longer offers for this game finds nothing. With `version`, only the offer
    holding that id, since a source may publish several files under one size. Of several
    that fit, the source's own first choice."""
    if enabled_ids is not None and source_id.lower() not in {one.lower() for one in enabled_ids}:
        return None
    found = [offer for offer in offers(kind, vps_id, (source_id,), who=who)
             if offer.source == source_id and (not size or offer.size == size)
             and offer.index_key == index_key
             and (not version or offer.ident.lower() == version.lower())]
    return next((one for one in found if one.main), found[0] if found else None)


def put_first(source_id: str) -> None:
    """Switch the source on and put it ahead of every other catalog in the order. The other
    sources keep the order they had."""
    from common.games.library_policy import get_library_policy

    policy = get_library_policy()
    order = [name for name in policy.get("source_order")
             if name.strip().lower() != source_id.lower()]
    named = {name.lower() for name in order}
    ahead = [one.id for one in catalogs() if one.id != source_id and one.id.lower() not in named]
    policy.set("source_order", [source_id, *order, *ahead])
    policy.set("hidden_sources", [name for name in policy.get("hidden_sources")
                                  if name.strip().lower() != source_id.lower()])


def watched() -> list[Source]:
    """The sources the watch asks to refresh, switched-off ones left out."""
    return [one for one in all_sources() if one.refresh is not None and enabled(one)]


def listing_sources() -> list[Source]:
    """The sources that say what they hold, switched-off ones left out."""
    return [one for one in all_sources() if one.listing is not None and enabled(one)]


def upgrade_sources() -> list[Source]:
    """The sources that can say what is later than what you hold. `versions` says only that
    a listing carries them, so a source that names none still answers."""
    return [one for one in all_sources() if one.upgrades is not None and enabled(one)]


def upgrade_kinds() -> frozenset[str]:
    """Every kind some enabled source can say a later one of: what it declares in
    `upgrades_for`, else the kinds it serves."""
    return frozenset(kind for one in upgrade_sources() for kind in (one.upgrades_for or one.kinds))


def upgrades(who: Mapping[str, Any], kind: str,
             among: Iterable[Source] | None = None) -> dict[str, Any]:
    """What each source that can say what is later says, by source id. A source with
    nothing later for this game is left out, and so is one that raises (logged), like
    `offers`. `among` is the sources to ask where the caller asks about many games and
    has `upgrade_sources` already: which are enabled is read from the settings, which
    costs more than the answers."""
    found: dict[str, Any] = {}
    for source in upgrade_sources() if among is None else among:
        asked = source.upgrades_for or source.kinds
        if source.upgrades is None or (asked and kind not in asked):
            continue
        try:
            later = source.upgrades(dict(who), kind)
            if later:
                found[source.id] = later
        except Exception:
            logger.warning("Source %s could not be asked what is later for %s", source.id,
                           kind, exc_info=True)
    return found


_changes: list[tuple[int, str]] = []
# Enough for a pane that was closed a while to learn what moved; past it, it redraws whole.
CHANGES_KEPT = 200


def changed(vps_id: str) -> None:
    """Note that what a source would offer for this VPS entry has moved, so an open
    Discovery pane draws it again. Safe from any thread."""
    vps_id = str(vps_id or "").strip()
    _drop_answers(vps_id=vps_id)
    with _lock:
        _changes.append((_changes[-1][0] + 1 if _changes else 1, vps_id))
        del _changes[:-CHANGES_KEPT]


def changes_since(version: int) -> tuple[int, list[str]]:
    """The newest version, and the VPS ids that moved after `version`. An empty id means
    "any of them": the caller was too far behind to be told which."""
    with _lock:
        newest = _changes[-1][0] if _changes else 0
        if version > newest or (_changes and version < _changes[0][0] - 1):
            return newest, [""]
        return newest, sorted({vps_id for number, vps_id in _changes if number > version})


def clear() -> None:
    """For tests: forget every source an extension contributed and every change noted. The
    ones that ship stay."""
    with _lock:
        for one in [one for one in _sources.values() if not one.built_in]:
            _sources.pop(one.id, None)
        _changes.clear()
        _answers.clear()
