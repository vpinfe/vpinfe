"""Protects: (a) a table's profile settings files follow it when it is renamed, replaced or swapped.

A settings file left under the old name is one Visual Pinball no longer reads for the table,
so every change a person made for a cabinet's profile would quietly stop applying.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from common.games import game_service
from common.games.game_service import settings_companions
from tests.api.test_game_file_rename import FOLDER, GAME_ID, GameFileChanges
from tests.games.test_table_swap import GAME_ID as SWAP_ID
from tests.games.test_table_swap import SwapCase

PROFILE_BUILD = "10906400"


class _Launcher:
    """What the launcher store hands back: the program it belongs to and its settings."""

    def __init__(self, app: str, values: dict[str, str]) -> None:
        self.app = app
        self._values = values

    def all_values(self) -> dict[str, str]:
        return dict(self._values)


class _Store:
    def __init__(self, *launchers: _Launcher) -> None:
        self._launchers = list(launchers)

    def launchers(self) -> list[_Launcher]:
        return list(self._launchers)


def _launcher_with(folder: Path, profile: str, app: str = "vpx") -> _Launcher:
    settings = folder / f"VPinballX-{profile or 'none'}.ini"
    text = f"[Version]\nVPinball = {PROFILE_BUILD}\n"
    settings.write_text(text + (f"[Global]\nProfileName = {profile}\n" if profile else ""),
                        encoding="utf-8")
    return _Launcher(app, {"ini_path": str(settings)})


class SettingsCompanionsTests(unittest.TestCase):
    def setUp(self) -> None:
        held = TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.folder = Path(held.name)
        self.table = self.folder / "Taxi.vpx"
        self.table.write_bytes(b"")

    def put(self, *names: str) -> None:
        for name in names:
            (self.folder / name).write_bytes(b"")

    def found(self, **options) -> list[str]:
        return sorted(one.name for one in settings_companions(self.table, **options))

    def test_a_name_with_a_dot_after_the_table_s_is_found_from_the_files_alone(self) -> None:
        self.put("Taxi.cab.ini", "Taxi.ini", "Taxi.directb2s")

        self.assertEqual(self.found(), ["Taxi.cab.ini"])

    def test_the_file_named_for_a_folder_that_continues_the_table_s_name_is_the_game_s(
            self) -> None:
        game = self.folder / "Taxi.v2"
        game.mkdir()
        table = game / "Taxi.vpx"
        for name in ("Taxi.vpx", "Taxi.v2.ini", "Taxi.cab.ini"):
            (game / name).write_bytes(b"")

        found = sorted(one.name for one in settings_companions(table))

        self.assertEqual(found, ["Taxi.cab.ini"])

    def test_the_plain_file_is_not_a_profile_s(self) -> None:
        self.put("Taxi.ini")

        self.assertEqual(self.found(), [])

    def test_another_table_s_profile_file_is_not_this_one_s(self) -> None:
        self.put("Taxi.cab.ini", "Taxi.cab.vpx")

        self.assertEqual(self.found(), [])

    def test_a_name_without_a_dot_needs_a_launcher_that_uses_it(self) -> None:
        self.put("Taxicab.ini")
        store = _Store(_launcher_with(self.folder, "cab"))

        with patch("common.games.launchers.get_launcher_store", return_value=store):
            self.assertEqual(self.found(launchers=True), ["Taxicab.ini"])
            self.assertEqual(self.found(), [])

    def test_a_launcher_of_another_program_does_not_count(self) -> None:
        self.put("Taxicab.ini")
        store = _Store(_launcher_with(self.folder, "cab", app="other"))

        with patch("common.games.launchers.get_launcher_store", return_value=store):
            self.assertEqual(self.found(launchers=True), [])

    def test_the_profile_of_a_build_before_profiles_is_not_a_name_to_look_for(self) -> None:
        self.put("Taxicab.ini")
        launcher = _launcher_with(self.folder, "cab")
        Path(launcher._values["ini_path"]).write_text(
            "[Version]\nVPinball = 10815353\n[Global]\nProfileName = cab\n", encoding="utf-8")

        with patch("common.games.launchers.get_launcher_store",
                   return_value=_Store(launcher)):
            self.assertEqual(self.found(launchers=True), [])

    def test_a_file_of_a_kind_no_program_plays_has_none(self) -> None:
        self.assertEqual(settings_companions(self.folder / "notes.txt", [self.folder / "a.ini"]),
                         [])


class RenamingATableCarriesProfileFilesTests(GameFileChanges):
    def setUp(self) -> None:
        super().setUp()
        info = {"Info": {"Name": "Attack from Mars"}, "VPinFE": {"game_id": GAME_ID},
                "tables": {"a1": {"id": "a1", "filename": f"{FOLDER}.vpx"},
                           "a2": {"id": "a2", "filename": "Other.vpx"},
                           "a3": {"id": "a3", "filename": "Other.cab.vpx"}}}
        (self.folder / f"{FOLDER}.info").write_text(json.dumps(info), encoding="utf-8")
        for name in ("Other.vpx", "Other.ini", "Other.desk.ini", "Other.cab.vpx",
                     "Other.cab.ini"):
            (self.folder / name).write_bytes(name.encode())
        patcher = patch("common.games.game_repository.catalog",
                        return_value={GAME_ID: self._game(info)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def _game(self, info: dict):
        from tests.support.library import fake_game

        return fake_game(self.folder, FOLDER, meta=info)

    def test_the_profile_file_is_named_among_what_follows(self) -> None:
        response = self._rename("Other.vpx", "New.vpx")

        self.assertEqual(409, response.status_code, response.text)
        named = {one["path"]: one["becomes"]
                 for one in response.json()["error"]["details"]["impacts"]
                 if one["code"] == "named_file"}
        self.assertEqual(named.get("Other.ini"), "New.ini")
        self.assertEqual(named.get("Other.desk.ini"), "New.desk.ini")
        self.assertNotIn("Other.cab.ini", named)

    def test_fix_takes_the_profile_file_along(self) -> None:
        response = self._rename("Other.vpx", "New.vpx", resolve=["fix"])

        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual(b"Other.desk.ini", (self.folder / "New.desk.ini").read_bytes())
        self.assertFalse((self.folder / "Other.desk.ini").exists())

    def test_break_leaves_it_behind(self) -> None:
        response = self._rename("Other.vpx", "New.vpx", resolve=["break"])

        self.assertEqual(200, response.status_code, response.text)
        self.assertTrue((self.folder / "Other.desk.ini").exists())
        self.assertFalse((self.folder / "New.desk.ini").exists())

    def test_a_table_with_profile_files_and_no_shared_one_renames_once(self) -> None:
        (self.folder / "Solo.vpx").write_bytes(b"solo")
        (self.folder / "Solo.desk.ini").write_bytes(b"desk")
        (self.folder / f"{FOLDER}.info").write_text(json.dumps({
            "Info": {"Name": "Attack from Mars"}, "VPinFE": {"game_id": GAME_ID},
            "tables": {"a1": {"id": "a1", "filename": f"{FOLDER}.vpx"},
                       "a4": {"id": "a4", "filename": "Solo.vpx"}}}), encoding="utf-8")

        response = self._rename("Solo.vpx", "Fresh.vpx", resolve=["fix"])

        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual(b"desk", (self.folder / "Fresh.desk.ini").read_bytes())
        self.assertFalse((self.folder / "Fresh.ini").exists())
        self.assertFalse((self.folder / "Solo.desk.ini").exists())

    def test_another_table_s_profile_file_stays_where_it_is(self) -> None:
        """`Other.cab.vpx` is a table of its own, so `Other.cab.ini` is its settings."""
        self._rename("Other.vpx", "New.vpx", resolve=["fix"])

        self.assertEqual(b"Other.cab.ini", (self.folder / "Other.cab.ini").read_bytes())
        self.assertFalse((self.folder / "New.cab.ini").exists())


class SwappingATableCarriesProfileFilesTests(SwapCase):
    def setUp(self) -> None:
        super().setUp()
        self.put("Cactus 1.1.ini", b"ini")
        self.put("Cactus 1.1.cab.ini", b"cab")
        self.put("Cactus 1.1.desk.ini", b"desk")

    def test_an_update_carries_each_profile_s_file_and_the_plain_one(self) -> None:
        self.swap()

        for name, held in (("Cactus 1.2.ini", b"ini"), ("Cactus 1.2.cab.ini", b"cab"),
                           ("Cactus 1.2.desk.ini", b"desk")):
            self.assertEqual((self.folder / name).read_bytes(), held, name)
        self.assertEqual([n for n in self.names() if n.startswith("Cactus 1.1")], [])

    def test_another_release_leaves_them_in_backups_and_carries_none(self) -> None:
        self.swap(instead=True)

        self.assertNotIn("Cactus 1.2.cab.ini", self.names())
        self.assertEqual([n for n in self.kept() if n.endswith(".ini")],
                         ["Cactus 1.1.cab.ini", "Cactus 1.1.desk.ini", "Cactus 1.1.ini"])

    def test_unticking_settings_leaves_every_one_of_them_in_backups(self) -> None:
        self.swap(carry=["backglass"])

        self.assertEqual([n for n in self.names() if n.endswith(".ini")], [])
        self.assertEqual(len([n for n in self.kept() if n.endswith(".ini")]), 3)

    def test_deleting_the_table_takes_every_profile_file_to_backups_with_it(self) -> None:
        from common.games import table_swap

        table_swap.delete(SWAP_ID, "t1")

        self.assertEqual([n for n in self.names() if n.startswith("Cactus 1.1")], [])
        self.assertEqual(sorted(n for n in self.kept() if n.endswith(".ini")),
                         ["Cactus 1.1.cab.ini", "Cactus 1.1.desk.ini", "Cactus 1.1.ini"])

    def test_the_plan_names_settings_once(self) -> None:
        from common.games import table_swap

        kinds = [one["kind"] for one in table_swap.plan(SWAP_ID, "t1")["files"]]

        self.assertEqual(kinds.count("ini"), 1)

    def test_a_profile_file_already_under_the_new_name_is_kept_before_it_is_replaced(
            self) -> None:
        self.put("Cactus 1.2.cab.ini", b"stale")

        self.swap()

        self.assertEqual((self.folder / "Cactus 1.2.cab.ini").read_bytes(), b"cab")
        self.assertIn("Cactus 1.2.cab.ini", self.kept())

    def test_a_table_named_for_the_folder_shares_its_files_and_carries_none(self) -> None:
        self.put("Cactus.cab.ini", b"shared")
        self.arrives.rename(self.offered / "Cactus.vpx")

        self.swap_to(self.offered / "Cactus.vpx")

        self.assertEqual((self.folder / "Cactus.cab.ini").read_bytes(), b"shared")

    def swap_to(self, path: Path) -> dict:
        from common.games import table_swap

        return table_swap.replace(SWAP_ID, "t1", str(path))


class ReplacingATableCarriesProfileFilesTests(unittest.TestCase):
    def setUp(self) -> None:
        held = TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.folder = Path(held.name)
        for name, data in (("Old.vpx", b"old"), ("Old.ini", b"ini"), ("Old.cab.ini", b"cab")):
            (self.folder / name).write_bytes(data)
        patcher = patch("common.games.game_service.refresh_game")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_profile_file_takes_the_new_name_beside_the_plain_one(self) -> None:
        done = game_service.replace_table(self.folder, "New.vpx", b"new", "vpx", "Old.vpx")

        self.assertEqual(sorted(one.name for one in self.folder.glob("*.ini")),
                         ["New.cab.ini", "New.ini"])
        self.assertEqual((self.folder / "New.cab.ini").read_bytes(), b"cab")
        self.assertEqual((self.folder / "New.ini").read_bytes(), b"ini")
        self.assertEqual(done["ini_filename"], "New.ini")

    def test_the_profile_file_is_never_taken_for_the_plain_one(self) -> None:
        (self.folder / "Old.ini").unlink()

        done = game_service.replace_table(self.folder, "New.vpx", b"new", "vpx", "Old.vpx")

        self.assertEqual(sorted(one.name for one in self.folder.glob("*.ini")), ["New.cab.ini"])
        self.assertEqual(done["ini_filename"], "")

    def test_a_replacement_under_the_same_name_leaves_them_as_they_are(self) -> None:
        game_service.replace_table(self.folder, "Old.vpx", b"new", "vpx", "Old.vpx")

        self.assertEqual(sorted(one.name for one in self.folder.glob("*.ini")),
                         ["Old.cab.ini", "Old.ini"])


class CompanionsBesideTests(unittest.TestCase):
    def setUp(self) -> None:
        held = TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.folder = Path(held.name)
        self.table = self.folder / "Taxi.vpx"
        for name in ("Taxi.vpx", "Taxi.ini", "Taxi.cab.ini", "Taxi 2.ini", "Taxi 2.cab.ini"):
            (self.folder / name).write_bytes(b"")

    def test_a_profile_file_goes_where_the_table_goes(self) -> None:
        found = sorted(one.name for one in game_service.companions_beside(self.table))

        self.assertEqual(found, ["Taxi.cab.ini", "Taxi.ini"])

    def test_it_keeps_its_name_where_the_table_is_copied(self) -> None:
        profile = self.folder / "Taxi.cab.ini"

        self.assertEqual(game_service.companion_target(self.table, profile),
                         Path("Taxi.cab.ini"))


if __name__ == "__main__":
    unittest.main()
