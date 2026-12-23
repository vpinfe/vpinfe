"""Protects: (a) A ROM that arrives for a game goes into the PinMAME Folder only where that is
chosen, reachable and safe, and a file already there is never replaced."""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from common.config import path_state
from common.games import pinmame_folder
from common.uploads import asset_import_service
from common.uploads.asset_analyzer_service import DetectedAsset, SourceEntry


def _settings(shared: str, chosen: str, state: str = path_state.OK):
    stack = [
        mock.patch.object(pinmame_folder, "configured", return_value=shared),
        mock.patch.object(pinmame_folder, "look",
                          return_value=path_state.PathState(state)),
        mock.patch.object(pinmame_folder, "get_ini_config",
                          return_value=mock.Mock(value=lambda *_: chosen)),
    ]
    return stack


class WhereANewRomGoes(unittest.TestCase):
    def setUp(self) -> None:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.game = Path(folder.name) / "Afm"
        self.shared = Path(folder.name) / "shared"
        self.game.mkdir()
        self.shared.mkdir()

    def where(self, chosen: str, state: str = path_state.OK) -> Path | None:
        patches = _settings(str(self.shared), chosen, state)
        for one in patches:
            one.start()
            self.addCleanup(one.stop)
        return asset_import_service.folder_for("rom", self.game)

    def test_it_goes_to_the_game_unless_the_other_place_was_chosen(self) -> None:
        self.assertEqual(self.where("game"), self.game / "pinmame" / "roms")

    def test_it_goes_to_the_pinmame_folder_where_that_was_chosen(self) -> None:
        self.assertEqual(self.where("shared"), self.shared / "roms")

    def test_its_nvram_and_alias_go_the_same_way(self) -> None:
        self.where("shared")
        self.assertEqual(asset_import_service.folder_for("nvram", self.game),
                         self.shared / "nvram")
        self.assertEqual(asset_import_service.folder_for("rom_alias", self.game),
                         self.shared)

    def test_a_score_file_for_a_shared_game_goes_to_the_shared_folder(self) -> None:
        self.where("game")
        self.assertEqual(asset_import_service.folder_for("nvram", self.game),
                         self.shared / "nvram")
        self.assertEqual(asset_import_service.folder_for("cfg", self.game),
                         self.shared / "cfg")
        self.assertEqual(asset_import_service.folder_for("rom_alias", self.game), self.shared)
        self.assertFalse((self.game / "pinmame").exists())

    def test_a_score_file_for_a_game_with_roms_of_its_own_stays_with_them(self) -> None:
        (self.game / "pinmame" / "roms").mkdir(parents=True)
        self.where("shared")
        self.assertEqual(asset_import_service.folder_for("nvram", self.game),
                         self.game / "pinmame" / "nvram")

    def test_a_game_with_roms_of_its_own_keeps_it_there(self) -> None:
        (self.game / "pinmame" / "roms").mkdir(parents=True)
        self.assertEqual(self.where("shared"), self.game / "pinmame" / "roms")

    def test_a_pinmame_folder_with_no_roms_in_it_gets_the_rom_beside_it(self) -> None:
        (self.game / "pinmame").mkdir()
        self.assertEqual(self.where("shared"), self.game / "pinmame" / "roms")

    def test_a_pinmame_folder_that_cannot_be_written_is_not_used(self) -> None:
        self.assertEqual(self.where("shared", path_state.READ_ONLY),
                         self.game / "pinmame" / "roms")

    def test_a_rom_already_in_the_pinmame_folder_is_left_as_it_is(self) -> None:
        (self.shared / "roms").mkdir()
        (self.shared / "roms" / "afm_113b.zip").write_bytes(b"theirs")
        self.where("shared")
        asset = DetectedAsset(
            kind="rom", label="ROM",
            entries=(SourceEntry("afm_113b.zip", "afm_113b.zip", 1, False),))
        planned = asset_import_service._plan_asset(
            asset, self.game, "afm", "afm_113b", "afm.zip", "copy")
        self.assertIsInstance(planned, asset_import_service.BlockedItem)


if __name__ == "__main__":
    unittest.main()
