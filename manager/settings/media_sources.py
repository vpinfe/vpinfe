"""The Sources section at the head of Settings > Library > Media: where media comes from, in
the order it is asked, with one switch each.

A drag, or Move Up and Move Down, writes `source_order`; a switch writes `hidden_sources`,
which lists the sources that are off. A source that core does not fetch from has a switch
and no place in the order, so it is listed under those that have one.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from functools import partial
from typing import Any

from nicegui import ui

from common.failures import why
from common.games.asset_registry import ASSET_SPECS
from common.i18n import t
from common.media.media_specs import media_label_map
from common.online import sources as source_registry
from manager.extensions import ext_page
from manager.kit import arrange, offload, panel, verbs
from manager.kit.data import Library
from manager.kit.on_page import on_page

MOVED = "hub_media_sources_moved"
KEY = "media_sources_block"
ORDER_KEY = "source_order"
HIDDEN_KEY = "hidden_sources"
# The extension list, where a source the person has not installed is found.
EXTENSION_LIST = "/manager?view=extensions"


def _listed(value: Any) -> list[str]:
    if isinstance(value, str):
        value = value.split(",")
    return [str(one).strip() for one in value or [] if str(one).strip()]


def kinds_line(kinds: list[str]) -> str:
    """The kinds a source serves, by the names the Kinds block uses."""
    named = {**{spec.kind: spec.label for spec in ASSET_SPECS}, **media_label_map()}
    return ", ".join(named.get(one, one) for one in kinds)


class Sources:
    """The list as the page drew it, and what the person can do to it.

    `redraw` draws the rows again: after a move, and after a refused write to put the
    control back."""

    def __init__(self, library: Library, found: list[dict[str, Any]],
                 policy: dict[str, Any], redraw: Callable[[], None] | None = None) -> None:
        self.library = library
        self.found = [one for one in found if not one.get("always_on")]
        self.redraw: Callable[[], None] = redraw or (lambda: None)
        self.off = {one.lower() for one in _listed(policy.get(HIDDEN_KEY))}
        self.order = _listed(policy.get(ORDER_KEY))
        self._turn = asyncio.Lock()

    @property
    def ordered(self) -> list[dict[str, Any]]:
        """The sources core fetches from, in the order they are asked."""
        return [one for one in self.found if one.get("catalog")]

    @property
    def others(self) -> list[dict[str, Any]]:
        return [one for one in self.found if not one.get("catalog")]

    def is_on(self, source_id: str) -> bool:
        return source_id.lower() not in self.off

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

    async def flip(self, source_id: str, wanted_on: bool) -> None:
        async with self._turn:
            off = set(self.off)
            if wanted_on:
                off.discard(source_id.lower())
            else:
                off.add(source_id.lower())
            saved = await self._write({HIDDEN_KEY: sorted(off)})
            if saved:
                self.off = off
        if not saved:
            self.redraw()


async def moved(state: dict[str, Any], event: Any) -> None:
    """A drop in the list, for the block the page drew last."""
    block = state.get(KEY)
    if block is not None:
        await block.moved(event.args)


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
    return [(panel.HEADING, t("manager.settings.heading_sources")),
            panel.lede(t("manager.settings.sources_intro")), (panel.FULL, rows),
            (panel.FULL, _more)]


def draw(block: Sources) -> None:
    with ui.column().classes("gap-0 w-full manager-plain-rows"):
        with ui.column().classes("gap-0 w-full").props(f'data-arrange="{MOVED}"'):
            for at, one in enumerate(block.ordered):
                _row(block, one, at, len(block.ordered))
        for one in block.others:
            _row(block, one, -1, 0)
    ui.run_javascript(arrange.SCRIPT)


def _more() -> None:
    with ui.row().classes("items-center pt-1"):
        panel.link_action(t("manager.settings.sources_more"), to=EXTENSION_LIST,
                          icon=verbs.GO)()


def _row(block: Sources, one: dict[str, Any], at: int, of: int) -> None:
    status = str(one.get("status") or source_registry.READY)
    waiting = status == source_registry.NEEDS_SETUP
    with ui.row().classes("items-center gap-2 w-full no-wrap manager-member-row"):
        if at >= 0:
            ui.icon(verbs.DRAG).classes("manager-drag-handle") \
                .props("tabindex=0 role=button").tooltip(t("manager.workbench.drag_hint"))
        with ui.column().classes("gap-0 grow min-w-0"):
            with ui.row().classes("items-center gap-2 no-wrap"):
                ui.label(str(one["name"])).classes("manager-fact-value truncate min-w-0")
                _chip(status, str(one.get("notice") or ""))
            line = kinds_line(list(one.get("kinds") or []))
            if line:
                ui.label(line).classes("manager-member-table truncate").tooltip(line)
        with _slot("set-up"):
            if one.get("extension"):
                panel.link_action(t("manager.settings.sources_set_up"),
                                  to=ext_page.address(str(one["extension"])), icon=verbs.GO)()
        with _slot("menu"):
            if at >= 0:
                _moves(block, str(one["id"]), at, of)
        with _slot("switch"):
            if not waiting:
                panel.switch(block.is_on(str(one["id"])), _flipper(block, str(one["id"])),
                             hint=t("manager.settings.sources_use", name=str(one["name"])))()


def _slot(name: str) -> ui.element:
    return ui.element("div").classes(f"manager-source-slot manager-source-slot--{name}")


def _chip(status: str, notice: str) -> None:
    if status == source_registry.NEEDS_SETUP:
        panel.state(t("manager.settings.sources_needs_setup"), "warn", hint=notice)()
    elif status == source_registry.UNREACHABLE:
        panel.state(t("manager.settings.sources_cant_reach"), "bad", hint=notice)()


def _flipper(block: Sources, source_id: str) -> Callable[[Any], Any]:
    return lambda event: block.flip(source_id, bool(event.value))


def _moves(block: Sources, source_id: str, at: int, of: int) -> None:
    """Move Up and Move Down, because a drag needs a way to do the same without a pointer."""
    _button, menu = panel.menu_button(verbs.MORE, t("manager.theme_sources.move"))
    with menu:
        panel.verb_entries([
            panel.Verb(t("manager.theme_sources.move_up"),
                       partial(block.step, source_id, -1) if at > 0 else None,
                       hint=t("manager.theme_sources.already_first")),
            panel.Verb(t("manager.theme_sources.move_down"),
                       partial(block.step, source_id, 1) if at < of - 1 else None,
                       hint=t("manager.theme_sources.already_last"))])
