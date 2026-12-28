"""A theme's presets on its settings panel: a row of pictured choices that set several
settings at once, the person's own settings kept as Custom, and presets of their own.

A preset sets only the settings it names. One the person saves keeps every setting in the
groups the theme lists for presets.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Coroutine
from typing import Any

from nicegui import run, ui

from common.failures import why
from common.i18n import t
from manager.frontend import theme_shown
from manager.kit import art, confirm, panel, rename, scroll, undo, verbs
from manager.kit import dialog as frame
from manager.kit.data import Library
from manager.kit.on_page import on_page
from manager.library import mediaview

NAME_LENGTH = 24
PICTURE_SIZE = 256

# The panel is rebuilt after a preset is chosen or an Undo, and a notice outlives the panel it
# came from: its Undo has to change what is on the page now, not what was there before.
_drawn: dict[str, Presets] = {}


class Presets:
    """The presets of one theme as drawn, and what choosing, saving and removing one does."""

    def __init__(self, found: dict[str, Any], wanted: dict[str, Any], *, library: Library,
                 key: str, keep: Callable[[], Awaitable[bool]],
                 again: Callable[[], Awaitable[Any]]) -> None:
        self.found = found
        self.declared: list[dict[str, Any]] = list(found.get("presets") or [])
        kept = found.get("kept") or {}
        self.custom: dict[str, Any] | None = dict(kept["custom"]) if kept.get("custom") else None
        self.saved: list[dict[str, Any]] = [dict(one) for one in kept.get("saved") or []]
        self.wanted = wanted
        self.library = library
        self.key = key
        self.keep = keep
        self.again = again
        options = found.get("options") or []
        self.kinds = {str(one["key"]): one.get("type") for one in options}
        _drawn[key] = self
        groups = set(found.get("presetGroups") or [])
        self.keys = list(dict.fromkeys(
            [str(one["key"]) for one in options if one.get("group") in groups
             and not one.get("section") and str(one["key"]) in wanted]
            + [name for one in [*self.declared, *self.saved] for name in one["values"]
               if name in wanted]))
        self.colors = [str(one["key"]) for one in options if one.get("type") == "color"]

    def entries(self) -> list[tuple]:
        return [(panel.FULL, self._draw)]

    def watching(self, keep: Callable[..., Awaitable[bool]]
                 ) -> Callable[..., Coroutine[Any, Any, bool]]:
        """`keep` for the settings drawn below the presets: a setting changed by hand
        moves the chosen preset to Custom, or to another preset it now matches."""
        @on_page
        async def kept(preview: str = "") -> bool:
            saved = await keep(preview)
            if saved and not preview:
                await scroll.held(self._refresh)
            return saved

        return kept

    async def _refresh(self) -> None:
        self._draw.refresh()

    @ui.refreshable_method
    def _draw(self) -> None:
        self._draw_band()
        self._draw_cards()

    def own(self) -> dict[str, Any]:
        return {name: self.wanted.get(name) for name in self.keys}

    def _token(self, name: str, value: Any) -> str:
        """A setting nothing was ever stored for reads as off or blank, as it is kept."""
        if value is None:
            value = False if self.kinds.get(name) == "boolean" else ""
        return theme_shown.token(value)

    def holds(self, values: dict[str, Any]) -> bool:
        """True when every setting of `values` this panel has is as it names; a preset that
        names none of them holds nothing."""
        named = [name for name in values if name in self.wanted]
        return bool(named) and all(
            self._token(name, self.wanted.get(name)) == self._token(name, values[name])
            for name in named)

    def current(self) -> dict[str, Any] | None:
        """The preset the settings now match, or None when they are the person's own."""
        return next((one for one in [*self.declared, *self.saved] if self.holds(one["values"])),
                    None)

    def _draw_band(self) -> None:
        with ui.row().classes("manager-presets-head"):
            ui.label(t("manager.themes.presets")).classes("manager-fact-heading")
            if self.current() is None:
                panel.action(t("manager.themes.preset_save"), self._ask_name,
                             icon=verbs.SAVE, hint=panel.NO_HINT)()

    def _draw_cards(self) -> None:
        now = self.current()
        with ui.element("div").classes("manager-presets"):
            for one in self.declared:
                self._card(one["name"], self.picture(one), "", now is one, self._picked(one),
                           large=self.picture(one, None))
            for one in self.saved:
                if any(name in self.wanted for name in one["values"]):
                    self._card(one["name"], "", "bookmark_border", now is one,
                               self._picked(one), saved=one)
            if self.custom or now is None:
                own = now is None and (self.custom is None or self.holds(self.custom))
                self._card(t("manager.themes.preset_custom"), "", "tune", own,
                           (lambda: self._choose(t("manager.themes.preset_custom"),
                                                 self.custom or {}, True))
                           if self.custom else None)

    def swatch(self, preset: dict[str, Any]) -> str:
        """The color a saved preset sets for the theme's first color setting, or ''."""
        for name in self.colors:
            value = str(preset["values"].get(name) or "")
            if value.startswith("#"):
                return value
        return ""

    def _picked(self, preset: dict[str, Any]) -> Callable[[], Any]:
        return lambda: self._choose(preset["name"], preset["values"], False)

    def _card(self, name: str, picture: str, glyph: str, on: bool,
              choose: Callable[[], Any] | None, *, saved: dict[str, Any] | None = None,
              large: str = "") -> None:
        with ui.element("div").classes("manager-preset-cell"):
            card = ui.element("button").classes("manager-preset").props(
                f'type=button aria-pressed={"true" if on else "false"}')
            if on:
                card.classes(add="manager-preset--on")
            with card:
                with ui.element("div").classes("manager-preset-frame"):
                    if picture:
                        ui.image(picture).props("no-spinner no-transition")
                    elif glyph:
                        ui.icon(glyph)
                    if saved is not None and (color := self.swatch(saved)):
                        ui.element("span").classes("manager-preset-swatch").style(
                            f"background: {color}")
                ui.label(name).classes("manager-preset-name")
            if not on and choose is not None:
                card.on("click", choose)
            if large:
                with ui.element("div").classes("manager-slot-zoom manager-preset-zoom"):
                    panel.icon_action(
                        t("word.enlarge"), lambda: mediaview.open_image(large, name),
                        icon=verbs.ENLARGE, hint=t("word.enlarge"))()
            if saved is not None:
                _button, menu = panel.menu_button(verbs.MORE, t("manager.folders.more"))
                _button.classes("manager-preset-more")
                with menu:
                    ui.menu_item(t("word.rename"), lambda: self._ask_rename(saved)) \
                        .classes("manager-menu-item")
                    ui.separator()
                    ui.menu_item(t("word.delete"), lambda: self._delete(saved)) \
                        .classes("manager-menu-item manager-menu-danger")

    def picture(self, preset: dict[str, Any], size: int | None = PICTURE_SIZE) -> str:
        return art.theme_preset_picture(self.key, preset["image"], size=size) \
            if preset.get("image") else ""

    @on_page
    async def _choose(self, name: str, values: dict[str, Any], is_custom: bool) -> None:
        """The preset's settings now, the person's own kept as Custom first where they are
        not another preset, and a notice that puts both back."""
        before, custom_before = self.own(), self.custom
        kept = before if self.current() is None and not is_custom else custom_before
        if not await self._write(values, kept):
            return
        await self.again()

        async def back() -> None:
            live = _drawn.get(self.key, self)
            await live._write(before, custom_before)
            await live.again()

        caption = ""
        if kept != custom_before:
            caption = t("manager.themes.preset_custom_replaced" if custom_before
                        else "manager.themes.preset_custom_kept")
        undo.offer(t("manager.themes.preset_applied", name=name), back, caption=caption)

    async def _write(self, values: dict[str, Any], custom: dict[str, Any] | None) -> bool:
        """The values into the theme's settings and written, the Custom look first where
        it changed."""
        if custom != self.custom and not await self._keep_presets(custom, self.saved):
            return False
        was = {name: self.wanted[name] for name in values if name in self.wanted}
        self.wanted.update({name: values[name] for name in was})
        if await self.keep():
            return True
        self.wanted.update(was)
        return False

    @on_page
    async def _keep_presets(self, custom: dict[str, Any] | None,
                            saved: list[dict[str, Any]]) -> bool:
        try:
            await run.io_bound(self.library.save_theme_presets, self.key,
                               {"custom": custom, "saved": saved})
        except Exception as exc:  # noqa: BLE001 - the reason belongs on screen
            ui.notify(t("manager.themes.save_failed"), caption=why(exc), type="negative")
            return False
        self.custom, self.saved = custom, saved
        self.found["kept"] = {"custom": custom, "saved": saved}
        return True

    def _ask_name(self) -> None:
        held: dict[str, Any] = {}
        takes = {one["name"].casefold() for one in self.declared} | {
            t("manager.themes.preset_custom").casefold()}

        async def save() -> None:
            field = held["name"]
            name = " ".join(str(field.value or "").split())
            if not name or name.casefold() in takes:
                field.props["error"] = True
                field.props["error-message"] = t(
                    "said.needs_name" if not name else "manager.themes.preset_name_taken")
                return
            clash = next((one for one in self.saved
                          if one["name"].casefold() == name.casefold()), None)
            if clash is not None and not await confirm.ask(
                    t("manager.themes.preset_replace", name=clash["name"]),
                    detail=t("manager.themes.preset_replace_detail"),
                    confirm=t("word.replace"), icon=verbs.REPLACE, danger=False):
                return
            box.close()
            await self._save_as(name, clash)

        def draw_name() -> None:
            held["name"] = frame.field("")
            held["name"].props(f"maxlength={NAME_LENGTH}")
            held["name"].on_value_change(lambda _event: held["name"].props.update(error=False))

        with frame.opened(t("manager.themes.preset_save"), ignore_outside_click=True) as box:
            panel.facts(ui, [(t("word.name"), draw_name)])
            with frame.footer():
                frame.cancel(box.close)
                go = frame.answer(t("word.save"), save, icon=verbs.SAVE)
        frame.focus(box, held["name"])
        frame.enter_presses(go)
        box.open()

    @on_page
    async def _save_as(self, name: str, replacing: dict[str, Any] | None) -> None:
        saved = [one for one in self.saved if one is not replacing]
        saved.append({"name": name, "values": self.own()})
        if await self._keep_presets(self.custom, saved):
            await self.again()

    @on_page
    async def _delete(self, preset: dict[str, Any]) -> None:
        at = next(index for index, one in enumerate(self.saved) if one is preset)
        if not await self._keep_presets(self.custom,
                                        [one for one in self.saved if one is not preset]):
            return
        await self.again()

        async def back() -> None:
            live = _drawn.get(self.key, self)
            now = [one for one in live.saved if one["name"].casefold() != preset["name"].casefold()]
            now.insert(at, preset)
            await live._keep_presets(live.custom, now)
            await live.again()

        undo.offer(t("manager.themes.preset_deleted", name=preset["name"]), back)

    @on_page
    async def _ask_rename(self, preset: dict[str, Any]) -> None:
        said = await rename.ask(preset["name"], title=t("manager.themes.preset_rename"),
                                label=t("word.name"))
        if not said or said == preset["name"]:
            return
        name = " ".join(str(said).split())[:NAME_LENGTH]
        taken = {one["name"].casefold() for one in self.declared} | {
            t("manager.themes.preset_custom").casefold()} | {
            one["name"].casefold() for one in self.saved if one is not preset}
        if name.casefold() in taken:
            ui.notify(t("manager.themes.preset_name_taken"), type="warning")
            return
        saved = [{**one, "name": name} if one is preset else one for one in self.saved]
        if await self._keep_presets(self.custom, saved):
            await self.again()


def presets(found: dict[str, Any], wanted: dict[str, Any], *, library: Library, key: str,
            keep: Callable[[], Awaitable[bool]],
            again: Callable[[], Awaitable[Any]]) -> Presets | None:
    """The presets of a theme that declares them, and None for one that does not."""
    if not found.get("presets"):
        return None
    return Presets(found, wanted, library=library, key=key, keep=keep, again=again)
