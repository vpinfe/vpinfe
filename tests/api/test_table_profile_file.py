"""Protects: (a) a table's profile file is only made or deleted when the person asked.

Deleting `<table><profile>.ini` loses the settings a person made for a cabinet, so it is
refused unless the shared file is there to go back to, and making one never overwrites.
"""

from __future__ import annotations

import pathlib
import unittest
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

import httpapi
from common import service_errors
from common.games import launcher_ops, launchers
from tests.support.launchers_api import put_launcher
from tests.support.library import own_launchers

KEY = "Backglass.BackglassOutput"
BUILD = "[Version]\nVPinball = 10906400\n"


def _table_file(output: str) -> str:
    return f"[Backglass]\nBackglassOutput = {output}\n"


class _Case(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = pathlib.Path(self.tmp.name)
        self.folder = root / "Taxi"
        self.folder.mkdir()
        (self.folder / "Taxi.vpx").write_bytes(b"x")
        self.store = own_launchers(self, self.tmp.name)
        game = SimpleNamespace(full_path_game=str(self.folder))
        for patcher in (patch.object(launchers, "get_launcher_store", return_value=self.store),
                        patch.object(launcher_ops, "find_table_by_id",
                                     side_effect=lambda _games, wanted:
                                     (game, "Taxi.vpx") if wanted == "t1" else None),
                        patch.object(launcher_ops.game_repository, "touch")):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.store.save([], {})
        self.client = TestClient(httpapi.create_api_app(), raise_server_exceptions=False)
        self.cab = self._launcher("cab", "[Global]\nProfileName = cab\n")
        self.plain = self._launcher("plain", "")

    def _launcher(self, name: str, extra: str) -> str:
        settings = pathlib.Path(self.tmp.name) / f"{name}.ini"
        settings.write_text(BUILD + extra, encoding="utf-8")
        made = put_launcher(self.client, name, json={
            "app": "vpx", "display_name": name.title(),
            "settings": {"bin_path": "/opt/vpx", "ini_path": str(settings)}})
        self.assertEqual(made.status_code, 200, made.text)
        return name

    def put(self, name: str, output: str = "0") -> pathlib.Path:
        made = self.folder / name
        made.write_text(_table_file(output), encoding="utf-8")
        return made

    def facts(self, launcher: str | None = None) -> dict:
        return launcher_ops.app_config(launcher or self.cab, "t1", "entry")["profile"]

    def names(self) -> list[str]:
        return sorted(one.name for one in self.folder.glob("*.ini"))


class WhatTheTableSaysTests(_Case):
    def test_no_file_yet_says_where_a_change_goes(self) -> None:
        facts = self.facts()

        self.assertEqual((facts["profile"], facts["kind"], facts["file"]),
                         ("cab", "none", "Taxicab.ini"))
        self.assertEqual((facts["profile_file"], facts["shared_file"]), ("Taxicab.ini", ""))

    def test_a_shared_file_is_the_one_a_change_goes_to(self) -> None:
        self.put("Taxi.ini")

        facts = self.facts()

        self.assertEqual((facts["kind"], facts["file"], facts["shared_file"]),
                         ("shared", "Taxi.ini", "Taxi.ini"))

    def test_a_profile_file_is_the_one_a_change_goes_to(self) -> None:
        self.put("Taxi.ini")
        self.put("Taxicab.ini")

        facts = self.facts()

        self.assertEqual((facts["kind"], facts["file"]), ("profile", "Taxicab.ini"))

    def test_the_profile_file_is_matched_without_regard_to_case(self) -> None:
        self.put("TAXICAB.INI")

        self.assertEqual(self.facts()["kind"], "profile")

    def test_what_deleting_it_would_change_is_what_differs_between_the_two(self) -> None:
        self.put("Taxi.ini", "1")
        self.put("Taxicab.ini", "0")

        self.assertEqual(self.facts()["changes"], [KEY])

    def test_two_files_that_agree_change_nothing(self) -> None:
        self.put("Taxi.ini", "1")
        self.put("Taxicab.ini", "1")

        self.assertEqual(self.facts()["changes"], [])

    def test_a_launcher_with_no_profile_says_none_while_another_has_one(self) -> None:
        self.put("Taxi.ini")

        facts = self.facts(self.plain)

        self.assertEqual((facts["profile"], facts["file"], facts["profile_file"]),
                         ("", "Taxi.ini", ""))

    def test_a_table_says_nothing_where_no_launcher_has_a_profile(self) -> None:
        self.store.save([], {})
        only_plain = self._launcher("only", "")

        self.assertEqual(self.facts(only_plain), {})

    def test_the_game_s_scope_says_nothing_of_profiles(self) -> None:
        self.assertEqual(launcher_ops.app_config(self.cab, "", "launcher")["profile"], {})


class MakingTheFileTests(_Case):
    def test_it_starts_as_a_copy_of_the_shared_file_which_stays(self) -> None:
        shared = self.put("Taxi.ini", "1")

        done = launcher_ops.make_profile_file(self.cab, "t1")

        self.assertEqual(done, {"file": "Taxicab.ini"})
        self.assertEqual(self.names(), ["Taxi.ini", "Taxicab.ini"])
        self.assertEqual((self.folder / "Taxicab.ini").read_bytes(), shared.read_bytes())
        self.assertEqual(self.facts()["kind"], "profile")

    def test_it_is_refused_where_there_is_nothing_to_copy(self) -> None:
        with self.assertRaises(service_errors.RefusedError):
            launcher_ops.make_profile_file(self.cab, "t1")

        self.assertEqual(self.names(), [])

    def test_it_is_refused_where_the_table_has_one_and_leaves_it_as_it_is(self) -> None:
        self.put("Taxi.ini", "1")
        held = self.put("Taxicab.ini", "0")

        with self.assertRaises(service_errors.RefusedError):
            launcher_ops.make_profile_file(self.cab, "t1")

        self.assertEqual(held.read_text(encoding="utf-8"), _table_file("0"))

    def test_it_is_refused_for_a_launcher_with_no_profile(self) -> None:
        self.put("Taxi.ini")

        with self.assertRaises(service_errors.RefusedError):
            launcher_ops.make_profile_file(self.plain, "t1")

        self.assertEqual(self.names(), ["Taxi.ini"])

    def test_a_table_that_is_not_there_is_not_found(self) -> None:
        with self.assertRaises(service_errors.NotFoundError):
            launcher_ops.make_profile_file(self.cab, "nobody")

    def test_the_route_answers_the_name(self) -> None:
        self.put("Taxi.ini")

        done = self.client.post(f"/launchers/{self.cab}/config/profile-file",
                                json={"table": "t1"})

        self.assertEqual(done.status_code, 200, done.text)
        self.assertEqual(done.json(), {"file": "Taxicab.ini"})


class DeletingTheFileTests(_Case):
    def test_the_shared_file_is_read_again_and_is_untouched(self) -> None:
        shared = self.put("Taxi.ini", "1")
        self.put("Taxicab.ini", "0")

        done = launcher_ops.remove_profile_file(self.cab, "t1")

        self.assertEqual(done, {"file": "Taxicab.ini"})
        self.assertEqual(self.names(), ["Taxi.ini"])
        self.assertEqual(shared.read_text(encoding="utf-8"), _table_file("1"))
        self.assertEqual(self.facts()["kind"], "shared")

    def test_it_is_refused_without_a_shared_file_to_go_back_to(self) -> None:
        held = self.put("Taxicab.ini", "0")

        with self.assertRaises(service_errors.RefusedError):
            launcher_ops.remove_profile_file(self.cab, "t1")

        self.assertTrue(held.is_file())

    def test_it_is_refused_where_the_table_has_only_a_shared_file(self) -> None:
        self.put("Taxi.ini")

        with self.assertRaises(service_errors.RefusedError):
            launcher_ops.remove_profile_file(self.cab, "t1")

        self.assertEqual(self.names(), ["Taxi.ini"])

    def test_a_launcher_with_no_profile_deletes_nothing(self) -> None:
        self.put("Taxi.ini")
        self.put("Taxicab.ini")

        with self.assertRaises(service_errors.RefusedError):
            launcher_ops.remove_profile_file(self.plain, "t1")

        self.assertEqual(self.names(), ["Taxi.ini", "Taxicab.ini"])

    def test_the_route_answers_the_name_deleted(self) -> None:
        self.put("Taxi.ini")
        self.put("Taxicab.ini")

        done = self.client.post(f"/launchers/{self.cab}/config/profile-file/delete",
                                json={"table": "t1"})

        self.assertEqual(done.status_code, 200, done.text)
        self.assertEqual(done.json(), {"file": "Taxicab.ini"})
        self.assertEqual(self.names(), ["Taxi.ini"])

    def test_the_route_refuses_as_a_bad_request(self) -> None:
        self.put("Taxicab.ini")

        refused = self.client.post(f"/launchers/{self.cab}/config/profile-file/delete",
                                   json={"table": "t1"})

        self.assertEqual(refused.status_code, 400, refused.text)
        self.assertEqual(self.names(), ["Taxicab.ini"])


if __name__ == "__main__":
    unittest.main()
