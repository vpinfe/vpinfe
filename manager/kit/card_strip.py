"""The strip over a file's card when the card has the section to itself.

Below 900px of panel the card takes the whole section, so the strip is the way back to the
map and on to the neighbouring file. It is drawn whatever the width and shown by the
stylesheet, which reads the panel's width and not this code's.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from nicegui import ui

from common.i18n import t
from manager.kit import panel, verbs


def neighbours(order: Sequence[str], current: str) -> tuple[str | None, str | None]:
    """The entry before and the entry after `current` in `order`. A `current` not in
    `order` has no entry before it, and the first of `order` after it."""
    if current in order:
        at = order.index(current)
        return (order[at - 1] if at else None,
                order[at + 1] if at + 1 < len(order) else None)
    return None, (order[0] if order else None)


def draw(back_word: str, back: Callable[[], Any], earlier: Callable[[], Any] | None,
         later: Callable[[], Any] | None, *, earlier_hint: str, later_hint: str) -> None:
    """The way back to `back_word`, then the steps `earlier` and `later`, each dimmed
    where `None`."""
    with ui.row().classes("manager-fillstrip items-center gap-1 w-full no-wrap"):
        panel.action(back_word, back, icon=verbs.BACK,
                     hint=t("manager.fill.back_to", where=back_word))()
        ui.element("div").classes("grow")
        for hint, icon, step in ((earlier_hint, verbs.EARLIER, earlier),
                                 (later_hint, verbs.LATER, later)):
            panel.icon_action(hint, step or (lambda: None), icon=icon, hint=hint,
                              enabled=step is not None)()
