"""Protects: (b), (c), (e) the playfield is filed under the view a table plays in, a stored
Full Single Screen choice keeps recording what it did, and a table whose score view is off
gets a black picture instead of the reels its backglass draws."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any
from unittest.mock import patch

from common.apps.contract import VIEW_CABINET, VIEW_DESKTOP, VIEW_FSS
from common.capture import run, session, settings
from tests.capture.test_preflight import config
from tests.capture.test_run import GAME_ID, _Library, _Started

OFF = {"key": "capture.screen.not_shown", "params": {"app": "VPX", "window": "scoreview"},
       "fix": "none", "remedy": None}


def _asks(view: str, off: dict[str, Any] | None = None):
    return (patch("common.capture.placing.plays", return_value=view),
            patch("common.capture.placing.off", return_value=off or {}))


class _Plays(_Library):
    def play(self, view: str, off: dict[str, Any] | None = None, **kwargs) -> dict:
        plays, offs = _asks(view, off)
        with plays, offs:
            return self.plan(**kwargs)


class FilingTests(_Plays):
    def test_a_desktop_table_files_its_playfield_as_the_desktop_one(self) -> None:
        planned = self.play(VIEW_DESKTOP, kinds=["playfield", "playfield_video"])

        self.assertEqual([row["files_as"] for row in planned["targets"][0]["kinds"]],
                         ["playfield_desktop", "playfield_desktop_video"])

    def test_a_cabinet_table_files_it_as_the_playfield(self) -> None:
        planned = self.play(VIEW_CABINET, kinds=["playfield", "playfield_video"])

        self.assertEqual([row["files_as"] for row in planned["targets"][0]["kinds"]],
                         ["playfield", "playfield_video"])

    def test_a_table_playing_in_the_full_single_screen_files_it_in_one_launch(self) -> None:
        with patch("common.capture.placing.views", return_value=frozenset({VIEW_FSS})), \
                patch("common.host.launch.this_devices_copy", side_effect=lambda game: game):
            planned = self.play(VIEW_FSS, kinds=["playfield", "playfield_fss"])

        rows = {row["kind"]: row for row in planned["targets"][0]["kinds"]}
        self.assertEqual(rows["playfield"]["files_as"], "playfield_fss")
        self.assertEqual((rows["playfield_fss"]["does"], planned["launches"]), ("leave", 1))

    def test_the_full_single_screen_video_is_recorded_with_the_image(self) -> None:
        with patch("common.capture.placing.views", return_value=frozenset({VIEW_FSS})), \
                patch("common.host.launch.this_devices_copy", side_effect=lambda game: game):
            planned = self.play(VIEW_CABINET, kinds=["playfield_fss", "playfield_fss_video"])

        self.assertEqual((planned["targets"][0]["recording"], planned["launches"]),
                         (["playfield_fss", "playfield_fss_video"], 1))


class ChosenViewTests(_Plays):
    """A view ticked beside Auto: filed where a viewer looks for it, one more launch for a
    view the table does not play in, and only the app's own recorder draws Standard and
    Desktop."""

    def play(self, view: str, off: dict[str, Any] | None = None, **kwargs) -> dict:
        with patch("common.capture.run._recorder_for", return_value=kwargs.pop(
                "recorder", settings.DRAWN)):
            return super().play(view, off, **kwargs)

    def test_standard_is_filed_as_the_plain_playfield_in_a_launch_of_its_own(self) -> None:
        planned = self.play(VIEW_DESKTOP, kinds=["playfield_standard"])

        self.assertEqual(planned["targets"][0]["kinds"][0]["files_as"], "playfield")
        self.assertEqual(planned["launches"], 1)

    def test_a_view_the_table_plays_in_is_the_same_recording_as_auto(self) -> None:
        planned = self.play(VIEW_CABINET, kinds=["playfield", "playfield_standard"])

        rows = {row["kind"]: row for row in planned["targets"][0]["kinds"]}
        self.assertEqual(rows["playfield_standard"]["does"], "leave")
        self.assertEqual(rows["playfield_standard"]["reason"]["key"],
                         run.SAME_AS_PLAYFIELD)
        self.assertEqual(planned["launches"], 1)

    def test_a_view_the_table_plays_in_is_left_even_when_the_playfield_is_not_ticked(self) -> None:
        planned = self.play(VIEW_CABINET, fill=["playfield_standard"],
                            replace=["playfield_standard"])

        row = planned["targets"][0]["kinds"][0]
        self.assertEqual((row["does"], row["reason"]["key"]), ("leave", run.SAME_AS_PLAYFIELD))

    def test_desktop_and_full_single_screen_share_one_launch(self) -> None:
        with patch("common.capture.placing.views",
                   return_value=frozenset({VIEW_CABINET, VIEW_DESKTOP, VIEW_FSS})), \
                patch("common.host.launch.this_devices_copy", side_effect=lambda game: game):
            planned = self.play(VIEW_CABINET, kinds=["playfield", "playfield_desktop",
                                                     "playfield_fss"])

        self.assertEqual(planned["launches"], 2)

    def test_screen_recording_leaves_standard_and_desktop_to_the_app(self) -> None:
        planned = self.play(VIEW_CABINET, recorder=settings.SCREEN,
                            kinds=["playfield", "playfield_standard", "playfield_desktop"])

        reasons = {row["kind"]: (row.get("reason") or {}).get("key")
                   for row in planned["targets"][0]["kinds"]}
        self.assertEqual(reasons["playfield_standard"], run.NEEDS_APP)
        self.assertEqual(reasons["playfield_desktop"], run.NEEDS_APP)
        self.assertEqual(planned["launches"], 1)

    def test_a_stored_full_single_screen_choice_still_records_it(self) -> None:
        chosen = settings.read(overrides={"playfield": "none", "playfield_fss": "both",
                                          "sound": False})

        kept = [kind for kind in session.ticked(chosen, config()) if kind.startswith("playfield")]
        self.assertEqual(kept, ["playfield_fss", "playfield_fss_video"])


class ScoreViewOffTests(_Plays):
    def test_its_picture_is_a_black_one_and_its_video_is_left(self) -> None:
        planned = self.play(VIEW_CABINET, {"scoreview": OFF},
                            kinds=["scoreview", "scoreview_video"])

        rows = {row["kind"]: row for row in planned["targets"][0]["kinds"]}
        video = rows["scoreview_video"]
        self.assertEqual(rows["scoreview"]["blank"], True)
        self.assertEqual((video["does"], video["reason"]), ("leave", OFF))
        self.assertEqual(planned["launches"], 0)

    def test_the_picture_is_the_kind_save_as_names(self) -> None:
        planned = self.play(VIEW_CABINET, {"scoreview": OFF},
                            kinds=["scoreview", "scoreview_video"])

        self.assertEqual(planned["targets"][0]["blank"], ["scoreview"])


class BlankRunTests(_Started):
    def test_a_black_picture_is_placed_without_launching_the_table(self) -> None:
        from common.capture import run

        plays, offs = _asks(VIEW_CABINET, {"scoreview": OFF})
        with plays, offs, patch("common.capture.session.blank") as blank:
            blank.return_value = session.Result(session.RECORDED, placed=[{"kind": "scoreview"}])
            job = self.finished(run.start(run.Request(games=[GAME_ID], kinds=["scoreview"])))

        self.assertEqual(self.sessions, [])
        self.assertEqual(blank.call_args.args[0].kinds, ("scoreview",))
        assert isinstance(job.result, dict)
        self.assertEqual(job.result["tables"][0]["state"], session.RECORDED)


class BlankPictureTests(_Library):
    def test_it_writes_a_black_picture_of_each_kind(self) -> None:
        from PIL import Image

        written: dict[str, tuple[Any, tuple[int, int]]] = {}

        def land(target: Any, kit: Any, result: Any, made: dict[str, Path]) -> None:
            for kind, path in made.items():
                with Image.open(path) as picture:
                    written[kind] = (picture.convert("RGB").getextrema(), picture.size)
            result.placed.append({"kind": "scoreview"})

        target = session.Target(GAME_ID, None, "", None, ("scoreview",))
        with tempfile.TemporaryDirectory() as work, \
                patch("common.capture.session.land", side_effect=land), \
                patch("common.capture.session.refresh"):
            result = session.blank(target, session.Kit(), Path(work) / "blank", at_once=False)

        self.assertEqual(result.state, session.RECORDED)
        self.assertFalse(result.at_once)
        self.assertEqual(written["scoreview"], (((0, 0), (0, 0), (0, 0)), session.BLANK_SIZE))
