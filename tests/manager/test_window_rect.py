"""Protects: (b) a theme reads the window bounds as x, y, width, height and can use the size."""

from __future__ import annotations

import unittest

from manager.settings import window_rect


class WindowRectTests(unittest.TestCase):
    def test_four_numbers_are_stored_and_four_empty_boxes_clear_it(self) -> None:
        self.assertEqual(window_rect.joined([10, 20, 1920, 1080]), "10, 20, 1920, 1080")
        self.assertEqual(window_rect.joined([None] * 4), "")

    def test_a_screen_left_of_or_above_the_main_one_is_a_valid_place(self) -> None:
        self.assertEqual(window_rect.joined([-1920, -40, 800, 600]), "-1920, -40, 800, 600")

    def test_a_size_below_one_is_not_stored(self) -> None:
        self.assertIsNone(window_rect.joined([0, 0, 0, 600]))
        self.assertIsNone(window_rect.joined([0, 0, 800, -5]))
        self.assertEqual(window_rect.problem([0, 0, 0, -5]), "manager.window_rect.too_small")

    def test_a_part_filled_set_is_not_stored(self) -> None:
        self.assertIsNone(window_rect.joined([0, 0, 800, None]))
        self.assertEqual(window_rect.problem([0, None, None, None]),
                         "manager.window_rect.incomplete")
