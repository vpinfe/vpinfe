"""Get missing art: which kinds, what each would fetch, then the fetch as a job.

The ticks are this browser's and only this dialog reads them. The fill for new games
never does.
"""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Callable
from typing import Any, Literal

from nicegui import ui

from common.failures import why
from common.games import media_fill
from common.i18n import t
from common.media.media_specs import media_label_map
from manager.extensions import ext_page
from manager.kit import confirm, offload, remembered, undo, verbs
from manager.kit import dialog as frame
from manager.kit.api import ApiClient
from manager.kit.on_page import on_page

TICKS = "media_fill.kinds"
_POLL_S = 1.0
_POLLS = 3600


def ticked(kinds: list[dict[str, Any]], held: dict[str, bool]) -> dict[str, bool]:
    """Which rows start ticked: a kind with nothing to get never is, and one this
    browser has not answered for yet is."""
    return {str(row["kind"]): int(row.get("available") or 0) > 0
            and bool(held.get(str(row["kind"]), True)) for row in kinds}


def remember(held: dict[str, bool], chosen: dict[str, bool],
             kinds: list[dict[str, Any]]) -> dict[str, bool]:
    """`held` with the answers given now. A dimmed row was not answered, so what was
    held for it stays."""
    open_rows = {str(row["kind"]) for row in kinds if int(row.get("available") or 0)}
    return {**held, **{kind: on for kind, on in chosen.items() if kind in open_rows}}


def outcome(result: dict[str, Any], copies: bool = False
            ) -> tuple[str, Literal["positive", "warning", "info"]]:
    """What the fill says when it ends, and the notice type to say it with. `copies` is a
    source whose files are copied from folders, not downloaded."""
    got, failed = int(result.get("filled") or 0), int(result.get("failed") or 0)
    unreachable = ", ".join(str(name) for name in result.get("unreachable") or ())
    if unreachable and not (got or failed):
        return t("manager.media_fill.unreachable", sources=unreachable), "warning"
    if unreachable:
        said, _ = outcome({"filled": got, "failed": failed}, copies)
        return t("manager.media_fill.also_unreachable", said=said, sources=unreachable), "warning"
    word = "manager.media_fill.copied" if copies else "manager.media_fill.got"
    if got and failed:
        return t("manager.media_fill.got_failed", got=t(word, count=got),
                 failed=failed), "warning"
    if got:
        return t(word, count=got), "positive"
    if failed:
        return t("manager.media_fill.get_failed", count=failed), "warning"
    return t("manager.media_fill.got_nothing"), "info"


@on_page
async def ask(game_ids: list[str] | None, state: dict[str, Any],
              then: Callable[[], Any], name: str = "") -> None:
    """Which kinds to get for these games, then get them. `None` is every game, and
    `name` stands for the count when the dialog is about one game. The window opens at
    once and says it is checking."""

    def read() -> dict[str, Any]:
        return ApiClient().missing_media(game_ids)

    def draw(found: dict[str, Any], go: ui.button) -> _Answer:
        return _draw(found, name, False, go)

    kinds = await _choose_while_checking(
        t("manager.media_fill.title_several"), read, _nothing_to_ask, draw, copies=False,
        retitle=lambda found: _title(found, False))
    if kinds:
        await get(lambda: ApiClient().fill_media(game_ids, kinds), state, then)


@on_page
async def ask_source(source: dict[str, Any], state: dict[str, Any],
                     then: Callable[[], Any] | None = None) -> None:
    """Which kinds to get from one source for the games missing them, then get them. A
    source that copies files from folders says Copy where the others say Download. The
    window opens at once and says it is checking, since reading a large library takes a while."""
    copies = bool(source.get("copies"))
    if await _unavailable(source):
        return
    name = str(source["name"])

    def read() -> dict[str, Any]:
        return {**ApiClient().fill_plan(str(source["id"])), "sources": [name]}

    def draw(found: dict[str, Any], go: ui.button) -> _Answer:
        return _draw(found, "", copies, go)

    kinds = await _choose_while_checking(
        t("manager.media_fill.title_copy" if copies else "manager.media_fill.title",
          source=name), read, lambda found: _nothing_from(found, name), draw, copies=copies)
    if kinds:
        await get(lambda: ApiClient().fill_from_source(str(source["id"]), kinds), state,
                  then or (lambda: None), copies=copies)


def _nothing_from(found: dict[str, Any], name: str) -> tuple[str, str] | None:
    if int(found.get("files") or 0):
        return None
    return t("manager.media_fill.nothing_from", source=name), "info"


class _Answer:
    """What a drawn window answers with, and what to keep once it has."""

    def __init__(self, picked: Callable[[], list[str]],
                 keep: Callable[[], None] = lambda: None) -> None:
        self.picked = picked
        self.keep = keep


async def _choose_while_checking(
        title: str, read: Callable[[], dict[str, Any]],
        say: Callable[[dict[str, Any]], tuple[str, str] | None],
        draw: Callable[[dict[str, Any], ui.button], _Answer], *, copies: bool,
        retitle: Callable[[dict[str, Any]], str] | None = None,
        narrow: bool = False) -> list[str]:
    """Open the window at once with a line saying it is checking, read, then draw what was
    read into the same window. The footer is there from the start with Cancel working and
    the answer dimmed, so the buttons stay where they are when the list arrives, and the
    body keeps room for it. A read that fails, or `say` giving a notice for what it found,
    closes the window with that said."""
    word = "manager.media_fill.copy" if copies else "manager.media_fill.get"
    answered: dict[str, _Answer] = {}
    with frame.opened(title, size="question" if narrow else "wide") as box:
        with ui.column().classes("manager-dialog-body manager-fill-body") as body:
            with ui.row().classes("items-center gap-2"):
                ui.spinner(size="16px").classes("shrink-0")
                ui.label(t("manager.media_fill.looking")).classes("manager-help")
        with frame.footer():
            frame.cancel(lambda: box.submit([]))
            go = frame.answer(
                t(word, count=0),
                lambda: box.submit(answered["drawn"].picked()) if "drawn" in answered else None,
                icon=verbs.FETCH)
            go.set_enabled(False)
        frame.enter_presses(go)
    heading = box.default_slot.children[0].default_slot.children[0]

    async def checking() -> None:
        found: dict[str, Any] = {}
        failure: Exception | None = None
        try:
            found = await offload.io(read)
        except Exception as exc:  # noqa: BLE001 - said, and nothing was fetched
            failure = exc
        if not box.value:
            return
        with box:
            notice = None if failure is not None else say(found)
            if failure is not None:
                ui.notify(t("manager.media_fill.read_failed"), caption=why(failure),
                          type="warning")
            elif notice is not None:
                ui.notify(notice[0], type=notice[1])  # type: ignore[arg-type]
            else:
                if retitle is not None and isinstance(heading, ui.label):
                    heading.set_text(retitle(found))
                body.clear()
                with body:
                    answered["drawn"] = draw(found, go)
                return
        box.submit([])

    reading = asyncio.ensure_future(checking())
    picked = list(await box or [])
    reading.cancel()
    if picked and "drawn" in answered:
        answered["drawn"].keep()
    return picked


@on_page
async def _unavailable(source: dict[str, Any]) -> bool:
    """Say why the source cannot be asked now, with the way to put it right, and whether it
    could not."""
    name = str(source["name"])
    try:
        listed = await offload.io(ApiClient().media_sources)
    except Exception:  # noqa: BLE001 - the plan reports its own failure
        return False
    found = next((one for one in listed if one.get("id") == source["id"]), None)
    if found is None:
        return False
    status = str(found.get("status") or "")
    if not found.get("enabled", True):
        ui.notify(t("manager.media_fill.off", source=name), type="info")
    elif status == "needs_key":
        to_key = ext_page.settings_address(str(found.get("contributor") or ""))
        undo.act(str(found.get("notice") or t("said.source.needs_key", source=name)),
                 t("manager.settings.sources_enter_key"),
                 lambda: _go(to_key), warn=True, icon=verbs.GO)
    elif status == "needs_setup":
        ui.notify(t("said.source.needs_setup", source=name), type="warning")
    elif status == "unreachable":
        ui.notify(t("manager.media_fill.cant_reach", source=name), type="warning")
    else:
        return False
    return True


async def _go(address: str) -> None:
    ui.navigate.to(address)


@on_page
async def confirm_slots(rows: list[dict[str, Any]], state: dict[str, Any],
                        then: Callable[[], Any]) -> None:
    """Get art for exactly these media rows, the ones among them that have no file."""
    gaps = [row for row in rows if media_fill.is_gap(row)]
    if not gaps:
        ui.notify(t("manager.media_fill.nothing_missing"), type="info")
        return
    games = {str(row["game_id"]): bool(row.get("vps_id")) for row in gaps}
    if not await confirm.ask(
            t("manager.media_fill.ask_slots", count=len(gaps)),
            lines=_unmatched(len(games), sum(not matched for matched in games.values())),
            confirm=t("manager.media_fill.get_media"), icon=verbs.FETCH, danger=False):
        return
    slots = tuple((str(row["game_id"]), str(row["kind"])) for row in gaps)
    await get(lambda: ApiClient().fill_media(slots=slots), state, then)


@on_page
async def confirm_kind(game_ids: list[str], kind: str, state: dict[str, Any],
                       then: Callable[[], Any]) -> None:
    """Get one kind for these games, asked as a plain question with no choices. The window
    opens at once and says it is checking."""

    def read() -> dict[str, Any]:
        return ApiClient().missing_media(game_ids)

    def draw(found: dict[str, Any], go: ui.button) -> _Answer:
        question, lines = _kind_question(found, kind)
        ui.label(question)
        for line in lines:
            ui.label(line).classes("manager-help")
        go.text = t("manager.media_fill.get_media")
        go.set_enabled(True)
        return _Answer(lambda: [kind])

    kinds = await _choose_while_checking(
        t("manager.media_fill.title_several"), read,
        lambda found: _nothing_for_kind(found, kind), draw, copies=False, narrow=True)
    if kinds:
        await get(lambda: ApiClient().fill_media(game_ids, kinds), state, then)


def _row_of(found: dict[str, Any], kind: str) -> dict[str, Any]:
    return next((one for one in found.get("kinds") or [] if one.get("kind") == kind), {})


def _nothing_for_kind(found: dict[str, Any], kind: str) -> tuple[str, str] | None:
    """The notice that closes the window instead of asking about `kind`, or None."""
    if not _anything_to_ask(found):
        return t("manager.media_fill.no_sources"), "warning"
    if int(_row_of(found, kind).get("available") or 0):
        return None
    games, unmatched = int(found.get("games") or 0), int(found.get("unmatched") or 0)
    if found.get("unreachable"):
        return t("manager.media_fill.unreachable",
                 sources=", ".join(found["unreachable"])), "warning"
    said = (_unmatched(games, unmatched) if unmatched == games else []) \
        or [t("manager.media_fill.none_for_kind",
              kind=media_label_map().get(kind, kind))]
    return said[0], "info"


def _kind_question(found: dict[str, Any], kind: str) -> tuple[str, list[str]]:
    """What is asked about `kind`, and the lines under it."""
    label = media_label_map().get(kind, kind)
    row = _row_of(found, kind)
    missing, available = int(row.get("missing") or 0), int(row.get("available") or 0)
    games, unmatched = int(found.get("games") or 0), int(found.get("unmatched") or 0)
    unreachable = ([t("manager.media_fill.unreachable", sources=", ".join(found["unreachable"]))]
                   if found.get("unreachable") else [])
    question = (t("manager.media_fill.ask_kind", kind=label, count=available)
                if available == missing
                else t("manager.media_fill.ask_kind_of", kind=label, count=available,
                       missing=missing))
    return question, _unmatched(games, unmatched) + unreachable


def _anything_to_ask(found: dict[str, Any]) -> bool:
    """Whether there is a source to ask: an online one that is on, or a game's own file."""
    return bool(found.get("sources")) or any(
        int(row.get("local") or 0) for row in found.get("kinds") or [])


def _from_files(found: dict[str, Any]) -> int:
    return sum(int(row.get("local") or 0) for row in found.get("kinds") or [])


def _unmatched(games: int, unmatched: int) -> list[str]:
    if not unmatched:
        return []
    return [t("manager.media_fill.game_unmatched") if games == 1
            else t("manager.media_fill.unmatched", count=unmatched)]


def _nothing_to_ask(found: dict[str, Any]) -> tuple[str, str] | None:
    """The notice that closes the window instead of asking, or None when there is
    something to choose from."""
    if not _anything_to_ask(found):
        return t("manager.media_fill.no_sources"), "warning"
    if any(int(row.get("available") or 0) for row in found.get("kinds") or []):
        return None
    unreachable = found.get("unreachable")
    if unreachable:
        return t("manager.media_fill.unreachable", sources=", ".join(unreachable)), "warning"
    return t("manager.media_fill.nothing_to_get"), "info"


def _title(found: dict[str, Any], copies: bool) -> str:
    sources = list(found.get("sources") or [])
    if len(sources) == 1 and not _from_files(found):
        return t("manager.media_fill.title_copy" if copies else "manager.media_fill.title",
                 source=sources[0])
    return t("manager.media_fill.title_several")


def _draw(found: dict[str, Any], name: str, copies: bool, go: ui.button) -> _Answer:
    """Draw the kinds into the window, and set the answer button to what is ticked."""
    rows = [row for row in found.get("kinds") or [] if int(row.get("available") or 0)]
    held = dict(remembered.get(TICKS) or {})
    chosen = ticked(rows, held)
    offered = {str(row["kind"]): int(row.get("available") or 0) for row in rows}
    games, unmatched = int(found.get("games") or 0), int(found.get("unmatched") or 0)

    def total() -> int:
        return sum(offered[kind] for kind, on in chosen.items() if on)

    word = "manager.media_fill.copy" if copies else "manager.media_fill.get"

    def recount() -> None:
        go.text = t(word, count=total())
        go.set_enabled(total() > 0)

    from_files = _from_files(found)
    ui.label(name or t("manager.media_fill.games", count=games)).classes("manager-help")
    with ui.grid(columns="minmax(0, 1fr) max-content max-content") \
            .classes("w-full items-center gap-x-4 gap-y-1"):
        labels = media_label_map()
        for row in rows:
            _kind_row(row, labels.get(str(row["kind"]), str(row["kind"])), chosen, recount)
    if from_files:
        ui.label(t("manager.media_fill.from_files", count=from_files)).classes("manager-help")
    for line in _unmatched(games, unmatched):
        ui.label(line).classes("manager-help")
    if found.get("unreachable"):
        ui.label(t("manager.media_fill.unreachable", sources=", ".join(found["unreachable"]))) \
            .classes("manager-help")
    recount()
    return _Answer(
        lambda: [kind for kind, on in chosen.items() if on and offered[kind]],
        lambda: remembered.put(TICKS, remember(held, chosen, rows)))


def _kind_row(row: dict[str, Any], label: str, chosen: dict[str, bool],
              changed: Callable[[], None]) -> None:
    """A kind, how many games lack it, and how many of those a source can fill."""
    kind = str(row["kind"])
    missing, available = int(row.get("missing") or 0), int(row.get("available") or 0)

    def picked(on: bool) -> None:
        chosen[kind] = on
        changed()

    box = ui.checkbox(label, value=chosen[kind]).props("dense")
    box.on_value_change(lambda event: picked(bool(event.value)))
    ui.label(t("manager.media_fill.missing", count=missing)).classes("manager-member-qualifier")
    ui.label(t("manager.media_fill.available", count=available)) \
        .classes("manager-member-qualifier")


@on_page
async def get(start: Callable[[], dict], state: dict[str, Any],
              then: Callable[[], Any], copies: bool = False) -> None:
    """Start the fill and say what it got once it ends, with Undo where it placed files; the
    footer line reports it while it runs. `then` runs only when something was placed."""
    client = ApiClient()
    starting = ui.notification(
        t("manager.media_fill.copying" if copies else "manager.media_fill.downloading"),
        spinner=True, timeout=None)
    try:
        job = await offload.io(start)
    except Exception as exc:  # noqa: BLE001 - said, and nothing was fetched
        ui.notify(t("manager.media_fill.could_not_start"), caption=why(exc), type="warning")
        return
    finally:
        starting.dismiss()
    watch = state.get("watch_jobs")
    if callable(watch):
        watch()
    for _ in range(_POLLS):
        await asyncio.sleep(_POLL_S)
        try:
            found = await offload.io(client.job, str(job.get("id") or ""))
        except Exception:  # noqa: BLE001 - the footer line still reports it
            return
        if found.get("state") == "running":
            continue
        if found.get("state") == "failed":
            ui.notify(t("manager.media_fill.failed"), caption=str(found.get("error") or ""),
                      type="negative")
            return
        result = found.get("result") or {}
        said, level = outcome(result, copies)
        if not int(result.get("filled") or 0):
            ui.notify(said, type=level)
            return
        _offer_undo(said, level, str(job.get("id") or ""), state, then)
        answer = then()
        if inspect.isawaitable(answer):
            await answer
        return


def _offer_undo(said: str, level: str, job_id: str, state: dict[str, Any],
                then: Callable[[], Any]) -> None:
    async def reverse() -> None:
        await offload.io(ApiClient().undo_media_job, job_id)
        refresh = state.get("watch_jobs")
        if callable(refresh):
            refresh()
        answer = then()
        if inspect.isawaitable(answer):
            await answer

    undo.offer(said, reverse, warn=level == "warning")
