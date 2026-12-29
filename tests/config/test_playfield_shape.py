"""Protects: (d) first run: a tall screen with nothing set draws tall, a stored portrait stays."""

from __future__ import annotations

import configparser
import unittest
from types import SimpleNamespace

from common.config.playfield_shape import (
    asks_rotation,
    playfield_shape,
    playfield_shape_of,
    playfield_view,
    playfield_view_of,
    rotation_unchecked,
    shape_after_turn,
)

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


class AsksRotationTests(unittest.TestCase):
    ASKING = dict(wide=True, turn=0, orientation="landscape", checked=False,
                  cabinet=True, apart=False)

    def _asks(self, **changed: object) -> bool:
        return asks_rotation(**{**self.ASKING, **changed})  # type: ignore[arg-type]

    def test_it_asks_when_every_condition_holds(self) -> None:
        self.assertTrue(self._asks())
        self.assertTrue(self._asks(cabinet=False, apart=True))

    def test_it_does_not_ask_without_a_reason_to_think_a_cabinet_is_behind_it(self) -> None:
        self.assertFalse(self._asks(cabinet=False, apart=False))

    def test_any_one_condition_missing_means_it_does_not_ask(self) -> None:
        for name, value in (("wide", False), ("turn", 90), ("orientation", "portrait"),
                            ("checked", True)):
            self.assertFalse(self._asks(**{name: value}), name)


class RotationUncheckedTests(unittest.TestCase):
    def _config(self, displays: dict[str, str],
                **other: dict[str, str]) -> configparser.ConfigParser:
        parser = configparser.ConfigParser()
        parser.read_dict({"Displays": displays, **other})
        return parser

    def _screens(self, *sizes: tuple[int, int]) -> list[SimpleNamespace]:
        return [SimpleNamespace(width=w, height=h) for w, h in sizes]

    def test_a_backglass_on_another_screen_is_a_reason_to_ask(self) -> None:
        parser = self._config({"playfieldscreenid": "0", "bgscreenid": "1"})

        self.assertTrue(rotation_unchecked(parser, self._screens(WIDE, WIDE)))

    def test_a_backglass_on_the_playfield_screen_is_not(self) -> None:
        parser = self._config({"playfieldscreenid": "0", "bgscreenid": "0"})

        self.assertFalse(rotation_unchecked(parser, self._screens(WIDE, WIDE)))

    def test_cabinet_mode_is_a_reason_to_ask(self) -> None:
        parser = self._config({}, presentation={"cab_mode": "true"})

        self.assertTrue(rotation_unchecked(parser, self._screens(WIDE)))

    def test_no_screen_is_never_asked(self) -> None:
        parser = self._config({"bgscreenid": "1"}, presentation={"cab_mode": "true"})

        self.assertFalse(rotation_unchecked(parser, []))

    def test_a_playfield_screen_that_is_not_attached_is_not_asked_about(self) -> None:
        parser = self._config({"playfieldscreenid": "2"}, presentation={"cab_mode": "true"})

        self.assertFalse(rotation_unchecked(parser, self._screens(WIDE)))

    def test_an_answer_stops_the_asking(self) -> None:
        parser = self._config({"bgscreenid": "1"},
                              **{"windows.playfield": {"rotation_checked": "true"}})

        self.assertFalse(rotation_unchecked(parser, self._screens(WIDE, WIDE)))


class PlayfieldViewTests(unittest.TestCase):
    def test_a_named_view_always_wins(self) -> None:
        for view in ("table", "fss", "desktop"):
            for shape in ("portrait", "landscape"):
                self.assertEqual(playfield_view(view, shape), view)

    def test_auto_follows_the_layout_showing(self) -> None:
        self.assertEqual(playfield_view("auto", "portrait"), "table")
        self.assertEqual(playfield_view("auto", "landscape"), "desktop")

    def test_auto_on_a_wide_screen_nobody_has_turned_plays_the_desktop_view(self) -> None:
        parser = configparser.ConfigParser()
        parser.read_dict({"Media": {"playfieldvariant": "auto"}})

        self.assertEqual(playfield_view_of(parser, [SimpleNamespace(width=1920, height=1080)]),
                         "desktop")
        self.assertEqual(playfield_view_of(parser, [SimpleNamespace(width=1080, height=1920)]),
                         "table")


if __name__ == "__main__":
    unittest.main()
