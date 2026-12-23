"""The Sources section at the head of Settings > Library > Media: where media comes from, in
the order it is asked, with one switch each.

A drag, or Move Up and Move Down, writes `source_order`; a switch writes `hidden_sources`,
which lists the sources that are off. A source that core does not fetch from has a switch
and no place in the order, so it is listed under those that have one.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from functools import partial
from typing import Any

from nicegui import run, ui

from common.failures import why
from common.i18n import t
from common.online import sources as source_registry
from manager.extensions import ext_page
from manager.kit import arrange, offload, panel, verbs, views
from manager.kit.data import Library
from manager.kit.on_page import on_page

MOVED = "hub_media_sources_moved"
KEY = "media_sources_block"
ORDER_KEY = "source_order"
HIDDEN_KEY = "hidden_sources"
# The extension list, where a source the person has not installed is found.
EXTENSION_LIST = "/manager?view=extensions"

logger = logging.getLogger(__name__)


def _listed(value: Any) -> list[str]:
    if isinstance(value, str):
        value = value.split(",")
    return [str(one).strip() for one in value or [] if str(one).strip()]


class Sources:
    """The list as the page drew it, and what the person can do to it.

    `redraw` draws the rows again: after a move, after an extension is switched, and after a
    refused write to put the control back."""

    def __init__(self, library: Library, found: list[dict[str, Any]],
                 policy: dict[str, Any], redraw: Callable[[], None] | None = None) -> None:
        self.library = library
        self.redraw: Callable[[], None] = redraw or (lambda: None)
        self._turn = asyncio.Lock()
        self._read(found, policy)

    def _read(self, found: list[dict[str, Any]], policy: dict[str, Any]) -> None:
        self.everything = found
        self.found = [one for one in found if not one.get("always_on")]
        self.off = {one.lower() for one in _listed(policy.get(HIDDEN_KEY))}
        # Off with nothing on the hidden list: its extension is switched off.
        self.stopped = {one["id"].lower() for one in self.found
                        if not one.get("enabled", True)} - self.off
        self.order = _listed(policy.get(ORDER_KEY))

    @property
    def ordered(self) -> list[dict[str, Any]]:
        """The sources core fetches from, in the order they are asked."""
        return [one for one in self.found if one.get("catalog")]

    @property
    def others(self) -> list[dict[str, Any]]:
        return [one for one in self.found if not one.get("catalog")]

    def is_on(self, source_id: str) -> bool:
        return source_id.lower() not in self.off | self.stopped

    def only_source_of(self, source: dict[str, Any]) -> str:
        """The extension this is the one source of, or "". Its switch is the extension's."""
        home = str(source.get("contributor") or "")
        if home and sum(one.get("contributor") == home for one in self.everything) == 1:
            return home
        return ""

    @on_page
    async def _write(self, changes: dict[str, list[str]]) -> bool:
        try:
            await offload.io(self.library.put_library_policy, changes)
        except Exception as exc:  # noqa: BLE001 - the reason belongs on the page
            ui.notify(t("manager.settings.save_failed"), caption=why(exc), type="negative")
            return False
        return True

    async def moved(self, event: Any) -> None:
        """One row put where it was dropped, then the list drawn again."""
        try:
            source, target = int(event["from"]), int(event["to"])
        except (KeyError, TypeError, ValueError):
            return
        async with self._turn:
            shown = list(self.ordered)
            if source == target or not (0 <= source < len(shown) and 0 <= target < len(shown)):
                return
            shown.insert(target, shown.pop(source))
            ids = [one["id"] for one in shown]
            # A source that is saved but not loaded now keeps its place after the shown ones.
            saved = [*ids, *(one for one in self.order if one not in ids)]
            if await self._write({ORDER_KEY: saved}):
                self.order = saved
                self.found = [*shown, *self.others]
        # Drawn again either way: a drop leaves the row where it landed, and a refusal
        # must not leave the list showing an order that was never saved.
        self.redraw()

    async def step(self, source_id: str, by: int) -> None:
        at = [one["id"] for one in self.ordered].index(source_id)
        await self.moved({"from": at, "to": at + by})

    @on_page
    async def flip(self, source_id: str, wanted_on: bool) -> None:
        """With one source, the switch is the extension's. One of several is hidden or
        shown on its own, and turning it on turns its extension on."""
        key = source_id.lower()
        async with self._turn:
            source = next(one for one in self.found if one["id"] == source_id)
            if not wanted_on:
                home = self.only_source_of(source)
                if home:
                    await self._switch_extension(home, False)
                elif await self._write({HIDDEN_KEY: sorted(self.off | {key})}):
                    self.off.add(key)
                else:
                    self.redraw()
                return
            home = str(source.get("contributor") or "")
            off = key in self.stopped
            if key in self.off:
                if not await self._write({HIDDEN_KEY: sorted(self.off - {key})}):
                    self.redraw()
                    return
                self.off.discard(key)
                # A hidden row does not say whether its extension is off as well.
                off = bool(home) and await self._extension_is_off(home)
            if off:
                await self._switch_extension(home, True)

    async def _extension_is_off(self, name: str) -> bool:
        records = await offload.io(self.library.extensions)
        return any(one.get("name") == name and one.get("enabled") is False for one in records)

    async def _switch_extension(self, name: str, on: bool) -> None:
        """Switch it as its panel does, then read the list again and draw it."""
        try:
            records = await offload.io(self.library.extensions)
            record = next((one for one in records if one.get("name") == name), None)
            if record is not None:
                await ext_page.switch(record, on)
            self._read(await offload.io(self.library.media_sources),
                       await offload.io(self.library.library_policy))
        except Exception as exc:  # noqa: BLE001 - the reason belongs on the page
            ui.notify(t("said.on_failed" if on else "said.off_failed"), caption=why(exc),
                      type="negative")
        self.redraw()


async def moved(state: dict[str, Any], event: Any) -> None:
    """A drop in the list, for the block the page drew last."""
    block = state.get(KEY)
    if block is not None:
        await block.moved(event.args)


def _not_installed(library: Library) -> bool:
    try:
        listed = library.extension_list().get("entries") or []
    except Exception:  # noqa: BLE001 - the link is left out, the section still draws
        logger.warning("manager: could not read the Extension List", exc_info=True)
        return False
    return any(one.get("media_source") and not one.get("installed") for one in listed)


async def entries(library: Library, state: dict[str, Any] | None) -> list[tuple[Any, ...]]:
    """The section's rows for the page's list of facts."""
    try:
        found = await offload.io(library.media_sources)
        policy = await offload.io(library.library_policy)
    except Exception as exc:  # noqa: BLE001 - a settings page says why, never 500s
        return [(panel.HEADING, t("manager.settings.heading_sources")),
                panel.intro(t("said.settings_unreadable"), hint=why(exc))]
    block = Sources(library, found, policy)
    if state is not None:
        state[KEY] = block
    rows = panel.region(partial(draw, block))
    block.redraw = rows.refill
    listing: list[tuple[Any, ...]] = [(panel.HEADING, t("manager.settings.heading_sources"))]
    if len(block.found) > 1:
        listing.append(panel.lede(t("manager.settings.sources_intro")))
    listing.append((panel.FULL, rows))
    if await offload.io(_not_installed, library):
        listing.append((panel.FULL, partial(_more, library)))
    return listing


def draw(block: Sources) -> None:
    with ui.column().classes("gap-0 w-full manager-plain-rows"):
        with ui.column().classes("gap-0 w-full").props(f'data-arrange="{MOVED}"'):
            for at, one in enumerate(block.ordered):
                _row(block, one, at, len(block.ordered))
        for one in block.others:
            _row(block, one, -1, 0)
    ui.run_javascript(arrange.SCRIPT)


@on_page
async def _show_available(library: Library) -> None:
    """Open Extensions on the view of what is not installed."""
    key = ext_page.LIST_SCOPE + views.VIEWS_SUFFIX
    try:
        kept = await offload.io(library.preferences_now, key)
        await run.io_bound(library.put_preferences, key,
                           {**kept, "active": ext_page.AVAILABLE_VIEW})
    except Exception:  # noqa: BLE001 - the page still opens, on the view it had
        logger.warning("manager: could not choose the Extensions view", exc_info=True)
    ui.navigate.to(EXTENSION_LIST)


def _more(library: Library) -> None:
    with ui.row().classes("items-center pt-1"):
        panel.action(t("manager.settings.sources_more"), partial(_show_available, library),
                     icon=verbs.GO, hint=panel.NO_HINT)()


# A press on a control inside the row is the control's, not the row's.
_OPENS = ("(e) => { if (!e.target.closest('button, a, input, .q-toggle, "
          ".manager-drag-handle, .q-menu')) emit(); }")


def _row(block: Sources, one: dict[str, Any], at: int, of: int) -> None:
    status = str(one.get("status") or source_registry.READY)
    waiting = status in (*source_registry.WAITING, source_registry.NO_FOLDERS)
    home = str(one.get("contributor") or one.get("extension") or "")
    name = str(one["name"])
    row = ui.row().classes("items-center gap-2 w-full no-wrap manager-member-row"
                           " manager-media-source")
    if home:
        row.classes("manager-source-row--opens").props("data-opens tabindex=0 role=link")
        to = ext_page.address(home)
        row.on("click", lambda _e=None: ui.navigate.to(to), js_handler=_OPENS)
        row.on("keydown.enter", lambda _e=None: ui.navigate.to(to),
               js_handler="(e) => { if (e.target === e.currentTarget) emit(); }")
    with row:
        if at >= 0 and of > 1:
            ui.icon(verbs.DRAG).classes("manager-drag-handle") \
                .props("tabindex=0 role=button").tooltip(t("manager.workbench.drag_hint"))
        elif at < 0 and len(block.ordered) > 1:
            ui.element("div").classes("manager-drag-gutter")
        with ui.row().classes("items-center justify-between gap-x-2 gap-y-1 grow min-w-0"):
            ui.label(name).classes("manager-fact-value truncate min-w-0")
            _chip(status, str(one.get("notice") or ""))
            if status == source_registry.NEEDS_KEY and home:
                to_key = ext_page.settings_address(home)
                panel.action(t("manager.settings.sources_enter_key"),
                             lambda: ui.navigate.to(to_key), icon=verbs.GO,
                             hint=panel.NO_HINT)()
        with _slot("menu"):
            entries = menu_entries(block, str(one["id"]), home, at, of)
            if entries:
                _button, menu = panel.menu_button(
                    verbs.MORE, t("manager.settings.sources_menu", name=name))
                with menu:
                    panel.verb_entries(entries, menu.close)
        with _slot("switch"):
            if not waiting:
                panel.switch(block.is_on(str(one["id"])), _flipper(block, str(one["id"])),
                             hint=t("manager.settings.sources_use", name=name))()


def _slot(name: str) -> ui.element:
    return ui.element("div").classes(f"manager-source-slot manager-source-slot--{name}")


def _chip(status: str, notice: str) -> None:
    if status == source_registry.NEEDS_SETUP:
        panel.state(t("manager.settings.sources_needs_setup"), "warn", hint=notice)()
    elif status == source_registry.NEEDS_KEY:
        panel.state(t("manager.settings.sources_needs_key"), "warn", hint=notice)()
    elif status == source_registry.UNREACHABLE:
        panel.state(t("manager.settings.sources_cant_reach"), "bad", hint=notice)()
    elif status == source_registry.NO_FOLDERS:
        panel.state(t("manager.settings.sources_no_folders"), "off", hint=notice)()
    elif status == source_registry.FOLDER_NOT_FOUND:
        panel.state(t("manager.settings.sources_folder_missing"), "warn", hint=notice)()


def _flipper(block: Sources, source_id: str) -> Callable[[Any], Any]:
    return lambda event: block.flip(source_id, bool(event.value))


def menu_entries(block: Sources, source_id: str, home: str, at: int,
                 of: int) -> list[panel.Verb]:
    """What a row's menu offers. A move that can't happen is left out."""
    entries: list[panel.Verb] = []
    if home:
        entries.append(panel.Verb(t("manager.settings.sources_open"),
                                  to=ext_page.address(home), group="open"))
    if at > 0:
        entries.append(panel.Verb(t("manager.theme_sources.move_up"),
                                  partial(block.step, source_id, -1), group="move"))
    if 0 <= at < of - 1:
        entries.append(panel.Verb(t("manager.theme_sources.move_down"),
                                  partial(block.step, source_id, 1), group="move"))
    return entries
