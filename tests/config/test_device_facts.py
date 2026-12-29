"""Protects: (b) a theme's `shown` rule for a layout or a screen is judged by the playfield's
shape and by which parts have a screen of their own, and by nothing when no screen is seen."""

from __future__ import annotations

import configparser
import unittest
from types import SimpleNamespace

from common.config.device_facts import device_facts


def _screen(width: int, height: int) -> SimpleNamespace:
    return SimpleNamespace(width=width, height=height)


def _config(**displays: str) -> configparser.ConfigParser:
    parser = configparser.ConfigParser()
    parser.read_dict({"Displays": displays})
    return parser


class DeviceFactsTests(unittest.TestCase):
    def test_a_tall_playfield_is_the_cabinet_layout_and_a_wide_one_the_desktop(self) -> None:
        self.assertEqual("cabinet", device_facts(_config(), [_screen(1080, 1920)]).layout)
        self.assertEqual("desktop", device_facts(_config(), [_screen(1920, 1080)]).layout)

    def test_a_turn_of_the_wide_screen_makes_it_a_cabinet(self) -> None:
        facts = device_facts(_config(playfieldrotation="90"), [_screen(1920, 1080)])
        self.assertEqual("cabinet", facts.layout)

    def test_no_screen_seen_says_nothing_of_the_layout(self) -> None:
        self.assertIsNone(device_facts(_config(), []).layout)

    def test_a_part_has_a_screen_only_when_one_is_set_for_it(self) -> None:
        facts = device_facts(_config(bgscreenid="1", dmdscreenid=""), [_screen(1920, 1080)])
        self.assertEqual(frozenset({"backglass"}), facts.screens)


if __name__ == "__main__":
    unittest.main()
