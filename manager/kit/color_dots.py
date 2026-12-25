"""A color setting as a row of dots, the last of them Custom.

A theme lists the colors it offers; the person picks one, or mixes any other.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable, Mapping, Sequence
from functools import partial
from typing import Any

from nicegui import ui

from common.i18n import t
from common.online.theme_service import is_hex_color
from manager.kit import panel, tag_chips
from manager.kit.dot_row import NameLine, dot_button

ROW = "manager-fact-edit manager-swatches colors"
CUSTOM = "any"


def colors(value: str, dots: Sequence[Mapping[str, Any]], on_pick: Callable[[str], Any], *,
           key: str = "", resolve: Callable[[str], str] | None = None,
           watch: dict[str, list[Callable[[], None]]] | None = None,
           disabled: bool = False) -> tuple[Callable[[], None], tuple[Any, Callable[[], None]]]:
    """The row, and the aside that names the color.

    `dots` is the theme's own list: a label and a value each, and `same_as` where the dot
    wears another setting's color and follows it. `resolve(setting)` is that setting's
    color now. `watch` lets a row ask to be drawn again when a setting it follows changes;
    `key` is this row's own setting.
    """
    state = {"value": value, "mixed": "" if (not is_hex_color(value)
                                           or any(_same(d["value"], value) for d in dots))
             else value.lower()}
    buttons: list[tuple[Mapping[str, Any], ui.button, ui.element]] = []
    custom: list[Any] = []

    def listed(current: str) -> Mapping[str, Any] | None:
        return next((d for d in dots if _same(d["value"], current)), None)

    def name_now() -> str:
        found = listed(state["value"])
        if found is not None:
            return str(found["label"])
        return str(state["value"]).upper() if is_hex_color(state["value"]) else ""

    def face(dot: Mapping[str, Any]) -> str:
        if is_hex_color(dot["value"]):
            return str(dot["value"])
        return (resolve(str(dot.get("same_as") or "")) if resolve else "") or ""

    def paint() -> None:
        for dot, button, spot in buttons:
            on = _same(dot["value"], state["value"])
            ring(button, on)
            if dot.get("same_as"):
                spot.style(f"background: {face(dot)}" if face(dot) else "")
        if custom:
            button, mark = custom
            on = bool(state["mixed"]) and listed(state["value"]) is None
            ring(button, on)
            mark.style(replace=f"background: {state['mixed']}" if state["mixed"]
                       else "display: none")
        names.show()

    names = NameLine(name_now)

    def color_now() -> str:
        found = listed(state["value"])
        shown = face(found) if found is not None else str(state["value"])
        return shown if is_hex_color(shown) else "#ffffff"

    async def pick(chosen: str) -> None:
        state["value"] = chosen
        paint()
        said = on_pick(chosen)
        if inspect.isawaitable(said):
            await said
        for again in (watch or {}).get(key, []):
            again()

    def draw() -> None:
        with ui.element("div").classes(ROW):
            for dot in dots:
                button = dot_button(partial(pick, str(dot["value"])), str(dot["label"]), names,
                                    classes="manager-swatch--auto" if dot.get("same_as") else "")
                with button:
                    spot = ui.element("span").classes(tag_chips.DOT)
                    spot.style(f"background: {face(dot)}" if face(dot) else "")
                if disabled:
                    button.disable()
                buttons.append((dot, button, spot))
                if dot.get("same_as") and watch is not None:
                    watch.setdefault(str(dot["same_as"]), []).append(paint)
            _custom_dot(disabled, state, custom, names, pick, color_now)
        paint()

    def aside() -> None:
        names.draw()

    return draw, (panel.ASIDE, aside)


def _custom_dot(disabled: bool, state: dict[str, str], custom: list[Any], names: NameLine,
                pick: Callable[[str], Any], color_now: Callable[[], str]) -> None:
    word = t("word.custom")

    def name() -> str:
        in_use = state["mixed"] and state["value"] == state["mixed"]
        return state["mixed"].upper() if in_use else word

    button = dot_button(lambda: None, name, names)
    with button:
        spot = ui.element("span").classes(f"{tag_chips.DOT} {CUSTOM}")
        with spot:
            mark = ui.element("i")
        if not disabled:
            async def mixed(event: Any) -> None:
                state["mixed"] = str(event.color or "").strip().lower()
                await pick(state["mixed"])

            picker = ui.color_picker(on_pick=mixed)
            picker.q_color.props.update({"no-header-tabs": True, "no-footer": True,
                                         "format-model": "hex", "default-view": "spectrum"})

            def again() -> None:
                # The last mixed color comes back when Custom is pressed, and the picker
                # opens on the color in use.
                picker.set_color(state["mixed"] or color_now())
                if state["mixed"] and state["value"] != state["mixed"]:
                    return pick(state["mixed"])

            button.on("click", again)
    if disabled:
        button.disable()
    custom.extend([button, mark])


def ring(button: ui.button, on: bool) -> None:
    if on:
        button.classes("manager-swatch--on")
    else:
        button.classes(remove="manager-swatch--on")
    button.props["aria-pressed"] = "true" if on else "false"


def _same(a: Any, b: Any) -> bool:
    return str(a or "").lower() == str(b or "").lower()
