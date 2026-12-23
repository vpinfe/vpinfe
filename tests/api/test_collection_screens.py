"""Protects: (b) the backgrounds a theme names for the other screens are read as the promise says.

A name is a file of the right type inside the theme's folder or it is nothing, a theme can turn
core's behavior off, and the person's choices decide what each screen shows.
"""

from __future__ import annotations

import configparser
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from common.media import theme_collection_screens
from frontend import config_api
from manager.settings import collection_screens


def _config(**presentation: str) -> configparser.ConfigParser:
    parsed = configparser.ConfigParser()
    parsed["presentation"] = presentation
    return parsed


class FilesTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        (self.folder / "art").mkdir()
        for name in ("art/top.mp4", "art/glass.png", "art/notes.txt"):
            (self.folder / name).write_bytes(b"x")

    def _named(self, **named: str) -> dict[str, str]:
        return theme_collection_screens.files(
            self.folder, {"collection_screens": named})

    def test_a_file_of_the_right_type_in_the_folder_is_named(self) -> None:
        found = self._named(topper="art/top.mp4", backglass="art/glass.png")
        self.assertEqual(found["topper"], "art/top.mp4")
        self.assertEqual(found["backglass"], "art/glass.png")
        self.assertEqual(found["scoreview"], "")

    def test_a_name_that_is_not_one_is_ignored(self) -> None:
        found = self._named(topper="art/missing.mp4", backglass="art/notes.txt",
                            scoreview="../glass.png", playfield="/etc/hosts")
        self.assertEqual(set(found.values()), {""})

    def test_a_link_out_of_the_folder_is_ignored(self) -> None:
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        target = Path(outside.name) / "glass.png"
        target.write_bytes(b"x")
        try:
            (self.folder / "link.png").symlink_to(target)
        except OSError:
            self.skipTest("links need a privilege on this system")
        self.assertEqual(self._named(topper="link.png")["topper"], "")

    def test_a_theme_that_says_nothing_names_nothing(self) -> None:
        self.assertEqual(set(theme_collection_screens.files(self.folder, {}).values()), {""})
        self.assertFalse(theme_collection_screens.draws_its_own({}))

    def test_enabled_false_is_a_theme_drawing_its_own(self) -> None:
        self.assertTrue(theme_collection_screens.draws_its_own(
            {"collection_screens": {"enabled": False}}))


class CollectionScreensTests(unittest.TestCase):
    NAMED = {"topper": "art/top.mp4", "backglass": "", "scoreview": "art/glass.png",
             "playfield": "art/field.png"}

    def _read(self, named: dict[str, str] | None = None, *, own: bool = False,
              **presentation: str) -> dict:
        with mock.patch.object(config_api, "_theme_collection_screens",
                               return_value=("Neon Nights", named or self.NAMED, own)):
            return config_api.get_collection_screens(_config(**presentation))

    def test_the_theme_background_is_used_where_it_has_one_and_the_rest_choice_elsewhere(
            self) -> None:
        got = self._read()
        self.assertEqual(got["screens"]["topper"], {
            "show": "theme", "url": "/themes/Neon%20Nights/art/top.mp4", "video": True})
        self.assertEqual(got["screens"]["backglass"], {"show": "dim"})
        self.assertFalse(got["screens"]["scoreview"]["video"])
        self.assertEqual(got["playfield"]["url"], "/themes/Neon%20Nights/art/field.png")

    def test_the_rest_choice_is_the_one_the_person_made(self) -> None:
        got = self._read(collection_screens_fallback="black")
        self.assertEqual(got["screens"]["backglass"], {"show": "black"})

    def test_a_first_choice_other_than_the_theme_applies_to_every_screen(self) -> None:
        got = self._read(collection_screens="keep", collection_screens_fallback="black")
        self.assertEqual({one["show"] for one in got["screens"].values()}, {"keep"})

    def test_a_theme_that_draws_its_own_gives_nothing(self) -> None:
        self.assertEqual(self._read(own=True),
                         {"enabled": False, "screens": {}, "playfield": None})

    def test_a_word_that_is_not_a_choice_is_the_default(self) -> None:
        got = self._read(collection_screens="sepia", collection_screens_fallback="theme")
        self.assertEqual(got["screens"]["backglass"], {"show": "dim"})

    def test_a_score_view_that_shows_nothing_is_left_alone(self) -> None:
        got = self._read(scoreview_shows="nothing")
        self.assertEqual(got["screens"]["scoreview"], {"show": "keep"})


def _row(shows: dict[str, str] | None = None, *, own: bool = False, two_x: bool = False,
         writable: bool = True, **presentation: str) -> collection_screens.CollectionScreens:
    listing = {"themes": [{"name": "Neon", "active": True, "collection_screens": {
        "screens": shows or {}, "own": own, "two_x": two_x}}]}
    return collection_screens.CollectionScreens(
        {"presentation": presentation}, listing, writable=writable)


class TheManagerRowsTests(unittest.TestCase):
    def test_a_theme_with_every_background_says_so(self) -> None:
        row = _row({"topper": "a.png", "backglass": "b.png", "scoreview": "c.png"})
        self.assertIn("Neon", row.words())
        self.assertFalse(row.locked())

    def test_a_theme_with_some_names_the_screens_it_lacks(self) -> None:
        row = _row({"topper": "a.png"})
        self.assertIn("back", row.words().lower())
        self.assertNotIn("top", row.words().lower().split("none for the")[-1])

    def test_a_theme_with_none_says_so(self) -> None:
        self.assertIn("no backgrounds", _row().words())

    def test_a_theme_that_draws_its_own_or_is_for_2x_locks_both_rows(self) -> None:
        for name, row in (("own", _row(own=True)), ("two_x", _row(two_x=True))):
            with self.subTest(flag=name):
                self.assertTrue(row.locked())
                self.assertIn("Neon", row.words())

    def test_a_first_choice_other_than_the_theme_has_nothing_to_say(self) -> None:
        self.assertEqual(_row(collection_screens="black").words(), "")

    def test_a_file_that_cannot_be_written_locks_both_rows(self) -> None:
        self.assertTrue(_row(writable=False).locked())


if __name__ == "__main__":
    unittest.main()
