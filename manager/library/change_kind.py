"""Change Kind: file media under another kind, moved or copied, with Undo.

Wherever media is listed the file menu offers it, and dragging a media tile to another slot
of the same game does the same for that one file. A drop on an empty kind moves at once; the
menu, and a drop on a kind that already holds a file, open the dialog, which shows what is
there and takes the answer to the games whose target kind is filled in the same place.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any

from nicegui import ui

from common.failures import why
from common.games import file_move as core
from common.i18n import t
from common.media.media_specs import MEDIA_SPECS, media_family
from manager.kit import art, candidates, dropdown, media_ownership, offload, panel, undo, verbs
from manager.kit import dialog as frame
from manager.kit.on_page import on_page

if TYPE_CHECKING:
    from manager.library.file_acts import File

logger = logging.getLogger("vpinfe.manager.library.change_kind")

After = Callable[[list[str]], Awaitable[Any]]
# What to change, per game: each file's kind and its path inside the game's folder.
Picked = dict[str, list[tuple[str, str]]]
# Told the kind the files went to, after a move or a swap, so a panel showing one of them
# can follow it.
Follow = Callable[[str], None]

_LABELS = {spec.kind: spec.label for spec in MEDIA_SPECS
           if spec.token and media_family(spec.kind) in ("image", "video")}
KINDS = frozenset(_LABELS)


@dataclass(frozen=True)
class Subject:
    """One file the dialog is about, and the game it is in."""

    game_id: str
    table: str
    kind: str
    path: str
    game: str = ""

    @property
    def name(self) -> str:
        return PurePosixPath(self.path.replace("\\", "/")).name


def changeable(one: File) -> bool:
    """A file that is there, in a kind a file can be filed under, and the lens's own: a
    file a table borrows from its game is the game's, and changing it changes every table."""
    via = one.row.get("via")
    own = via is None or media_ownership.key_of(via) == (
        media_ownership.TABLE if one.table else media_ownership.GAME)
    return bool(one.present and one.path and one.kind in _LABELS and own)


def subjects_of(files: list[File]) -> list[Subject]:
    return [Subject(one.game_id, one.table, one.kind, one.path,
                    str(one.game.get("name") or "")) for one in files]


def picked_from(subjects: list[Subject]) -> Picked:
    found: Picked = {}
    for one in subjects:
        found.setdefault(one.game_id, []).append((one.kind, one.path))
    return found


def targets(subjects: list[Subject], kept: set[str] | None = None) -> dict[str, str]:
    """The kinds these files could be filed under, as kind to what a person reads: the
    kinds that hold the same sort of file, that the library keeps, apart from the one they
    all already are."""
    families = {media_family(one.kind) for one in subjects}
    only = {one.kind for one in subjects}
    sort = next(iter(families)) if len(families) == 1 else ""
    return {kind: label for kind, label in sorted(_LABELS.items(), key=lambda pair: pair[1])
            if sort and media_family(kind) == sort and (kept is None or kind in kept)
            and kind not in (only if len(only) == 1 else ())}


def _kept(library: Any) -> set[str] | None:
    return set(library.kept_kinds()["media"]) or None


def verb(library: Any, files: list[File], after: After,
         follow: Follow | None = None) -> panel.Verb | None:
    """Change Kind, for the files among these that can be."""
    chosen = subjects_of([one for one in files if changeable(one)])
    if not chosen:
        return None
    options = targets(chosen, _kept(library))
    if not options:
        return panel.Verb(t("manager.change_kind.verb"),
                          hint=t("manager.change_kind.no_kind"))

    @on_page
    async def press() -> None:
        await ask(library, chosen, options, after, follow=follow)

    return panel.Verb(t("manager.change_kind.verb"), press)


def card_button(library: Any, row: dict[str, Any], game: dict[str, Any], after: After,
                follow: Follow | None = None) -> None:
    """Change Kind for the one file a panel card shows, beside Replace and Remove."""
    from manager.library.file_acts import File

    offered = verb(library, [File(row, game)], after, follow)
    if offered is not None:
        panel.action(offered.label, offered.run, icon=verbs.SHARE, hint=offered.hint,
                     enabled=offered.run is not None)()


@on_page
async def ask(library: Any, subjects: list[Subject], options: dict[str, str], after: After,
              *, preset: str = "", follow: Follow | None = None) -> None:
    """Show what each file would meet in the kind, ask which kind and how, then change them."""
    chosen = await _choose(library, subjects, options, preset)
    if chosen is None:
        return
    to_kind, way, on_clash = chosen
    await run(library, picked_from(subjects), to_kind, way, on_clash, after, follow)


class _Choosing:
    """The Change Kind dialog's state: the kind picked, what each file finds there and,
    for several files, what to do with the ones that find a file."""

    def __init__(self, library: Any, subjects: list[Subject], preset: str) -> None:
        self.library = library
        self.subjects = subjects
        self.kind = preset
        self.clash = ""
        self.found: list[dict[str, Any]] = []
        self.stamp = str(int(time.time()))

    async def look(self) -> None:
        self.clash = ""
        self.found = []
        if not self.kind:
            return
        self.found = [await offload.io(self.library.check_kind_change, one.game_id,
                                       [(one.kind, one.path)], self.kind)
                      for one in self.subjects]

    @property
    def filled(self) -> int:
        return sum(1 for one in self.found if one["filled"])

    @property
    def swappable(self) -> bool:
        return any(one["filled"] and not one["unswappable"] for one in self.found)

    @property
    def movable(self) -> int:
        return sum(int(one["movable"]) for one in self.found)

    @property
    def count(self) -> int:
        """How many files would change: those that can, less the filled ones a Skip leaves."""
        return self.movable - (self.filled if self.clash == core.CLASH_SKIP else 0)


def _frame_of(one: Subject, kind: str, stamp: str = "") -> None:
    """The file there is for `kind`, drawn at the size of a card."""
    family = media_family(kind)
    src = art.media(one.game_id, kind, one.table, version=stamp or None, size=art.PANEL)
    if family == "video":
        ui.html(f'<video src="{src}#t=0.1" preload="metadata" muted playsinline></video>')
    else:
        ui.html(f'<img src="{src}">')


async def _choose(library: Any, subjects: list[Subject], options: dict[str, str],
                  preset: str) -> tuple[str, str, str] | None:
    """The kind, how (move or copy) and what the filled kinds get, or None to leave it all."""
    several = len(subjects) > 1
    state = _Choosing(library, subjects, preset if preset in options else "")
    if state.kind:
        await state.look()
    only = subjects[0]
    title = (t("manager.change_kind.title_many", count=len(subjects)) if several else
             t("manager.change_kind.title", name=only.game or _LABELS.get(only.kind, "")))

    @ui.refreshable
    def there() -> None:
        """What the picked kind already has: a picture, or None. The room is kept either way."""
        with ui.column().classes("manager-kindswap-there"):
            with ui.element("div").classes("manager-kindswap-pic"):
                if state.found:
                    check = state.found[0]
                    if check["shown"]:
                        _frame_of(only, state.kind, state.stamp)
                    elif not check["movable"]:
                        reasons = [str(row["reason"]) for row in check["skipped"]]
                        ui.label("; ".join(dict.fromkeys(reasons))).classes("manager-help")
                    else:
                        ui.label(t("manager.change_kind.none")).classes("manager-help")
            ui.label(t("manager.change_kind.backups")
                     if state.found and state.found[0]["filled"] else "") \
                .classes("manager-help manager-kindswap-note")

    @ui.refreshable
    def rows() -> None:
        with ui.column().classes("manager-kindswap-rows w-full gap-1"):
            for position, one in enumerate(subjects):
                found = state.found[position] if state.found else None
                with ui.row().classes("items-center no-wrap w-full gap-3 manager-kindswap-row"):
                    candidates.thumb(art.media(one.game_id, one.kind, one.table,
                                               size=art.CELL), "image",
                                     family=media_family(one.kind))
                    ui.label(one.name).classes("grow min-w-0 ellipsis")
                    ui.icon(verbs.GO).classes("shrink-0")
                    if found is None:
                        ui.element("div").classes("manager-kindswap-thumb")
                    elif found["shown"]:
                        candidates.thumb(art.media(one.game_id, state.kind, one.table,
                                                   version=state.stamp, size=art.CELL),
                                         "image", family=media_family(state.kind))
                    else:
                        ui.label(t("manager.change_kind.none")).classes("manager-help")

    @ui.refreshable
    def asking() -> None:
        with ui.column().classes("manager-kindswap-ask w-full gap-1"):
            if not state.filled:
                return
            ui.label(t("manager.change_kind.filled", kind=_LABELS[state.kind],
                       count=state.filled)).classes("manager-label")
            ways = {core.CLASH_REPLACE: t("manager.change_kind.replace"),
                    **({core.CLASH_SWAP: t("manager.change_kind.swap")}
                       if state.swappable else {}),
                    core.CLASH_SKIP: t("word.skip")}
            panel.segmented(ways, state.clash or None, answered)
            ui.label(t("manager.change_kind.swap_limit")
                     if state.clash == core.CLASH_SWAP else "").classes("manager-help")

    def answered(event: Any) -> None:
        state.clash = str(event.value or "")
        settle()

    async def picked(event: Any) -> None:
        state.kind = str(event.value or "")
        await state.look()
        there.refresh()
        rows.refresh()
        asking.refresh()
        settle()

    with frame.opened(title, size="wide" if several else "form", classes="manager-kindswap-box") \
            as box:
        with ui.column().classes("w-full gap-3"):
            if several:
                ui.label(t("manager.change_kind.kind")).classes("manager-label")
                dropdown.Select(options, value=state.kind or None, on_change=picked)
                rows()
                asking()
            else:
                with ui.row().classes("manager-kindswap no-wrap items-start w-full gap-3"):
                    with ui.column().classes("manager-kindswap-here"):
                        ui.label(_LABELS.get(only.kind, only.kind)).classes("manager-label")
                        with ui.element("div").classes("manager-kindswap-pic"):
                            _frame_of(only, only.kind)
                    ui.icon(verbs.GO).classes("manager-kindswap-arrow")
                    with ui.column().classes("grow min-w-0 gap-2"):
                        ui.label(t("manager.change_kind.kind")).classes("manager-label")
                        dropdown.Select(options, value=state.kind or None, on_change=picked)
                        there()
        with frame.footer():
            frame.cancel(lambda: box.submit(None))
            swap = frame.quiet(t("manager.change_kind.swap_one"), lambda: box.submit(
                (state.kind, core.KIND_MOVE, core.CLASH_SWAP)), icon=verbs.REPLACE)
            copy = frame.quiet(t("manager.change_kind.copy"), lambda: finish(core.KIND_COPY),
                               icon=verbs.COPY)
            go = frame.answer(t("manager.change_kind.move"), lambda: finish(core.KIND_MOVE),
                              icon=verbs.MOVE)
        frame.enter_presses(go)

        def finish(way: str) -> None:
            clash = state.clash or (core.CLASH_REPLACE if state.filled else core.CLASH_SKIP)
            box.submit((state.kind, way, clash))

        def settle() -> None:
            ready = bool(state.kind and state.found and state.movable
                         and (not several or not state.filled or state.clash)
                         and (not several or state.count))
            swap.set_visibility(not several and state.filled > 0 and state.swappable)
            swap.set_enabled(ready)
            blocked = several and state.clash == core.CLASH_SWAP
            copy.set_enabled(ready and not blocked)
            go.set_enabled(ready)
            go.props("color=primary" if ready else "color=grey-6")
            if several:
                copy.set_text(t("manager.change_kind.copy_n", count=state.count))
                go.set_text(t("manager.change_kind.move_n", count=state.count))

        settle()
    return await box


@on_page
async def dropped(library: Any, game_id: str, kind: str, path: str, to_kind: str,
                  after: After, *, table: str = "", name: str = "") -> None:
    """A media tile let go on another slot of its game. Moved at once where the slot is
    empty, and through the dialog, with that kind picked, where it holds a file."""
    one = Subject(game_id, table, kind, path, name)
    try:
        checked = await offload.io(library.check_kind_change, game_id, [(kind, path)], to_kind)
    except Exception as exc:  # noqa: BLE001 - said, and nothing changed
        _failed(exc)
        return
    if checked["filled"]:
        options = targets([one], _kept(library))
        if to_kind in options:
            await ask(library, [one], options, after, preset=to_kind)
            return
    await run(library, picked_from([one]), to_kind, core.KIND_MOVE, core.CLASH_SKIP, after)


@on_page
async def run(library: Any, picked: Picked, to_kind: str, way: str, on_clash: str,
              after: After, follow: Follow | None = None) -> None:
    """Check each game, change them all as the answer says, and offer Undo."""
    try:
        checks = {game_id: await offload.io(library.check_kind_change, game_id, files,
                                            to_kind)
                  for game_id, files in picked.items()}
    except Exception as exc:  # noqa: BLE001 - said, and nothing changed
        _failed(exc)
        return
    if any(one["playing"] for one in checks.values()):
        ui.notify(t("manager.file_move.playing"), type="warning")
        return
    if not sum(int(one["movable"]) for one in checks.values()):
        reasons = [str(row["reason"]) for one in checks.values() for row in one["skipped"]]
        ui.notify(t("manager.change_kind.nothing"), caption="; ".join(dict.fromkeys(reasons)),
                  type="info")
        return
    done: list[tuple[str, dict[str, Any]]] = []
    try:
        for game_id, files in picked.items():
            if checks[game_id]["movable"]:
                done.append((game_id, await offload.io(
                    library.change_media_kind, game_id, files, to_kind, way, on_clash)))
    except Exception as exc:  # noqa: BLE001 - said, with what did change still undoable
        _failed(exc)
    changed = [(game_id, one) for game_id, one in done if one["undo"]]
    if not done:
        return
    if follow is not None and changed and way == core.KIND_MOVE:
        follow(to_kind)
    await after(list(picked))
    ran = {game_id for game_id, _one in done}
    skipped = [str(row["reason"]) for _game, one in done for row in one["skipped"]] \
        + [str(row["reason"]) for game_id, one in checks.items() if game_id not in ran
           for row in one["skipped"]]
    if not changed:
        ui.notify(t("manager.change_kind.nothing"), caption="; ".join(dict.fromkeys(skipped)),
                  type="info")
        return
    _offer(library, changed, _LABELS[to_kind], skipped, after)


def _offer(library: Any, done: list[tuple[str, dict[str, Any]]], label: str,
           skipped: list[str], after: After) -> None:
    count = sum(len(one["changed"]) for _game, one in done)
    kept = any(one["replaced"] for _game, one in done)
    notes = [t("manager.file_move.said.kept")] if kept else []
    if skipped:
        notes.append(t("manager.change_kind.left", count=len(skipped)))

    async def put_back() -> None:
        for game_id, one in reversed(done):
            await offload.io(library.undo_file_move, game_id, str(one["undo"]))
        await after([game_id for game_id, _one in done])

    undo.offer(t("manager.change_kind.said", count=count, kind=label), put_back,
               caption=". ".join(notes))


def _failed(exc: Exception) -> None:
    logger.warning("manager: a change of kind failed", exc_info=True)
    ui.notify(t("manager.change_kind.failed"), caption=why(exc), type="negative")
