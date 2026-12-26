"""Protects: (b) a slider is drawn only when a theme asks and gives both bounds."""

from __future__ import annotations

import unittest

from manager.frontend import themes

BAR = {"key": "curve", "name": "Curve", "type": "number", "control": "slider",
       "default": 0.4, "min": 0, "max": 1, "step": 0.05, "ends": ["Straight", "Deep"]}


class SliderOptionTests(unittest.TestCase):
    def test_a_number_with_both_bounds_that_asks_for_a_slider_gets_one(self) -> None:
        drawn = themes._as_option(BAR)

        self.assertTrue(drawn["slider"])
        self.assertEqual(drawn["ends"], ["Straight", "Deep"])
        self.assertEqual(drawn["label"], "Curve")

    def test_a_number_without_both_bounds_stays_a_box(self) -> None:
        for missing in ("min", "max"):
            option = {k: v for k, v in BAR.items() if k != missing}
            self.assertNotIn("slider", themes._as_option(option), msg=missing)
        self.assertNotIn("slider", themes._as_option({**BAR, "min": 1, "max": 1}))

    def test_a_step_that_is_not_a_positive_number_stays_a_box(self) -> None:
        for step in ("fine", 0, -1, [1], True):
            self.assertNotIn("slider", themes._as_option({**BAR, "step": step}), msg=repr(step))

    def test_a_number_that_does_not_ask_stays_a_box(self) -> None:
        option = {k: v for k, v in BAR.items() if k != "control"}

        self.assertNotIn("slider", themes._as_option(option))

    def test_ends_are_optional_and_only_two_are_used(self) -> None:
        bare = {k: v for k, v in BAR.items() if k != "ends"}

        self.assertEqual(themes._as_option(bare)["ends"], [])
        self.assertEqual(themes._as_option({**BAR, "ends": ["a", "b", "c"]})["ends"], ["a", "b"])

    def test_a_number_holding_a_switch_value_shows_its_default(self) -> None:
        self.assertEqual(themes._stored(BAR, {"curve": True}), 0.4)
        self.assertEqual(themes._stored(BAR, {"curve": False}), 0.4)
        self.assertEqual(themes._stored(BAR, {"curve": 0.7}), 0.7)
        self.assertEqual(themes._stored(BAR, {}), 0.4)
        self.assertEqual(themes._stored(BAR, {"curve": None}), 0.4)

    def test_a_number_with_no_number_to_show_shows_nothing_rather_than_failing(self) -> None:
        self.assertIsNone(themes._stored({**BAR, "default": "abc"}, {"curve": True}))
        self.assertIsNone(themes._stored({**BAR, "default": "abc"}, {}))


if __name__ == "__main__":
    unittest.main()
