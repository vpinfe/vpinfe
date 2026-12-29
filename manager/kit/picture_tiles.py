"""A setting whose choices are pictures, one tile each.

A theme gives each choice a picture, and may give it a different one for each value of
another setting, so the tiles redraw the moment that setting changes.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from nicegui import ui

ROW = "manager-picture-tiles"
TILE = "manager-picture-tile"
ON = "manager-picture-tile--on"


def tiles(value: Any, choices: Sequence[Mapping[str, Any]], on_pick: Callable[[Any], Any], *,
          follows: str = "", resolve: Callable[[str], str] | None = None,
          watch: dict[str, list[Callable[[], None]]] | None = None,
          disabled: bool = False) -> Callable[[], None]:
    """The row of tiles.

    `choices` carry `label`, `value` and `image`: a URL, or a URL for each value of the
    setting `follows`. A choice with a URL for each value is not offered for a value it
    omits, unless no choice names that value. `resolve(setting)` is that setting's value
    now, and `watch` lets the row be asked to draw again when a setting it follows changes.
    """
    state = {"value": value}
    drawn: list[tuple[Mapping[str, Any], ui.element, ui.element, ui.image]] = []

    def picture(choice: Mapping[str, Any]) -> str:
        said = choice.get("image")
        if isinstance(said, dict):
            return str(said.get(resolve(follows) if resolve and follows else "") or "")
        return str(said or "")

    def offered(choice: Mapping[str, Any]) -> bool:
        said = choice.get("image")
        if not isinstance(said, dict) or bool(picture(choice)):
            return True
        return not any(picture(one) for one in choices)

    def paint() -> None:
        for choice, button, frame, art in drawn:
            on = str(choice["value"]) == str(state["value"])
            if on:
                button.classes(ON)
            else:
                button.classes(remove=ON)
            button.props["aria-pressed"] = "true" if on else "false"
            art.set_source(picture(choice))
            frame.set_visibility(bool(picture(choice)))
            button.set_visibility(offered(choice))

    async def pick(chosen: Any) -> None:
        said = on_pick(chosen)
        if inspect.isawaitable(said):
            said = await said
        if said is not False:
            state["value"] = chosen
            paint()

    def draw() -> None:
        with ui.element("div").classes(ROW):
            for choice in choices:
                button = ui.element("button").classes(TILE)
                button.props["type"] = "button"
                button.on("click", lambda _e=None, one=choice["value"]: pick(one))
                with button:
                    frame = ui.element("span").classes(f"{TILE}-art")
                    with frame:
                        art = ui.image(picture(choice)).props("fit=contain no-transition")
                    ui.label(str(choice["label"])).classes(f"{TILE}-name")
                if disabled:
                    button.props["disabled"] = True
                drawn.append((choice, button, frame, art))
            if watch is not None and follows:
                watch.setdefault(follows, []).append(paint)
        paint()

    return draw
