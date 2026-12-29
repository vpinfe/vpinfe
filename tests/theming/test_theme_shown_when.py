"""Protects: (b) a theme's `shown` rule hides a setting for the values it does not name,
keeps what was saved, and a rule that cannot be read leaves the setting drawn."""

from __future__ import annotations

import asyncio
import unittest
from typing import Any

from nicegui import core, ui

from common.config.device_facts import DeviceFacts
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
        self.assertEqual((theme_shown.Clause("font", frozenset({"segments", "square"})),),
                         theme_shown.rule_of({**UNLIT, "shown": {
                             "follows": "font", "for": ["segments", "square"]}}, KEYS))

    def test_a_single_value_needs_no_brackets_and_a_switch_matches_true_or_false(self) -> None:
        for said, token in (("square", "square"), ([True], "true"), ([1.0], "1")):
            self.assertEqual((theme_shown.Clause("font", frozenset({token})),),
                             theme_shown.rule_of(
                                 {**UNLIT, "shown": {"follows": "font", "for": said}}, KEYS))

    def test_a_rule_that_cannot_be_read_is_no_rule(self) -> None:
        shown: Any
        for shown in (None, "font", [], {}, {"follows": ""}, {"follows": "nothing", "for": ["a"]},
                      {"follows": "unlit", "for": ["a"]}, {"follows": "font"},
                      {"follows": "font", "for": []}, {"follows": "font", "for": [None]},
                      {"follows": "font", "for": {"a": 1}}, {"follows": ["font"], "for": ["a"]}):
            self.assertIsNone(theme_shown.rule_of({**UNLIT, "shown": shown}, KEYS),
                              msg=repr(shown))


class DeviceTests(unittest.TestCase):
    CABINET = DeviceFacts("cabinet", frozenset({"backglass"}))
    DESKTOP = DeviceFacts("desktop", frozenset())

    @staticmethod
    def _option(shown: Any) -> dict[str, Any]:
        return {"key": "mark", "shown": shown}

    def _drawn(self, shown: Any, facts: DeviceFacts | None) -> bool:
        return theme_shown.Shown([FONT, self._option(shown)], {"font": "square"},
                                 facts=facts).is_shown("mark")

    def test_a_setting_for_a_layout_is_drawn_only_there(self) -> None:
        self.assertTrue(self._drawn({"layout": "cabinet"}, self.CABINET))
        self.assertFalse(self._drawn({"layout": "cabinet"}, self.DESKTOP))
        self.assertTrue(self._drawn({"layout": ["cabinet", "desktop"]}, self.DESKTOP))

    def test_a_setting_for_a_screen_is_drawn_only_when_that_part_has_one(self) -> None:
        self.assertTrue(self._drawn({"screen": "backglass"}, self.CABINET))
        self.assertFalse(self._drawn({"screen": "scoreview"}, self.CABINET))

    def test_everything_is_drawn_where_the_device_cannot_be_read(self) -> None:
        self.assertTrue(self._drawn({"layout": "cabinet"}, None))
        self.assertTrue(self._drawn({"layout": "cabinet"}, DeviceFacts(None)))

    def test_every_condition_of_one_rule_must_hold_and_one_rule_of_a_list_is_enough(self) -> None:
        both = {"layout": "cabinet", "follows": "font", "for": ["segments"]}
        self.assertFalse(self._drawn(both, self.CABINET))
        either = [both, {"screen": "backglass"}]
        self.assertTrue(self._drawn(either, self.CABINET))
        self.assertFalse(self._drawn(either, self.DESKTOP))

    def test_a_layout_or_screen_this_build_does_not_know_is_no_rule(self) -> None:
        unknown: tuple[dict[str, object], ...] = (
            {"layout": "arcade"}, {"screen": "topper"}, {"layout": []},
            {"layout": ["cabinet", 3]}, {"layout": "cabinet", "screen": "x"})
        for shown in unknown:
            self.assertIsNone(theme_shown.rule_of(self._option(shown), KEYS), msg=repr(shown))
            self.assertTrue(self._drawn(shown, self.DESKTOP), msg=repr(shown))

    def test_what_a_hidden_setting_holds_is_not_touched(self) -> None:
        wanted = {"font": "square", "mark": "kept"}
        theme_shown.Shown([FONT, self._option({"layout": "cabinet"})], wanted,
                          facts=self.DESKTOP)
        self.assertEqual("kept", wanted["mark"])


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
