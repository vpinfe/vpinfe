"""Protects: (a, d) an Open Pinball Device works out of the box, and adding its buttons to
a settings file keeps every choice in it.

Its buttons as bindings: their selectors, how they read, what ships bound to them, and the
settings file written before they shipped."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from common.config import input_registry
from common.config.config_store import CONFIG_SCHEMA, ConfigStore


class SelectorTests(unittest.TestCase):
    def test_every_bit_has_a_selector_that_names_it_back(self) -> None:
        for bit in range(len(input_registry.OPD_BUTTONS)):
            selector = input_registry.opd_selector(input_registry.OPD_PINBALL, bit)
            self.assertEqual(input_registry.opd_bit(selector), (input_registry.OPD_PINBALL, bit))
        for bit in range(32):
            selector = input_registry.opd_selector(input_registry.OPD_GENERIC_FIELD, bit)
            self.assertEqual(selector, f"opd:button:{bit + 1}")
            self.assertEqual(input_registry.opd_bit(selector),
                             (input_registry.OPD_GENERIC_FIELD, bit))

    def test_the_named_bits_are_the_ones_the_device_defines(self) -> None:
        names = input_registry.OPD_BUTTONS
        self.assertEqual(len(names), 27)
        self.assertEqual((names[0], names[1], names[7], names[9], names[10], names[13],
                          names[26]),
                         ("start", "exit", "launch", "left_flipper", "right_flipper",
                          "left_magna", "volume_down"))

    def test_what_is_not_one_button_has_no_bit(self) -> None:
        for selector in ("opd:nothing", "opd:button:0", "opd:button:33", "opd:start@hold:500",
                         "key:KeyA", "pad:0/button:1", ""):
            self.assertIsNone(input_registry.opd_bit(selector), selector)
        self.assertEqual(input_registry.opd_selector(input_registry.OPD_PINBALL, 27), "")
        self.assertEqual(input_registry.opd_selector(input_registry.OPD_GENERIC_FIELD, 32), "")


class DescribeTests(unittest.TestCase):
    def test_a_pinball_button_reads_as_what_it_is_for(self) -> None:
        self.assertEqual(input_registry.describe("opd:left_flipper"), "Left Flipper")
        self.assertEqual(input_registry.describe("opd:launch"), "Launch Ball")
        self.assertEqual(input_registry.describe("opd:right_magna"), "Right MagnaSave")

    def test_a_generic_button_reads_by_its_number(self) -> None:
        self.assertEqual(input_registry.describe("opd:button:12"), "Pinball Button 12")

    def test_holds_and_chords_are_named_from_their_parts(self) -> None:
        self.assertEqual(input_registry.describe("opd:exit@hold:1500"), "Exit, held 1.5s")
        self.assertEqual(input_registry.describe("chord(opd:left_flipper+opd:right_flipper)"),
                         "Left Flipper + Right Flipper")

    def test_one_this_build_does_not_know_is_shown_as_stored(self) -> None:
        self.assertEqual(input_registry.describe("opd:plunger"), "opd:plunger")

    def test_a_button_of_the_board_is_a_controller_s(self) -> None:
        self.assertTrue(input_registry.is_pad("opd:start"))
        self.assertTrue(input_registry.is_pad("chord(key:KeyA+opd:button:3)"))
        self.assertTrue(input_registry.capturable("opd:exit@hold:1500"))


class DefaultTests(unittest.TestCase):
    def test_the_board_ships_mapped_as_a_cabinet_is(self) -> None:
        shipped = input_registry.defaults()
        opd = {name: [one for one in bindings if one.startswith("opd:")]
               for name, bindings in shipped.items()}

        self.assertEqual(opd, {
            "previous": ["opd:left_flipper"], "next": ["opd:right_flipper"],
            "page_previous": ["opd:left_magna"], "page_next": ["opd:right_magna"],
            "select": ["opd:start", "opd:launch"], "back": ["opd:exit"],
            "menu": ["opd:fire"], "collection_menu": ["opd:extra_ball"],
            "tutorial": [], "exit": ["opd:exit@hold:1500"], "take_picture": []})
        for action, (role, _key) in input_registry.CABINET_ROLES.items():
            self.assertIn(f"opd:{role}", [input_registry.with_hold(one, 0)
                                          for one in opd[action]], action)

    def test_no_two_actions_want_the_same_press_of_it(self) -> None:
        self.assertEqual(input_registry.collisions(input_registry.defaults()), {})

    def test_a_file_from_before_gets_the_buttons_nothing_else_has(self) -> None:
        stored = {name: [b for b in bindings if not b.startswith("opd:")]
                  for name, bindings in input_registry.defaults().items()}
        stored["menu"] = ["key:KeyM", "opd:left_flipper"]
        stored.pop("tutorial")

        added = input_registry.with_opd_defaults(stored)

        self.assertNotIn("previous", added)
        self.assertEqual(added["menu"], ["key:KeyM", "opd:left_flipper", "opd:fire"])
        self.assertEqual(added["select"], [*stored["select"], "opd:start", "opd:launch"])
        self.assertEqual(added["exit"], [*stored["exit"], "opd:exit@hold:1500"])
        self.assertNotIn("tutorial", added)
        self.assertNotIn("take_picture", added)

    def test_a_file_that_has_them_is_not_changed(self) -> None:
        self.assertEqual(input_registry.with_opd_defaults(input_registry.defaults()), {})


class SettingsFileTests(unittest.TestCase):
    """A settings file of generation 3, written before the board's buttons shipped."""

    def setUp(self) -> None:
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "vpinfe.json"

    def _write(self, schema: int, inputs: dict[str, str]) -> None:
        self.path.write_text(json.dumps({"schema": schema, "settings": {"input": inputs}}),
                             encoding="utf-8")

    def test_gets_them_once_where_nothing_else_has_them(self) -> None:
        self._write(3, {"previous": "key:ArrowLeft", "next": "key:ArrowRight",
                        "select": "key:Enter,opd:left_flipper"})

        config = ConfigStore(str(self.path))

        self.assertEqual(config.config.get("input", "previous"), "key:ArrowLeft")
        self.assertEqual(config.config.get("input", "next"), "key:ArrowRight,opd:right_flipper")
        self.assertEqual(config.config.get("input", "select"),
                         "key:Enter,opd:left_flipper,opd:start,opd:launch")
        config.save()
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["schema"],
                         CONFIG_SCHEMA)

    def test_a_button_taken_off_afterwards_stays_off(self) -> None:
        self._write(CONFIG_SCHEMA, {"next": "key:ArrowRight"})

        config = ConfigStore(str(self.path))

        self.assertEqual(config.config.get("input", "next"), "key:ArrowRight")


class EngineNumberingTests(unittest.TestCase):
    """A Mac asks about pad buttons another engine may number differently; a board's are
    named by what they do."""

    def test_a_board_button_of_its_own_is_not_a_pad_the_engine_numbers(self) -> None:
        self.assertFalse(input_registry.own_pad_bindings({"menu": ["opd:button:3"]}))
        self.assertFalse(input_registry.own_pad_bindings({"back": "opd:tilt"}))

    def test_a_pad_button_of_its_own_still_is(self) -> None:
        self.assertTrue(input_registry.own_pad_bindings({"menu": ["pad:0/button:7"]}))

    def test_a_chord_with_a_pad_button_in_it_still_is(self) -> None:
        self.assertTrue(input_registry.own_pad_bindings(
            {"menu": ["chord(opd:start+pad:0/button:7)"]}))


if __name__ == "__main__":
    unittest.main()
