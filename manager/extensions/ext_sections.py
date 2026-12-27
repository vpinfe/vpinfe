"""The sections an extension declared for its own panel, after Details and Settings.

The extension answers what each section holds (facts, fields, rows) when it is opened, and
the actions its author placed there; core draws both as it draws every other panel. A field
is written when it is set, and the answer is the panel drawn again.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from functools import partial
from typing import Any
from urllib.parse import quote

from nicegui import background_tasks, ui

from common.backups.copies import SUBJECT_EXTENSION
from common.extensions import host
from common.extensions.context import IN_PANEL
from common.extensions.pane import BACKUPS_FACT
from common.failures import why
from common.i18n import t
from manager.backups import backup_rows
from manager.extensions import ext_action, ext_cells, ext_lists, ext_page, ext_places, ext_row
from manager.kit import arrange, deeplink, link_tab, offload, panel, undo, verbs
from manager.kit.api import ApiClient
from manager.kit.on_page import on_page

# Not a section of any other rail, and not a row's `ext:` either.
SECTION_PREFIX = deeplink.SECTION_PREFIX
SUBJECT = "extension"
LIST_PREFIX = SECTION_PREFIX + "list_"
MOVED = "hub_ext_list_moved"
_MOVE = "ext_list_move"
# How often a section that says it is busy is read again while it is open.
BUSY_READ_S = 2.0


def sections(context: dict[str, Any]) -> tuple[Any, ...]:
    """The rail's entries for the running extension's sections, in the order declared.
    Imported late: the rail is drawn by the workbench, which draws this."""
    from manager.workbench.core import Section

    record = context["extension"]["record"] or {}
    if record.get("state") != host.LOADED:
        return ()
    return (*(
        Section(SECTION_PREFIX + str(one["key"]), partial(_label, str(one["title"])),
                partial(_draw, one), subjects=frozenset({SUBJECT}),
                titled=True)
        for one in record.get("sections") or []),
        *(Section(LIST_PREFIX + str(one["key"]), partial(_label, str(one["title"])),
                  partial(_draw_list, one), subjects=frozenset({SUBJECT}),
                  titled=True)
          for one in panel_lists(record)))


def panel_lists(record: dict[str, Any]) -> list[dict[str, Any]]:
    """The lists the extension keeps in its own panel instead of the rail."""
    return [one for one in record.get("lists") or [] if one["area"] == IN_PANEL]


def keys(extensions: list[dict[str, Any]]) -> list[str]:
    """Every rail key an address can name for a running extension's own sections."""
    return [*(SECTION_PREFIX + str(one["key"]) for extension in extensions
              if extension.get("state") == host.LOADED
              for one in extension.get("sections") or []),
            *(LIST_PREFIX + str(one["key"]) for extension in extensions
              if extension.get("state") == host.LOADED for one in panel_lists(extension))]


def _label(title: str, _context: dict[str, Any]) -> str:
    return title


async def _draw(one: dict[str, Any], context: dict[str, Any]) -> None:
    record = context["extension"]["record"] or {}
    name = str(record.get("name") or "")
    route = f"/ext/{name}{one['base']}"
    offered = ext_page.placed(record, str(one["key"]))
    filling = ext_page.section_fillers(record, one)
    try:
        answer = await offload.io(ApiClient().ext_get, route)
    except Exception as exc:  # noqa: BLE001 - the section says why, never 500s
        with ui.column().classes("gap-0 manager-form w-full"):
            if offered or filling:
                ext_page.action_lines(offered, name, context["refill"], filling,
                                      context["state"], str(one.get("fills_help") or ""))
            panel.facts(ui, [panel.note(t("manager.community.read_failed", name=one["title"]),
                                        hint=why(exc))])
        return
    shown = answer.get("section") or {}
    redraw = context["rebuild"]

    async def written(_answer: Any) -> None:
        await redraw()

    menu = {str(one["key"]): one for one in answer.get("acts") or []}

    @on_page
    async def press(act: str) -> None:
        await _press(record, route, menu.get(act, {"key": act}), redraw, context["state"])

    held = {**await ext_cells.prepared(context, [shown]), "route": route,
            "redraw": written, "again": None, "act": press, "record": record,
            "busy": bool(shown.get("busy"))}
    held = await _with_backups(held, shown, name)
    with ui.column().classes("gap-0 manager-form w-full"):
        if shown.get("busy"):
            ui.timer(BUSY_READ_S, redraw_unless_typing_in(redraw), immediate=False)
        pressable = list(shown.get("actions") or [])
        if offered or filling or pressable:
            ext_page.action_lines(offered, name, context["refill"], filling,
                                  context["state"], str(one.get("fills_help") or ""),
                                  pressable, press)
        entries = ext_row.section_entries(shown, held)
        if entries:
            panel.facts(ui, entries)
        elif not (offered or filling or pressable):
            panel.facts(ui, [panel.note(t("manager.ext_sections.empty"))])


def _playing(library: Any) -> bool:
    try:
        return bool((library.play_state() or {}).get("launching"))
    except Exception:  # noqa: BLE001 - not knowing is not a reason to refuse to draw
        return False


async def _with_backups(held: dict[str, Any], shown: dict[str, Any],
                        name: str) -> dict[str, Any]:
    """`held` with the copies each Backups fact of the section lists, and whether a table is
    playing, which a restore waits for. Read off the loop; `ext_row` only draws them."""
    facts = [fact for part in (shown, *(shown.get("groups") or []))
             for fact in part.get("facts") or [] if fact["kind"] == BACKUPS_FACT]
    library = held.get("library")
    if not facts or library is None:
        return held
    found = {str(fact["subject"]): await backup_rows.listed(
        library, SUBJECT_EXTENSION, f"{name}:{fact['subject']}") for fact in facts}
    return {**held, "backups": found,
            "playing": await offload.io(_playing, library)}


@on_page
async def _press(record: dict[str, Any], route: str, act: dict[str, Any],
                 redraw: Callable[[], Awaitable[None]],
                 state: dict[str, Any] | None = None) -> None:
    """Do one of the section's acts: open its dialog, or ask the extension and say what it
    answered. The section is read again either way."""
    if act.get("action"):
        await ext_lists.open_over(record, str(act["action"]), [])
        await redraw()
        return
    try:
        said = await offload.io(ApiClient().ext_post,
                                f"{route}/acts/{quote(str(act['key']), safe='')}", {})
    except Exception as exc:  # noqa: BLE001 - the reason belongs on screen
        ui.notify(t("said.action_failed"), caption=why(exc), type="negative")
        await redraw()
        return
    if ext_lists.web(said.get("url")):
        link_tab.open_link(ext_lists.web(said["url"]))
    if said.get("action"):
        await ext_lists.open_over(record, str(said["action"]), [])
    opener = (state or {}).get("open_on")
    if said.get("setting") and opener is not None:
        from manager.overview import needs

        await opener(needs.Opens("extensions", keys={
            "extension": str(record.get("name") or ""), "section": ext_page.SETTINGS_RAIL,
            ext_page.FOCUS_FIELD: str(said["setting"])}))
    if said.get("place") and opener is not None:
        await opener(ext_places.opens(str(said["place"]), str(said.get("of") or "")))
        if said.get("message"):
            ui.notify(str(said["message"]), caption=str(said.get("caption") or "") or None)
        return
    then = said.get("then")
    if said.get("message") and then:
        undo.act(str(said["message"]), str(then["label"]),
                 partial(_press, record, route, {"key": then["act"]}, redraw, state),
                 caption=str(said.get("caption") or ""), warn=True)
    elif said.get("message"):
        ui.notify(str(said["message"]), caption=str(said.get("caption") or "") or None)
    await redraw()


_TYPING = ("/^(INPUT|TEXTAREA|SELECT)$/.test((document.activeElement || {}).tagName || '')"
           " || !!document.querySelector('.q-menu, .q-dialog')")


def redraw_unless_typing_in(redraw: Callable[[], Awaitable[None]]
                            ) -> Callable[[], Awaitable[None]]:
    """The timer's read of a busy section. The panel is drawn again unless a field has the
    cursor or a menu or dialog is open, which a redraw would take away. The redraw is a task
    of its own: the timer sits in the column the redraw deletes, and NiceGUI cancels a
    deleted timer's running call, which leaves the panel cleared with nothing drawn."""
    async def tick() -> None:
        try:
            if await ui.run_javascript(_TYPING, timeout=2.0):
                return
        except TimeoutError:
            return
        background_tasks.create(on_page(redraw)(), name="manager-extension-busy-read")

    return tick


async def _draw_list(declared: dict[str, Any], context: dict[str, Any]) -> None:
    """A list kept in the panel: a line for each row with its state and what can be done to
    it, then what puts something in the list and what is done to all of it."""
    record = context["extension"]["record"] or {}
    name = str(record.get("name") or "")
    redraw = context["rebuild"]
    now = await offload.io(ext_lists.as_it_stands, record)
    route = f"/ext/{name}{declared['base']}"
    try:
        found = await offload.io(ApiClient().ext_get, route)
        said = await offload.io(ext_lists.standing, name, str(declared.get("about") or ""))
    except Exception as exc:  # noqa: BLE001 - the section says why, never 500s
        with ui.column().classes("gap-0 manager-form w-full"):
            panel.facts(ui, [panel.note(t("manager.community.read_failed", name=declared["title"]),
                                        hint=why(exc))])
        return
    rows = [one for one in found.get("rows") or [] if isinstance(one, dict)]
    ids = [str(row["id"]) for row in rows if row.get("id")]
    ordered = bool(declared.get("orders")) and len(rows) > 1 and len(ids) == len(rows)

    async def again() -> None:
        await redraw()

    @on_page
    async def moved(source: int, target: int) -> None:
        if not (ordered and 0 <= source < len(ids) and 0 <= target < len(ids)):
            return
        wanted = list(ids)
        wanted.insert(target, wanted.pop(source))
        try:
            await offload.io(ApiClient().ext_post, f"{route}/order", {"ids": wanted})
        except Exception as exc:  # noqa: BLE001 - the reason belongs on screen
            ui.notify(t("said.action_failed"), caption=why(exc), type="negative")
        await again()

    context["state"][_MOVE] = moved

    async def verb(row: dict[str, Any], each: dict[str, Any]) -> None:
        await ext_lists.run_verb(now, declared, each, [row], again)

    def menu_of(at: int, row: dict[str, Any]) -> list[panel.Verb]:
        out: list[panel.Verb] = []
        if ordered and at > 0:
            out.append(panel.Verb(t("manager.theme_sources.move_up"),
                                  partial(moved, at, at - 1)))
        if ordered and at < len(rows) - 1:
            out.append(panel.Verb(t("manager.theme_sources.move_down"),
                                  partial(moved, at, at + 1)))
        if row.get("id"):
            out += ext_lists.verb_entries(declared, [row], partial(_verb_of, verb, row))
        return out

    def listed() -> None:
        with ui.column().classes("gap-0 w-full").props(f'data-arrange="{MOVED}"'):
            for at, row in enumerate(rows):
                _list_row(declared, row, menu_of(at, row), ordered)

    entries: list[tuple[Any, ...]] = []
    if ordered and declared.get("order_help"):
        entries.append(panel.intro(str(declared["order_help"])))
    if rows:
        entries.append((panel.FULL, listed))
    elif declared.get("empty"):
        entries.append(panel.intro(str(declared["empty"])))
    entries.append((panel.FULL,
                    partial(_list_buttons, declared, now, said, rows, context, again)))
    with ui.column().classes("gap-0 manager-form w-full"):
        panel.facts(ui, entries)
    if ordered:
        ui.run_javascript(arrange.SCRIPT)


async def moved(state: dict[str, Any], event: Any) -> None:
    """A drop in the panel list drawn last."""
    move = state.get(_MOVE)
    try:
        source, target = int(event["from"]), int(event["to"])
    except (KeyError, TypeError, ValueError):
        return
    if move is not None:
        await move(source, target)


def _verb_of(run: Any, row: dict[str, Any], each: dict[str, Any], _chosen: Any) -> Any:
    return run(row, each)


def _list_row(declared: dict[str, Any], row: dict[str, Any], menu: list[panel.Verb],
              ordered: bool) -> None:
    first = ext_lists.identifier_of(declared)
    others = [one for one in declared.get("columns") or [] if one is not first]
    said = [str(row[each]) for each in first.get("under") or []
            if row.get(each) not in (None, "")]
    states = []
    for column in others:
        value = row.get(column["field"])
        if value in (None, ""):
            continue
        if column["kind"] == "state":
            states.append(((column.get("states") or {}).get(str(value)) or {}, str(value)))
        elif column["field"] not in (first.get("under") or []):
            said.append(str(value))
    with ui.row().classes("items-center gap-2 w-full no-wrap manager-member-row"):
        if ordered:
            ui.icon("drag_indicator").classes("manager-drag-handle") \
                .props("tabindex=0 role=button") \
                .tooltip(t("manager.workbench.drag_hint"))
        # The chip drops under the text in a narrow panel rather than squeezing a path to a name.
        with ui.row().classes("items-center gap-x-2 gap-y-1 grow min-w-0"):
            with ui.column().classes("gap-0 grow basis-40 min-w-0"):
                named = str(row.get(first["field"]) or "")
                if first.get("kind") == "path":
                    panel.path_text(named)
                else:
                    ui.label(named).classes("manager-fact-value truncate min-w-0")
                for line in said:
                    ui.label(line).classes("manager-member-table")
            for look, value in states:
                tier = str(look.get("tier") or "")
                chip = ui.label(str(look.get("label") or value)).classes(
                    f"manager-tier manager-tier--{tier} shrink-0" if tier in ("warn", "bad")
                    else "manager-member-chip manager-chip-quiet shrink-0")
                if look.get("why"):
                    chip.tooltip(str(look["why"]))
        if menu:
            _button, held = panel.menu_button(verbs.MORE, t("manager.needs.row_menu"))
            with held:
                panel.verb_entries(menu, held.close)


def _list_buttons(declared: dict[str, Any], now: dict[str, Any], said: dict[str, Any],
                  rows: list[dict[str, Any]], context: dict[str, Any], again: Any) -> None:
    """What puts something in the list; with rows in it, also what is done to all of them
    and filling games from what they hold."""
    name = str(now.get("name") or "")
    refill = context["refill"]
    state = context["state"]
    fillers = ext_page.fillers(now)
    adds = {str(each["action"]) for each in declared.get("add") or []}

    def added(message: str) -> None:
        if not message:
            return
        if len(fillers) == 1:
            undo.act(message, ext_page.fill_label(fillers[0], fillers),
                     partial(ext_page.fill, fillers[0], state))
        else:
            ui.notify(message, type="positive")

    @on_page
    async def add(action: dict[str, Any]) -> None:
        if await ext_action.open_action(name, action, done=added):
            refill()

    @on_page
    async def act(one: dict[str, Any]) -> None:
        await ext_lists.run_act(now, str(declared.get("about") or ""), one, again)

    with ui.row().classes("items-center gap-2"):
        for action in now.get("actions") or []:
            if action.get("key") in adds:
                panel.action(str(action.get("label") or action["key"]), partial(add, action),
                             icon=verbs.ADD, hint=panel.NO_HINT)()
        if not rows:
            return
        for one in said.get("acts") or []:
            if isinstance(one, dict) and one.get("key") and "url" not in one:
                panel.action(str(one.get("label") or one["key"]), partial(act, one),
                             icon=verbs.REFRESH, hint=panel.NO_HINT)()
        for source in fillers:
            panel.action(ext_page.fill_label(source, fillers),
                         partial(ext_page.fill, source, state),
                         icon=verbs.FETCH, hint=panel.NO_HINT)()
