"""Protects: (c) a game played on another device from a shared library reads as never
played on this one, while its table, read from the same .info, shows the plays.

The other device writes the .info and this process is never told. What it holds was read
at startup, so the game's record is read again when the file has changed since.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

import httpapi
from common.games import game_play_service, game_repository, library_folders
from common.games.game import Game
from common.games.game_metadata import load_game_meta
from manager.kit.data import Library
from tests.support.library import TempTree, own_locations, write_game

INFO = {"Info": {"Name": "Example"}, "vpinfe": {"game_id": "gid0000001"}}


def play_elsewhere(folder: Path) -> None:
    """What the other device's launch writes, through a game of its own."""
    game = Game(game_dir_name=folder.name, full_path_game=str(folder))
    game.meta_config = load_game_meta(game)
    game_play_service.increment_start_count(game, "Example.vpx")
    game_play_service.add_play_time(game, 540, "Example.vpx")


class GameReadTests(TempTree):
    def setUp(self) -> None:
        super().setUp()
        library = self.root / "tables"
        self.folder = write_game(library, "Example", info=INFO)
        store = own_locations(self, self.root / "config")
        store.save([library_folders.Location(location_id="one", path=str(library),
                                             kind="root")])
        patch.object(library_folders, "configured",
                     side_effect=lambda: store.locations()).start()
        self.addCleanup(patch.stopall)
        game_repository.all_games(reload=True)
        self.addCleanup(game_repository.all_games, True)
        self.client = TestClient(httpapi.create_api_app(), raise_server_exceptions=False)

    def user(self) -> dict:
        got = self.client.get("/games/gid0000001")
        self.assertEqual(got.status_code, 200, got.text)
        return got.json()["user"]

    def test_the_game_shows_a_play_written_by_another_device(self) -> None:
        self.assertEqual(self.user()["play_count"], 0)

        play_elsewhere(self.folder)

        user = self.user()
        self.assertEqual(user["play_count"], 1)
        self.assertEqual(user["play_time_seconds"], 540)

    def test_a_game_whose_file_has_not_changed_is_not_read_again(self) -> None:
        self.user()

        with patch.object(game_repository, "reread_game") as reread:
            self.user()

        reread.assert_not_called()


class PanelReadTests(unittest.TestCase):
    """The Manager holds the list for the page's life, and a game's tables beside it."""

    def setUp(self) -> None:
        self.held = {"id": "g1", "user": {"play_count": 0}, "assets": {"roms": 1}}
        self.client = Mock()
        self.client.games.return_value = [self.held]
        self.library = Library(self.client)
        self.library.games = [self.held]
        self.library.tables["g1"] = [{"id": "t1", "user": {"play_count": 0}}]

    def test_a_record_that_moved_reads_the_tables_again(self) -> None:
        self.client.game.return_value = {**self.held, "user": {"play_count": 1}}

        shown = self.library.game_as_it_stands("g1")

        self.assertEqual(shown["user"]["play_count"], 1)
        self.assertEqual(self.library.games[0]["user"]["play_count"], 1)
        self.assertNotIn("g1", self.library.tables)

    def test_only_a_recount_of_the_folder_keeps_the_tables(self) -> None:
        self.client.game.return_value = {**self.held, "assets": {"roms": 2}}

        self.library.game_as_it_stands("g1")

        self.assertIn("g1", self.library.tables)


if __name__ == "__main__":
    unittest.main()
