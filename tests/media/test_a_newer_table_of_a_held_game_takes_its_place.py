"""Protects: (a) a table is not turned away or made a second game when the library has it.

A table that is a later version of a game the library holds is a table for that game. One
with a file name the game already has takes the place of that file, and one that is the same
file byte for byte is refused by name.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from common.uploads import upload_ops
from common.uploads.asset_analyzer_service import analyze_path
from common.uploads.asset_import_service import build_import_plan, existing_game_for
from tests.support.library import fake_game, game_info
from tests.support.saved import save_record
from tests.support.swaps import library_of
from tests.support.uploads import make_zip

NAME = "Diamond Lady (Gottlieb 1988)"


class _Held(unittest.TestCase):
    def _game(self, tmp: str, held: bytes = b"y" * 16) -> Path:
        folder = Path(tmp) / "tables" / NAME
        folder.mkdir(parents=True)
        (folder / f"{NAME}.vpx").write_bytes(held)
        meta = game_info("Diamond Lady", game_id="Diamond00001", tables={
            "t1": {"id": "t1", "filename": f"{NAME}.vpx"}})
        save_record(folder / f"{NAME}.info", meta)
        library_of(self, {"Diamond00001": fake_game(folder, folder.name, meta=meta)})
        return folder

    def _drop(self, tmp: str, *names: str) -> Path:
        path = Path(tmp) / "drop.zip"
        make_zip(path, list(names))
        return path


class ANewerVersionIsATableOfTheGameTests(_Held):
    def test_a_version_of_the_title_names_the_game(self) -> None:
        with TemporaryDirectory() as tmp:
            folder = self._game(tmp)
            drop = self._drop(tmp, "Diamond Lady (Gottlieb 1988) v1.1.vpx")

            found = existing_game_for(analyze_path(drop))

            self.assertEqual(found, ("Diamond00001", folder))

    def test_a_title_that_only_starts_the_same_does_not(self) -> None:
        with TemporaryDirectory() as tmp:
            self._game(tmp)
            drop = self._drop(tmp, "Diamond Lady Deluxe (Gottlieb 1989).vpx")

            self.assertIsNone(existing_game_for(analyze_path(drop)))


class ATableWithTheNameOfOneHeldTests(_Held):
    def test_it_takes_the_place_of_that_table_though_a_second_was_asked_for(self) -> None:
        with TemporaryDirectory() as tmp:
            folder = self._game(tmp)
            drop = self._drop(tmp, f"{NAME}.vpx")

            plan = build_import_plan(analyze_path(drop), game_dir=folder, add_table=True)

            self.assertEqual([one.action for one in plan.items], ["replace_vpx"])
            self.assertEqual(plan.blocked, ())

    def test_the_same_file_is_refused_by_name(self) -> None:
        with TemporaryDirectory() as tmp:
            folder = self._game(tmp, held=b"x" * 16)
            drop = self._drop(tmp, f"{NAME}.vpx")
            plan = build_import_plan(analyze_path(drop), game_dir=folder)

            narrowed = upload_ops._without_the_unchanged(plan, drop)

            self.assertEqual(narrowed.items, ())
            self.assertEqual([one.reason for one in narrowed.blocked],
                             [f"{NAME}.vpx is already in the library"])

    def test_a_changed_file_is_kept(self) -> None:
        with TemporaryDirectory() as tmp:
            folder = self._game(tmp)
            drop = self._drop(tmp, f"{NAME}.vpx")
            plan = build_import_plan(analyze_path(drop), game_dir=folder)

            self.assertEqual(upload_ops._without_the_unchanged(plan, drop), plan)

    def test_the_choice_says_the_name_is_held_so_keep_both_is_not_offered(self) -> None:
        from manager.library.import_swap import Swapping

        with TemporaryDirectory() as tmp:
            folder = self._game(tmp)
            drop = self._drop(tmp, f"{NAME}.vpx")
            plan = build_import_plan(analyze_path(drop), game_dir=folder, add_table=True)

            choice = upload_ops._choice_of(plan)
            assert choice is not None
            swapping = Swapping.of(choice, keep_first=True)

            self.assertTrue(choice["same_name"])
            assert swapping is not None
            self.assertTrue(swapping.replace)

    def test_a_table_of_another_name_still_offers_keep_both(self) -> None:
        with TemporaryDirectory() as tmp:
            folder = self._game(tmp)
            drop = self._drop(tmp, "Another Name.vpx")
            plan = build_import_plan(analyze_path(drop), game_dir=folder, add_table=True)

            choice = upload_ops._choice_of(plan)
            assert choice is not None
            self.assertFalse(choice["same_name"])


if __name__ == "__main__":
    unittest.main()
