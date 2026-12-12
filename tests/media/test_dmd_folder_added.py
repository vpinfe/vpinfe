"""Protects: (d) a DMD folder added to a table is placed where the table's script looks for it.

A script reads its DMD artwork from a folder beside the table, by the folder's name, so a
folder that lost or changed its name on the way in leaves the table playing without it.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from common.i18n import t
from common.uploads import arrival, asset_import_service
from common.uploads.asset_analyzer_service import analyze_path
from common.uploads.asset_import_service import (
    ImportPlan,
    build_import_plan,
    execute_import_plan,
)
from tests.support.library import fake_game, game_info
from tests.support.saved import save_record
from tests.support.swaps import library_of
from tests.support.uploads import make_zip


class _Game(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.game = self.root / "Foo (Bar 1999)"
        self.game.mkdir()
        (self.game / "Foo.vpx").write_bytes(b"x")
        self.source = self.root / "incoming"
        self.source.mkdir()

    def script_names(self, *dmd: str) -> None:
        """The game's record, holding a table whose script names these DMD folders."""
        table = {"id": "t1", "filename": "Foo.vpx", "script_folders": {"dmd": list(dmd)}}
        info = game_info("Foo", game_id="Foo00000001", tables={"t1": table})
        save_record(self.game / "Foo (Bar 1999).info", info)
        library_of(self, {"Foo00000001": fake_game(self.game, self.game.name, meta=info)})

    def drop(self, *members: str, picked: str = "") -> ImportPlan:
        for member in members:
            path = self.source / member
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"x" * 16)
        found = arrival.read(self.source, game_dir=self.game, asset_kind="dmd_content")
        return arrival.plan(found, game_dir=self.game, picked_folder=picked)

    def landed(self, built: ImportPlan) -> set[str]:
        with mock.patch.object(asset_import_service, "refresh_game"):
            execute_import_plan(built, self.source)
        return {path.relative_to(self.game).as_posix()
                for path in self.game.rglob("*")
                if path.is_file() and path.suffix not in {".vpx", ".info"}}


class DmdFolderTests(_Game):
    def test_a_folder_added_to_the_dmd_row_keeps_its_name(self) -> None:
        built = self.drop("MFDOOMDMD/a.png", "MFDOOMDMD/b.png")

        self.assertEqual(self.landed(built), {"MFDOOMDMD/a.png", "MFDOOMDMD/b.png"})

    def test_a_picked_folder_keeps_its_name(self) -> None:
        built = self.drop("a.png", "sub/b.png", picked="Foo.UltraDMD")

        self.assertEqual(self.landed(built), {"Foo.UltraDMD/a.png", "Foo.UltraDMD/sub/b.png"})

    def test_a_picked_folder_keeps_its_name_when_everything_in_it_is_in_one_subfolder(self) -> None:
        built = self.drop("sub/a.png", "sub/b.png", picked="Foo.UltraDMD")

        self.assertEqual(self.landed(built),
                         {"Foo.UltraDMD/sub/a.png", "Foo.UltraDMD/sub/b.png"})

    def test_a_file_beside_the_dmd_folder_is_not_put_inside_it(self) -> None:
        built = self.drop("Wrap/Foo.UltraDMD/a.png", "Wrap/readme.txt", "notes.txt")

        self.assertEqual(self.landed(built), {"Foo.UltraDMD/a.png"})

    def test_files_beside_several_dmd_folders_are_left_out(self) -> None:
        built = self.drop("Pack/One.UltraDMD/a.png", "Pack/Two.FlexDMD/b.png", "Pack/readme.txt")

        self.assertEqual(self.landed(built), {"One.UltraDMD/a.png", "Two.FlexDMD/b.png"})

    def test_files_with_no_folder_take_the_one_name_the_script_gives(self) -> None:
        self.script_names("MFDOOMDMD")

        built = self.drop("a.png", "b.png")

        self.assertEqual(self.landed(built), {"MFDOOMDMD/a.png", "MFDOOMDMD/b.png"})

    def test_files_with_no_folder_and_a_script_with_two_names_are_refused(self) -> None:
        self.script_names("One", "Two")

        built = self.drop("a.png")

        self.assertEqual(built.items, ())
        self.assertEqual([one.reason for one in built.blocked],
                         [t("error.uploads.dmd_needs_name")])

    def test_files_with_no_folder_and_a_wildcard_name_are_refused(self) -> None:
        self.script_names("MFDOOM*")

        built = self.drop("a.png")

        self.assertEqual([one.reason for one in built.blocked],
                         [t("error.uploads.dmd_needs_name")])

    def test_a_dmd_folder_inside_a_wrapper_is_named_for_itself(self) -> None:
        built = self.drop("Downloads/Foo.FlexDMD/a.png")

        self.assertEqual(self.landed(built), {"Foo.FlexDMD/a.png"})

    def test_a_wrapper_holding_several_dmd_folders_keeps_each_name(self) -> None:
        built = self.drop("Pack/One.UltraDMD/a.png", "Pack/Two.FlexDMD/b.png")

        self.assertEqual(self.landed(built), {"One.UltraDMD/a.png", "Two.FlexDMD/b.png"})


class DroppedAmongOtherFilesTests(_Game):
    def test_a_folder_ending_in_a_dmd_suffix_is_found_without_being_asked_for(self) -> None:
        make_zip(self.root / "drop.zip", ["Foo.UltraDMD/a.png", "Foo.UltraDMD/b.mp4",
                                          "Foo.directb2s"])

        analysis = analyze_path(self.root / "drop.zip")
        built = build_import_plan(analysis, game_dir=self.game)

        self.assertIn("dmd_content", {one.kind for one in analysis.assets})
        self.assertEqual(sorted(Path(item.destination).relative_to(self.game).as_posix()
                                for item in built.items if item.asset.kind == "dmd_content"),
                         ["Foo.UltraDMD"])

    def test_the_videos_in_a_dmd_folder_are_not_taken_for_a_pup_pack(self) -> None:
        make_zip(self.root / "drop.zip", [f"Foo.FlexDMD/s{n}/v.mp4" for n in range(12)])

        analysis = analyze_path(self.root / "drop.zip")

        self.assertEqual({one.kind for one in analysis.assets}, {"dmd_content"})


if __name__ == "__main__":
    unittest.main()
