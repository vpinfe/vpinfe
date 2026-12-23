"""Protects: (c) a game's row put back after its media arrived stays in the view that was
narrowed to it, which Just Added, New, Get Media, Missing and Updates each are."""

from __future__ import annotations

import unittest

from manager.library import games


class ARowReadAgain(unittest.TestCase):
    def test_it_keeps_the_marks_the_grids_own_row_carries(self) -> None:
        shown = {"g-1": {"id": "g-1", games.JUST_COLUMN: ["Just Added"],
                         games.NEW_COLUMN: [], games.UNFILLED_COLUMN: ["Get Media"],
                         games.LACKING_COLUMN: ["Missing"], games.UPDATES_COLUMN: []}}

        again = games.carry_marks([{"id": "g-1", "media_wheel": "wheel.png"}], shown)

        self.assertEqual(again[0]["media_wheel"], "wheel.png")
        for column in games.MARK_COLUMNS:
            self.assertEqual(again[0][column], shown["g-1"][column])

    def test_a_game_the_grid_does_not_hold_gains_no_marks(self) -> None:
        again = games.carry_marks([{"id": "g-2"}], {})

        self.assertEqual(again, [{"id": "g-2"}])

    def test_a_new_game_is_marked_just_added_where_the_last_add_made_it(self) -> None:
        again = games.stamp_just_added(games.carry_marks([{"id": "g-2"}], {}), {"g-2"})

        self.assertEqual(again[0][games.JUST_COLUMN], [games.just_added_label()])


if __name__ == "__main__":
    unittest.main()
