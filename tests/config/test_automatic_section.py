"""Protects: (a) a setting made under the beta.5 section name [updates] is still in force
after the section became [automatic].

The file on a beta tester's disk, the old address of the settings API, and the old page
address of a saved bookmark.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

import httpapi
from common.config.config_store import ConfigStore
from common.settings import config_service
from manager.kit import deeplink

CHANGED = {"refresh_minutes": "360", "match_new_games": "false", "update_game_details": "true",
           "get_media_for_new_games": "false", "update_downloaded_media": "false",
           "ask_where_new_games_go": "false", "download_spreadsheet": "weekly"}


class TheOldSectionName(unittest.TestCase):
    def setUp(self) -> None:
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "vpinfe.ini"
        lines = "".join(f"{key} = {value}\n" for key, value in CHANGED.items())
        self.path.write_text(f"[updates]\n{lines}", encoding="utf-8")
        self.store = ConfigStore(str(self.path))

    def test_a_beta_5_file_loads_under_the_new_name_and_keeps_every_value(self) -> None:
        for key, value in CHANGED.items():
            with self.subTest(key=key):
                self.assertEqual(value, self.store.config.get("automatic", key))

        self.assertFalse(self.store.config.has_section("updates"))

    def test_the_settings_api_answers_the_old_section_name_with_the_new_values(self) -> None:
        real = config_service.get_ini_config
        config_service.get_ini_config = lambda: self.store
        self.addCleanup(setattr, config_service, "get_ini_config", real)
        client = TestClient(httpapi.create_api_app(), raise_server_exceptions=False)

        old = client.get("/config/settings/updates")
        new = client.get("/config/settings/automatic")

        self.assertEqual(200, old.status_code, old.text)
        self.assertEqual(new.json(), old.json())
        self.assertEqual("360", str(old.json()["refresh_minutes"]))

    def test_a_bookmark_of_the_old_page_opens_automatic(self) -> None:
        state: dict = {}

        deeplink.apply(state, {"view": "settings", "page": "library.updates"},
                       views=["settings"], sections=[])

        self.assertEqual("library.automatic", state["settings_page"])
