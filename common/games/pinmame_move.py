"""Moving a game's PinMAME files between its own folder and the PinMAME Folder.

A game reads its own `pinmame` folder or the library's PinMAME Folder, never both. Moving puts
everything in the game's folder in the same place in the PinMAME Folder and removes the game's
folder; giving the game its own copy does the reverse for the files its tables use, and leaves
the PinMAME Folder as it is.

A file in the way is never replaced: a different one stops the move before anything changes. A
file taken out of a game is kept in Backups first, and every step is journaled so `undo` puts
the move back.
"""

from __future__ import annotations

import contextlib
import filecmp
import logging
import os
import secrets
import shutil
import threading
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from common import atomic_write, service_errors
from common.backups import folder as backup_folder
from common.backups import media as backups_media
from common.backups.copies import REASON_MOVE
from common.failures import why
from common.games import (
    asset_resolver,
    game_lens,
    game_repository,
    pinmame_folder,
    table_lens,
)
from common.host import launch_state
from common.i18n import t

logger = logging.getLogger("vpinfe.common.games.pinmame_move")

ROM = "rom"
SCORES = "scores"
SETTINGS = "settings"
ALIAS = "alias"
OTHER = "other"

# Why a move or copy was refused, as `details["reason"]`.
NOT_OWN = "not_own"
ALREADY_OWN = "already_own"
NO_ROM = "no_rom"

# What a file's fate is in a move.
MOVE = "move"
SAME = "same"
DIFFERS = "differs"

_KEPT = 500
_done: OrderedDict[str, _Done] = OrderedDict()
_lock = threading.Lock()

_KINDS = {pinmame_folder.ROMS: ROM, pinmame_folder.NVRAM: SCORES, pinmame_folder.CFG: SETTINGS}


@dataclass
class _Op:
    kind: str  # "copy" (target made), "delete" (source taken out, kept), "write", "mkdir"
    path: Path
    source: Path | None = None
    before: bytes | None = None
    wrote: bytes | None = None
    game_id: str = ""
    shared: bool = False


@dataclass
class _Done:
    game_id: str
    ops: list[_Op]


@dataclass
class Item:
    """One file of the plan: where it is in the game's `pinmame` folder, what kind it is and
    what a move does with it."""

    path: str
    kind: str
    size: int
    fate: str

    def as_dict(self) -> dict[str, Any]:
        return {"path": self.path, "kind": self.kind, "size": self.size, "fate": self.fate}


@dataclass
class Plan:
    """What a move or a copy would do, for the dialog to say."""

    game_id: str
    folder: str
    items: list[Item] = field(default_factory=list)
    alias_added: list[str] = field(default_factory=list)
    alias_same: int = 0
    alias_differs: list[str] = field(default_factory=list)
    readers: list[dict[str, Any]] = field(default_factory=list)

    @property
    def stops(self) -> list[Item]:
        return [one for one in self.items if one.fate == DIFFERS]

    @property
    def scores_differ(self) -> bool:
        return any(one.kind == SCORES for one in self.stops)

    def as_dict(self) -> dict[str, Any]:
        return {"game_id": self.game_id, "folder": self.folder,
                "items": [one.as_dict() for one in self.items],
                "alias": {"added": self.alias_added, "same": self.alias_same,
                          "differs": self.alias_differs},
                "readers": self.readers,
                "stops": [one.as_dict() for one in self.stops],
                "scores_differ": self.scores_differ}


def _kind_of(relative: str) -> str:
    first, _, rest = relative.partition("/")
    if not rest:
        return ALIAS if first.lower() == pinmame_folder.ALIAS_FILE else OTHER
    return _KINDS.get(first.lower(), OTHER)


# --- the folders ------------------------------------------------------------------


def _shared_or_refuse() -> Path:
    folder = pinmame_folder.configured()
    if not folder:
        raise service_errors.RefusedError(t("error.pinmame_move.no_folder"))
    if (why_not := pinmame_folder.refusal()):
        raise service_errors.BlockedError(why_not)
    return Path(os.path.expanduser(folder))


def _game_or_refuse(game_id: str) -> tuple[Any, Path]:
    game = game_lens.game_for_writing(game_id)
    running = launch_state.current()
    if running.launching and (running.game_id == game_id
                              or (not running.game_id
                                  and running.game_name == game.game_dir_name)):
        raise service_errors.BlockedError(
            t("error.pinmame_move.playing", game=game.game_dir_name or game_id))
    return game, Path(game.full_path_game or "")


def _name(game: Any, game_id: str) -> str:
    return str(getattr(game, "game_dir_name", "") or game_id)


def _files_under(folder: Path) -> list[Path]:
    return sorted((one for one in folder.rglob("*") if one.is_file()),
                  key=lambda one: one.relative_to(folder).as_posix())


def _relative(path: Path, folder: Path) -> str:
    return path.relative_to(folder).as_posix()


# --- alias lines ------------------------------------------------------------------


def _alias_lines(text: str) -> list[tuple[str, str, str]]:
    """Each alias line as (raw line, alias, real name); comments and blanks are not lines."""
    found = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = [part.strip() for part in line.replace(",", " ").split()]
        if len(parts) >= 2:
            found.append((raw, parts[0].lower(), parts[1]))
    return found


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


# --- reading the library ----------------------------------------------------------


def readers_of(rom: str, *, apart_from: str = "") -> list[dict[str, Any]]:
    """The games that read this ROM from the PinMAME Folder, each with the tables that name
    it and whether the Folder holds scores for it. A game with its own folder reads its own
    copy and is not one."""
    wanted = rom.lower()
    folder = pinmame_folder.configured()
    if not folder or not wanted or not pinmame_folder.look(folder).reachable:
        return []
    scores = Path(os.path.expanduser(folder)) / pinmame_folder.NVRAM / f"{rom}.nv"
    has_scores = scores.is_file()
    found: dict[str, dict[str, Any]] = {}
    for row in table_lens.library_rows()["tables"]:
        if str(row.get("rom") or "").lower() != wanted or row["game_id"] == apart_from:
            continue
        game = game_repository.game_by_id(row["game_id"])
        if game is None or pinmame_folder.place(game.full_path_game or "").where \
                != pinmame_folder.SHARED:
            continue
        one = found.setdefault(row["game_id"], {"game_id": row["game_id"],
                                                "game": row["game"], "tables": [],
                                                "scores": has_scores})
        one["tables"].append(row["filename"])
    return sorted(found.values(), key=lambda one: str(one["game"]).lower())


def _rom_names(game_dir: Path, aliases: dict[str, str]) -> list[str]:
    """The ROM sets a game's tables play: each table's declared name, alias followed."""
    names: list[str] = []
    for entry in table_lens.table_settings(game_dir).values():
        declared = str(entry.get("rom", "") or "").strip() if isinstance(entry, dict) else ""
        real = aliases.get(declared.lower(), declared) if declared else ""
        if real and real not in names:
            names.append(real)
    return names


def _parent_of(rom: str, shared: Path) -> str:
    """The parent set a clone needs, or "" where nothing says there is one."""
    try:
        from common.host import pinmame_catalog

        answer = pinmame_catalog.lookup(table_lens.LauncherView().bin_path(),
                                        str(shared / pinmame_folder.ROMS), rom)
    except Exception:  # noqa: BLE001 - a catalog that cannot answer names no parent
        logger.debug("No parent for %s", rom, exc_info=True)
        return ""
    return str((answer or {}).get("clone_of") or "")


# --- plans ------------------------------------------------------------------------


def plan_move(game_id: str) -> Plan:
    """What moving this game's `pinmame` folder into the PinMAME Folder would do."""
    game, game_dir = _game_or_refuse(game_id)
    shared = _shared_or_refuse()
    own = game_dir / pinmame_folder.GAME_FOLDER
    if not own.is_dir() or own.resolve() == shared.resolve():
        raise service_errors.RefusedError(
            t("error.pinmame_move.not_own", game=_name(game, game_id)),
            details={"reason": NOT_OWN})
    plan = Plan(game_id, str(shared))
    for path in _files_under(own):
        relative = _relative(path, own)
        kind = _kind_of(relative)
        size = path.stat().st_size
        if kind == ALIAS:
            _plan_alias(plan, path, shared / pinmame_folder.ALIAS_FILE)
            continue
        there = shared / relative
        if not there.is_file():
            fate = MOVE
        elif filecmp.cmp(path, there, shallow=False):
            fate = SAME
        else:
            fate = DIFFERS
        plan.items.append(Item(relative, kind, size, fate))
    rom = next((one.path for one in plan.items if one.kind == ROM), "")
    plan.readers = readers_of(Path(rom).stem, apart_from=game_id) if rom else []
    return plan


def _plan_alias(plan: Plan, own_file: Path, shared_file: Path) -> None:
    theirs = {alias: real for _, alias, real in _alias_lines(_read_text(shared_file))}
    for raw, alias, real in _alias_lines(_read_text(own_file)):
        if alias not in theirs:
            plan.alias_added.append(raw.strip())
        elif theirs[alias].lower() == real.lower():
            plan.alias_same += 1
        else:
            plan.alias_differs.append(raw.strip())


def _stop(plan: Plan, game: Any, game_id: str, *, shared_scores: bool) -> None:
    """Refuse a move a different file is in the way of. With `shared_scores` the game's own
    scores are not in the way: they go to Backups and the game reads the shared ones."""
    stops = [one for one in plan.stops if not (shared_scores and one.kind == SCORES)]
    if not stops and not plan.alias_differs:
        return
    named = [one.path for one in stops] + (
        [pinmame_folder.ALIAS_FILE] if plan.alias_differs else [])
    first = named[0]
    scores = any(one.kind == SCORES for one in stops)
    raise service_errors.RefusedError(
        t("error.pinmame_move.scores_differ" if scores else "error.pinmame_move.differs",
          file=Path(first).name, game=_name(game, game_id)),
        details={"reason": "differs", "files": named, "scores": scores})


# --- the journal ------------------------------------------------------------------


class _Run:
    def __init__(self, game_id: str, game_dir: Path) -> None:
        self.game_id = game_id
        self.game_dir = game_dir
        self.ops: list[_Op] = []

    def take_out(self, path: Path) -> None:
        """Keep a game's file in Backups, then remove it."""
        relative = path.relative_to(self.game_dir).as_posix()
        kept = backups_media.keep(backup_folder.current(), self.game_id, path,
                                  relative, REASON_MOVE, area=backups_media.ASSETS)
        path.unlink()
        self.ops.append(_Op("delete", path, kept))

    def copy(self, source: Path, target: Path) -> None:
        if os.path.lexists(target):
            raise FileExistsError(str(target))
        self.make_folder(target.parent)
        with atomic_write.staged_for(target) as staged:
            shutil.copy2(source, staged)
        self.ops.append(_Op("copy", target, source, game_id=self.game_id,
                            shared=not target.is_relative_to(self.game_dir)))

    def make_folder(self, folder: Path) -> None:
        missing = []
        while not folder.exists():
            missing.append(folder)
            folder = folder.parent
        for one in reversed(missing):
            one.mkdir()
            self.ops.append(_Op("mkdir", one))

    def write(self, target: Path, data: bytes) -> None:
        before = target.read_bytes() if target.is_file() else None
        self.make_folder(target.parent)
        with atomic_write.staged_for(target) as staged:
            Path(staged).write_bytes(data)
        self.ops.append(_Op("write", target, before=before, wrote=data))

    def remove_folder(self, folder: Path) -> None:
        folder.rmdir()
        self.ops.append(_Op("rmdir", folder))

    def rollback(self) -> None:
        failure: Exception | None = None
        while self.ops:
            op = self.ops.pop()
            try:
                _reverse(op)
            except Exception as exc:  # noqa: BLE001 - the others still go back
                logger.exception("Could not reverse %s of %s", op.kind, op.path)
                failure = failure or exc
        if failure is not None:
            raise failure


def _reverse(op: _Op) -> None:
    if op.kind == "copy":
        _undo_copy(op)
    elif op.kind == "mkdir":
        with contextlib.suppress(OSError):
            op.path.rmdir()
    elif op.kind == "rmdir":
        op.path.mkdir()
    elif op.kind == "write":
        _undo_write(op)
    elif op.kind == "delete" and op.source is not None:
        if os.path.lexists(op.path):
            return
        op.path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(op.source, op.path)
        op.source.unlink(missing_ok=True)
        backups_media.prune(op.source)


def _undo_copy(op: _Op) -> None:
    """Remove a file a move or copy made, unless it is no longer what was made: a game that
    has played since changed it, and another game that reads it from the PinMAME Folder
    needs it."""
    if not op.path.is_file() or op.source is None or not op.source.is_file():
        return
    if not filecmp.cmp(op.source, op.path, shallow=False):
        return
    if op.shared and readers_of(op.path.stem, apart_from=op.game_id):
        return
    op.path.unlink()


def _undo_write(op: _Op) -> None:
    """Take out the lines a move added, leaving any a game or person added since."""
    current = op.path.read_bytes() if op.path.is_file() else b""
    wrote = op.wrote or b""
    before = op.before or b""
    if current == wrote:
        restored = op.before
    else:
        added = wrote[len(before):]
        if not added or added not in current:
            return
        restored = current.replace(added, b"", 1)
    if restored is None:
        op.path.unlink(missing_ok=True)
        return
    with atomic_write.staged_for(op.path) as staged:
        Path(staged).write_bytes(restored)


def _finish(run: _Run, work: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    try:
        result = work()
    except Exception as exc:
        try:
            run.rollback()
        except Exception:  # noqa: BLE001 - the first failure is the one to report
            logger.exception("Could not put every file back after a failed move")
        if isinstance(exc, service_errors.ServiceError):
            raise
        logger.warning("A PinMAME move failed and was put back", exc_info=exc)
        raise service_errors.BlockedError(why(exc)) from exc
    token = secrets.token_urlsafe(12)
    with _lock:
        _done[token] = _Done(run.game_id, list(run.ops))
        while len(_done) > _KEPT:
            _done.popitem(last=False)
    game_repository.refresh_games()
    return {**result, "undo": token}


# --- the moves --------------------------------------------------------------------


def move_to_shared(game_id: str, *, shared_scores: bool = False) -> dict[str, Any]:
    """Put every file of the game's `pinmame` folder in the PinMAME Folder and remove the
    game's folder. Stops before anything changes when a different file is in the way, except
    the game's own scores where `shared_scores` says to keep the PinMAME Folder's."""
    game, game_dir = _game_or_refuse(game_id)
    plan = plan_move(game_id)
    _stop(plan, game, game_id, shared_scores=shared_scores)
    own = game_dir / pinmame_folder.GAME_FOLDER
    shared = Path(plan.folder)
    run = _Run(game_id, game_dir)

    def work() -> dict[str, Any]:
        moved = same = dropped = 0
        for path in _files_under(own):
            relative = _relative(path, own)
            if _kind_of(relative) == ALIAS:
                continue
            fate = next(one.fate for one in plan.items if one.path == relative)
            if fate == MOVE:
                run.copy(path, shared / relative)
                moved += 1
            elif fate == SAME:
                same += 1
            else:
                dropped += 1
            run.take_out(path)
        alias_file = own / pinmame_folder.ALIAS_FILE
        if alias_file.is_file():
            if plan.alias_added:
                target = shared / pinmame_folder.ALIAS_FILE
                held = target.read_bytes() if target.is_file() else b""
                gap = b"" if not held or held.endswith(b"\n") else b"\n"
                run.write(target, held + gap
                          + ("\n".join(plan.alias_added) + "\n").encode("utf-8"))
            run.take_out(alias_file)
        for folder in sorted((d for d in own.rglob("*") if d.is_dir()),
                             key=lambda d: len(d.parts), reverse=True):
            run.remove_folder(folder)
        run.remove_folder(own)
        return {"moved": moved, "same": same, "scores_dropped": dropped,
                "aliases": len(plan.alias_added), "readers": plan.readers}

    return _finish(run, work)


def plan_copy(game_id: str) -> Plan:
    """What giving this game its own copy of what it reads from the PinMAME Folder would do."""
    game, game_dir = _game_or_refuse(game_id)
    shared = _shared_or_refuse()
    place = pinmame_folder.place(game_dir)
    if place.where != pinmame_folder.SHARED:
        raise service_errors.RefusedError(
            t("error.pinmame_move.already_own", game=_name(game, game_id)),
            details={"reason": ALREADY_OWN})
    aliases = asset_resolver.read_alias_map(place)
    names = _rom_names(game_dir, aliases)
    plan = Plan(game_id, str(shared))
    wanted: list[tuple[str, str]] = []
    for rom in names:
        wanted.append((rom, ""))
        if parent := _parent_of(rom, shared):
            wanted.append((parent, rom))
    own = game_dir / pinmame_folder.GAME_FOLDER
    for rom, _ in wanted:
        for relative in _files_of(shared, rom):
            there = own / relative
            fate = MOVE if not there.exists() else DIFFERS
            plan.items.append(Item(relative, _kind_of(relative),
                                   (shared / relative).stat().st_size, fate))
    declared = {str(entry.get("rom", "") or "").strip().lower()
                for entry in table_lens.table_settings(game_dir).values()
                if isinstance(entry, dict)}
    for raw, alias, _real in _alias_lines(_read_text(shared / pinmame_folder.ALIAS_FILE)):
        if alias in declared:
            plan.alias_added.append(raw.strip())
    if not any(one.kind == ROM for one in plan.items):
        raise service_errors.RefusedError(
            t("error.pinmame_move.no_rom", game=_name(game, game_id)),
            details={"reason": NO_ROM})
    rom = next(one.path for one in plan.items if one.kind == ROM)
    plan.readers = readers_of(Path(rom).stem, apart_from=game_id)
    return plan


def _files_of(shared: Path, rom: str) -> list[str]:
    """What the PinMAME Folder holds for one ROM set: a file named for it in a folder of the
    Folder, or a folder named for it."""
    wanted = rom.lower()
    found: list[str] = []
    try:
        folders = sorted(one for one in shared.iterdir() if one.is_dir())
    except OSError:
        return []
    for folder in folders:
        try:
            entries = sorted(folder.iterdir())
        except OSError:
            continue
        for entry in entries:
            if entry.name.lower() != wanted and entry.stem.lower() != wanted:
                continue
            if entry.is_file():
                found.append(_relative(entry, shared))
            elif entry.is_dir():
                found.extend(_relative(one, shared) for one in _files_under(entry))
    return found


def give_own_copy(game_id: str) -> dict[str, Any]:
    """Copy what the game reads from the PinMAME Folder into a `pinmame` folder of its own.
    The PinMAME Folder is not changed and no file of the game is replaced."""
    game, game_dir = _game_or_refuse(game_id)
    plan = plan_copy(game_id)
    if plan.stops:
        raise service_errors.RefusedError(
            t("error.pinmame_move.in_the_way", file=Path(plan.stops[0].path).name,
              game=_name(game, game_id)),
            details={"reason": "in_the_way", "files": [one.path for one in plan.stops]})
    shared = Path(plan.folder)
    own = game_dir / pinmame_folder.GAME_FOLDER
    run = _Run(game_id, game_dir)

    def work() -> dict[str, Any]:
        for one in plan.items:
            run.copy(shared / one.path, own / one.path)
        if plan.alias_added:
            target = own / pinmame_folder.ALIAS_FILE
            held = target.read_bytes() if target.is_file() else b""
            gap = b"" if not held or held.endswith(b"\n") else b"\n"
            run.write(target, held + gap + ("\n".join(plan.alias_added) + "\n").encode("utf-8"))
        return {"copied": len(plan.items), "aliases": len(plan.alias_added),
                "readers": plan.readers}

    return _finish(run, work)


def readers_for(game_id: str, rom: str) -> list[dict[str, Any]]:
    """The other games that read this ROM from the PinMAME Folder, where this game does
    too. A game with a folder of its own shares nothing with them."""
    _game, game_dir = _game_or_refuse(game_id)
    if pinmame_folder.place(game_dir).where != pinmame_folder.SHARED:
        return []
    return readers_of(rom, apart_from=game_id)


def undo(game_id: str, token: str) -> dict[str, Any]:
    """Put back what a move or copy of this game did. It can be undone once, and not after
    the server restarts; Backups holds the files a move took out of the game."""
    with _lock:
        done = _done.pop(token, None)
        if done is not None and done.game_id != game_id:
            _done[token] = done
            done = None
    if done is None:
        raise service_errors.NotFoundError(t("error.pinmame_move.expired"))
    _game_or_refuse(game_id)
    try:
        while done.ops:
            _reverse(done.ops[-1])
            done.ops.pop()
    except OSError as exc:
        with _lock:
            _done[token] = done
        raise service_errors.BlockedError(why(exc)) from exc
    game_repository.refresh_games()
    return {"undone": True}
