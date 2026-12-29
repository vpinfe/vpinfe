"""Protects: (d) a tall screen with nothing set draws tall, and a stored portrait never changes."""

from __future__ import annotations

import configparser
import unittest
from types import SimpleNamespace

from common.config.playfield_shape import playfield_shape, playfield_shape_of, shape_after_turn

WIDE = (1920, 1080)
TALL = (1080, 1920)


def _shape(stored: str, rotation: int, screen: tuple[int, int] | None) -> str:
    width, height = screen if screen else (None, None)
    return playfield_shape(stored, rotation, width, height)


class ShapeTableTests(unittest.TestCase):
    def test_a_tall_screen_with_no_turn_is_drawn_tall_though_landscape_is_stored(self) -> None:
        self.assertEqual(_shape("landscape", 0, TALL), "portrait")

    def test_a_wide_screen_that_vpinfe_turns_a_quarter_is_drawn_tall(self) -> None:
        for turn in (90, 270):
            self.assertEqual(_shape("landscape", turn, WIDE), "portrait")

    def test_a_tall_screen_that_vpinfe_turns_a_quarter_is_drawn_wide(self) -> None:
        for turn in (90, 270):
            self.assertEqual(_shape("landscape", turn, TALL), "landscape")

    def test_a_wide_screen_with_no_turn_is_a_desktop(self) -> None:
        self.assertEqual(_shape("landscape", 0, WIDE), "landscape")

    def test_a_stored_portrait_is_kept_whatever_the_screen_says(self) -> None:
        for screen in (WIDE, TALL, None):
            for turn in (0, 90, 180, 270):
                self.assertEqual(_shape("portrait", turn, screen), "portrait")

    def test_with_no_screen_to_see_the_stored_value_stands(self) -> None:
        for stored in ("landscape", "portrait"):
            self.assertEqual(_shape(stored, 0, None), stored)
            self.assertEqual(_shape(stored, 90, None), stored)

    def test_a_square_screen_says_nothing_so_the_stored_value_stands(self) -> None:
        self.assertEqual(_shape("landscape", 90, (1080, 1080)), "landscape")

    def test_a_half_turn_does_not_change_the_shape(self) -> None:
        self.assertEqual(shape_after_turn(*WIDE, 180), "landscape")
        self.assertEqual(shape_after_turn(*TALL, 180), "portrait")


class FromAConfigTests(unittest.TestCase):
    def _config(self, **displays: str) -> configparser.ConfigParser:
        parser = configparser.ConfigParser()
        parser.read_dict({"Displays": displays})
        return parser

    def _screens(self, *sizes: tuple[int, int]) -> list[SimpleNamespace]:
        return [SimpleNamespace(width=w, height=h) for w, h in sizes]

    def test_it_measures_the_screen_playfield_is_on(self) -> None:
        parser = self._config(playfieldscreenid="1")

        self.assertEqual(playfield_shape_of(parser, self._screens(WIDE, TALL)), "portrait")
        self.assertEqual(playfield_shape_of(parser, self._screens(TALL, WIDE)), "landscape")

    def test_a_screen_number_past_the_last_falls_back_to_the_first(self) -> None:
        parser = self._config(playfieldscreenid="5")

        self.assertEqual(playfield_shape_of(parser, self._screens(TALL)), "portrait")

    def test_no_screens_at_all_gives_the_stored_value(self) -> None:
        parser = self._config(playfieldorientation="landscape")

        self.assertEqual(playfield_shape_of(parser, []), "landscape")


if __name__ == "__main__":
    unittest.main()
