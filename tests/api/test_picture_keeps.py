"""Protects: (a) a picture marked Keep stays marked, and deleting several pictures deletes
only the ones named, wherever they are.

Over the API: the mark set and cleared, carried by a delete and its undo, and the delete and
zip of pictures from more than one game.
"""

from __future__ import annotations

import zipfile
from datetime import datetime
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from starlette.testclient import TestClient

import httpapi
from common.games import pictures
from common.media import sized_media
from tests.support.library import TempTree, fake_game, write_game

GAMES = {"Pictures0001": ("Example (Maker 1990)", "Example"),
         "Pictures0002": ("Other (Maker 1991)", "Other: The Sequel")}


def _png() -> Image.Image:
    return Image.new("RGB", (40, 80), (200, 40, 40))


class PictureKeepTests(TempTree):
    def setUp(self) -> None:
        super().setUp()
        self.folders: dict[str, Path] = {}
        catalog = {}
        for game_id, (folder, title) in GAMES.items():
            info = {"Info": {"Title": title},
                    "vpinfe": {"schema": 2, "id": game_id, "default_table": "t1"},
                    "tables": {"t1": {"id": "t1", "filename": "t1.vpx"}}}
            path = write_game(self.root, folder, info=info, vpx=False,
                              files={"t1.vpx": b"vpx"})
            self.folders[game_id] = path
            catalog[game_id] = fake_game(path, folder, meta=info)
        for patcher in (patch("common.games.game_repository.catalog", return_value=catalog),
                        patch.object(sized_media, "ROOT", self.root / "sized")):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client = TestClient(httpapi.create_api_app(), raise_server_exceptions=False)

    def _keep(self, game_id: str, when: str) -> str:
        return pictures.keep(_png(), self.folders[game_id], table_id="t1",
                             taken=datetime.fromisoformat(when)).name

    def _listed(self, game_id: str) -> list[dict]:
        response = self.client.get(f"/games/{game_id}/pictures")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["pictures"]

    def _mark(self, game_id: str, name: str, kept: bool):
        return self.client.put(f"/games/{game_id}/pictures/{name}/kept", json={"kept": kept})

    def test_a_picture_is_marked_and_the_mark_cleared(self) -> None:
        name = self._keep("Pictures0001", "2026-09-28T21:04:05")
        self.assertFalse(self._listed("Pictures0001")[0]["kept"])

        self.assertEqual(self._mark("Pictures0001", name, True).json(),
                         {"name": name, "kept": True})
        self.assertTrue(self._listed("Pictures0001")[0]["kept"])

        self._mark("Pictures0001", name, False)
        self.assertFalse(self._listed("Pictures0001")[0]["kept"])
        self.assertFalse((pictures.folder_of(self.folders["Pictures0001"])
                          / pictures.KEPT_FILE).exists())

    def test_the_mark_file_is_not_a_picture_and_marking_a_missing_one_is_not_found(self) -> None:
        name = self._keep("Pictures0001", "2026-09-28T21:04:05")
        self._mark("Pictures0001", name, True)

        self.assertEqual([row["name"] for row in self._listed("Pictures0001")], [name])
        self.assertEqual(self._mark("Pictures0001", "gone.png", True).status_code, 404)

    def test_deleting_a_picture_takes_its_mark_and_putting_it_back_kept_gives_it_back(self) -> None:
        name = self._keep("Pictures0001", "2026-09-28T21:04:05")
        other = self._keep("Pictures0001", "2026-09-29T21:04:05")
        self._mark("Pictures0001", name, True)
        self._mark("Pictures0001", other, True)
        path = pictures.folder_of(self.folders["Pictures0001"]) / name
        held = path.read_bytes()

        self.assertEqual(self.client.delete(f"/games/Pictures0001/pictures/{name}")
                         .status_code, 200)
        self.assertEqual(pictures.kept_names(self.folders["Pictures0001"]), {other})

        back = self.client.put(f"/games/Pictures0001/pictures/{name}?kept=true",
                               files={"file": (name, held)})
        self.assertEqual(back.status_code, 200, back.text)
        self.assertTrue(back.json()["kept"])
        self.assertEqual(pictures.kept_names(self.folders["Pictures0001"]), {name, other})

    def test_pictures_of_every_game_are_listed_newest_first_and_narrowed_by_game(self) -> None:
        first = self._keep("Pictures0001", "2026-09-27T20:00:00")
        second = self._keep("Pictures0002", "2026-09-28T21:04:05")

        rows = self.client.get("/pictures").json()["pictures"]

        self.assertEqual([(row["game_id"], row["name"]) for row in rows],
                         [("Pictures0002", second), ("Pictures0001", first)])
        self.assertEqual(rows[0]["game_name"], "Other: The Sequel")
        self.assertEqual([row["game_id"] for row in
                          self.client.get("/pictures?q=exam").json()["pictures"]],
                         ["Pictures0001"])

    def test_a_download_is_named_for_its_game_and_the_time_it_was_taken(self) -> None:
        self._keep("Pictures0002", "2026-09-28T21:04:05")

        (row,) = self._listed("Pictures0002")

        self.assertEqual(row["download_name"], "Other The Sequel 2026-09-28 21-04-05.png")

    def test_deleting_several_deletes_only_those_named_and_reports_what_it_could_not(self) -> None:
        keep = self._keep("Pictures0001", "2026-09-27T20:00:00")
        gone_one = self._keep("Pictures0001", "2026-09-28T21:04:05")
        gone_two = self._keep("Pictures0002", "2026-09-28T21:04:05")

        answer = self.client.post("/pictures/delete", json={"pictures": [
            {"game_id": "Pictures0001", "name": gone_one},
            {"game_id": "Pictures0002", "name": gone_two},
            {"game_id": "Pictures0002", "name": "never-there.png"}]})

        self.assertEqual(answer.status_code, 200, answer.text)
        said = answer.json()
        self.assertEqual(said["removed"], 2)
        self.assertGreater(said["size_bytes"], 0)
        self.assertEqual([(one["game_id"], one["name"]) for one in said["failed"]],
                         [("Pictures0002", "never-there.png")])
        self.assertEqual([row["name"] for row in self._listed("Pictures0001")], [keep])
        self.assertEqual(self._listed("Pictures0002"), [])

    def test_several_come_as_one_zip_with_a_folder_for_each_game(self) -> None:
        one = self._keep("Pictures0001", "2026-09-28T21:04:05")
        two = self._keep("Pictures0002", "2026-09-28T21:04:05")

        answer = self.client.post("/pictures/archive", json={"pictures": [
            {"game_id": "Pictures0001", "name": one},
            {"game_id": "Pictures0002", "name": two}]})

        self.assertEqual(answer.status_code, 200, answer.text)
        self.assertIn("Pictures.zip", answer.headers["content-disposition"])
        with zipfile.ZipFile(BytesIO(answer.content)) as zipped:
            self.assertEqual(sorted(zipped.namelist()), [
                "Example/Example 2026-09-28 21-04-05.png",
                "Other The Sequel/Other The Sequel 2026-09-28 21-04-05.png"])

    def test_the_zip_of_one_game_is_named_for_it_with_no_folder(self) -> None:
        one = self._keep("Pictures0001", "2026-09-28T21:04:05")
        two = self._keep("Pictures0001", "2026-09-28T21:04:06")

        answer = self.client.post("/pictures/archive", json={"pictures": [
            {"game_id": "Pictures0001", "name": one},
            {"game_id": "Pictures0001", "name": two}]})

        self.assertIn('filename="Example.zip"', answer.headers["content-disposition"])
        with zipfile.ZipFile(BytesIO(answer.content)) as zipped:
            self.assertEqual(sorted(zipped.namelist()), [
                "Example 2026-09-28 21-04-05.png", "Example 2026-09-28 21-04-06.png"])
