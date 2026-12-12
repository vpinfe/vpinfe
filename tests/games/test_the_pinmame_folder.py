"""Protects: (b), (d) a game reads its own PinMAME files before the library's PinMAME
Folder, a folder nobody can reach is "cannot tell" rather than a missing ROM, and a launch
that needs it says so before it starts."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from common.games import asset_resolver, pinmame_folder, table_lens
from common.games.game import Game
from common.host import launch
from tests.support.library import fake_game


class _Library(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.shared = self.root / "shared"
        (self.shared / "roms").mkdir(parents=True)
        self.game = self.root / "game"
        self.game.mkdir()
        pinmame_folder._looks.clear()
        self.addCleanup(pinmame_folder._looks.clear)

    def _configured(self, folder: Path | str) -> mock._patch:
        return mock.patch.object(pinmame_folder, "configured", return_value=str(folder))


class PlaceTests(_Library):
    def test_a_game_with_its_own_roms_reads_them_and_not_the_libraries(self) -> None:
        (self.game / "pinmame" / "roms").mkdir(parents=True)

        with self._configured(self.shared):
            place = pinmame_folder.place(self.game)

        self.assertEqual((place.where, place.base), ("game", self.game / "pinmame"))

    def test_a_game_without_them_reads_the_libraries_folder(self) -> None:
        with self._configured(self.shared):
            place = pinmame_folder.place(self.game)

        self.assertEqual((place.where, place.base), ("shared", self.shared))
        self.assertEqual(place.nvram, self.shared / "nvram")

    def test_with_no_folder_set_a_game_reads_its_own(self) -> None:
        with self._configured(""):
            place = pinmame_folder.place(self.game)

        self.assertEqual((place.where, place.state), ("game", None))

    def test_the_nvram_read_follows_the_place(self) -> None:
        (self.shared / "nvram").mkdir()
        (self.shared / "nvram" / "afm_113b.nv").write_bytes(b"scores")

        with self._configured(self.shared):
            found = asset_resolver.nvram_state(pinmame_folder.place(self.game), "afm_113b")

        self.assertTrue(found["present"])


class UnreachableTests(_Library):
    def test_a_folder_that_is_gone_is_cannot_tell_and_not_a_missing_rom(self) -> None:
        gone = self.root / "gone"

        with self._configured(gone):
            place = pinmame_folder.place(self.game)

        self.assertFalse(place.reachable)
        said = table_lens._folder_of(place)
        assert said is not None
        self.assertEqual(said["path"], str(gone))
        self.assertNotEqual(said["state"], "ok")

    def test_the_refusal_names_the_folder_and_why(self) -> None:
        gone = self.root / "gone"

        with self._configured(gone):
            said = pinmame_folder.refusal()

        self.assertIn("PinMAME Folder", said)
        self.assertIn("not reachable", said)

    def test_a_reachable_folder_refuses_nothing(self) -> None:
        with self._configured(self.shared):
            self.assertEqual(pinmame_folder.refusal(), "")


class LaunchTests(_Library):
    def _game(self) -> Game:
        return fake_game(self.game)

    def test_a_table_naming_a_rom_is_refused_while_the_folder_is_out_of_reach(self) -> None:
        with self._configured(self.root / "gone"), \
                self.assertRaises(launch.ReferenceUnreachableError):
            launch._pinmame_folder_is_reachable(self._game(), {"rom": "afm_113b"})

    def test_a_table_naming_none_is_not_held_up_by_it(self) -> None:
        with self._configured(self.root / "gone"):
            launch._pinmame_folder_is_reachable(self._game(), {"rom": ""})

    def test_a_game_with_roms_of_its_own_is_not_held_up_by_it(self) -> None:
        (self.game / "pinmame" / "roms").mkdir(parents=True)

        with self._configured(self.root / "gone"):
            launch._pinmame_folder_is_reachable(self._game(), {"rom": "afm_113b"})

    def test_a_rom_name_the_script_never_uses_is_not_held_up_by_it(self) -> None:
        with self._configured(self.root / "gone"):
            launch._pinmame_folder_is_reachable(
                self._game(), {"rom": "afm_113b", "detect_pinmame": "false"})


class NothingIsReadFromAFolderOutOfReachTests(_Library):
    def test_no_file_is_looked_for_in_it(self) -> None:
        with self._configured(self.root / "gone"):
            place = pinmame_folder.place(self.game)

        with mock.patch("os.listdir") as listing, mock.patch("os.stat") as stat, \
                mock.patch("builtins.open") as opened:
            self.assertEqual(asset_resolver.read_rom_files(place), [])
            self.assertEqual(asset_resolver.read_alias_map(place), {})
            self.assertEqual(asset_resolver.nvram_state(place, "afm_113b"), {"present": False})

        for call in (listing, stat, opened):
            call.assert_not_called()


if __name__ == "__main__":
    unittest.main()
