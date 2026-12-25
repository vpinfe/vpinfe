"""The Bezel Opening row on Settings > Hardware > Displays: the part of the Score View
screen a bezel shows, set by moving a frame on the real screen.

The value is `x, y, width, height` in the units the screen's size is listed in, or empty for
none. The frame is drawn by the device (`frontend.opening_card`) and again here as a
picture of the screen; either one moves the other. Setting up works only on the device that
serves this Manager, so the row is left out of any other install's settings.
"""
from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any

from nicegui import run, ui

from common.config import config_schema
from common.devices import device_client
from common.failures import why
from common.i18n import t
from common.values import fit_rect
from manager.kit import panel, undo, verbs
from manager.kit.on_page import on_page
from manager.library.backglass_view import BOX_JS, GRIPS
from manager.settings import displays, screens, window_rect
from manager.settings.screens import Screen

SECTION = "windows.scoreview"
KEY = "opening"
# Well under `frontend.opening_card.HOLD`, which closes a frame nobody has asked about.
POLL_S = 0.5
# A change made here is not overwritten by the device's older answer for this long.
SETTLE_S = 1.0
# Where the frame starts when none is stored, as fractions of the screen.
START = (0.1, 0.25, 0.8, 0.5)
PARTS = ("x", "y", "width", "height")


def parse(value: Any) -> list[int] | None:
    """The stored value as four numbers, or None for none or for anything that is not four."""
    parts = window_rect.split(value)
    if window_rect.problem(parts) or any(one is None for one in parts):
        return None
    return [int(one) for one in parts if one is not None]


def said(value: Any) -> str:
    rect = parse(value)
    if rect is None:
        return t("word.none")
    return t("manager.bezel.readout", x=rect[0], y=rect[1], width=rect[2], height=rect[3])


def shown(section: str, options: Sequence[dict], values: Mapping[str, Any], *,
          here: bool) -> list[dict]:
    """A section's options without the Bezel Opening where there is nothing to set it on: no
    Score View screen is chosen, or the settings are another install's."""
    if section != SECTION:
        return list(options)
    chosen = displays.number_of((values.get(SECTION) or {}).get("screen_id"))
    if here and chosen is not None:
        return list(options)
    return [one for one in options if one.get("key") != KEY]


def editor(option: dict, value: Any, save: Callable[[Any], Any], *,
           section: Mapping[str, Any] | None = None, writable: bool = True,
           suggestions: Mapping[str, Any] | None = None, **_: Any) -> Callable[[], None]:
    here = screens.numbered((suggestions or {}).get(config_schema.SUGGEST_SCREENS) or [], [])
    number = displays.number_of((section or {}).get("screen_id"))
    screen = next((one for one in here if one.number == number), None)
    return _Row(value, save, screen, writable).draw


def _labelled(label: str) -> Callable[[Any], Any]:
    def name(control: Any) -> Any:
        return control.props(f'aria-label="{label}"')

    return name


class _Row:
    """One row, in two states: the reading with its buttons, or the frame being set."""

    def __init__(self, value: Any, save: Callable[[Any], Any], screen: Screen | None,
                 writable: bool) -> None:
        self.stored = str(value or "")
        self.save = save
        self.screen = screen
        self.writable = writable
        self.rect: list[int] = []
        self.active = False
        self.busy = False
        self.starting = False
        self.sending = asyncio.Lock()
        self.settled = 0.0
        self.row: ui.row
        self.setup: ui.column
        self.fields: ui.row
        self.frame: ui.element

    def draw(self) -> None:
        with ui.column().classes("gap-2 items-start w-full"):
            self.row = ui.row().classes("items-center gap-x-3 gap-y-1")
            self.setup = ui.column().classes("gap-2 items-start w-full")
        self._idle()

    def _idle(self) -> None:
        if self.row.is_deleted:
            return
        self.active = False
        self.setup.clear()
        self.row.clear()
        has = parse(self.stored) is not None
        usable = self.writable and self.screen is not None
        with self.row:
            ui.label(said(self.stored)).classes("manager-fact-value")
            panel.action(t("word.change") if has else t("manager.bezel.set_up"), self._begin,
                         icon=verbs.EDIT, enabled=usable,
                         hint=panel.NO_HINT if usable else t("manager.screens.not_connected"))()
            if has:
                panel.action(t("word.remove"), self._remove, icon=verbs.REMOVE,
                             enabled=self.writable, hint=panel.NO_HINT)()

    @on_page
    async def _begin(self) -> None:
        screen = self.screen
        if screen is None or self.starting or self.active:
            return
        self.starting = True
        try:
            await self._start(screen)
        finally:
            self.starting = False

    @on_page
    async def _start(self, screen: Screen) -> None:
        start = parse(self.stored) or [round(screen.width * START[0]),
                                       round(screen.height * START[1]),
                                       round(screen.width * START[2]),
                                       round(screen.height * START[3])]
        self.rect = fit_rect(start, screen.width, screen.height)
        device = device_client.local()
        try:
            await run.io_bound(device.show_opening_frame, screen, self.rect)
            up = bool(((await run.io_bound(device.opening_frame)) or {}).get("up"))
        except Exception as exc:  # noqa: BLE001 - the reason belongs on the page
            ui.notify(t("manager.bezel.frame_failed"), caption=why(exc), type="negative")
            return
        if not up:
            ui.notify(t("manager.bezel.frame_failed"), type="negative")
            return
        self.active = True
        self.row.clear()
        with self.setup:
            ui.label(t("manager.bezel.help")).classes("manager-help")
            self._drawing(screen)
            self.fields = ui.row().classes("items-start gap-x-3 gap-y-2")
            self._fields()
            ui.label(t("manager.bezel.keys")).classes("manager-help")
            with ui.row().classes("items-center gap-2"):
                panel.action(t("word.done"), self._done, icon=verbs.DONE, hint=panel.NO_HINT)()
                panel.action(t("word.cancel"), self._cancel, icon=verbs.CANCEL,
                             hint=panel.NO_HINT)()
            ui.timer(POLL_S, self._poll)

    def _drawing(self, screen: Screen) -> None:
        with ui.element("div").classes("manager-opening-box") \
                .style(f"aspect-ratio:{screen.width}/{screen.height}"):
            with ui.element("div").classes("manager-opening-stage"):
                with ui.element("div").classes("manager-opening-frame") \
                        .style(self._place()) as frame:
                    for grip in GRIPS:
                        ui.element("div") \
                            .classes(f"manager-bgview-grip manager-bgview-grip--{grip}") \
                            .props(f"data-grip={grip}")
        frame.on("boxset", self._dragged, js_handler="(e) => emit(e.detail)")
        ui.run_javascript(BOX_JS.replace("__ID__", str(frame.id)).replace("__TURNS__", "0")
                          .replace("__ACROSS__", str(screen.width))
                          .replace("__DOWN__", str(screen.height))
                          .replace("__FROMTOP__", "true"))
        self.frame = frame

    def _place(self) -> str:
        screen = self.screen
        if screen is None:
            return ""
        x, y, width, height = self.rect
        return (f"left:{x / screen.width * 100:.4f}%;top:{y / screen.height * 100:.4f}%;"
                f"width:{width / screen.width * 100:.4f}%;"
                f"height:{height / screen.height * 100:.4f}%")

    def _fields(self) -> None:
        self.fields.clear()
        with self.fields:
            for index, part in enumerate(PARTS):
                async def typed(event: Any, index: int = index) -> None:
                    if event.value is None:
                        self._fields()
                        return
                    wanted = list(self.rect)
                    wanted[index] = int(event.value)
                    await self._moved(wanted, redraw=False)

                label = t(f"manager.bezel.{part}")
                with ui.column().classes("gap-0"):
                    ui.label(label).classes("manager-help")
                    panel.number(self.rect[index], typed, on_leave=True,
                                 low=0 if index < 2 else 1, stepper=True,
                                 on_control=_labelled(label))()

    async def _dragged(self, event: Any) -> None:
        screen = self.screen
        if screen is None or not self.active:
            return
        box = event.args
        await self._moved([round(float(box["left"]) * screen.width / 100),
                           round(float(box["top"]) * screen.height / 100),
                           round(float(box["width"]) * screen.width / 100),
                           round(float(box["height"]) * screen.height / 100)], redraw=True)

    @on_page
    async def _moved(self, wanted: list[int], *, redraw: bool) -> None:
        """Put the frame at `wanted` on both screens. The boxes are drawn again where they
        are not what was just typed, so a number being tabbed through keeps its focus."""
        screen = self.screen
        if screen is None or not self.active:
            return
        self.rect = fit_rect(wanted, screen.width, screen.height)
        self.settled = time.monotonic() + SETTLE_S
        self.frame.style(self._place())
        if redraw or self.rect != wanted:
            self._fields()
        try:
            # One at a time, and what is sent is where the frame is by then, so a held
            # button's messages cannot reach the device out of order.
            async with self.sending:
                await run.io_bound(device_client.local().move_opening_frame, self.rect)
        except Exception as exc:  # noqa: BLE001 - the reason belongs on the page
            ui.notify(t("manager.bezel.frame_failed"), caption=why(exc), type="negative")

    @on_page
    async def _poll(self) -> None:
        if self.busy or not self.active:
            return
        self.busy = True
        try:
            state = await run.io_bound(device_client.local().opening_frame) or {"up": False}
        except Exception:  # noqa: BLE001 - a frame that cannot be asked is a frame that is gone
            state = {"up": False}
        finally:
            self.busy = False
        if not self.active:
            return
        if not state.get("up"):
            self._idle()
            ui.notify(t("manager.bezel.frame_closed"), type="warning")
            return
        if state.get("done") and len(state.get("rect") or []) == 4:
            self.rect = [int(one) for one in state["rect"]]
            if state["done"] == "kept":
                await self._done()
            else:
                await self._cancel()
            return
        found = [int(one) for one in state.get("rect") or []]
        if len(found) == 4 and found != self.rect and time.monotonic() > self.settled:
            self.rect = found
            self.frame.style(self._place())
            self._fields()

    async def _done(self) -> None:
        if not self.active:
            return
        parts: list[int | None] = list(self.rect)
        text = window_rect.joined(parts)
        if text is None:
            return
        self.active = False
        if text != self.stored and not await self.save(text):
            self.active = True
            return
        self.stored = text
        await self._close()
        self._idle()

    async def _cancel(self) -> None:
        if not self.active:
            return
        self.active = False
        await self._close()
        self._idle()

    @staticmethod
    @on_page
    async def _close() -> None:
        try:
            await run.io_bound(device_client.local().close_opening_frame)
        except Exception as exc:  # noqa: BLE001 - nothing to do for a frame that would not close
            ui.notify(t("manager.bezel.frame_failed"), caption=why(exc), type="warning")

    @on_page
    async def _remove(self) -> None:
        before = self.stored
        if not await self.save(""):
            return
        self.stored = ""
        self._idle()

        async def reverse() -> None:
            if await self.save(before):
                self.stored = before
                self._idle()

        undo.offer(t("manager.bezel.removed"), reverse)


@on_page
async def said_cleared(was: str, write: Callable[[dict[str, dict[str, Any]]], Awaitable[bool]],
                       refill: Callable[[], None]) -> None:
    """Says the opening was dropped with a move of Score View, and offers it back."""
    async def reverse() -> None:
        if await write({SECTION: {KEY: was}}):
            refill()

    undo.offer(t("manager.bezel.removed"), reverse, caption=t("manager.bezel.new_screen"))
