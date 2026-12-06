"""Pictures: every picture taken during play, across the library, newest first.

A row is one picture, named by its game and its file. What is acted on is that pair, and
nothing here builds a path.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from nicegui import ui

from common import i18n, icons
from common.config import input_registry
from common.config.paths import get_ini_config
from common.failures import why
from common.games import picture_cleanup
from common.i18n import t
from manager.kit import (
    art,
    busy,
    confirm,
    deeplink,
    game_tables,
    offload,
    panel,
    states,
    thumbnails,
    verbs,
    when,
)
from manager.kit import grid as grid_module
from manager.kit.data import Library
from manager.kit.on_page import on_page
from manager.library import mediaview
from manager.library.pictures import PNG, ZIP

logger = logging.getLogger("vpinfe.manager.library.pictures_page")

SCOPE = "pictures"

Changes = Callable[..., Awaitable[None]]

# Several pictures are named in a question up to here and counted after it.
NAMED_AT_MOST = 8

KEPT = "kept"
LOOK = thumbnails.Look(thumbnails.WIDE, "large")

KEPT_STATE = states.Table(
    covers=t("manager.pictures.kept.help"),
    states=(states.State(KEPT, t("manager.pictures.kept"),
                         t("manager.pictures.kept.meaning"), icon=verbs.LOCK),))

_SHOWN = """(() => {
  const ids = [];
  getElement(%d).api.forEachNodeAfterFilterAndSort(node => ids.push(node.data.id));
  return ids;
})()"""

COLUMNS: list[dict[str, Any]] = [
    grid_module.identifier("game", t("word.game"), 220, pinned="left",
                           help=grid_module.NO_HELP, subtitle=("table_line", "", ""),
                           picture=thumbnails.FIELD, glyph=icons.GAMES),
    grid_module.column("taken", t("manager.pictures.taken"), 190, tooltipField="taken_utc",
                       help=t("manager.pictures.taken.help"),
                       **{":valueFormatter": "params => (params.data || {}).taken_text || ''"}),
    grid_module.column("size", t("word.size"), 100, type="numericColumn",
                       help=grid_module.NO_HELP,
                       **{":valueFormatter": "params => (params.data || {}).size_text || ''"}),
    KEPT_STATE.column("kept", t("manager.pictures.kept"), 100),
]
_NEWEST_FIRST = ({"colId": "taken", "sort": "desc", "sortIndex": 0},)


def row_id(game_id: str, name: str) -> str:
    return f"{game_id}/{name}"


def split_id(picture_id: str) -> tuple[str, str]:
    """The game and the file a row id names. A file name holds no slash."""
    game_id, _, name = picture_id.rpartition("/")
    return game_id, name


def table_names(library: Library, found: list[dict[str, Any]]) -> dict[str, str]:
    """Each table's name by its id, for the games that have several. Off the loop."""
    names: dict[str, str] = {}
    for game_id in {str(shot["game_id"]) for shot in found if shot.get("table_id")}:
        tables = library.tables_for(game_id)
        if len(tables) > 1:
            names.update({str(table.get("id")): game_tables.name_among(table, tables)
                          for table in tables})
    return names


def rows(found: list[dict[str, Any]], names: dict[str, str]) -> list[dict[str, Any]]:
    built = []
    for shot in found:
        game_id, name = str(shot["game_id"]), str(shot["name"])
        taken = str(shot.get("taken") or "")
        built.append({
            "id": row_id(game_id, name), "game_id": game_id, "name": name,
            "game": str(shot.get("game_name") or game_id),
            "art": art.picture(game_id, name, version=str(shot.get("version") or ""),
                               size=art.CELL),
            "table_line": names.get(str(shot.get("table_id") or ""), ""),
            "taken": taken, "taken_text": when.local(taken), "taken_utc": taken,
            "size": int(shot.get("size_bytes") or 0),
            "size_text": i18n.size(int(shot.get("size_bytes") or 0)),
            "kept": KEPT if shot.get("kept") else states.BLANK,
            "version": str(shot.get("version") or ""),
            "download_name": str(shot.get("download_name") or name)})
    return built


def summary(shown: list[dict[str, Any]]) -> str:
    return t("manager.pictures.summary", count=len(shown),
             size=i18n.size(sum(int(one.get("size") or 0) for one in shown)))


def is_kept(row: dict[str, Any]) -> bool:
    return row.get("kept") == KEPT


def game_address(row: dict[str, Any]) -> str:
    """The game's own Pictures section."""
    return "/manager?" + deeplink.query({"view": "games", "game": row["game_id"],
                                         "section": "pictures"})


def build(library: Library, state: dict[str, Any], on_select: Callable[[Any], Any],
          rerender: Callable[[], None]) -> None:
    body = ui.column().classes("w-full grow min-h-0 gap-0")
    state["pictures_arrived"] = None
    busy.fill(body, lambda: _fill(library, body, state, on_select, rerender))


def cleanup_said() -> str:
    """The automatic cleanup's rule in force, as the link to where it is set."""
    days, count = picture_cleanup.rules(get_ini_config())
    if not days and not count:
        return t("manager.pictures.cleanup_off")
    age = t(f"config.automatic.delete_pictures_older_than.choice.{days}") if days else ""
    if not count:
        return t("manager.pictures.cleanup_age", age=age)
    return t("manager.pictures.cleanup_both" if days else "manager.pictures.cleanup_count",
             age=age, count=count)


def cleanup_address() -> str:
    from manager.settings import settings as settings_page

    return settings_page.address_for(picture_cleanup.SECTION)


def _no_button_set() -> bool:
    return not input_registry.bound(get_ini_config()).get("take_picture")


def _empty() -> None:
    from manager.settings import settings as settings_page

    with ui.column().classes("gap-2 px-3"):
        ui.label(t("manager.workbench.no_pictures")).classes("manager-help manager-intro")
        if _no_button_set():
            panel.link(t("manager.pictures.set_button"),
                       to=settings_page.address_for("input"))()


async def _fill(library: Library, body: Any, state: dict[str, Any],
                on_select: Callable[[Any], Any], rerender: Callable[[], None]) -> None:
    try:
        found = await offload.io(library.library_pictures)
        names = await offload.io(table_names, library, found)
    except Exception as exc:  # noqa: BLE001 - this page says why, never 500s
        with body:
            panel.facts(ui, [panel.intro(t("manager.pictures.read_failed"), hint=why(exc))])
        return
    built = rows(found, names)
    by_id = {row["id"]: row for row in built}
    on_screen: dict[str, Any] = {"ids": [row["id"] for row in built], "selected": 0}
    columns = grid_module.with_art(list(COLUMNS), LOOK)

    with body:
        with ui.row().classes(
                "w-full items-center gap-2 px-3 py-2 mb-2 shrink-0 manager-panel manager-grid-bar"):
            bar = panel.grid_bar()
            with bar.top, panel.bar_end():
                search = panel.search(t("manager.pictures.search"))
            with bar.bottom:
                panel.link(cleanup_said(), to=cleanup_address())()
            with bar.bottom, panel.bar_end():
                count = ui.label(summary(built)).classes("text-xs manager-label")
                show_selection = panel.selection_menu(
                    t("manager.pictures.actions_selected"), lambda: picked(),
                    lambda chosen: acts(library, chosen, changes, shown_rows),
                    lambda: table.run_grid_method("deselectAll"))
        if not built:
            _empty()

            async def first() -> None:
                rerender()

            state["pictures_arrived"] = first
            return

        def counted_text() -> str:
            if on_screen["selected"]:
                return grid_module.selection_said(
                    table, on_screen["selected"],
                    t("manager.pictures.selected", picked=on_screen["selected"],
                      shown=len(on_screen["ids"])))
            return summary([by_id[one] for one in on_screen["ids"] if one in by_id])

        def on_selected(chosen_rows: list[dict[str, Any]]) -> None:
            on_screen["selected"] = len(chosen_rows)
            show_selection(bool(chosen_rows))
            count.text = counted_text()

        def fill_menu(row: dict | None) -> None:
            one = by_id.get(str((row or {}).get("id") or ""))
            if one is None:
                menu.clear()
                return
            on = grid_module.menu_rows(table, one)
            panel.verb_menu(menu, one["game"] if len(on) == 1
                            else t("manager.pictures.selected_n", count=len(on)),
                            panel.for_selection(acts(library, on, changes, shown_rows), len(on)))

        async def on_header_context(col_id: str | None) -> None:
            await grid_module.header_menu(menu, table, columns, col_id)

        with ui.element("div").classes("w-full grow min-h-0 flex flex-col"):
            table: ui.aggrid = grid_module.build(columns, built, SCOPE,
                                                 on_select_rows=on_selected,
                                                 on_context=fill_menu,
                                                 on_header_context=on_header_context)
            menu: ui.context_menu = ui.context_menu()
        table.run_grid_method("applyColumnState", {"state": list(_NEWEST_FIRST)})
        grid_module.on_row_focus(
            SCOPE, lambda event: on_select(by_id.get(grid_module.focused_row(event))))
        search.on_value_change(
            lambda: table.run_grid_method("setGridOption", "quickFilterText",
                                          search.value or ""))

        async def counted() -> None:
            drawn = await ui.run_javascript(_SHOWN % table.id) or []
            on_screen["ids"] = [str(one) for one in drawn]
            count.text = counted_text()

        table.on("modelUpdated", counted)

    def picked() -> list[dict[str, Any]]:
        return [by_id[str(r["id"])] for r in grid_module.selection(table)
                if str(r.get("id")) in by_id]

    async def changes(updated: list[dict[str, Any]], removed: list[str], *,
                      redraw_panel: bool = True) -> None:
        """Put what an act changed on the grid, and on the panel where it is open on a
        picture that changed or went. `redraw_panel` is False while the viewer is open,
        because the viewer is drawn inside the panel's slot and a rebuild would close it."""
        if updated:
            grid_module.transact(table, built, {"update": updated}, by_id)
            if redraw_panel and state.get("picture") in {one["id"] for one in updated}:
                await on_select(by_id.get(state["picture"]))
        if removed:
            grid_module.transact(table, built, {"remove": [{"id": one} for one in removed]},
                                 by_id)
            on_screen["ids"] = [one for one in on_screen["ids"] if one not in removed]
            count.text = counted_text()
            if state.get("picture") in removed:
                await on_select(None)
            if not built:
                rerender()

    def shown_rows() -> list[dict[str, Any]]:
        return [by_id[one] for one in on_screen["ids"] if one in by_id]

    async def arrived() -> None:
        """Pictures taken since the grid was read join it, without redrawing the page."""
        try:
            found_now = await offload.io(library.library_pictures)
            fresh = [shot for shot in found_now
                     if row_id(str(shot["game_id"]), str(shot["name"])) not in by_id]
            added = rows(fresh, await offload.io(table_names, library, fresh))
        except Exception:  # noqa: BLE001 - the page already on screen stays as it is
            logger.warning("manager: could not read the pictures taken since", exc_info=True)
            return
        if added:
            grid_module.transact(table, built, {"add": added, "addIndex": 0}, by_id)
            on_screen["ids"] = [row["id"] for row in added] + on_screen["ids"]
            count.text = counted_text()

    state["open_picture"] = lambda wanted: _look(library, shown_rows, wanted, changes)
    state["picture_changes"] = changes
    state["pictures_arrived"] = arrived


def acts(library: Library, rows_on: list[dict[str, Any]], changes: Changes,
         among: Callable[[], list[dict[str, Any]]] | None = None) -> list[panel.Verb]:
    """What can be done to the pictures a menu is open on. The viewer steps through
    `among` where given, and through the picture alone otherwise."""
    kept = all(is_kept(one) for one in rows_on)
    entries = [
        panel.Verb(t("manager.mediaview.open"),
                   lambda: _look(library, among or (lambda: rows_on), rows_on[0], changes),
                   one=True),
        panel.Verb(t("manager.mediaview.download"), lambda: download(library, rows_on)),
        panel.Verb(t("manager.mediaview.unkeep") if kept else t("manager.mediaview.keep"),
                   lambda: keep(library, rows_on, not kept, changes)),
        panel.Verb(t("manager.pictures.open_game"), to=game_address(rows_on[0]), one=True),
        panel.Verb(t("word.delete"), lambda: delete(library, rows_on, changes), danger=True)]
    return entries


def _look(library: Library, among_now: Callable[[], list[dict[str, Any]]],
          first: dict[str, Any], changes: Changes) -> None:
    among = among_now()
    if all(one["id"] != first["id"] for one in among):
        among = [first]
    steps = [mediaview.Step(art.picture(one["game_id"], one["name"], version=one["version"]),
                            game_tables.JOIN.join((one["game"], one["taken_text"])),
                            is_kept(one))
             for one in among]

    async def downloaded(at: int) -> None:
        await download(library, [among[at]])

    async def kept(at: int, wanted: bool) -> bool:
        return await keep(library, [among[at]], wanted,
                          lambda updated, removed: changes(updated, removed,
                                                           redraw_panel=False))

    async def deleted(at: int) -> None:
        await delete(library, [among[at]], changes)

    start = next((place for place, one in enumerate(among, 1) if one["id"] == first["id"]), 1)
    mediaview.open_steps(steps, start, download=downloaded, keep=kept, delete=deleted)


@on_page
async def download(library: Library, rows_on: list[dict[str, Any]]) -> None:
    """One picture as itself, several as one zip."""
    try:
        if len(rows_on) == 1:
            one = rows_on[0]
            data = await offload.io(library.picture_bytes, one["game_id"], one["name"])
            ui.download.content(data, one["download_name"], PNG)
            return
        filename, data = await offload.io(
            library.archive_pictures, [(one["game_id"], one["name"]) for one in rows_on])
        ui.download.content(data, filename, ZIP)
    except Exception as exc:  # noqa: BLE001 - the reason belongs on screen
        ui.notify(t("manager.workbench.pictures_download_failed"), caption=why(exc),
                  type="negative")


@on_page
async def keep(library: Library, rows_on: list[dict[str, Any]], wanted: bool,
               changes: Changes) -> bool:
    """Mark the pictures kept, or not. True where every one changed."""
    updated: list[dict[str, Any]] = []
    reason = ""
    for one in rows_on:
        try:
            await offload.io(library.keep_picture, one["game_id"], one["name"], wanted)
        except Exception as exc:  # noqa: BLE001 - the reason belongs on screen
            reason = why(exc)
            break
        one["kept"] = KEPT if wanted else states.BLANK
        updated.append(one)
    if reason:
        ui.notify(t("manager.workbench.picture_keep_failed"), caption=reason,
                  type="negative")
    await changes(updated, [])
    return len(updated) == len(rows_on)


def _named(rows_on: list[dict[str, Any]]) -> list[str]:
    names = [game_tables.JOIN.join((one["game"], one["taken_text"])) for one in rows_on]
    if len(names) <= NAMED_AT_MOST:
        return names
    return names[:NAMED_AT_MOST] + [t("said.and_more", count=len(names) - NAMED_AT_MOST)]


@on_page
async def delete(library: Library, rows_on: list[dict[str, Any]],
                 changes: Changes) -> None:
    if not rows_on:
        return
    if not await confirm.ask(t("manager.pictures.delete_question", count=len(rows_on)),
                             detail=t("manager.pictures.delete_detail"),
                             lines=_named(rows_on), confirm=t("word.delete"),
                             icon=verbs.DELETE):
        return
    try:
        done = await offload.io(library.remove_pictures,
                                [(one["game_id"], one["name"]) for one in rows_on])
    except Exception as exc:  # noqa: BLE001 - the reason belongs on screen
        ui.notify(t("said.delete_failed"), caption=why(exc), type="negative")
        return
    failed = {row_id(str(one.get("game_id")), str(one.get("name")))
              for one in done.get("failed") or []}
    gone = [one["id"] for one in rows_on if one["id"] not in failed]
    if failed:
        ui.notify(t("said.delete_failed"),
                  caption="\n".join(str(one.get("reason") or "")
                                    for one in done.get("failed") or []), type="negative")
    if gone:
        ui.notify(t("manager.pictures.deleted", count=len(gone)), type="positive")
    await changes([], gone)


def read_row(library: Library, picture_id: str) -> dict[str, Any] | None:
    """One picture's row, read from its game alone. Off the loop."""
    game_id, name = split_id(picture_id)
    found = [shot for shot in library.pictures(game_id) if shot.get("name") == name]
    return rows(found, table_names(library, found))[0] if found else None


def _changes_of(state: dict[str, Any]) -> Changes:
    """What an act changes, looked up when it runs: the grid is not always drawn yet when
    the panel is."""
    async def changes(updated: list[dict[str, Any]], removed: list[str], **how: Any) -> None:
        again = state.get("picture_changes")
        if callable(again):
            await again(updated, removed, **how)

    return changes


def panel_verbs(context: dict[str, Any]) -> list[panel.Verb]:
    return acts(context["library"], [context["picture"]], _changes_of(context["state"]))


async def details(context: dict[str, Any]) -> None:
    row, state = context["picture"], context["state"]
    entries: list[tuple[Any, Any]] = [(t("manager.pictures.taken"), row["taken_text"])]
    if row["table_line"]:
        entries.append((t("word.table"), row["table_line"]))
    entries.append((t("word.size"), row["size_text"]))

    def view() -> None:
        opener = state.get("open_picture")
        if callable(opener):
            opener(row)
        else:
            _look(context["library"], lambda: [row], row, _changes_of(state))

    with ui.column().classes("gap-2 manager-form w-full min-w-0"):
        ui.image(art.picture(row["game_id"], row["name"], version=row["version"],
                             size=art.PANEL)).classes("manager-picture-large").on(
            "click", view)
        panel.facts(ui, entries)
        panel.link(t("manager.pictures.open_game"), to=game_address(row))()
