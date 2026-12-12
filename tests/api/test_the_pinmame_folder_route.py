"""Protects: (b) the PinMAME Folder is one answer an API consumer can ask for, with the
path, what the disk says of it, how many ROM sets it holds, and where a device that has
none could get one."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from starlette.testclient import TestClient

import httpapi
from common.games import pinmame_folder, pinmame_folder_ops
from httpapi import models


class PinmameFolderRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "roms").mkdir()
        (self.root / "roms" / "afm_113b.zip").write_bytes(b"")
        (self.root / "roms" / "notes.txt").write_bytes(b"")
        pinmame_folder._looks.clear()
        self.addCleanup(pinmame_folder._looks.clear)
        self.client = TestClient(httpapi.create_api_app(), raise_server_exceptions=False)

    def _ask(self, folder: str) -> dict:
        with mock.patch.object(pinmame_folder, "configured", return_value=folder), \
                mock.patch.object(pinmame_folder_ops, "_offer", return_value=None), \
                mock.patch.object(pinmame_folder_ops, "_suggest", return_value=None):
            got = self.client.get("/locations/pinmame-folder")
        self.assertEqual(got.status_code, 200, got.text)
        return got.json()

    def test_a_folder_that_is_there_says_how_many_sets_it_holds(self) -> None:
        said = self._ask(str(self.root))

        self.assertEqual((said["path"], said["state"], said["roms"]),
                         (str(self.root), "ok", 1))

    def test_one_that_is_gone_says_so_and_holds_none(self) -> None:
        said = self._ask(str(self.root / "gone"))

        self.assertNotEqual(said["state"], "ok")
        self.assertEqual(said["roms"], 0)

    def test_none_set_offers_what_there_is(self) -> None:
        with mock.patch.object(pinmame_folder, "configured", return_value=""), \
                mock.patch.object(pinmame_folder_ops, "_offer",
                                  return_value={"path": "/p", "roms": 3}), \
                mock.patch.object(pinmame_folder_ops, "_suggest",
                                  return_value={"path": "/q"}):
            said = self.client.get("/locations/pinmame-folder").json()

        self.assertEqual((said["path"], said["offer"], said["suggest"]),
                         ("", {"path": "/p", "roms": 3}, {"path": "/q"}))

    def test_a_game_says_whose_folder_it_reads_and_what_state_that_is_in(self) -> None:
        chain = models.PinmameChain.model_validate({
            "declared": "afm_113b", "alias_of": None, "effective": "afm_113b",
            "required": None, "catalog": None, "clone_of": None, "audit": "unreachable",
            "installed": None, "nvram": {"present": False}, "where": "shared",
            "folder": {"path": "/pm", "state": "not_connected", "reason": "no answer"}})

        self.assertEqual((chain.where, chain.folder.path if chain.folder else None),
                         ("shared", "/pm"))
        self.assertIsNone(chain.installed)


if __name__ == "__main__":
    unittest.main()
