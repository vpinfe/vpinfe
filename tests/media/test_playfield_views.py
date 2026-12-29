"""Protects: (b) what a theme's playfield plays on a device, for each Playfield Media choice."""

from __future__ import annotations

import unittest

from common.media.media_specs import playfield_pick

ALL = {"playfield", "playfield_video", "playfield_fss", "playfield_fss_video",
       "playfield_desktop", "playfield_desktop_video"}


def _plays(view: str, held: set[str]) -> tuple[str | None, str | None]:
    found = held.__contains__
    return (playfield_pick(view, "playfield", lambda one: one if found(one) else None),
            playfield_pick(view, "playfield_video", lambda one: one if found(one) else None))


class PlayfieldViewTests(unittest.TestCase):
    def test_each_view_plays_its_own_art_first(self) -> None:
        self.assertEqual(_plays("table", ALL), ("playfield", "playfield_video"))
        self.assertEqual(_plays("fss", ALL), ("playfield_fss", "playfield_fss_video"))
        self.assertEqual(_plays("desktop", ALL), ("playfield_desktop", "playfield_desktop_video"))

    def test_a_still_never_plays_under_another_views_video(self) -> None:
        held = {"playfield", "playfield_video", "playfield_fss"}

        self.assertEqual(_plays("fss", held), ("playfield_fss", None))

    def test_desktop_falls_back_to_fss_and_then_the_standard_playfield(self) -> None:
        self.assertEqual(_plays("desktop", {"playfield", "playfield_fss"}), ("playfield_fss", None))
        self.assertEqual(_plays("desktop", {"playfield_fss", "playfield_fss_video"}),
                         ("playfield_fss", "playfield_fss_video"))
        self.assertEqual(_plays("desktop", {"playfield", "playfield_video"}),
                         ("playfield", "playfield_video"))

    def test_a_desktop_still_is_not_covered_by_a_later_views_video(self) -> None:
        held = {"playfield_desktop", "playfield_fss_video", "playfield_video"}

        self.assertEqual(_plays("desktop", held), ("playfield_desktop", None))

    def test_standard_falls_back_to_fss_when_it_has_nothing(self) -> None:
        self.assertEqual(_plays("table", {"playfield_fss"}), ("playfield_fss", None))

    def test_an_unknown_choice_plays_the_standard_view(self) -> None:
        self.assertEqual(_plays("night", ALL), ("playfield", "playfield_video"))



class PlayfieldViewNameTests(unittest.TestCase):
    def test_a_theme_is_told_which_view_each_playfield_kind_is(self) -> None:
        from common.media.media_specs import playfield_source

        def source(view: str, held: set[str]) -> tuple[str, str]:
            def found(one: str) -> str | None:
                return one if one in held else None

            return (playfield_source(view, "playfield", found)[1],
                    playfield_source(view, "playfield_video", found)[1])

        self.assertEqual(source("desktop", ALL), ("desktop", "desktop"))
        self.assertEqual(source("desktop", {"playfield_fss", "playfield_video"}), ("fss", ""))
        self.assertEqual(source("fss", {"playfield", "playfield_video"}), ("standard", "standard"))
        self.assertEqual(source("table", set()), ("", ""))


if __name__ == "__main__":
    unittest.main()
