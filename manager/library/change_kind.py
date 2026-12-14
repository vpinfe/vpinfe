"""Change Kind: file media under another kind, moved or copied, with Undo.

Wherever media is listed the file menu offers it, and dragging a media tile to another slot
of the same game does the same for that one file. Both come through `run`, which asks once
what to do with the games whose target kind already holds a file.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from nicegui import ui

from common.failures import why
from common.games import file_move as core
from common.i18n import t
from common.media.media_specs import MEDIA_SPECS, media_family
from manager.kit import dialog as frame
from manager.kit import dropdown, media_ownership, offload, panel, undo, verbs
from manager.kit.on_page import on_page

if TYPE_CHECKING:
    from manager.library.file_acts import File

logger = logging.getLogger("vpinfe.manager.library.change_kind")

After = Callable[[list[str]], Awaitable[Any]]
# What to change, per game: each file's kind and its path inside the game's folder.
Picked = dict[str, list[tuple[str, str]]]

_LABELS = {spec.kind: spec.label for spec in MEDIA_SPECS
           if spec.token and media_family(spec.kind) in ("image", "video")}
KINDS = frozenset(_LABELS)


def changeable(one: File) -> bool:
    """A file that is there, in a kind a file can be filed under, and the lens's own: a
    file a table borrows from its game is the game's, and changing it changes every table."""
    via = one.row.get("via")
    own = via is None or media_ownership.key_of(via) == (
        media_ownership.TABLE if one.table else media_ownership.GAME)
    return bool(one.present and one.path and one.kind in _LABELS and own)


def picked_from(files: list[File]) -> Picked:
    found: Picked = {}
    for one in files:
        found.setdefault(one.game_id, []).append((one.kind, one.path))
    return found


def targets(files: list[File]) -> dict[str, str]:
    """The kinds these files could be filed under, as kind to what a person reads: the
    kinds that hold the same sort of file, apart from the one they all already are."""
    families = {media_family(one.kind) for one in files}
    only = {one.kind for one in files}
    sort = next(iter(families)) if len(families) == 1 else ""
    return {kind: label for kind, label in sorted(_LABELS.items(), key=lambda pair: pair[1])
            if sort and media_family(kind) == sort and kind not in (only if len(only) == 1
                                                                     else ())}


def verb(library: Any, files: list[File], after: After) -> panel.Verb | None:
    """Change Kind, for the files among these that can be."""
    chosen = [one for one in files if changeable(one)]
    if not chosen:
        return None
    options = targets(chosen)
    if not options:
        return panel.Verb(t("manager.change_kind.verb"),
                          hint=t("manager.change_kind.no_kind"))

    @on_page
    async def press() -> None:
        await ask(library, chosen, options, after)

    return panel.Verb(t("manager.change_kind.verb"), press)


def card_button(library: Any, row: dict[str, Any], game: dict[str, Any], after: After) -> None:
    """Change Kind for the one file a panel card shows, beside Replace and Remove."""
    from manager.library.file_acts import File

    offered = verb(library, [File(row, game)], after)
    if offered is not None:
        panel.action(offered.label, offered.run, icon=verbs.SHARE, hint=offered.hint,
                     enabled=offered.run is not None)()


@on_page
async def ask(library: Any, files: list[File], options: dict[str, str], after: After) -> None:
    """Ask which kind and whether to move or copy, then change them."""
    chosen = await _choose(files, options)
    if chosen is None:
        return
    to_kind, way = chosen
    await run(library, picked_from(files), to_kind, way, after)


async def _choose(files: list[File], options: dict[str, str]) -> tuple[str, str] | None:
    held = {"kind": next(iter(options)), "way": core.KIND_MOVE}
    ways = {core.KIND_MOVE: t("manager.change_kind.move"),
            core.KIND_COPY: t("manager.change_kind.copy")}

    @ui.refreshable
    def explained() -> None:
        ui.label(t("manager.change_kind.copy_help" if held["way"] == core.KIND_COPY
                   else "manager.change_kind.move_help")).classes("manager-help")

    with frame.opened(t("manager.change_kind.title", count=len(files)), size="form") as box:
        with ui.grid(columns="max-content minmax(0, 1fr)") \
                .classes("w-full items-center gap-x-4 gap-y-3"):
            ui.label(t("manager.change_kind.kind")).classes("manager-label")
            dropdown.Select(options, value=held["kind"],
                            on_change=lambda event: held.update(kind=str(event.value)))
            ui.label(t("manager.change_kind.way")).classes("manager-label")
            dropdown.Select(ways, value=held["way"],
                            on_change=lambda event: (held.update(way=str(event.value)),
                                                     explained.refresh()))
        explained()
        with frame.footer():
            frame.cancel(lambda: box.submit(None))
            go = frame.answer(t("manager.change_kind.go"), lambda: box.submit(dict(held)),
                              icon=verbs.REPLACE)
        frame.enter_presses(go)
    answered = await box
    if not answered:
        return None
    return str(answered["kind"]), str(answered["way"])


@on_page
async def dropped(library: Any, game_id: str, kind: str, path: str, to_kind: str,
                  after: After) -> None:
    """A media tile let go on another slot of its game: the same as Change Kind, moved."""
    await run(library, {game_id: [(kind, path)]}, to_kind, core.KIND_MOVE, after)


@on_page
async def run(library: Any, picked: Picked, to_kind: str, way: str, after: After) -> None:
    """Check each game, ask once about the games whose kind is filled, change them all,
    and offer Undo."""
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
    movable = sum(int(one["movable"]) for one in checks.values())
    if not movable:
        reasons = [str(row["reason"]) for one in checks.values() for row in one["skipped"]]
        ui.notify(t("manager.change_kind.nothing"), caption="; ".join(dict.fromkeys(reasons)),
                  type="info")
        return
    filled = sum(1 for one in checks.values() if one["filled"])
    on_clash = core.CLASH_SKIP
    if filled:
        swappable = way == core.KIND_MOVE and any(
            one["filled"] > one["unswappable"] for one in checks.values())
        answered = await _clash(_LABELS[to_kind], filled, swappable)
        if answered is None:
            return
        on_clash = answered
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


async def _clash(label: str, games: int, swappable: bool) -> str | None:
    """What the games whose kind already has a file are to get, or None to leave it all."""
    lines = [t("manager.change_kind.replace_help")]
    if swappable:
        lines.append(t("manager.change_kind.swap_help"))
    lines.append(t("manager.change_kind.skip_help"))
    with frame.opened(t("manager.change_kind.filled", kind=label, count=games),
                      size="question") as box:
        for line in lines:
            ui.label(line).classes("manager-help")
        with frame.footer():
            frame.cancel(lambda: box.submit(None))
            frame.quiet(t("word.skip"), lambda: box.submit(core.CLASH_SKIP), icon=verbs.SKIP)
            if swappable:
                frame.quiet(t("manager.change_kind.swap"),
                            lambda: box.submit(core.CLASH_SWAP), icon=verbs.REPLACE)
            frame.answer(t("manager.change_kind.replace"),
                         lambda: box.submit(core.CLASH_REPLACE), icon=verbs.REPLACE)
    return await box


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
