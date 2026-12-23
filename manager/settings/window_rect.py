"""A window's place on its screen as four boxes, kept as the one value the setting holds.

The value is `x, y, width, height`, or empty for none: nothing outside the Manager asks
for it in another shape, so a half-filled set is never written.
"""
from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import Any

from nicegui import ui

from common.i18n import t
from manager.kit import panel

PARTS = ("left", "top", "width", "height")


def split(value: Any) -> list[int | None]:
    """The four numbers in a stored value, each None where it is missing or is not a whole
    number."""
    found = [one.strip() for one in str(value or "").split(",")][:len(PARTS)]
    found += [""] * (len(PARTS) - len(found))
    return [_whole(one) for one in found]


def _whole(text: str) -> int | None:
    try:
        return int(text)
    except ValueError:
        return None


def problem(parts: list[int | None]) -> str:
    """The key of what keeps these boxes from being stored, or "" where they can be. Left
    and Top may be below zero, for a screen to the left of or above the main one."""
    if any(one is None for one in parts) and not all(one is None for one in parts):
        return "manager.window_rect.incomplete"
    if any(one is not None and one < 1 for one in parts[2:]):
        return "manager.window_rect.too_small"
    return ""


def joined(parts: list[int | None]) -> str | None:
    """The value to store: "" for none, None where the boxes cannot be stored yet."""
    if problem(parts):
        return None
    if all(one is None for one in parts):
        return ""
    return ", ".join(str(one) for one in parts)


def _named(label: str, control: Any) -> None:
    control.props["aria-label"] = label


def editor(option: dict, value: Any, save: Callable[[Any], Any], *,
           writable: bool = True, **_: Any) -> Callable[[], None]:
    """Left, Top, Width and Height, saved together once all four hold a number or all four
    are empty."""
    held = split(value)

    def draw() -> None:
        with ui.column().classes("gap-1"):
            with ui.row().classes("items-start gap-x-3 gap-y-2"):
                for index, part in enumerate(PARTS):
                    async def typed(event: Any, index: int = index) -> None:
                        held[index] = None if event.value is None else int(event.value)
                        refresh()
                        if (text := joined(held)) is not None:
                            await save(text)

                    with ui.column().classes("gap-0"):
                        ui.label(t(f"manager.window_rect.{part}")).classes("manager-help")
                        panel.number(held[index], typed, disabled=not writable,
                                     on_leave=True,
                                     on_control=partial(_named, t(f"manager.window_rect.{part}")))()
            warning = ui.label().classes("manager-help text-negative")

            def refresh() -> None:
                key = problem(held)
                warning.set_text(t(key) if key else "")
                warning.set_visibility(bool(key))

            refresh()

    return draw
