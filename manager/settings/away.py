"""The line over every page for library folders VPinFE cannot read.

The disk is asked again on every poll and nothing is kept, so a share that comes back
clears the line without anybody pressing anything. One line per cause: a second folder
away for the same reason joins the line rather than adding another.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable
from typing import Any

from nicegui import run, ui

from common.config import path_state
from common.devices import browser_opener, install_identity
from common.i18n import t
from manager.kit import acting, offload, panel, verbs
from manager.kit.data import Library
from manager.kit.on_page import on_page

logger = logging.getLogger("vpinfe.manager.settings.away")

POLL_S = 15.0
PRIVACY_PANE = "x-apple.systempreferences:com.apple.preference.security?Privacy_FilesAndFolders"

NOT_CONNECTED = "not_connected"
NOT_ANSWERING = "not_answering"
NOT_FOUND = "not_found"
NO_PERMISSION = "no_permission"
# The order the lines are drawn in.
CAUSES = (NOT_CONNECTED, NOT_ANSWERING, NOT_FOUND, NO_PERMISSION)

_CAUSE_OF = {path_state.NOT_CONNECTED: NOT_CONNECTED,
             path_state.NOT_ANSWERING: NOT_ANSWERING,
             path_state.MISSING: NOT_FOUND,
             path_state.WRONG_KIND: NOT_FOUND,
             path_state.NO_PERMISSION: NO_PERMISSION}


def grouped(found: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """The locations that cannot be read, under why. A cause nothing is away for is absent."""
    out: dict[str, list[dict[str, Any]]] = {}
    for row in found.get("locations") or []:
        cause = _CAUSE_OF.get(str(row.get("state") or ""))
        if cause and not row.get("reachable"):
            out.setdefault(cause, []).append(row)
    return {cause: out[cause] for cause in CAUSES if cause in out}


def read(client: Any) -> dict[str, list[dict[str, Any]]]:
    """The folders away now, blocking. Empty where the question cannot be put, so a page
    is never held back by it."""
    try:
        return grouped(client.locations())
    except Exception:  # noqa: BLE001 - no answer, no line
        logger.debug("Could not read the library folders", exc_info=True)
        return {}


def said(cause: str, rows: list[dict[str, Any]], *, on_this_mac: bool, here: bool,
         device: str) -> str:
    """The line for one cause. A single folder is named by its path; several are counted."""
    if len(rows) > 1:
        if cause != NO_PERMISSION:
            return t(f"manager.away.many.{cause}", count=len(rows))
        which = "here" if on_this_mac and here else "remote" if on_this_mac else "other"
        return t(f"manager.away.many.no_permission_{which}", count=len(rows), device=device)
    path = str(rows[0].get("path") or "")
    if cause != NO_PERMISSION:
        return t(f"manager.away.{cause}", path=path)
    if on_this_mac and here:
        return t("manager.away.no_permission_here", path=path)
    if on_this_mac:
        return t("manager.away.no_permission_remote", path=path, device=device)
    return t("manager.away.no_permission_other", path=path)


def _paths(found: dict[str, list[dict[str, Any]]]) -> set[str]:
    return {str(row.get("path") or "") for rows in found.values() for row in rows}


def device_name() -> str:
    from common.config.paths import get_ini_config

    return install_identity.display_name(get_ini_config())


def open_privacy() -> None:
    if not browser_opener.open_link(PRIVACY_PANE):
        ui.notify(t("said.action_failed"), type="warning")


class Bar:
    """One per Manager page. `place` is called where the header draws it; `refresh` asks the
    disk again and redraws when the answer moved."""

    def __init__(self, library: Library, state: dict[str, Any],
                 answer: dict[str, list[dict[str, Any]]],
                 redraw: Callable[[], None] | None = None) -> None:
        self.library = library
        self.state = state
        self.redraw = redraw
        self.answer = answer
        state["away"] = bool(answer)
        self._slot: ui.element | None = None
        self._trying = False

    def place(self) -> None:
        self._slot = ui.column().classes("w-full gap-0")
        self._draw()

    @on_page
    async def refresh(self) -> None:
        if self._trying:
            return
        try:
            found = await offload.io(self.library.locations)
        except Exception:  # noqa: BLE001 - a Manager that cannot ask draws no line
            logger.debug("Could not read the library folders", exc_info=True)
            return
        grouped_now = grouped(found)
        if grouped_now == self.answer:
            return
        changed = set(grouped_now) != set(self.answer)
        came_back = _paths(self.answer) - _paths(grouped_now)
        self.answer = grouped_now
        self.state["away"] = bool(grouped_now)
        if came_back:
            await run.io_bound(self.library.refresh_after_import)
        self._draw()
        if (changed or came_back) and self.redraw is not None:
            self.redraw()

    def _draw(self) -> None:
        slot = self._slot
        if slot is None or slot.is_deleted:
            return
        slot.clear()
        if self._trying:
            with slot, ui.element("div").classes("manager-attention w-full mb-2"):
                ui.spinner(size="16px").classes("shrink-0")
                ui.label(t("manager.away.loading")).classes("manager-attention-line grow")
            return
        on_this_mac = sys.platform == "darwin"
        here = acting.browser_is_here()
        device = device_name()
        for cause, rows in self.answer.items():
            line = said(cause, rows, on_this_mac=on_this_mac, here=here, device=device)
            with slot, ui.element("div").classes("manager-attention w-full mb-2"):
                ui.icon("error_outline").classes("manager-attention-icon")
                ui.label(line).classes("manager-attention-line grow min-w-0 break-words "
                                       "cursor-pointer underline") \
                    .on("click", self.open_folders)
                if cause != NO_PERMISSION:
                    panel.action(t("manager.page.try_again"), self.try_again,
                                 icon=verbs.REFRESH, hint=panel.NO_HINT)()
                elif on_this_mac and here:
                    panel.action(t("manager.away.open_privacy"), open_privacy,
                                 icon=verbs.GO, hint=panel.NO_HINT)()
                elif not on_this_mac:
                    panel.action(t("manager.page.try_again"), self.try_again,
                                 icon=verbs.REFRESH, hint=panel.NO_HINT)()

    @on_page
    async def open_folders(self) -> None:
        from manager.overview import needs
        from manager.settings import folders

        await self.state["open_on"](needs.Opens(
            "settings", keys={"settings_page": folders.KEY}))

    @on_page
    async def try_again(self) -> None:
        self._trying = True
        self._draw()
        try:
            await offload.io(self.library.retry_locations)
        except Exception:  # noqa: BLE001 - the line comes back and says what is still away
            logger.exception("Could not ask the library folders again")
        self._trying = False
        try:
            found = await offload.io(self.library.locations)
        except Exception:  # noqa: BLE001 - keep what was said, minus the spinner
            logger.debug("Could not read the library folders", exc_info=True)
            self._draw()
            return
        self.answer = grouped(found)
        self.state["away"] = bool(self.answer)
        self._draw()
        if self.redraw is not None:
            self.redraw()
