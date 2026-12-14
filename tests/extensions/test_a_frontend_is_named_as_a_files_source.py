"""Protects: (b) an extension names the program a file came from, and core keeps that name.

A name a media refresh treats as its own would let the refresh replace a person's imported
file, so core refuses those names before any file is written.
"""

from __future__ import annotations

import unittest
from pathlib import Path

from common.games import asset_origin, info_files
from tests.extensions.test_put_asset import PutAssetCase


class OriginTests(PutAssetCase):
    def setUp(self) -> None:
        super().setUp()
        info_files.game_info_path(self.game).write_text("{}", encoding="utf-8")

    def _file(self, name: str) -> Path:
        path = self.source / name
        path.write_bytes(name.encode())
        return path

    def _recorded(self, landed: str) -> dict:
        return asset_origin.sources(self.game)["medias/" + landed]

    def test_a_named_frontend_is_the_source_and_the_date_is_kept(self) -> None:
        landed = self.games.put_media("g1", "wheel", self._file("w.png"), table_stem="Taxi",
                                      origin="PinUP Popper")

        source = self._recorded(landed)
        self.assertEqual(source["host"], "PinUP Popper")
        self.assertTrue(source["added"].endswith("Z"))

    def test_no_name_reads_as_the_persons_own(self) -> None:
        landed = self.games.put_media("g1", "wheel", self._file("w.png"), table_stem="Taxi")

        self.assertEqual(self._recorded(landed)["host"], "user")

    def test_a_name_a_refresh_owns_is_refused_before_a_file_is_written(self) -> None:
        for origin in ("vpinmediadb", "unknown", "capture"):
            with self.subTest(origin), self.assertRaises(ValueError):
                self.games.put_media("g1", "wheel", self._file("w.png"), table_stem="Taxi",
                                     origin=origin)
        self.assertFalse((self.game / "medias").exists()
                         and any((self.game / "medias").iterdir()))

    def test_a_kept_file_names_its_frontend_too(self) -> None:
        self.games.put_other_media("g1", "Other1", self._file("a.png"), table_stem="Taxi",
                                   origin="PinballX")

        self.assertEqual({one["host"] for one in asset_origin.sources(self.game).values()},
                         {"PinballX"})


if __name__ == "__main__":
    unittest.main()
