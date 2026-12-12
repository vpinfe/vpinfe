"""Protects: (c) a table dropped on the library is refused when a game holds only media.

A table whose file name is the folder of a game already in the library goes into that game,
whichever library folder holds it, instead of planning a second game under the same name.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from common.uploads.asset_analyzer_service import analyze_path
from common.uploads.asset_import_service import build_import_plan, execute_import_plan
from common.uploads.upload_ops import _analysis_to_dict
from tests.support.library import fake_game, game_info
from tests.support.saved import save_record
from tests.support.swaps import library_of
from tests.support.uploads import make_zip

NAME = "Foo (Williams 1990)"


class TableNamesAGameTests(unittest.TestCase):
    def _library(self, tmp: str, *, with_table: bool) -> tuple[Path, Path]:
        game_dir = Path(tmp) / "elsewhere" / NAME
        (game_dir / "media").mkdir(parents=True)
        (game_dir / "media" / "bg.png").write_bytes(b"x")
        meta = game_info("Foo", game_id="Foo00000001")
        if with_table:
            (game_dir / "Old.vpx").write_bytes(b"x")
            meta = game_info("Foo", game_id="Foo00000001", tables={
                "t1": {"id": "t1", "filename": "Old.vpx"}})
        save_record(game_dir / f"{NAME}.info", meta)
        library_of(self, {"Foo00000001": fake_game(game_dir, game_dir.name, meta=meta)})
        zip_path = Path(tmp) / "drop.zip"
        make_zip(zip_path, [f"{NAME}.vpx", f"{NAME}.ini"])
        return game_dir, zip_path

    def test_a_game_with_only_media_takes_the_table(self):
        with TemporaryDirectory() as tmp:
            game_dir, zip_path = self._library(tmp, with_table=False)
            analysis = analyze_path(zip_path)
            self.assertEqual(_analysis_to_dict(analysis)["names_game"], "Foo00000001")
            plan = build_import_plan(analysis, allow_new_game=True,
                                     games_path=str(Path(tmp) / "tables"))
            self.assertEqual(plan.new_game_dir_name, "")
            with mock.patch("common.uploads.asset_import_service.refresh_game"):
                execute_import_plan(plan, zip_path)
            self.assertTrue((game_dir / f"{NAME}.vpx").is_file())
            self.assertTrue((game_dir / "media" / "bg.png").is_file())

    def test_a_game_that_has_a_table_is_the_one_planned(self):
        with TemporaryDirectory() as tmp:
            game_dir, zip_path = self._library(tmp, with_table=True)
            plan = build_import_plan(analyze_path(zip_path), allow_new_game=True,
                                     games_path=str(Path(tmp) / "tables"))
            self.assertEqual(plan.game_dir, str(game_dir))
            self.assertEqual(plan.new_game_dir_name, "")

    def test_a_caller_that_names_the_new_folder_gets_a_new_game(self):
        with TemporaryDirectory() as tmp:
            _, zip_path = self._library(tmp, with_table=False)
            plan = build_import_plan(analyze_path(zip_path), allow_new_game=True,
                                     games_path=str(Path(tmp) / "tables"), join_named=False)
            self.assertEqual(plan.new_game_dir_name, NAME)

    def test_a_table_with_no_game_of_its_name_is_a_new_game(self):
        with TemporaryDirectory() as tmp:
            self._library(tmp, with_table=False)
            other = Path(tmp) / "Bar.zip"
            make_zip(other, ["Bar.vpx"])
            analysis = analyze_path(other)
            self.assertEqual(_analysis_to_dict(analysis)["names_game"], "")
            plan = build_import_plan(analysis, allow_new_game=True,
                                     games_path=str(Path(tmp) / "tables"))
            self.assertEqual(plan.new_game_dir_name, "Bar")


if __name__ == "__main__":
    unittest.main()
