"""What this install has run, and how each went.

Answers *what did this install just do, and how did it go*, from the job registry rather
than a log file. It is a grid, so it takes the grid's sorting and filters; the bar above
it narrows by job, by outcome and by a find. A row opens the job's panel.

The list is read again every EVERY_SECONDS.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from nicegui import ui

from common.failures import why
from common.i18n import t
from manager.kit import busy, dropdown, grid, offload, panel
from manager.kit.data import Library
from manager.kit.on_page import on_page
from manager.system import jobs_list

EVERY_SECONDS = 2.0


def build(library: Library, state: dict[str, Any], on_select: Callable[[Any], Any],
          redraw: Callable[[], None]) -> None:
    """The control bar, and the grid under it."""
    held: dict[str, Any] = {
        "outcome": state.get("jobs_outcome", ""),
        "kind": state.get("jobs_kind", ""),
        "find": state.get("jobs_find", ""),
        "found": [],
        "kinds": None,
        # What the box holds now: the grid, or the words standing in for it.
        "table": None,
        "rows": [],
        "error": "",
    }

    with ui.column().classes("w-full grow min-h-0 gap-2"):
        bar = ui.row().classes("items-center gap-2 w-full px-3 pt-2 manager-filter-row")
        # The grid's own container: a flex column, so the grid takes the height left.
        box = ui.element("div").classes("w-full grow min-h-0 flex flex-col")

    with bar:
        kind_box = ui.element("div")
        dropdown.Select({"": t("manager.jobs.all_outcomes"),
                         **{one: t(f"manager.jobs.outcome.{one}")
                            for one in jobs_list.OUTCOMES}},
                        value=held["outcome"], look=dropdown.OUTLINED).classes("w-40") \
            .on_value_change(lambda e: narrow("outcome", e.value or ""))
        ui.input(placeholder=t("manager.jobs.find"), value=held["find"]) \
            .props("dense outlined clearable").classes("grow min-w-0") \
            .on_value_change(lambda e: narrow("find", e.value or ""))

    def draw_kinds() -> None:
        """The job select, offering the kinds the list holds now."""
        kinds = jobs_list.kinds_present(held["found"])
        if held["kinds"] == kinds:
            return
        held["kinds"] = kinds
        if held["kind"] not in kinds:
            held["kind"] = state["jobs_kind"] = ""
        kind_box.clear()
        with kind_box:
            dropdown.Select({"": t("manager.jobs.all_kinds"), **kinds},
                            value=held["kind"], look=dropdown.OUTLINED).classes("w-56") \
                .on_value_change(lambda e: narrow("kind", e.value or ""))

    def show() -> None:
        shown = jobs_list.rows(held["found"], time.time(), held["outcome"], held["kind"],
                               held["find"])
        _draw(box, held, shown, bool(held["found"]), on_select)

    @on_page
    async def load() -> None:
        try:
            held["found"] = await offload.io(library.jobs, jobs_list.LIMIT)
        except Exception as exc:  # noqa: BLE001 - this page says why, never 500s
            held["error"] = why(exc)
        else:
            held["error"] = ""
        draw_kinds()
        show()

    def narrow(field: str, value: str) -> None:
        held[field] = state[f"jobs_{field}"] = value
        show()

    busy.fill(box, load)
    ui.timer(EVERY_SECONDS, load)


def _draw(box: Any, held: dict[str, Any], shown: list[dict[str, Any]], any_ran: bool,
          on_select: Callable[[Any], Any]) -> None:
    """The grid, or the words that stand in for it. What is up is left alone when nothing
    about it changed: drawing it again would blink the page every tick."""
    if held["error"] or not shown:
        said = ("error", held["error"]) if held["error"] else (
            "none", t("manager.jobs.nothing_matches") if any_ran
            else t("manager.jobs.nothing_ran_yet"))
        if held["table"] == said:
            return
        held["table"] = said
        held["rows"] = []
        box.clear()
        with box:
            panel.facts(ui, [panel.intro(t("manager.jobs.read_failed"),
                                         hint=held["error"])] if held["error"]
                        else [panel.intro(said[1])])
        return
    table = held["table"]
    if table is None or isinstance(table, tuple):
        box.clear()
        held["rows"] = shown
        with box:
            menu = ui.context_menu()

            async def on_header_context(col_id: str | None) -> None:
                await grid.header_menu(menu, table, jobs_list.COLUMNS, col_id)

            table = grid.build(jobs_list.COLUMNS, shown, jobs_list.SCOPE,
                               on_context=lambda _row: menu.clear(),
                               on_header_context=on_header_context)
        held["table"] = table
        grid.on_row_focus(jobs_list.SCOPE, lambda event: on_select(
            next((one for one in held["rows"] if one["id"] == grid.focused_row(event)),
                 None)))
        return
    if held["rows"] != shown:
        held["rows"] = shown
        table.run_grid_method("setGridOption", "rowData", shown)
