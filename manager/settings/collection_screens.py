"""The two Other Screens rows on Presentation: what the topper, backglass and score view show
while the collections wheel is up.

The second row only has a say under The Theme's Backgrounds, so it is drawn hidden under any
other first choice. Both are disabled in place while the theme in use draws its own screens
or was made for 2.x, which have no collections wheel to fill them for.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from nicegui import ui
from nicegui.elements.mixins.disableable_element import DisableableElement

from common.config import collection_screen_choices as choices
from common.i18n import t
from common.media import theme_collection_screens
from manager.kit import panel

SECTION = choices.SECTION
SHOW = choices.SHOW_KEY
REST = choices.REST_KEY

_NAMES = {"topper": "config.capture.topper.label",
          "backglass": "config.capture.backglass.label",
          "scoreview": "config.capture.scoreview.label"}


class CollectionScreens:
    """What the two rows need beyond the schema's own controls."""

    def __init__(self, values: dict, listing: dict, *, writable: bool) -> None:
        now = dict(values.get(SECTION) or {})
        self.writable = writable
        self.main = choices.show_or_default(now.get(SHOW, choices.DEFAULT_SHOW))
        active: dict = next(
            (one for one in listing.get("themes") or () if one.get("active")), {})
        said: dict = active.get("collection_screens") or {}
        self.theme = str(active.get("name") or "")
        self.screens: dict[str, str] = dict(said.get("screens") or {})
        self.left_to_theme = ("own" if said.get("own") else "two_x" if said.get("two_x") else "")
        self.holders: dict[str, Any] = {}
        self.fall_label: Any = None
        self.fall_cell: Any = None
        self.line: Any = None

    def under_heading(self, group: str) -> list[tuple[Any, Any]]:
        return []

    def saves(self, key: str, save: Callable[[Any], Any]) -> Callable[[Any], Any]:
        if key != SHOW:
            return save

        async def saved(now: Any) -> bool:
            done = bool(await save(now))
            if done:
                self.main = choices.show_or_default(now)
                self.show_rest()
                self.say()
            return done

        return saved

    def draws(self, key: str, control: Callable[[], None]) -> Callable[[], None]:
        if key not in (SHOW, REST):
            return control

        def draw() -> None:
            if key == REST:
                self.find_label()
            with ui.element("div").classes("manager-fact-edit") as holder:
                control()
            self.holders[key] = holder
            self.relock()
            self.show_rest()

        return draw

    def find_label(self) -> None:
        """The label and the cell of the second row. A waiting chip puts the control in a row
        of its own inside the cell, and the label is that row's neighbor."""
        here = ui.context.slot.parent
        cell = here if "manager-waiting-row" in here.classes else None
        grid = cell.parent_slot.parent if cell is not None and cell.parent_slot else here
        children = grid.default_slot.children
        self.fall_label = children[children.index(cell) - 1] if cell is not None else children[-1]
        self.fall_cell = cell

    def under(self, key: str) -> list[tuple[Any, Any]]:
        if key != SHOW:
            return []

        def draw() -> None:
            self.line = panel.line(self.words())
            self.line.set_visibility(bool(self.words()))

        return [(panel.ASIDE, draw)]

    def locked(self) -> bool:
        return not self.writable or bool(self.left_to_theme)

    def relock(self) -> None:
        for holder in self.holders.values():
            for one in holder.descendants(include_self=True):
                if isinstance(one, DisableableElement):
                    (one.disable if self.locked() else one.enable)()

    def show_rest(self) -> None:
        shown = self.main == choices.THEME
        for one in (self.fall_label, self.fall_cell or self.holders.get(REST)):
            if one is not None:
                one.set_visibility(shown)

    def say(self) -> None:
        if self.line is not None:
            self.line.set_text(self.words())
            self.line.set_visibility(bool(self.words()))

    def words(self) -> str:
        """The line under the first row: what the theme in use has to give, and where it
        gives none."""
        if not self.theme:
            return ""
        if self.left_to_theme:
            return t(f"manager.settings.collection_screens.{self.left_to_theme}", theme=self.theme)
        if self.main != choices.THEME:
            return ""
        given = [one for one in theme_collection_screens.SCREENS
                 if one != choices.PLAYFIELD and self.screens.get(one)]
        if not given:
            return t("manager.settings.collection_screens.none", theme=self.theme)
        lacking = [t(_NAMES[one]).lower() for one in choices.SCREENS if one not in given]
        if lacking:
            return t("manager.settings.collection_screens.missing", theme=self.theme,
                     screens=", ".join(lacking))
        return t("manager.settings.collection_screens.from_theme", theme=self.theme)
