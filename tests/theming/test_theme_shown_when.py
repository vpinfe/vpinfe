"""Protects: (b) a theme's `shown` rule hides a setting for the values it does not name,
keeps what was saved, and a rule that cannot be read leaves the setting drawn."""

from __future__ import annotations

import asyncio
import unittest
from typing import Any

from nicegui import core, ui

from manager.frontend import theme_shown, themes
from manager.kit import panel

# Made at import, outside any task, where NiceGUI still hands out the script's own page.
_PAGE = ui.element()

FONT: dict[str, Any] = {
    "key": "font", "name": "Font", "type": "select", "group": "Look", "default": "segments",
    "options": [{"label": "Segments", "value": "segments"},
                {"label": "Square", "value": "square"}]}
UNLIT: dict[str, Any] = {
    "key": "unlit", "name": "Unlit", "type": "number", "group": "Look", "default": 0.2,
    "shown": {"follows": "font", "for": ["segments"]}}
OPTIONS: list[dict[str, Any]] = [FONT, UNLIT]
KEYS = {"font", "unlit", "glow"}


def _ran(run: Any) -> Any:
    async def inside() -> Any:
        was = core.loop
        core.loop = asyncio.get_running_loop()
        try:
            return await run()
        finally:
            core.loop = was

    return asyncio.run(inside())


async def _settled() -> None:
    for _ in range(8):
        await asyncio.sleep(0)


class RuleTests(unittest.TestCase):
    def test_a_rule_names_another_setting_and_the_values_it_shows_for(self) -> None:
        self.assertEqual(("font", frozenset({"segments", "square"})),
                         theme_shown.rule_of({**UNLIT, "shown": {
                             "follows": "font", "for": ["segments", "square"]}}, KEYS))

    def test_a_single_value_needs_no_brackets_and_a_switch_matches_true_or_false(self) -> None:
        self.assertEqual(("font", frozenset({"square"})), theme_shown.rule_of(
            {**UNLIT, "shown": {"follows": "font", "for": "square"}}, KEYS))
        self.assertEqual(("font", frozenset({"true"})), theme_shown.rule_of(
            {**UNLIT, "shown": {"follows": "font", "for": [True]}}, KEYS))
        self.assertEqual(("font", frozenset({"1"})), theme_shown.rule_of(
            {**UNLIT, "shown": {"follows": "font", "for": [1.0]}}, KEYS))

    def test_a_rule_that_cannot_be_read_is_no_rule(self) -> None:
        shown: Any
        for shown in (None, "font", [], {}, {"follows": ""}, {"follows": "nothing", "for": ["a"]},
                      {"follows": "unlit", "for": ["a"]}, {"follows": "font"},
                      {"follows": "font", "for": []}, {"follows": "font", "for": [None]},
                      {"follows": "font", "for": {"a": 1}}, {"follows": ["font"], "for": ["a"]}):
            self.assertIsNone(theme_shown.rule_of({**UNLIT, "shown": shown}, KEYS),
                              msg=repr(shown))


class ChainTests(unittest.TestCase):
    @staticmethod
    def _chain(follows_a: str = "font") -> theme_shown.Shown:
        a = {"key": "a", "shown": {"follows": follows_a, "for": ["segments"]}}
        b = {"key": "b", "shown": {"follows": "a", "for": ["on"]}}
        return theme_shown.Shown([FONT, a, b], {"font": "square", "a": "on", "b": "x"})

    def test_a_setting_whose_followed_setting_is_hidden_is_hidden_too(self) -> None:
        shown = self._chain()
        self.assertFalse(shown.is_shown("a"))
        self.assertFalse(shown.is_shown("b"))

    def test_rules_that_loop_back_on_themselves_draw_every_setting_in_the_loop(self) -> None:
        shown = self._chain(follows_a="b")
        self.assertTrue(shown.is_shown("a"))
        self.assertTrue(shown.is_shown("b"))


    def test_a_setting_that_only_leads_into_a_loop_follows_its_rule(self) -> None:
        a = {"key": "a", "shown": {"follows": "b", "for": ["x"]}}
        b = {"key": "b", "shown": {"follows": "a", "for": ["x"]}}
        c = {"key": "c", "shown": {"follows": "a", "for": ["x"]}}
        shown = theme_shown.Shown([a, b, c], {"a": "y", "b": "y", "c": "y"})
        self.assertTrue(shown.is_shown("a"))
        self.assertFalse(shown.is_shown("c"))

    def test_a_switch_nothing_was_saved_for_counts_as_off_and_a_color_ignores_case(self) -> None:
        glow = {"key": "glow", "type": "boolean"}
        dim = {"key": "dim", "shown": {"follows": "glow", "for": [False]}}
        tint = {"key": "tint", "type": "color"}
        mark = {"key": "mark", "shown": {"follows": "tint", "for": ["#ff0000"]}}
        shown = theme_shown.Shown([glow, dim, tint, mark], {"tint": "#FF0000"})
        self.assertTrue(shown.is_shown("dim"))
        self.assertTrue(shown.is_shown("mark"))
        by_number = theme_shown.Shown([{**glow, "default": 1}, dim], {"glow": 1})
        self.assertFalse(by_number.is_shown("dim"))


class DrawnTests(unittest.TestCase):
    def _page(self, options: list[dict[str, Any]], wanted: dict[str, Any],
              saved: list[dict[str, Any]]) -> tuple[theme_shown.Shown, ui.element]:
        shown = theme_shown.Shown(options, wanted)

        async def keep() -> bool:
            saved.append(dict(wanted))
            return True

        with _PAGE:
            holder = ui.element("div")
            with holder:
                panel.facts(ui, themes._rows(options, wanted, keep, shown=shown))
        shown.reconcile()
        return shown, holder

    @staticmethod
    def _groups(holder: ui.element) -> list[ui.element]:
        return [one for one in holder.descendants() if "manager-fact-group" in one.classes]

    def test_a_setting_follows_the_other_at_once_and_its_saved_value_stays(self) -> None:
        saved: list[dict[str, Any]] = []
        wanted: dict[str, Any] = {"font": "segments", "unlit": 0.7}

        async def run() -> list[bool]:
            _shown, holder = self._page(OPTIONS, wanted, saved)
            groups = self._groups(holder)
            seen = [all(one.visible for one in groups)]
            select = next(one for one in holder.descendants() if isinstance(one, ui.select))
            select.set_value("square")
            await _settled()
            seen.append(any(one.visible for one in groups))
            select.set_value("segments")
            await _settled()
            seen.append(all(one.visible for one in groups))
            holder.delete()
            return seen

        self.assertEqual([True, False, True], _ran(run))
        self.assertEqual({0.7}, {one["unlit"] for one in saved})

    def test_a_setting_that_starts_hidden_is_drawn_hidden(self) -> None:
        async def run() -> list[bool]:
            _shown, holder = self._page(OPTIONS, {"font": "square", "unlit": 0.2}, [])
            seen = [one.visible for one in self._groups(holder)]
            holder.delete()
            return seen

        seen = _ran(run)
        self.assertTrue(seen)
        self.assertFalse(any(seen))

    def test_a_setting_with_no_rule_gets_no_wrapper(self) -> None:
        async def run() -> int:
            _shown, holder = self._page([FONT], {"font": "segments"}, [])
            found = len(self._groups(holder))
            holder.delete()
            return found

        self.assertEqual(0, _ran(run))

    def test_a_group_heading_hides_only_when_every_setting_under_it_hides(self) -> None:
        both = theme_shown.Shown(OPTIONS, {"font": "segments"})
        self.assertFalse(both.hides("Look"))
        alone = theme_shown.Shown([FONT, {**UNLIT, "group": "Extras"}], {"font": "square"})
        self.assertTrue(alone.hides("Extras"))
        self.assertFalse(alone.is_shown("unlit"))


if __name__ == "__main__":
    unittest.main()
