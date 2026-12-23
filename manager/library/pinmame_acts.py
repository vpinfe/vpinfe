"""Moving a game's PinMAME files into the PinMAME Folder, and giving it a copy of its own.

The files move in `common/games/pinmame_move.py`. A move or a copy asks for its plan first,
which says what goes where and whether a different file is in the way, and is then run with
an Undo that puts the game back as it was.

A game with several tables is one game here: PinMAME reads one folder per game.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from nicegui import run, ui

from common.failures import why
from common.i18n import t
from manager.kit import confirm, panel, undo, verbs
from manager.kit import dialog as frame
from manager.kit.api import ApiError
from manager.kit.on_page import on_page

logger = logging.getLogger("vpinfe.manager.library.pinmame_acts")

Refresh = Callable[[list[str]], Awaitable[None]]

TO_FOLDER = "to-folder"
OWN_COPY = "own-copy"
USE_SHARED = "use"
LEAVE = "leave"


def verbs_for(library: Any, games: list[dict[str, Any]], refresh: Refresh,
              group: str) -> list[panel.Verb]:
    """Move to the PinMAME Folder and Give its own copy, where the library has a PinMAME
    Folder. Each says why it did nothing for a game it does not apply to."""
    if not getattr(library, "has_pinmame_folder", lambda: False)():
        return []

    @on_page
    async def move() -> None:
        await _each(library, games, refresh, TO_FOLDER)

    @on_page
    async def give() -> None:
        await _each(library, games, refresh, OWN_COPY)

    can_move, can_give = _applies(library, games)
    verbs_here = []
    if can_move:
        verbs_here.append(panel.Verb(t("manager.pinmame.move"), move, group=group))
    if can_give:
        verbs_here.append(panel.Verb(t("manager.pinmame.give", count=len(games)), give,
                                     group=group))
    return verbs_here


def _applies(library: Any, games: list[dict[str, Any]]) -> tuple[bool, bool]:
    """Whether any of these games has files to move, and whether any reads the PinMAME
    Folder and could be given its own copy. A game the table list does not know yet counts
    for both, and the act says why it did nothing."""
    rows: dict[str, list[dict[str, Any]]] = {}
    for row in library.table_rows():
        rows.setdefault(str(row.get("game_id") or ""), []).append(row)
    move = give = False
    for game in games:
        mine = [one for one in rows.get(str(game.get("id") or ""), []) if one.get("rom")]
        if not rows.get(str(game.get("id") or "")):
            return True, True
        move = move or any(one.get("rom_where") == "game" or one.get("rom_hidden")
                           for one in mine)
        give = give or any(one.get("rom_where") == "shared" and one.get("rom_installed")
                           and not one.get("rom_hidden") for one in mine)
    return move, give


async def move_all(library: Any, games: list[dict[str, Any]], refresh: Refresh) -> None:
    """Move these games' files to the PinMAME Folder, asking as the menu entry does."""
    if games:
        await _each(library, games, refresh, TO_FOLDER)


async def _each(library: Any, games: list[dict[str, Any]], refresh: Refresh, way: str) -> None:
    if len(games) == 1:
        await _one(library, games[0], refresh, way)
    else:
        await _several(library, games, refresh, way)


async def _io(call: Callable[..., Any], *args: Any) -> dict[str, Any]:
    return dict(await run.io_bound(call, *args) or {})


def _named(game: dict[str, Any]) -> str:
    return str(game.get("name") or game.get("folder") or game.get("id") or "")


def _file_line(item: dict[str, Any]) -> str:
    key = {"scores": "manager.pinmame.file_scores",
           "settings": "manager.pinmame.file_settings"}.get(str(item["kind"]), "")
    file = str(item["path"])
    if str(item["fate"]) == "same":
        return t("manager.pinmame.file_same", file=file)
    return t(key, file=file) if key else file


def _lines(plan: dict[str, Any]) -> list[str]:
    lines = [_file_line(one) for one in plan["items"]]
    if (count := len(plan["alias"]["added"])):
        lines.append(t("manager.pinmame.aliases", count=count))
    return lines


def _readers(plan: dict[str, Any]) -> str:
    count = len(plan["readers"])
    return t("manager.pinmame.readers", count=count) if count else ""


async def _one(library: Any, game: dict[str, Any], refresh: Refresh, way: str) -> None:
    game_id, name = str(game["id"]), _named(game)
    try:
        plan = await _io(library.pinmame_move_plan, game_id, way)
    except Exception as exc:  # noqa: BLE001 - the sentence names the game and the file
        ui.notify(t("manager.pinmame.failed"), caption=why(exc), type="warning")
        return
    shared_scores = False
    if way == TO_FOLDER:
        stops = [one for one in plan["stops"] if one["kind"] != "scores"]
        if stops or plan["alias"]["differs"]:
            await _stopped(name, [one["path"] for one in stops]
                           or ["alias.txt"])
            return
        if plan["scores_differ"]:
            chosen = await _scores_differ(name, plan)
            if chosen is None:
                return
            shared_scores = chosen == USE_SHARED
        elif (plan["items"] or plan["alias"]["added"]) and not await _ask_move(name, plan):
            return
    else:
        if plan["stops"]:
            await _stopped(name, [one["path"] for one in plan["stops"]])
            return
        if not await _ask_give(name, plan):
            return
    try:
        done = await _io(library.move_pinmame, game_id, way, shared_scores)
    except Exception as exc:  # noqa: BLE001 - nothing was moved, and the reason is said
        ui.notify(t("manager.pinmame.failed"), caption=why(exc), type="negative")
        return
    await refresh([game_id])
    await _offer_undo(library, [(game_id, str(done.get("undo") or ""))],
                      t("manager.pinmame.moved" if way == TO_FOLDER else "manager.pinmame.copied",
                        name=name), refresh)


async def _offer_undo(library: Any, tokens: list[tuple[str, str]], said: str,
                      refresh: Refresh) -> None:
    @on_page
    async def put_back() -> None:
        for game_id, token in reversed(tokens):
            await _io(library.undo_pinmame_move, game_id, token)
        await refresh([game_id for game_id, _ in tokens])

    undo.offer(said, put_back)


async def _several(library: Any, games: list[dict[str, Any]], refresh: Refresh,
                   way: str) -> None:
    """Every game that can go, in one step. A game with something in its way is named and
    left as it is: the question about its scores is asked on its own page."""
    going: list[dict[str, Any]] = []
    nothing: list[str] = []
    stopped: list[str] = []
    for game in games:
        try:
            plan = await _io(library.pinmame_move_plan, str(game["id"]), way)
        except ApiError as exc:
            if exc.details.get("reason") in ("not_own", "already_own"):
                nothing.append(_named(game))
            else:
                stopped.append(_named(game))
            continue
        except Exception:  # noqa: BLE001 - a game that cannot be read is left out and named
            logger.debug("manager: no plan for %s", game.get("id"), exc_info=True)
            stopped.append(_named(game))
            continue
        if plan["stops"] or plan["alias"]["differs"]:
            stopped.append(_named(game))
        else:
            going.append(game)
    moving = way == TO_FOLDER
    lines = []
    if going:
        lines.append(t("manager.pinmame.several_going_move" if moving
                       else "manager.pinmame.several_going_give", count=len(going)))
    if nothing:
        lines.append(t("manager.pinmame.several_nothing", count=len(nothing)))
    if stopped:
        lines.append(t("manager.pinmame.several_stopped", count=len(stopped)))
        lines += [f"    {one}" for one in stopped]
    if not going:
        ui.notify(t("manager.pinmame.several_none"), caption="; ".join(lines), type="info")
        return
    if not await confirm.ask(
            t("manager.pinmame.several_move" if moving else "manager.pinmame.several_give",
              count=len(going)),
            lines=lines,
            confirm=t("manager.pinmame.go_move" if moving else "manager.pinmame.go_give"),
            icon=verbs.MOVE, danger=False):
        return
    tokens: list[tuple[str, str]] = []
    failed: list[str] = []
    for game in going:
        try:
            done = await _io(library.move_pinmame, str(game["id"]), way, False)
        except Exception:  # noqa: BLE001 - the others go on, and this one is named
            logger.warning("manager: PinMAME %s failed for %s", way, game.get("id"),
                           exc_info=True)
            failed.append(_named(game))
            continue
        tokens.append((str(game["id"]), str(done.get("undo") or "")))
    await refresh([game_id for game_id, _ in tokens])
    if failed:
        ui.notify(t("manager.pinmame.failed"), caption=", ".join(failed), type="negative")
    if tokens:
        await _offer_undo(library, tokens,
                          t("manager.pinmame.several_done" if moving
                            else "manager.pinmame.several_copied", count=len(tokens)),
                          refresh)


async def _ask_move(name: str, plan: dict[str, Any]) -> bool:
    return await confirm.ask(t("manager.pinmame.move_title", name=name),
                             detail=_readers(plan),
                             lines=_lines(plan), confirm=t("manager.pinmame.go_move"),
                             icon=verbs.MOVE, danger=False)


async def _ask_give(name: str, plan: dict[str, Any]) -> bool:
    return await confirm.ask(t("manager.pinmame.give_title", name=name),
                             detail=t("manager.pinmame.give_detail"), lines=_lines(plan),
                             confirm=t("manager.pinmame.go_give"), icon=verbs.COPY,
                             danger=False)


async def _stopped(name: str, files: list[str]) -> None:
    """A different file is in the way. Nothing has moved, and the file is named."""
    with frame.opened(t("manager.pinmame.stopped_title", name=name), size="question") as box:
        ui.label(t("manager.pinmame.stopped_detail", count=len(files))).classes("manager-help")
        for one in files:
            ui.label(one).classes("manager-confirm-line")
        with frame.footer():
            frame.cancel(lambda: box.submit(None), t("word.close"))
    await box


async def _scores_differ(name: str, plan: dict[str, Any]) -> str | None:
    """Two sets of scores cannot share one file, so the person says which stay. Leaving the
    game as it is, the default, moves nothing; None is a cancel."""
    scores = next((one for one in plan["stops"] if one["kind"] == "scores"), None)
    file = str(scores["path"]) if scores else ""
    helps = {USE_SHARED: t("manager.pinmame.use_shared_help")}
    with frame.opened(t("manager.pinmame.move_title", name=name), size="form") as box:
        ui.label(t("manager.pinmame.scores_differ", file=file)).classes("manager-help")
        if (readers := _readers(plan)):
            ui.label(readers).classes("manager-help")
        choice = ui.radio({USE_SHARED: t("manager.pinmame.use_shared"),
                           LEAVE: t("manager.pinmame.leave")}, value=LEAVE)
        ui.label().classes("manager-help").bind_text_from(
            choice, "value", backward=lambda one: helps.get(one, ""))
        with frame.footer():
            frame.cancel(lambda: box.submit(None))
            go = frame.answer(t("manager.pinmame.go_move"), lambda: box.submit(choice.value),
                              icon=verbs.MOVE)
            go.bind_enabled_from(choice, "value", backward=lambda one: one == USE_SHARED)
    chosen = await box
    return None if chosen in (None, LEAVE) else str(chosen)
