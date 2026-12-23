"""Protects: (c) a drop of several games went wrong as soon as one was already in the library.

Games were counted by their place in the list, and the place changes when a game with nothing
new is left out, so a file went to the wrong game and a folder was refused as taken.
"""

from __future__ import annotations

import io
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from fastapi.testclient import TestClient

import httpapi
from common.uploads import asset_import_service, upload_ops
from tests.support.drops import png_bytes
from tests.support.library import fake_game, game_info
from tests.support.saved import save_record
from tests.support.swaps import library_of

HELD = "Flash Gordon (Bally 1981)"
HELD_TOO = "Eight Ball (Bally 1977)"
GORGAR = "Gorgar (Williams 1979)"
TAXI = "Taxi (Williams 1988)"


def _archive(members: dict[str, bytes]) -> bytes:
    held = io.BytesIO()
    with zipfile.ZipFile(held, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return held.getvalue()


class _Drop(unittest.TestCase):
    def setUp(self) -> None:
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.tmp = Path(scratch.name)
        self.games = self.tmp / "games"
        self.games.mkdir()
        held: dict = {}
        for number, name in enumerate((HELD, HELD_TOO), 1):
            folder = self.games / name
            folder.mkdir()
            (folder / f"{name}.vpx").write_bytes(b"old")
            meta = game_info(name, game_id=f"Held0000000{number}",
                             tables={"t1": {"id": "t1", "filename": f"{name}.vpx"}})
            save_record(folder / f"{name}.info", meta)
            held[f"Held0000000{number}"] = fake_game(folder, name, meta=meta)
        library_of(self, held)
        entries = {"cab": {"id": "cab", "name": "Cabbie", "manufacturer": "Williams",
                           "year": 1988}}
        for patched in (mock.patch.object(asset_import_service, "refresh_game"),
                        mock.patch.object(upload_ops, "find_vps_entry", entries.get),
                        mock.patch.object(asset_import_service, "_new_games_under",
                                          return_value=str(self.games)),
                        mock.patch("common.games.library_enrichment.read_one",
                                   return_value={}),
                        mock.patch("common.games.game_service.load_vpsdb", return_value=[])):
            patched.start()
            self.addCleanup(patched.stop)
        self.client = TestClient(httpapi.create_api_app(), raise_server_exceptions=False)

    def _session(self, members: dict[str, bytes]) -> str:
        begun = self.client.post("/uploads")
        upload_id = begun.json()["id"]
        self.addCleanup(self.client.delete, f"/uploads/{upload_id}")
        self.client.post(f"/uploads/{upload_id}/files", data={"relpath": "drop.zip"},
                         files={"file": ("drop.zip", _archive(members))})
        return upload_id

    def _plan(self, upload_id: str, **body):
        return self.client.post(f"/uploads/{upload_id}/plan",
                                json={"allow_new_game": True, **body})

    def _import(self, upload_id: str, **body):
        return self.client.post(f"/uploads/{upload_id}/import",
                                json={"allow_new_game": True, **body})


    def _planned(self, upload_id: str, **body) -> dict:
        found = self._plan(upload_id, **body)
        self.assertEqual(found.status_code, 200, found.text)
        return found.json()

    @staticmethod
    def _keys(plan: dict) -> dict[str, str]:
        """The key of each game the plan makes, by the name it has."""
        return {plan["new_game_dir_name"]: plan["game_key"],
                **{one["new_game_dir_name"]: one["key"] for one in plan["also"]}}

    def _run(self, upload_id: str, plan: dict, **body) -> dict:
        done = self._import(upload_id, selected=[one["index"] for one in plan["items"]], **body)
        self.assertEqual(done.status_code, 200, done.text)
        return done.json()

    def _files(self, folder: str) -> list[str]:
        return sorted(one.name for one in (self.games / folder).rglob("*") if one.is_file())


class AHeldGameDoesNotMoveTheOthersTests(_Drop):
    def test_two_new_games_beside_one_the_library_holds_are_both_added(self) -> None:
        up = self._session({f"{HELD}.vpx": b"old", f"{GORGAR}.vpx": b"g", f"{TAXI}.vpx": b"t"})
        plan = self._planned(up)

        keys = self._keys(plan)
        self._run(up, plan, game_names={key: name for name, key in keys.items()})

        self.assertEqual(sorted(keys), [GORGAR, TAXI])
        self.assertEqual((self.games / GORGAR / f"{GORGAR}.vpx").read_bytes(), b"g")
        self.assertEqual((self.games / TAXI / f"{TAXI}.vpx").read_bytes(), b"t")

    def test_an_image_named_for_a_new_game_goes_to_that_game_and_not_to_a_held_one(self) -> None:
        up = self._session({f"{HELD}.vpx": b"old", f"{GORGAR}.vpx": b"g", f"{TAXI}.vpx": b"t",
                            f"{GORGAR}.png": png_bytes(8, 8)})
        plan = self._planned(up)
        image = next(one for one in plan["unclaimed"] if one["member"] == f"{GORGAR}.png")

        self.assertEqual(image["game"], self._keys(plan)[GORGAR])
        self._run(up, plan, assignments=[{"member": image["member"], "kind": "media",
                                          "media_kind": "wheel", "game": image["game"]}])

        self.assertTrue([name for name in self._files(GORGAR) if name.endswith((".png", ".webp"))],
                        self._files(GORGAR))
        self.assertEqual([name for name in self._files(TAXI) if name.endswith((".png", ".webp"))],
                         [])
        self.assertEqual(self._files(HELD), [f"{HELD}.info", f"{HELD}.vpx"])

    def test_every_file_in_the_plan_names_a_game_the_plan_has(self) -> None:
        up = self._session({f"{HELD}.vpx": b"old", f"{HELD_TOO}.vpx": b"old",
                            f"{GORGAR}.vpx": b"g", f"{TAXI}.vpx": b"t",
                            f"{GORGAR}.png": png_bytes(8, 8), f"{TAXI}.png": png_bytes(8, 8)})
        plan = self._planned(up)

        keys = [plan["game_key"], *(one["key"] for one in plan["also"])]
        self.assertEqual(len(keys), 2)
        self.assertEqual(len(set(keys)), 2)
        for one in plan["items"]:
            self.assertLess(one["game"], len(keys), one)
        for one in plan["unclaimed"]:
            self.assertIn(one["game"], [*keys, None], one)
        self.assertEqual(len(plan["choices"]), 2)

    def test_two_new_and_two_held_with_an_image_each_are_added(self) -> None:
        up = self._session({f"{HELD}.vpx": b"old", f"{HELD_TOO}.vpx": b"old",
                            f"{GORGAR}.vpx": b"g", f"{TAXI}.vpx": b"t",
                            f"{GORGAR}.png": png_bytes(8, 8), f"{TAXI}.png": png_bytes(9, 9)})
        plan = self._planned(up)
        keys = self._keys(plan)

        asked = {"game_names": {key: name for name, key in keys.items()},
                 "assignments": [{"member": one["member"], "kind": "media", "media_kind": "wheel",
                                  "game": one["game"]} for one in plan["unclaimed"]]}
        again = self._planned(up, **asked)
        done = self._import(up, selected=[one["index"] for one in again["items"]], **asked)
        self.assertEqual(done.status_code, 200, done.text)

        self.assertEqual((self.games / GORGAR / f"{GORGAR}.vpx").read_bytes(), b"g")
        self.assertEqual((self.games / TAXI / f"{TAXI}.vpx").read_bytes(), b"t")
        for game in (GORGAR, TAXI):
            pictures = [name for name in self._files(game) if name.endswith((".png", ".webp"))]
            self.assertTrue(pictures, (game, self._files(game)))


class AChoiceReachesTheGameItWasMadeForTests(_Drop):
    def test_a_name_chosen_for_a_game_is_that_games_folder(self) -> None:
        up = self._session({f"{HELD}.vpx": b"old", f"{GORGAR}.vpx": b"g", f"{TAXI}.vpx": b"t"})
        plan = self._planned(up)
        keys = self._keys(plan)

        self._run(up, plan, game_names={keys[TAXI]: "Taxi Cab (Williams 1988)"})

        self.assertEqual((self.games / "Taxi Cab (Williams 1988)" / f"{TAXI}.vpx").read_bytes(),
                         b"t")
        self.assertEqual((self.games / GORGAR / f"{GORGAR}.vpx").read_bytes(), b"g")
        self.assertFalse((self.games / TAXI).exists())

    def test_a_name_chosen_for_the_first_game_does_not_go_to_the_second(self) -> None:
        up = self._session({f"{HELD}.vpx": b"old", f"{GORGAR}.vpx": b"g", f"{TAXI}.vpx": b"t"})
        plan = self._planned(up)
        keys = self._keys(plan)

        self._run(up, plan, game_names={keys[GORGAR]: "Gorgar Two (Williams 1979)"})

        self.assertEqual(
            (self.games / "Gorgar Two (Williams 1979)" / f"{GORGAR}.vpx").read_bytes(), b"g")
        self.assertEqual((self.games / TAXI / f"{TAXI}.vpx").read_bytes(), b"t")

    def test_a_vps_match_chosen_for_a_game_names_that_games_folder(self) -> None:
        up = self._session({f"{HELD}.vpx": b"old", f"{GORGAR}.vpx": b"g", f"{TAXI}.vpx": b"t"})
        plan = self._planned(up)
        keys = self._keys(plan)

        self._run(up, plan, game_vps={keys[TAXI]: "cab"})

        self.assertEqual((self.games / "Cabbie (Williams 1988)" / f"{TAXI}.vpx").read_bytes(),
                         b"t")
        self.assertEqual((self.games / GORGAR / f"{GORGAR}.vpx").read_bytes(), b"g")

    def test_a_game_the_plan_does_not_have_is_ignored(self) -> None:
        up = self._session({f"{HELD}.vpx": b"old", f"{GORGAR}.vpx": b"g", f"{TAXI}.vpx": b"t"})
        plan = self._planned(up)

        self._run(up, plan, game_names={"nothing": "Elsewhere (Bally 1)"})

        self.assertFalse((self.games / "Elsewhere (Bally 1)").exists())
        self.assertTrue((self.games / TAXI).exists())


if __name__ == "__main__":
    unittest.main()
