"""Protects: (b) a theme gets the rows it asked for, and (d) a row launches its own table.

Tables in the Frontend is One per Game or Every Table. A theme reads `entries`, `expanded` and
a launch by position, so each of those has to agree with the setting.
"""

from __future__ import annotations

import configparser
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from common.games import remote_library
from common.games.collection_resolver import order_games, resolve
from common.games.collection_store import BUILTIN_ALL, CollectionStore
from common.games.remote_library import entries_url
from frontend import wheel_tables
from frontend.api import API
from frontend.library_resolver import LibraryResolver
from tests.support.library import TempTree


def _game(gid, title, tables, default=""):
    return SimpleNamespace(
        game_dir_name=title,
        full_path_game=f"/games/{title}",
        full_path_vpx_file=f"/games/{title}/{title}.vpx",
        creation_time=0,
        pup_pack_exists=False, alt_color_exists=False, alt_sound_exists=False,
        meta_config={
            "Info": {"Title": title, "Manufacturer": "", "Year": "1995", "Type": "SS",
                     "Themes": []},
            "User": {"Rating": 0, "LastRun": 0, "StartCount": 0, "RunTime": 0},
            "vpinfe": {"game_id": gid, **({"default_table": default} if default else {})},
            "tables": tables,
        },
    )


def _table(tid, filename):
    return {"id": tid, "filename": filename}


def _ini(setting: str | None) -> SimpleNamespace:
    parser = configparser.ConfigParser()
    parser.add_section("general")
    if setting:
        parser.add_section("behavior")
        parser.set("behavior", "tables_in_frontend", setting)
    return SimpleNamespace(config=parser, save=lambda: None)


class TablesInTheFrontendTests(TempTree):
    def setUp(self) -> None:
        super().setUp()
        self.store = CollectionStore(str(self.root / "collections.json"))
        for target in ("frontend.library_resolver.get_collections_manager",):
            patcher = patch(target, lambda: self.store)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.mm = _game("mm", "Medieval Madness",
                        {"vpw": _table("vpw", "MM VPW.vpx"),
                         "jp": _table("jp", "MM JP.vpx"),
                         "ab": _table("ab", "MM AB.vpx")}, default="jp")
        self.afm = _game("afm", "Attack from Mars", {"a1": _table("a1", "AFM.vpx")})
        self.games = [self.mm, self.afm]

    def _rows(self, entries):
        return [(e.game.meta_config["vpinfe"]["game_id"], e.table_id) for e in entries]

    def _resolver(self, setting: str | None) -> LibraryResolver:
        return LibraryResolver(_ini(setting), games=list(self.games))

    def test_every_table_of_a_game_is_a_row_default_first_then_by_file_name(self) -> None:
        rows = self._rows(resolve(BUILTIN_ALL, self.store, self.games, expanded=True))

        self.assertEqual(rows, [("afm", "a1"), ("mm", "jp"), ("mm", "ab"), ("mm", "vpw")])
        self.assertEqual(rows, self._rows(
            resolve(BUILTIN_ALL, self.store, list(reversed(self.games)), expanded=True)),
            "the same rows whatever order the library lists its games in")

    def test_one_per_game_stays_one_row_with_its_default_table(self) -> None:
        rows = self._rows(resolve(BUILTIN_ALL, self.store, self.games))

        self.assertEqual(rows, [("afm", "a1"), ("mm", "jp")])

    def test_a_table_a_collection_names_is_not_widened(self) -> None:
        self.store.add_collection("Friday Night")
        self.store.set_order("Friday Night", "manual")
        self.store.add_member("Friday Night", "mm", table_id="vpw")
        self.store.add_member("Friday Night", "afm")

        rows = self._rows(resolve("Friday Night", self.store, self.games, expanded=True))

        self.assertEqual(rows, [("mm", "vpw"), ("afm", "a1")])

    def test_the_payload_says_which_it_is_and_a_row_starts_its_own_table(self) -> None:
        resolver = self._resolver("every_table")
        resolver.filtered_games = resolver.resolve_view(BUILTIN_ALL)
        api = API.__new__(API)
        api.library = resolver

        payload = json.loads(resolver.payload(2))

        self.assertTrue(payload["expanded"])
        self.assertEqual(payload["count"], 4)
        self.assertEqual([getattr(api.entry_at(n), "table_id", None) for n in (2, 3)],
                         ["ab", "vpw"])

    def test_a_theme_on_contract_one_keeps_a_row_per_game(self) -> None:
        with patch.object(wheel_tables.theme_api, "resolve_theme_dir",
                          return_value=Path("theme")), \
                patch.object(wheel_tables, "declared_contract", return_value=1):
            resolver = self._resolver("every_table")

        self.assertFalse(resolver.expanded)
        self.assertEqual(len(resolver.resolve_view(BUILTIN_ALL)), 2)

    def test_changing_the_setting_is_noticed_so_the_wheel_is_rebuilt(self) -> None:
        ini = _ini(None)
        resolver = LibraryResolver(ini, games=list(self.games))
        self.assertFalse(resolver.expansion_changed())

        ini.config.add_section("behavior")
        ini.config.set("behavior", "tables_in_frontend", "every_table")

        self.assertTrue(resolver.expansion_changed())
        resolver.reload()
        self.assertTrue(resolver.expanded)
        self.assertFalse(resolver.expansion_changed())

    def test_a_remote_library_is_asked_for_every_table(self) -> None:
        self.assertEqual(entries_url("http://library.example:8001", "", True),
                         "http://library.example:8001/api/v1/library/entries?expanded=true")
        self.assertEqual(entries_url("http://library.example:8001", "Favorites", True),
                         "http://library.example:8001/api/v1/collections/Favorites/entries"
                         "?expanded=true")

    def test_a_host_that_ignores_the_query_is_read_as_one_row_per_game(self) -> None:
        row = {"game": {"id": "afm", "name": "Attack from Mars"},
               "table": {"id": "a1", "filename": "AFM.vpx"}}
        url = "http://library.example:8001"

        def held(wire) -> bool:
            with patch.object(remote_library.http_client, "get_json",
                              lambda *a, **k: wire):
                return remote_library.fetch_entry_list(url, expanded=True)[1]

        self.assertFalse(held({"count": 1, "entries": [row]}))
        self.assertTrue(held({"count": 1, "expanded": True, "entries": [row]}))

    def test_sorting_the_wheel_again_keeps_each_games_tables_in_their_order(self) -> None:
        rows = resolve(BUILTIN_ALL, self.store, self.games, expanded=True)
        scrambled = [rows[3], rows[1], rows[0], rows[2]]

        order_games(scrambled, "title")

        self.assertEqual(self._rows(scrambled), self._rows(rows))


if __name__ == "__main__":
    unittest.main()
