"""Protects: (c) a version in a table's file name became part of its game's folder name.

A new game's folder is the name of the folder the table was dropped in where that names the
same game, else the file's name without a version at the end.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from common.uploads import game_titles
from common.uploads.asset_analyzer_service import analyze_path
from common.uploads.asset_import_service import build_import_plan
from tests.support.swaps import library_of
from tests.support.uploads import make_zip

GAME = "Fish Tales (Williams 1992)"


class FolderNameTests(unittest.TestCase):
    def test_the_dropped_folder_names_the_game(self) -> None:
        self.assertEqual(GAME, game_titles.folder_name(f"{GAME} v2.0", GAME))

    def test_a_folder_of_another_game_is_not_the_name(self) -> None:
        self.assertEqual("Fish Tales", game_titles.folder_name("Fish Tales v2.0", "Downloads"))

    def test_a_version_at_the_end_is_dropped(self) -> None:
        self.assertEqual(GAME, game_titles.folder_name(f"{GAME} v2.0"))
        self.assertEqual("Fish Tales", game_titles.folder_name("Fish Tales 1.2"))

    def test_a_number_that_is_part_of_the_title_stays(self) -> None:
        self.assertEqual("Terminator 2", game_titles.folder_name("Terminator 2"))


class PlanTests(unittest.TestCase):
    def _plan(self, members: list[str]):
        with TemporaryDirectory() as tmp:
            library_of(self, {})
            zip_path = Path(tmp) / "drop.zip"
            make_zip(zip_path, members)
            return build_import_plan(analyze_path(zip_path), allow_new_game=True,
                                     games_path=str(Path(tmp) / "tables"))

    def test_a_folder_holding_a_versioned_table_makes_the_folders_name(self) -> None:
        plan = self._plan([f"{GAME}/{GAME} v2.0.vpx"])

        self.assertEqual(GAME, plan.new_game_dir_name)

    def test_a_loose_versioned_table_makes_a_folder_without_the_version(self) -> None:
        plan = self._plan([f"{GAME} v2.0.vpx"])

        self.assertEqual(GAME, plan.new_game_dir_name)


if __name__ == "__main__":
    unittest.main()
