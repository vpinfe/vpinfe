"""Protects: (d) a cabinet whose buttons stop working once the Bezel Opening frame closes."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest import mock

from frontend import opening_card

SCREEN = SimpleNamespace(number=2, name="", width=1080, height=1920, x=0, y=0)
RECT = [100, 200, 300, 400]


def _window() -> mock.Mock:
    return mock.Mock(**{"poll.return_value": None})


class CloseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.manager = self.enterContext(
            mock.patch.object(opening_card.webkit_manager, "make_manager"))
        self.launch = self.enterContext(mock.patch.object(opening_card.screen_numbers, "launch"))
        self.enterContext(mock.patch.object(opening_card.screen_numbers, "place_all"))
        self.enterContext(mock.patch.object(opening_card.screen_numbers, "take_focus"))
        self.enterContext(mock.patch.object(opening_card.screen_numbers, "report"))
        self.refocus = self.enterContext(mock.patch.object(opening_card.screen_numbers, "refocus"))
        self.enterContext(mock.patch.object(opening_card.screen_numbers, "window_commands",
                                            return_value=None))
        self.enterContext(mock.patch.object(opening_card.screen_numbers, "focused",
                                            return_value="view-9"))
        self.enterContext(mock.patch.object(opening_card, "_watch"))
        self.launch.side_effect = lambda _manager, screen, url, keys=False: (
            screen, _window(), mock.Mock())
        self.addCleanup(opening_card.close)

    def test_closing_the_frame_gives_the_keyboard_back(self) -> None:
        opening_card.show(SCREEN, RECT)
        self.refocus.assert_not_called()

        opening_card.close()

        self.manager.return_value.terminate_all.assert_called_once_with()
        self.refocus.assert_called_once_with(None, "view-9")

    def test_closing_with_no_frame_open_gives_nothing_back(self) -> None:
        opening_card.close()

        self.refocus.assert_not_called()

    def test_a_frame_that_fails_to_open_still_gives_the_keyboard_back(self) -> None:
        self.launch.side_effect = OSError("no display")

        with self.assertRaises(OSError):
            opening_card.show(SCREEN, RECT)

        self.refocus.assert_called_once_with(None, "view-9")
