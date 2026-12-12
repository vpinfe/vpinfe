"""A game's Pictures section: every screen as a player took them during play, to look at,
download, keep and delete."""

from __future__ import annotations

import html
import logging
from collections.abc import Callable
from typing import Any

from nicegui import ui

from common.failures import why
from common.i18n import t
from manager.kit import art, game_tables, offload, panel, undo, verbs, when
from manager.kit.on_page import on_page
from manager.library import mediaview

logger = logging.getLogger("vpinfe.manager.library.pictures")

ZIP = "application/zip"
PNG = "image/png"


async def read(context: dict[str, Any]) -> dict[str, Any]:
    """`pictures` for the panel's subject, or the `reason` they could not be read."""
    try:
        return {"pictures": await offload.io(context["library"].pictures,
                                             context["game_id"], context["lens"])}
    except Exception as exc:  # noqa: BLE001 - the reason belongs on the page
        logger.warning("manager: could not list the pictures of %s: %s",
                       context["game_id"], exc)
        return {"reason": why(exc)}


def count(context: dict[str, Any]) -> int:
    return len((context.get("pictures") or {}).get("pictures") or [])


def table_names(context: dict[str, Any], shots: list[dict[str, Any]]) -> dict[str, str]:
    """Each table's name by its id, where the pictures come from more than one."""
    ids = {str(shot.get("table_id") or "") for shot in shots}
    if len(ids) < 2:
        return {}
    tables = context["tables"]
    return {str(table.get("id")): game_tables.name_among(table, tables)
            for table in tables if str(table.get("id") or "") in ids}


async def section(context: dict[str, Any]) -> None:
    """The section's content: Download All over a grid, or what to do to have some."""
    found = context.get("pictures") or {}
    with ui.column().classes("gap-2 w-full manager-form px-3"):
        if "reason" in found:
            panel.line(t("manager.workbench.pictures_unreadable"),
                       hint=str(found["reason"]))
            return
        shots = list(found.get("pictures") or [])
        if not shots:
            ui.label(t("manager.workbench.no_pictures")).classes("manager-help")
            return
        with ui.element("div").classes("manager-slot-actions"):
            panel.action(t("manager.workbench.pictures_download_all"),
                         lambda: _download_all(context, shots), icon=verbs.DOWNLOADS,
                         hint=panel.NO_HINT)()
        _grid(context, shots, table_names(context, shots))


def _grid(context: dict[str, Any], shots: list[dict[str, Any]],
          names: dict[str, str]) -> None:
    marks: dict[str, Callable[[bool], None]] = {}
    with ui.element("div").classes("manager-mediatile-grid"):
        for shot in shots:
            marks[str(shot["name"])] = _tile(
                context, shots, shot, names.get(str(shot.get("table_id") or ""), ""), marks)


def _tile(context: dict[str, Any], shots: list[dict[str, Any]], shot: dict[str, Any],
          table: str, marks: dict[str, Callable[[bool], None]]) -> Callable[[bool], None]:
    """One picture, and the function that shows its mark as kept or not."""
    taken = str(shot.get("taken") or "")
    width, height = int(shot.get("width") or 0), int(shot.get("height") or 0)
    src = art.picture(context["game_id"], str(shot["name"]),
                      version=str(shot.get("version") or ""), size=art.CELL)
    tile = ui.element("div").classes(
        "manager-mediatile manager-mediatile--present cursor-pointer")
    tile.on("click", lambda: _look(context, shots, shot, marks))
    with tile:
        art_box = ui.element("div").classes("manager-mediatile-art")
        if width and height:
            art_box.style(f"aspect-ratio:{width}/{height}")
        with art_box:
            ui.html(f'<img src="{html.escape(src)}" loading="lazy"'
                    f' alt="{html.escape(when.local(taken))}">') \
                .classes("manager-mediatile-media")
            lock = ui.icon(verbs.LOCK).classes("manager-mediatile-kept") \
                .tooltip(t("manager.workbench.picture_kept"))
            with ui.element("div").classes("manager-mediatile-more") \
                    .on("click.stop", lambda: None) \
                    .on("keydown.enter.stop", lambda: None):
                _button, menu = panel.menu_button(
                    verbs.MORE, t("manager.workbench.picture_options"))
        ui.label(when.ago(taken)).classes("manager-mediatile-cap")
        if table:
            ui.label(table).classes("manager-mediatile-cap")
    tile.tooltip(game_tables.JOIN.join(part for part in (when.local(taken), table) if part))

    with menu:
        panel.menu_entry(t("manager.mediaview.open"), lambda: _look(context, shots, shot, marks),
                         slot=False)
        panel.menu_entry(t("manager.mediaview.download"), lambda: _download(context, shot),
                         slot=False)
        keep = panel.menu_entry(t("manager.mediaview.keep"),
                                lambda: _keep(context, shot, True, marks), slot=False)
        unkeep = panel.menu_entry(t("manager.mediaview.unkeep"),
                                  lambda: _keep(context, shot, False, marks), slot=False)
        ui.separator()
        panel.menu_entry(t("word.delete"), lambda: _delete(context, shot), slot=False,
                         classes="manager-menu-danger")

    def show(kept: bool) -> None:
        lock.set_visibility(kept)
        keep.set_visibility(not kept)
        unkeep.set_visibility(kept)

    show(bool(shot.get("kept")))
    return show


def _look(context: dict[str, Any], shots: list[dict[str, Any]], shot: dict[str, Any],
          marks: dict[str, Callable[[bool], None]]) -> None:
    """The viewer, on `shot` and stepping through the rest of the section."""
    steps = [mediaview.Step(art.picture(context["game_id"], str(one["name"]),
                                        version=str(one.get("version") or "")),
                            when.local(str(one.get("taken") or "")),
                            bool(one.get("kept"))) for one in shots]

    async def download(at: int) -> None:
        await _download(context, shots[at])

    async def keep(at: int, wanted: bool) -> bool:
        return await _keep(context, shots[at], wanted, marks)

    async def delete(at: int) -> None:
        await _delete(context, shots[at])

    mediaview.open_steps(steps, shots.index(shot) + 1, download=download, keep=keep,
                         delete=delete)


@on_page
async def _download(context: dict[str, Any], shot: dict[str, Any]) -> None:
    name = str(shot["name"])
    try:
        data = await offload.io(context["library"].picture_bytes, context["game_id"], name)
    except Exception as exc:  # noqa: BLE001 - the reason belongs on screen
        ui.notify(t("manager.workbench.pictures_download_failed"), caption=why(exc),
                  type="negative")
        return
    ui.download.content(data, str(shot.get("download_name") or name), PNG)


@on_page
async def _download_all(context: dict[str, Any], shots: list[dict[str, Any]]) -> None:
    try:
        filename, data = await offload.io(
            context["library"].archive_pictures,
            [(context["game_id"], str(shot["name"])) for shot in shots])
    except Exception as exc:  # noqa: BLE001 - the reason belongs on screen
        ui.notify(t("manager.workbench.pictures_download_failed"), caption=why(exc),
                  type="negative")
        return
    ui.download.content(data, filename, ZIP)


@on_page
async def _keep(context: dict[str, Any], shot: dict[str, Any], wanted: bool,
                marks: dict[str, Callable[[bool], None]]) -> bool:
    """Mark the picture kept, or not. The mark is changed in place: the page is not redrawn,
    so a viewer that is open stays open."""
    try:
        await offload.io(context["library"].keep_picture, context["game_id"],
                         str(shot["name"]), wanted)
    except Exception as exc:  # noqa: BLE001 - the reason belongs on screen
        ui.notify(t("manager.workbench.picture_keep_failed"), caption=why(exc),
                  type="negative")
        return False
    shot["kept"] = wanted
    marks[str(shot["name"])](wanted)
    return True


@on_page
async def _delete(context: dict[str, Any], shot: dict[str, Any]) -> None:
    library, game_id, name = context["library"], context["game_id"], str(shot["name"])
    try:
        held = await offload.io(library.remove_picture, game_id, name)
    except Exception as exc:  # noqa: BLE001 - the reason belongs on screen
        ui.notify(t("said.delete_failed"), caption=why(exc), type="negative")
        return
    kept = bool(shot.get("kept"))
    await context["rebuild"]()
    state = context["state"]
    view = state.get("view")

    async def put_back() -> None:
        await offload.io(library.put_picture, game_id, name, held, kept)
        redraw = state.get("panel_rebuild")
        if state.get("game") == game_id and state.get("view") == view and callable(redraw):
            await redraw()

    undo.offer(t("manager.workbench.picture_deleted"), put_back)
