"""Protects: (b) the score view's media is what the device's Score View Shows says, for every
theme and every contract.

A theme asks for `scoreview` and gets the Score View file; under Full DMD the Full DMD file
where the table has one; under Real DMD the Real DMD file alone, never a picture.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from typing import Any

from common.games import media_lookup
from common.games.game import Game
from common.games.media_lookup import FULL_DMD, NOTHING, REAL_DMD, SCORE_VIEW, Shows
from frontend.game_state import games_json
from tests.support.entries import entries_for
from tests.support.library import TempTree, fake_game

SCORE, FULL, REAL = Shows(SCORE_VIEW), Shows(FULL_DMD), Shows(REAL_DMD)
OFF = Shows(NOTHING)

# The file each kind is saved as, and the attributes the scan resolves it into.
_FILES = {"score": ("dmd", "dmd_image_path", "dmd_video_path"),
          "full": ("fulldmd", "full_dmd_image_path", "full_dmd_video_path"),
          "real": ("realdmd", "real_dmd_image_path", "real_dmd_video_path"),
          "color": ("realdmd-color", "real_dmd_color_image_path",
                    "real_dmd_color_video_path")}


def _game(root: Path, *held: str, name: str) -> Game:
    folder = root / name
    medias = folder / "medias"
    medias.mkdir(parents=True)
    extra: dict[str, Any] = {}
    for one in held:
        stem, picture, video = _FILES[one]
        (medias / f"{stem}.png").write_bytes(b"p")
        (medias / f"{stem}.mp4").write_bytes(b"v")
        extra[picture] = str(medias / f"{stem}.png")
        extra[video] = str(medias / f"{stem}.mp4")
    return fake_game(folder, name, **extra)


class _Tables(TempTree):
    def setUp(self) -> None:
        super().setUp()
        self.both = _game(self.root, "score", "full", name="Both")
        self.only_full = _game(self.root, "full", name="Full")
        self.only_score = _game(self.root, "score", name="Score")
        self.real = _game(self.root, "score", "real", "color", name="Real")
        self.only_color = _game(self.root, "color", name="Color")

    def name_of(self, path: str | None) -> str:
        return Path(path).name if path else ""

    def given(self, table: Game, shows: Shows) -> tuple[str, str]:
        got = media_lookup.screen_payload(table, shows)
        return self.name_of(got["DMDImagePath"]), self.name_of(got["DMDVideoPath"])


class TheOneDecisionTests(_Tables):
    def test_the_choice_is_the_files_a_theme_is_handed(self) -> None:
        for shows, table, picture in (
                (SCORE, self.both, "dmd"),
                (FULL, self.both, "fulldmd"),
                (FULL, self.only_score, "dmd"),
                (SCORE, self.only_full, ""),
                (FULL, self.only_full, "fulldmd")):
            with self.subTest(shows=shows.shows, table=Path(str(table.full_path_game)).name):
                self.assertEqual(self.given(table, shows),
                                 (f"{picture}.png", f"{picture}.mp4") if picture else ("", ""))

    def test_real_dmd_plays_its_own_file_by_priority_and_never_a_picture(self) -> None:
        for priority, expect in (("color", "realdmd-color"), ("standard", "realdmd")):
            with self.subTest(priority=priority):
                self.assertEqual(self.given(self.real, Shows(REAL_DMD, priority)),
                                 (f"{expect}.png", f"{expect}.mp4"))
        self.assertEqual(self.given(self.only_color, Shows(REAL_DMD, "standard")),
                         ("realdmd-color.png", "realdmd-color.mp4"))
        for table in (self.both, self.only_score, self.only_full):
            with self.subTest(table=Path(str(table.full_path_game)).name):
                self.assertEqual(self.given(table, REAL), ("", ""))

    def test_nothing_hands_a_theme_no_score_view_file_and_keeps_the_files(self) -> None:
        for table in (self.both, self.only_full, self.only_score):
            with self.subTest(table=Path(str(table.full_path_game)).name):
                shown = media_lookup.screen_payload(table, OFF)
                self.assertEqual((shown["DMDImagePath"], shown["DMDVideoPath"]), (None, None))
                self.assertFalse({"scoreview", "scoreview_video"}
                                 & set(media_lookup.resolved_kinds(table, shows=OFF)))
        self.assertIn("full_dmd", media_lookup.resolved_kinds(self.both))
        self.assertIn("scoreview", media_lookup.resolved_kinds(self.both))

    def test_a_table_with_only_a_full_dmd_lists_no_score_view_unless_full_dmd_shows(self) -> None:
        for shows, listed in ((SCORE, False), (REAL, False), (FULL, True)):
            with self.subTest(shows=shows.shows):
                self.assertEqual(
                    "scoreview" in media_lookup.resolved_kinds(self.only_full, shows=shows),
                    listed)

    def test_the_kinds_a_manager_lists_stay_each_itself(self) -> None:
        kinds = media_lookup.resolved_kinds(self.only_full)

        self.assertIn("full_dmd", kinds)
        self.assertNotIn("scoreview", kinds)

    def test_pictures_and_videos_follow_the_same_rule(self) -> None:
        folder = Path(str(self.both.full_path_game)) / "medias"
        for shows, expect in ((FULL, "fulldmd"), (SCORE, "dmd")):
            for kind, ext in (("scoreview", "png"), ("scoreview_video", "mp4")):
                with self.subTest(shows=shows.shows, kind=kind):
                    got = media_lookup.screen_file(self.both, "", kind, shows)

                    self.assertEqual(got, str(folder / f"{expect}.{ext}"))

    def test_a_kind_that_is_not_the_score_views_is_its_own_file(self) -> None:
        for shows in (SCORE, FULL, REAL, OFF):
            self.assertEqual(media_lookup.screen_file(self.both, "", "full_dmd", shows),
                             self.both.full_dmd_image_path)


class TheRouteTests(_Tables):
    def test_the_media_route_answers_what_the_screen_shows(self) -> None:
        self.both.meta_config = {"vpinfe": {"game_id": "dmd0000001"}}
        for shows, kind, name in ((FULL, "scoreview", "fulldmd.png"),
                                  (FULL, "scoreview_video", "fulldmd.mp4"),
                                  (SCORE, "scoreview", "dmd.png"),
                                  (SCORE, "scoreview_video", "dmd.mp4")):
            with self.subTest(shows=shows.shows, kind=kind):
                got = media_lookup.media_path([self.both], "dmd0000001", kind, shows=shows)

                self.assertEqual(got.name if got else "", name)

    def test_the_media_route_answers_nothing_under_nothing(self) -> None:
        self.both.meta_config = {"vpinfe": {"game_id": "dmd0000001"}}
        for kind in ("scoreview", "scoreview_video"):
            with self.subTest(kind=kind):
                self.assertIsNone(
                    media_lookup.media_path([self.both], "dmd0000001", kind, shows=OFF))

    def test_without_a_choice_each_kind_is_itself(self) -> None:
        self.both.meta_config = {"vpinfe": {"game_id": "dmd0000001"}}

        got = media_lookup.media_path([self.both], "dmd0000001", "scoreview")

        self.assertEqual(got.name if got else "", "dmd.png")


class ThePayloadTests(_Tables):
    def payload(self, shows: Shows, contract: int, table: Game) -> dict:
        said = json.loads(games_json(entries_for([table]), contract=contract, shows=shows))
        (row,) = said if contract == 1 else said["entries"]
        return row

    def test_contract_one_rows_carry_what_the_screen_shows(self) -> None:
        for shows, table, picture in ((FULL, self.both, "fulldmd.png"),
                                      (SCORE, self.both, "dmd.png"),
                                      (FULL, self.only_full, "fulldmd.png"),
                                      (REAL, self.real, "realdmd-color.png")):
            with self.subTest(shows=shows.shows):
                row = self.payload(shows, 1, table)

                self.assertEqual(self.name_of(row["DMDImagePath"]), picture)

    def test_a_table_with_only_a_full_dmd_has_no_score_view_under_score_view(self) -> None:
        row = self.payload(SCORE, 1, self.only_full)

        self.assertFalse(row["DMDImagePath"])
        self.assertFalse(row["DMDVideoPath"])

    def test_nothing_leaves_a_contract_one_row_without_a_score_view(self) -> None:
        row = self.payload(OFF, 1, self.both)

        self.assertFalse(row["DMDImagePath"])
        self.assertFalse(row["DMDVideoPath"])
        self.assertNotIn("scoreview", self.payload(OFF, 2, self.both)["media"])

    def test_contract_two_lists_the_score_view_by_what_the_screen_plays(self) -> None:
        self.assertIn("scoreview", self.payload(FULL, 2, self.only_full)["media"])
        self.assertNotIn("scoreview", self.payload(SCORE, 2, self.only_full)["media"])


if __name__ == "__main__":
    unittest.main()
