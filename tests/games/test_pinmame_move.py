"""Protects: (a) A move between a game's pinmame folder and the PinMAME Folder never replaces
a file, keeps what it takes out of a game in Backups, and undo puts every file back."""

from __future__ import annotations

import unittest
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import mock

from common import service_errors
from common.games import pinmame_move
from common.games.game import Game


class Library:
    """A game folder, a PinMAME Folder and a Backups folder in a scratch directory."""

    def __init__(self, root: Path) -> None:
        self.game = root / "Afm (Bally 1993)"
        self.shared = root / "pinmame"
        self.backups = root / "backups"
        self.game.mkdir()
        self.shared.mkdir()
        self.backups.mkdir()
        entity = Game()
        entity.full_path_game = str(self.game)
        entity.game_dir_name = self.game.name
        self.entity = entity

    def put(self, folder: Path, name: str, body: bytes) -> Path:
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        return path

    @contextmanager
    def running(self) -> Iterator[None]:
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(
                pinmame_move.game_lens, "game_for_writing", return_value=self.entity))
            stack.enter_context(mock.patch.object(
                pinmame_move.pinmame_folder, "configured", return_value=str(self.shared)))
            stack.enter_context(mock.patch.object(
                pinmame_move.pinmame_folder, "refusal", return_value=""))
            stack.enter_context(mock.patch.object(
                pinmame_move.backup_folder, "current", return_value=self.backups))
            stack.enter_context(mock.patch.object(
                pinmame_move.launch_state, "current",
                return_value=SimpleNamespace(launching=False, game_id="", game_name="")))
            stack.enter_context(mock.patch.object(
                pinmame_move.table_lens, "table_settings",
                return_value={"afm.vpx": {"rom": "afm_113b"}}))
            stack.enter_context(mock.patch.object(
                pinmame_move.table_lens, "library_rows", return_value={"tables": []}))
            stack.enter_context(mock.patch.object(pinmame_move, "_parent_of", return_value=""))
            stack.enter_context(mock.patch.object(pinmame_move.game_repository, "refresh_games"))
            yield

    def files(self, folder: Path) -> set[str]:
        return {one.relative_to(folder).as_posix() for one in folder.rglob("*") if one.is_file()}


class MovingToThePinMAMEFolder(unittest.TestCase):
    def test_every_file_goes_and_the_games_folder_is_gone(self) -> None:
        with TemporaryDirectory() as tmp:
            lib = Library(Path(tmp))
            own = lib.game / "pinmame"
            lib.put(own, "roms/afm_113b.zip", b"rom")
            lib.put(own, "nvram/afm_113b.nv", b"scores")
            lib.put(own, "cfg/afm_113b.cfg", b"cfg")
            with lib.running():
                done = pinmame_move.move_to_shared("g1")

            self.assertEqual({"roms/afm_113b.zip", "nvram/afm_113b.nv", "cfg/afm_113b.cfg"},
                             lib.files(lib.shared))
            self.assertFalse(own.exists())
            self.assertEqual(3, done["moved"])
            self.assertEqual(3, len(lib.files(lib.backups)))

    def test_undo_puts_the_games_files_back_and_takes_them_from_the_folder(self) -> None:
        with TemporaryDirectory() as tmp:
            lib = Library(Path(tmp))
            own = lib.game / "pinmame"
            lib.put(own, "roms/afm_113b.zip", b"rom")
            lib.put(own, "nvram/afm_113b.nv", b"scores")
            with lib.running():
                token = pinmame_move.move_to_shared("g1")["undo"]
                pinmame_move.undo("g1", token)

            self.assertEqual(b"scores", (own / "nvram/afm_113b.nv").read_bytes())
            self.assertEqual(b"rom", (own / "roms/afm_113b.zip").read_bytes())
            self.assertEqual(set(), lib.files(lib.shared))
            self.assertEqual(set(), lib.files(lib.backups))

    def test_a_different_rom_in_the_way_stops_it_and_nothing_changes(self) -> None:
        with TemporaryDirectory() as tmp:
            lib = Library(Path(tmp))
            own = lib.game / "pinmame"
            lib.put(own, "roms/afm_113b.zip", b"mine")
            lib.put(own, "nvram/afm_113b.nv", b"scores")
            lib.put(lib.shared, "roms/afm_113b.zip", b"theirs")
            with lib.running(), self.assertRaises(service_errors.RefusedError):
                pinmame_move.move_to_shared("g1")

            self.assertEqual(b"theirs", (lib.shared / "roms/afm_113b.zip").read_bytes())
            self.assertEqual(b"mine", (own / "roms/afm_113b.zip").read_bytes())
            self.assertEqual({"roms/afm_113b.zip"}, lib.files(lib.shared))
            self.assertEqual(set(), lib.files(lib.backups))

    def test_the_same_rom_already_there_is_not_copied_twice(self) -> None:
        with TemporaryDirectory() as tmp:
            lib = Library(Path(tmp))
            lib.put(lib.game / "pinmame", "roms/afm_113b.zip", b"rom")
            lib.put(lib.shared, "roms/afm_113b.zip", b"rom")
            with lib.running():
                done = pinmame_move.move_to_shared("g1")

            self.assertEqual(1, done["same"])
            self.assertEqual(0, done["moved"])
            self.assertFalse((lib.game / "pinmame").exists())

    def test_different_scores_stop_it_unless_the_shared_ones_are_chosen(self) -> None:
        with TemporaryDirectory() as tmp:
            lib = Library(Path(tmp))
            own = lib.game / "pinmame"
            lib.put(own, "roms/afm_113b.zip", b"rom")
            lib.put(own, "nvram/afm_113b.nv", b"mine")
            lib.put(lib.shared, "roms/afm_113b.zip", b"rom")
            lib.put(lib.shared, "nvram/afm_113b.nv", b"theirs")
            with lib.running():
                with self.assertRaises(service_errors.RefusedError) as stopped:
                    pinmame_move.move_to_shared("g1")
                self.assertTrue(stopped.exception.details["scores"])
                self.assertEqual(b"mine", (own / "nvram/afm_113b.nv").read_bytes())

                done = pinmame_move.move_to_shared("g1", shared_scores=True)

            self.assertEqual(1, done["scores_dropped"])
            self.assertEqual(b"theirs", (lib.shared / "nvram/afm_113b.nv").read_bytes())
            kept = [one for one in lib.backups.rglob("*") if one.is_file()
                    and one.read_bytes() == b"mine"]
            self.assertEqual(1, len(kept))

    def test_alias_lines_join_the_shared_file_and_a_clashing_one_stops_it(self) -> None:
        with TemporaryDirectory() as tmp:
            lib = Library(Path(tmp))
            lib.put(lib.game / "pinmame", "roms/afm_113b.zip", b"rom")
            lib.put(lib.game / "pinmame", "alias.txt", b"afm_x, afm_113b\n")
            lib.put(lib.shared, "alias.txt", b"other, other_rom")
            with lib.running():
                pinmame_move.move_to_shared("g1")

            self.assertEqual("other, other_rom\nafm_x, afm_113b\n",
                             (lib.shared / "alias.txt").read_text(encoding="utf-8"))

            (Path(tmp) / "second").mkdir()
            clash = Library(Path(tmp) / "second")
            clash.put(clash.game / "pinmame", "roms/afm_113b.zip", b"rom")
            clash.put(clash.game / "pinmame", "alias.txt", b"afm_x, afm_113b\n")
            clash.put(clash.shared, "alias.txt", b"afm_x, something_else\n")
            with clash.running(), self.assertRaises(service_errors.RefusedError):
                pinmame_move.move_to_shared("g1")
            self.assertTrue((clash.game / "pinmame" / "alias.txt").is_file())

    def test_undo_keeps_scores_the_game_has_written_since(self) -> None:
        with TemporaryDirectory() as tmp:
            lib = Library(Path(tmp))
            own = lib.game / "pinmame"
            lib.put(own, "roms/afm_113b.zip", b"rom")
            lib.put(own, "nvram/afm_113b.nv", b"scores")
            with lib.running():
                token = pinmame_move.move_to_shared("g1")["undo"]
                (lib.shared / "nvram/afm_113b.nv").write_bytes(b"newer scores")
                pinmame_move.undo("g1", token)

            self.assertEqual(b"newer scores", (lib.shared / "nvram/afm_113b.nv").read_bytes())
            self.assertEqual(b"scores", (own / "nvram/afm_113b.nv").read_bytes())

    def test_a_folder_with_nothing_in_it_goes_too(self) -> None:
        with TemporaryDirectory() as tmp:
            lib = Library(Path(tmp))
            (lib.game / "pinmame" / "roms").mkdir(parents=True)
            with lib.running():
                pinmame_move.move_to_shared("g1")

            self.assertFalse((lib.game / "pinmame").exists())

    def test_a_game_that_reads_the_folder_already_has_nothing_to_move(self) -> None:
        with TemporaryDirectory() as tmp:
            lib = Library(Path(tmp))
            with lib.running(), self.assertRaises(service_errors.RefusedError):
                pinmame_move.move_to_shared("g1")


class GivingAGameItsOwnCopy(unittest.TestCase):
    def test_what_the_game_reads_is_copied_and_the_folder_keeps_it(self) -> None:
        with TemporaryDirectory() as tmp:
            lib = Library(Path(tmp))
            lib.put(lib.shared, "roms/afm_113b.zip", b"rom")
            lib.put(lib.shared, "roms/other.zip", b"other")
            lib.put(lib.shared, "nvram/afm_113b.nv", b"scores")
            lib.put(lib.shared, "nvram/other.nv", b"other")
            with lib.running():
                done = pinmame_move.give_own_copy("g1")

            own = lib.game / "pinmame"
            self.assertEqual({"roms/afm_113b.zip", "nvram/afm_113b.nv"}, lib.files(own))
            self.assertEqual(2, done["copied"])
            self.assertEqual(4, len(lib.files(lib.shared)))

    def test_undo_takes_the_copy_away_again(self) -> None:
        with TemporaryDirectory() as tmp:
            lib = Library(Path(tmp))
            lib.put(lib.shared, "roms/afm_113b.zip", b"rom")
            with lib.running():
                token = pinmame_move.give_own_copy("g1")["undo"]
                pinmame_move.undo("g1", token)

            self.assertFalse((lib.game / "pinmame").exists())

    def test_a_file_already_in_the_games_folder_is_never_replaced(self) -> None:
        with TemporaryDirectory() as tmp:
            lib = Library(Path(tmp))
            lib.put(lib.shared, "roms/afm_113b.zip", b"theirs")
            lib.put(lib.game / "pinmame", "nvram/afm_113b.nv", b"mine")
            lib.put(lib.shared, "nvram/afm_113b.nv", b"theirs")
            with lib.running(), self.assertRaises(service_errors.RefusedError):
                pinmame_move.give_own_copy("g1")

            self.assertEqual(b"mine", (lib.game / "pinmame/nvram/afm_113b.nv").read_bytes())
            self.assertFalse((lib.game / "pinmame/roms").exists())

    def test_no_rom_to_copy_leaves_no_folder_behind(self) -> None:
        with TemporaryDirectory() as tmp:
            lib = Library(Path(tmp))
            lib.put(lib.shared, "nvram/afm_113b.nv", b"scores")
            with lib.running(), self.assertRaises(service_errors.RefusedError):
                pinmame_move.give_own_copy("g1")

            self.assertFalse((lib.game / "pinmame").exists())


if __name__ == "__main__":
    unittest.main()
