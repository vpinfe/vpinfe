"""Protects: (a) a table replaced that the person meant to keep beside the other.

A drop holding a newer table for each of two games the library holds is asked, for each game,
whether its table takes the place of one or stays beside them. Answering for one game does not
answer for the other.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from common.uploads import asset_import_service, upload_ops
from common.uploads.asset_analyzer_service import analyze_path
from common.uploads.asset_import_service import build_import_plan
from tests.support.library import fake_game, game_info
from tests.support.saved import save_record
from tests.support.swaps import library_of
from tests.support.uploads import make_zip

WHIRLWIND = "Whirlwind (Williams 1990)"
ZONE = "Twilight Zone (Bally 1993)"


class _TwoHeld(unittest.TestCase):
    def setUp(self) -> None:
        held = TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.tmp = Path(held.name)
        for patched in (mock.patch.object(asset_import_service, "refresh_game"),
                        mock.patch("common.games.library_enrichment.read_one",
                                   return_value={})):
            patched.start()
            self.addCleanup(patched.stop)
        games = {}
        for number, name in enumerate((WHIRLWIND, ZONE), 1):
            folder = self.tmp / "tables" / name
            folder.mkdir(parents=True)
            (folder / f"{name}.vpx").write_bytes(b"y" * 16)
            meta = game_info(name, game_id=f"Game0000000{number}", tables={
                "t1": {"id": "t1", "filename": f"{name}.vpx"}})
            save_record(folder / f"{name}.info", meta)
            games[f"Game0000000{number}"] = fake_game(folder, folder.name, meta=meta)
        library_of(self, games)
        self.zip = self.tmp / "drop.zip"
        make_zip(self.zip, [f"{WHIRLWIND} v2.vpx", f"{ZONE} v2.vpx"])

    def _plan(self, swaps=None):
        """`swaps` is one swap per game in the order of the drop, sent by the game's key."""
        keys = (f"{WHIRLWIND} v2", f"{ZONE} v2")
        return build_import_plan(analyze_path(self.zip), allow_new_game=True,
                                 game_swaps=dict(zip(keys, swaps, strict=True)) if swaps else None)


class EachHeldGameIsAskedTests(_TwoHeld):
    def test_each_game_has_a_choice_of_its_own(self) -> None:
        said = upload_ops._plan_to_dict(self._plan())

        self.assertEqual(len(said["choices"]), 2)
        self.assertTrue(all(one and one["tables"] for one in said["choices"]))

    def test_both_start_beside_the_held_table(self) -> None:
        actions = [one.action for one in self._plan().items]

        self.assertEqual(actions, ["add_table", "add_table"])

    def test_naming_a_table_for_one_game_replaces_only_in_that_game(self) -> None:
        plan = self._plan([{}, {"replace_table": "t1"}])

        self.assertEqual([(one.game, one.action) for one in plan.items],
                         [(0, "add_table"), (1, "replace_vpx")])

    def test_naming_one_for_the_first_leaves_the_second_beside(self) -> None:
        plan = self._plan([{"replace_table": "t1"}, {}])

        self.assertEqual([(one.game, one.action) for one in plan.items],
                         [(0, "replace_vpx"), (1, "add_table")])

    def test_an_item_that_replaces_carries_its_own_games_swap(self) -> None:
        said = upload_ops._plan_to_dict(self._plan([{}, {"replace_table": "t1"}]))

        swaps = {one["game"]: one["swap"] for one in said["items"]}
        self.assertIsNone(swaps[0])
        self.assertEqual(swaps[1]["label"], said["choices"][1]["tables"][0]["label"])


if __name__ == "__main__":
    unittest.main()
