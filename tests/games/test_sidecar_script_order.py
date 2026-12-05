"""Protects: (d, e) the script a table runs is the one that is read and the one that is carried.

A table whose fixed script sits in `scripts/`, or is named for its folder, plays that script,
so reading the one inside the table finds the wrong ROM and folders and an import leaves the
fix behind.  The player matches names without regard to case on every system, so these are
written with the case changed.
"""

from __future__ import annotations

import contextlib
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from common.games import game_service
from common.games.formats.vpx_parser import VPXParser, find_sidecar_script


class SidecarScriptTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self.folder = root / "Old Name"
        self.folder.mkdir()
        self.table = self.folder / "Table.vpx"
        self.table.write_bytes(b"")

    def script(self, *parts: str) -> Path:
        path = self.folder.joinpath(*parts)
        path.parent.mkdir(exist_ok=True)
        path.write_text(f"' {'/'.join(parts)}\n", encoding="utf-8")
        return path

    def test_nothing_beside_the_table_finds_nothing(self) -> None:
        self.assertIsNone(find_sidecar_script(self.table))

    def test_the_table_s_own_name_comes_first(self) -> None:
        self.script("Old Name.vbs")
        self.script("scripts", "Table.vbs")
        self.script("user", "Table.vbs")
        own = self.script("Table.vbs")

        self.assertEqual(find_sidecar_script(self.table), own)

    def test_user_comes_before_scripts(self) -> None:
        self.script("Old Name.vbs")
        self.script("scripts", "Table.vbs")
        wanted = self.script("user", "Table.vbs")

        self.assertEqual(find_sidecar_script(self.table), wanted)

    def test_scripts_comes_before_the_folder_s_name(self) -> None:
        self.script("Old Name.vbs")
        wanted = self.script("scripts", "Table.vbs")

        self.assertEqual(find_sidecar_script(self.table), wanted)

    def test_the_folder_s_name_comes_last(self) -> None:
        wanted = self.script("Old Name.vbs")

        self.assertEqual(find_sidecar_script(self.table), wanted)

    def test_case_is_ignored_in_the_name_and_in_the_folder(self) -> None:
        wanted = self.script("SCRIPTS", "TABLE.VBS")

        self.assertEqual(find_sidecar_script(self.table), wanted)
        self.assertEqual(find_sidecar_script(self.folder / "table.VPX"), wanted)

    def test_a_script_for_another_table_is_not_this_one(self) -> None:
        self.script("Other.vbs")
        self.script("scripts", "Other.vbs")

        self.assertIsNone(find_sidecar_script(self.table))

    def test_a_folder_called_for_the_script_is_not_one(self) -> None:
        (self.folder / "Table.vbs").mkdir()

        self.assertIsNone(find_sidecar_script(self.table))

    def test_the_script_read_is_the_one_found(self) -> None:
        self.script("scripts", "Table.vbs").write_text('Const cGameName = "fixed"\n',
                                                       encoding="utf-8")
        values = {"game_data": 'Const cGameName = "inside"'}

        parser = VPXParser()
        parser.load_sidecar_vb_code(str(self.table), values)
        parser.extract_rom_name(values)

        self.assertEqual(values["rom"], "fixed")


class CarriedScriptTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = self.root = Path(self._tmp.name)
        self.source = root / "Tables" / "Old Name"
        self.source.mkdir(parents=True)
        self.table = self.source / "Table.vpx"
        self.table.write_bytes(b"table")
        self.game = root / "Library" / "New Name"
        self.game.mkdir(parents=True)

    def bring(self, move: bool = False) -> dict:
        with mock.patch("common.games.library_enrichment.read_one", return_value=None):
            return game_service.add_table_file(self.game, self.table, "tbl0000001", move=move)

    def test_a_script_named_for_the_old_folder_takes_the_table_s_name(self) -> None:
        (self.source / "Old Name.vbs").write_text("fixed", encoding="utf-8")

        found = self.bring()

        self.assertEqual((self.game / "Table.vbs").read_text(encoding="utf-8"), "fixed")
        self.assertFalse((self.game / "Old Name.vbs").exists())
        self.assertEqual(found["companions"], ["Table.vbs"])

    def test_a_script_in_scripts_keeps_its_folder(self) -> None:
        (self.source / "scripts").mkdir()
        (self.source / "scripts" / "table.VBS").write_text("fixed", encoding="utf-8")

        found = self.bring()

        self.assertEqual((self.game / "scripts" / "Table.vbs").read_text(encoding="utf-8"),
                         "fixed")
        self.assertEqual(found["companions"], ["scripts/Table.vbs"])

    def test_only_the_script_the_player_runs_comes(self) -> None:
        (self.source / "Old Name.vbs").write_text("shadowed", encoding="utf-8")
        (self.source / "user").mkdir()
        (self.source / "user" / "Table.vbs").write_text("runs", encoding="utf-8")

        self.bring()

        self.assertEqual((self.game / "user" / "Table.vbs").read_text(encoding="utf-8"), "runs")
        self.assertFalse((self.game / "Table.vbs").exists())
        self.assertFalse((self.game / "Old Name.vbs").exists())

    def test_a_script_beside_the_table_is_carried_once(self) -> None:
        (self.source / "Table.vbs").write_text("fixed", encoding="utf-8")

        self.assertEqual(self.bring()["companions"], ["Table.vbs"])

    def test_a_moved_table_takes_the_script_named_for_its_own_stem(self) -> None:
        (self.source / "scripts").mkdir()
        (self.source / "scripts" / "Table.vbs").write_text("runs", encoding="utf-8")

        self.bring(move=True)

        self.assertFalse((self.source / "scripts" / "Table.vbs").exists())
        self.assertTrue((self.game / "scripts" / "Table.vbs").exists())

    def test_what_the_table_says_is_read_again_once_its_script_is_there(self) -> None:
        (self.source / "Old Name.vbs").write_text("fixed", encoding="utf-8")

        def read(landing: Path) -> dict:
            fixed = (landing.parent / "Table.vbs").exists()
            return {"rom": "fixed" if fixed else "inside", "game_data": ""}

        with mock.patch("common.games.library_enrichment.read_one", side_effect=read):
            found = game_service.add_table_file(self.game, self.table, "tbl0000001")

        self.assertEqual(found["rom"], "fixed")

    def test_a_relative_path_carries_the_script_once_and_in_place(self) -> None:
        (self.source / "Old Name.vbs").write_text("fixed", encoding="utf-8")
        (self.source / "scripts").mkdir()
        (self.source / "scripts" / "Table.vbs").write_text("runs", encoding="utf-8")
        relative = self.table.relative_to(self.root)

        with contextlib.chdir(self.root):
            found = game_service.companions_beside(relative)

        self.assertEqual([one.as_posix() for one in found],
                         [(relative.parent / "scripts" / "Table.vbs").as_posix()])
        self.assertEqual(game_service.companion_target(relative, found[0]).as_posix(),
                         "scripts/Table.vbs")

    def test_a_relative_path_gives_the_folder_s_script_the_table_s_name(self) -> None:
        (self.source / "Old Name.vbs").write_text("fixed", encoding="utf-8")
        relative = self.table.relative_to(self.root)

        with contextlib.chdir(self.root):
            found = game_service.companions_beside(relative)

        self.assertEqual(game_service.companion_target(relative, found[0]).as_posix(),
                         "Table.vbs")

    def test_a_moved_table_leaves_the_script_its_neighbours_share(self) -> None:
        (self.source / "Old Name.vbs").write_text("shared", encoding="utf-8")
        (self.source / "Other.vpx").write_bytes(b"other")

        self.bring(move=True)

        self.assertTrue((self.source / "Old Name.vbs").exists())
        self.assertEqual((self.game / "Table.vbs").read_text(encoding="utf-8"), "shared")

    def test_a_script_in_scripts_counts_as_brought_for_a_swap(self) -> None:
        from common.games import table_swap

        (self.source / "scripts").mkdir()
        (self.source / "scripts" / "Table.vbs").write_text("runs", encoding="utf-8")

        self.assertIn("script", table_swap.brought(self.table))

    def test_the_count_beforehand_agrees_with_what_comes(self) -> None:
        (self.source / "Old Name.vbs").write_text("fixed", encoding="utf-8")

        self.assertEqual([one.name for one in game_service.companions_beside(self.table)],
                         ["Old Name.vbs"])


if __name__ == "__main__":
    unittest.main()
