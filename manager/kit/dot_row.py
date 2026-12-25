"""Round dots, and the line under their row naming the one the pointer or keyboard is on."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from nicegui import ui

from manager.kit import panel


def dot_button(on_click: Callable[[], Any], name: str | Callable[[], str], names: NameLine, *,
               classes: str = "") -> ui.button:
    """A round dot that is its own icon. `name` is what it is called to a screen reader
    and on the line under the row; a function is asked each time."""
    button = ui.button(on_click=lambda _e=None: on_click()).props("flat round dense") \
        .classes(f"manager-swatch {classes}".strip())
    button.props["aria-label"] = name() if callable(name) else name
    names.listen(button, name)
    return button


class NameLine:
    """The line under a row of dots that says which color it is."""

    def __init__(self, words: Callable[[], str]) -> None:
        self.words = words
        self.label: ui.label | None = None
        self.over: str | Callable[[], str] = ""

    def draw(self) -> None:
        self.label = panel.line(self.words())

    def show(self) -> None:
        if self.label is not None:
            said = self.over() if callable(self.over) else self.over
            self.label.set_text(said or self.words())

    def point(self, name: str | Callable[[], str]) -> None:
        self.over = name
        self.show()

    def leave(self, name: str | Callable[[], str]) -> None:
        if self.over == name:
            self.point("")

    def listen(self, button: ui.button, name: str | Callable[[], str]) -> None:
        """Pointing at the button or reaching it by keyboard shows `name` until it goes."""
        button.on("mouseenter", lambda _e=None: self.point(name))
        button.on("focusin", lambda _e=None: self.point(name))
        button.on("mouseleave", lambda _e=None: self.leave(name))
        button.on("focusout", lambda _e=None: self.leave(name))
