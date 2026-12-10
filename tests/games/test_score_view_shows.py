"""Protects: (b) the score view's media is what the screen shows, for every theme and every
contract, and a DMD stays the dots alone.

A theme asks for `scoreview` and gets Full DMD where the screen shows it and the table has
one, else the DMD; under the DMD choice it never gets a Full DMD.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from typing import Any

from common.games import media_lookup
from common.games.game import Game
from common.games.media_lookup import DMD, FULL_DMD, NOTHING
from frontend.game_state import games_json
from tests.support.entries import entries_for
from tests.support.library import TempTree, fake_game

SHOWS = (FULL_DMD, DMD)


def _game(root: Path, *, dots: bool, full: bool, name: str = "Fathom") -> Game:
    folder = root / name
    medias = folder / "medias"
    medias.mkdir(parents=True)
    extra: dict[str, Any] = {}
    for flag, attr, video_attr, stem in ((dots, "dmd_image_path", "dmd_video_path", "dmd"),
                                        (full, "full_dmd_image_path",
                                         "full_dmd_video_path", "fulldmd")):
        if flag:
            (medias / f"{stem}.png").write_bytes(b"p")
            (medias / f"{stem}.mp4").write_bytes(b"v")
            extra[attr] = str(medias / f"{stem}.png")
            extra[video_attr] = str(medias / f"{stem}.mp4")
    return fake_game(folder, name, **extra)


class _Tables(TempTree):
    def setUp(self) -> None:
        super().setUp()
        self.both = _game(self.root, dots=True, full=True, name="Both")
        self.only_full = _game(self.root, dots=False, full=True, name="Full")
        self.only_dots = _game(self.root, dots=True, full=False, name="Dots")

    def name_of(self, path: str | None) -> str:
        return Path(path).name if path else ""


class TheOneDecisionTests(_Tables):
    def test_the_choice_is_the_files_a_theme_is_handed(self) -> None:
        for shows, table, picture, video in (
                (FULL_DMD, self.both, "fulldmd.png", "fulldmd.mp4"),
                (DMD, self.both, "dmd.png", "dmd.mp4"),
                (FULL_DMD, self.only_dots, "dmd.png", "dmd.mp4"),
                (DMD, self.only_dots, "dmd.png", "dmd.mp4"),
                (FULL_DMD, self.only_full, "fulldmd.png", "fulldmd.mp4"),
                (DMD, self.only_full, "", "")):
            with self.subTest(shows=shows, table=Path(str(table.full_path_game)).name):
                got = media_lookup.screen_payload(table, shows)

                self.assertEqual((self.name_of(got["DMDImagePath"]),
                                  self.name_of(got["DMDVideoPath"])), (picture, video))

    def test_nothing_hands_a_theme_no_score_view_file_and_keeps_the_files(self) -> None:
        for table in (self.both, self.only_full, self.only_dots):
            with self.subTest(table=Path(str(table.full_path_game)).name):
                got = media_lookup.screen_payload(table, NOTHING)

                self.assertEqual(got, {"DMDImagePath": None, "DMDVideoPath": None})
                self.assertFalse({"scoreview", "scoreview_video"}
                                 & set(media_lookup.resolved_kinds(table, shows=NOTHING)))
        self.assertIn("full_dmd", media_lookup.resolved_kinds(self.both))
        self.assertIn("scoreview", media_lookup.resolved_kinds(self.both))

    def test_a_table_with_only_a_full_dmd_lists_no_score_view_under_dmd(self) -> None:
        kinds = media_lookup.resolved_kinds(self.only_full, shows=DMD)

        self.assertNotIn("scoreview", kinds)
        self.assertNotIn("scoreview_video", kinds)
        self.assertIn("scoreview", media_lookup.resolved_kinds(self.only_full, shows=FULL_DMD))

    def test_the_kinds_a_manager_lists_stay_each_itself(self) -> None:
        kinds = media_lookup.resolved_kinds(self.only_full)

        self.assertIn("full_dmd", kinds)
        self.assertNotIn("scoreview", kinds)

    def test_pictures_and_videos_follow_the_same_rule(self) -> None:
        folder = Path(str(self.both.full_path_game)) / "medias"
        for shows, expect in ((FULL_DMD, "fulldmd"), (DMD, "dmd")):
            for kind, ext in (("scoreview", "png"), ("scoreview_video", "mp4")):
                with self.subTest(shows=shows, kind=kind):
                    got = media_lookup.screen_file(self.both, "", kind, shows)

                    self.assertEqual(got, str(folder / f"{expect}.{ext}"))

    def test_a_kind_that_is_not_the_score_views_is_its_own_file(self) -> None:
        for shows in SHOWS:
            self.assertEqual(media_lookup.screen_file(self.both, "", "full_dmd", shows),
                             self.both.full_dmd_image_path)


class TheRouteTests(_Tables):
    def test_the_media_route_answers_what_the_screen_shows(self) -> None:
        self.both.meta_config = {"vpinfe": {"game_id": "dmd0000001"}}
        for shows, kind, name in ((FULL_DMD, "scoreview", "fulldmd.png"),
                                  (FULL_DMD, "scoreview_video", "fulldmd.mp4"),
                                  (DMD, "scoreview", "dmd.png"),
                                  (DMD, "scoreview_video", "dmd.mp4")):
            with self.subTest(shows=shows, kind=kind):
                got = media_lookup.media_path([self.both], "dmd0000001", kind, shows=shows)

                self.assertEqual(got.name if got else "", name)

    def test_the_media_route_answers_nothing_under_nothing(self) -> None:
        self.both.meta_config = {"vpinfe": {"game_id": "dmd0000001"}}
        for kind in ("scoreview", "scoreview_video"):
            with self.subTest(kind=kind):
                self.assertIsNone(
                    media_lookup.media_path([self.both], "dmd0000001", kind, shows=NOTHING))

    def test_without_a_choice_each_kind_is_itself(self) -> None:
        self.both.meta_config = {"vpinfe": {"game_id": "dmd0000001"}}

        got = media_lookup.media_path([self.both], "dmd0000001", "scoreview")

        self.assertEqual(got.name if got else "", "dmd.png")


class ThePayloadTests(_Tables):
    def payload(self, shows: str, contract: int, table: Game) -> dict:
        said = json.loads(games_json(entries_for([table]), contract=contract, shows=shows))
        (row,) = said if contract == 1 else said["entries"]
        return row

    def test_contract_one_rows_carry_what_the_screen_shows(self) -> None:
        for shows, table, picture in ((FULL_DMD, self.both, "fulldmd.png"),
                                      (DMD, self.both, "dmd.png"),
                                      (FULL_DMD, self.only_full, "fulldmd.png")):
            with self.subTest(shows=shows):
                row = self.payload(shows, 1, table)

                self.assertEqual(self.name_of(row["DMDImagePath"]), picture)

    def test_a_table_with_only_a_full_dmd_has_no_dmd_under_dmd(self) -> None:
        row = self.payload(DMD, 1, self.only_full)

        self.assertFalse(row["DMDImagePath"])
        self.assertFalse(row["DMDVideoPath"])

    def test_nothing_leaves_a_contract_one_row_without_a_score_view(self) -> None:
        row = self.payload(NOTHING, 1, self.both)

        self.assertFalse(row["DMDImagePath"])
        self.assertFalse(row["DMDVideoPath"])
        self.assertNotIn("scoreview", self.payload(NOTHING, 2, self.both)["media"])

    def test_contract_two_lists_the_score_view_by_what_the_screen_plays(self) -> None:
        self.assertIn("scoreview", self.payload(FULL_DMD, 2, self.only_full)["media"])
        self.assertNotIn("scoreview", self.payload(DMD, 2, self.only_full)["media"])


if __name__ == "__main__":
    unittest.main()
