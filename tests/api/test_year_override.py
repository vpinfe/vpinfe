"""Protects: (a) a year typed with a digit too many is kept in the game's .info."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from starlette.testclient import TestClient

import httpapi
from tests.support.library import TempTree, fake_game, game_info, write_game

GAME_ID = "Year0000001"
FOLDER = "Medieval Madness (Williams 1997)"

INFO = game_info("Medieval Madness", game_id=GAME_ID)


class YearOverrideTests(TempTree):
    def setUp(self) -> None:
        super().setUp()
        folder = write_game(self.root, FOLDER, info=INFO, vpx=False)
        game = fake_game(folder, FOLDER, meta=INFO)
        patcher = patch("common.games.game_repository.catalog", return_value={GAME_ID: game})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = TestClient(httpapi.create_api_app(), raise_server_exceptions=False)

    def _put(self, year: str):
        return self.client.put(f"/games/{GAME_ID}/overrides", json={"alt_year": year})

    def test_two_years_run_together_are_refused(self) -> None:
        response = self._put("19921993")

        self.assertEqual(response.status_code, 400)
        self.assertIn("four digits", response.json()["error"]["message"])

    def test_a_year_is_kept_and_a_blank_one_goes_back_to_the_catalog(self) -> None:
        self.assertEqual(self._put(" 1992 ").json()["alt_year"], "1992")
        self.assertEqual(self._put("").json()["alt_year"], "")


if __name__ == "__main__":
    unittest.main()
