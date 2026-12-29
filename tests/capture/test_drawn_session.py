"""Protects: (d) a table recorded by the app that plays it is placed, closed or failed as it ended.

The app draws each window itself and says so on its output, so these runs stand in for it
with a launch that prints what it prints and writes what it writes.
"""

from __future__ import annotations

import dataclasses
import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

from apps.vpx.capture import VPXCapture
from common.apps.contract import Drawing
from common.capture import drawn_session, session, settings
from common.games.media_files import SkipError
from common.host import launch, launch_state

QUICK = settings.Settings(length=0.3, wait=0, fps=30, size="1920",  # type: ignore[arg-type]
                          video_codec="auto", playfield_orientation="bottom_right",
                          sound=False, sound_source="auto")
SIZES = {"playfield": (3840, 2160), "backglass": (1280, 1024), "scoreview": (1920, 480)}


def _config() -> Any:
    import configparser

    held = configparser.ConfigParser()
    held["presentation"] = {"scoreview_shows": "scoreview"}
    return held


class App:
    """A launch that prints lines and writes files for each drawing it is asked for."""

    def __init__(self, *, writes: dict[str, bytes] | None = None, says_error: str = "",
                 omits: tuple[str, ...] = (), exit_code: int | None = None,
                 raises: str = "") -> None:
        self.writes = writes or {}
        self.says_error = says_error
        self.omits = omits
        self.exit_code = exit_code
        self.raises = raises
        self.drawings: list[Drawing] = []
        self.placed: list[tuple] = []

    def launch(self, game: Any, config: Any, **kwargs: Any) -> None:
        if self.raises:
            raise launch.LaunchUnavailableError(self.raises)
        drawn = kwargs["drawn"]
        drawing = drawn.drawing
        self.drawings.append(drawing)
        drawn.exit_code = self.exit_code
        if self.says_error:
            drawn.on_line("VPXCAPTURE " + json.dumps({"event": "error",
                                                       "message": self.says_error}))
            return
        suffix = ".webp" if drawing.picture else ".f4v"
        outputs = []
        for window in drawing.sizes:
            if window in self.omits:
                continue
            path = Path(drawing.folder) / f"{window}{suffix}"
            path.write_bytes(self.writes.get(window, b"drawn"))
            outputs.append({"display": window, "path": str(path)})
        drawn.on_line("VPXCAPTURE " + json.dumps({"event": "progress", "phase": "x",
                                                   "frame": 1, "total": 2}))
        drawn.on_line("VPXCAPTURE " + json.dumps({"event": "done", "outputs": outputs}))

    def place(self, *args: Any) -> dict[str, str]:
        self.placed.append(args)
        return {"written": f"{args[1]}{Path(args[3]).suffix}"}

    def kit(self) -> session.Kit:
        return session.Kit(launch=self.launch, stop=lambda: True, place=self.place)


class DrawnSessionTests(unittest.TestCase):
    def setUp(self) -> None:
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.work = Path(held.name) / "recording"
        launch_state.clear()
        self.addCleanup(launch_state.clear)

    def record(self, app: App, kinds: tuple[str, ...], *, view: str = "",
               halt: threading.Event | None = None, sizes: dict[str, Any] | None = None,
               chosen: settings.Settings | None = None) -> session.Result:
        target = session.Target("game1", SimpleNamespace(full_path_game=""), "", None, kinds,
                                view=view)
        return drawn_session.DrawnSession(
            target, chosen or QUICK, hears=VPXCapture().draw_heard, sizes=sizes or SIZES,
            work=self.work,
            config=_config(), kit=app.kit(), halt=halt).run()

    def test_each_file_is_kept_as_the_app_wrote_it(self) -> None:
        app = App()

        result = self.record(app, ("playfield_video", "backglass"))

        self.assertEqual(result.state, session.RECORDED)
        self.assertEqual({(args[1], Path(args[3]).suffix) for args in app.placed},
                         {("playfield_video", ".f4v"), ("backglass", ".webp")})
        self.assertEqual([one.picture for one in app.drawings], [False, True])

    def test_desktop_and_full_single_screen_are_drawn_once_and_each_gets_the_file(self) -> None:
        app = App()

        result = self.record(app, ("playfield_desktop", "playfield_fss_video"),
                             view="desktop")

        self.assertEqual(result.state, session.RECORDED)
        self.assertEqual([one.picture for one in app.drawings], [False, True])
        self.assertEqual({(args[1], Path(args[3]).suffix) for args in app.placed},
                         {("playfield_desktop", ".webp"), ("playfield_fss_video", ".f4v")})

    def test_one_asked_for_by_both_names_is_placed_under_both(self) -> None:
        app = App()

        self.record(app, ("playfield_desktop", "playfield_fss"), view="desktop")

        self.assertEqual(len(app.drawings), 1)
        self.assertEqual({args[1] for args in app.placed},
                         {"playfield_desktop", "playfield_fss"})

    def test_a_window_the_app_drew_nothing_on_is_said_and_the_rest_are_placed(self) -> None:
        app = App(omits=("backglass",))

        result = self.record(app, ("playfield_video", "backglass_video"))

        self.assertEqual([one["kind"] for one in result.placed], ["playfield_video"])
        self.assertEqual([(one["kind"], one["reason"]["key"]) for one in result.failed],
                         [("backglass_video", drawn_session.NOTHING_DRAWN)])

    def test_an_app_that_finishes_with_every_window_empty_says_what_each_showed(self) -> None:
        app = App(omits=("backglass", "scoreview"))

        result = self.record(app, ("backglass", "scoreview"))

        self.assertEqual(app.placed, [])
        self.assertEqual(result.state, session.FAILED)
        self.assertEqual([(one["kind"], one["reason"]["key"]) for one in result.failed],
                         [("backglass", drawn_session.NOTHING_DRAWN),
                          ("scoreview", drawn_session.NOTHING_DRAWN)])

    def test_an_empty_file_is_not_placed(self) -> None:
        app = App(writes={"playfield": b""})

        result = self.record(app, ("playfield_video",))

        self.assertEqual(app.placed, [])
        self.assertEqual(result.state, session.FAILED)
        self.assertEqual(result.failed[0]["reason"]["key"], session.NOT_WRITTEN)

    def test_what_the_app_says_failed_is_the_reason(self) -> None:
        app = App(says_error="no such table")

        result = self.record(app, ("playfield_video",))

        self.assertEqual(result.state, session.FAILED)
        self.assertEqual(result.reason["detail"], "no such table")  # type: ignore[index]

    def test_an_app_that_ends_with_nothing_said_is_closed(self) -> None:
        app = App(omits=("playfield",))
        app.launch = lambda *a, **k: None  # type: ignore[method-assign]

        result = self.record(app, ("playfield_video",))

        self.assertEqual(result.state, session.CLOSED)

    def test_a_launch_that_cannot_start_fails_the_table(self) -> None:
        result = self.record(App(raises="no such program"), ("playfield_video",))

        self.assertEqual(result.state, session.FAILED)
        self.assertIn("no such program", result.reason["detail"])  # type: ignore[index]

    def test_the_full_single_screen_picture_is_drawn_at_its_own_size(self) -> None:
        app = App()

        self.record(app, (session.FSS,), view="fss")

        self.assertEqual(app.drawings[0].sizes, {"playfield": drawn_session.FSS_SIZE})

    def test_a_halted_run_places_nothing(self) -> None:
        halt = threading.Event()
        halt.set()
        app = App()

        result = self.record(app, ("playfield_video",), halt=halt)

        self.assertEqual(result.state, session.STOPPED)
        self.assertEqual(app.placed, [])

    def _turning(self, app: App, sizes: dict[str, Any], orientation: str,
                 kinds: tuple[str, ...] = ("playfield_video",), fails: bool = False
                 ) -> tuple[session.Result, list[int]]:
        """A run with the turn replaced by one that notes its angle and writes the file."""
        asked: list[int] = []

        def turn_file(source: Path, staged: Path, ccw: int, ffmpeg: Any) -> None:
            asked.append(ccw)
            if fails:
                raise SkipError("no FFmpeg")
            staged.write_bytes(b"turned")

        chosen = dataclasses.replace(QUICK, playfield_orientation=orientation)
        with mock.patch.object(drawn_session.media_rotate, "turn_file", turn_file):
            return self.record(app, kinds, sizes=sizes, chosen=chosen), asked

    def test_a_playfield_drawn_in_a_portrait_frame_is_turned_to_bottom_at_right(self) -> None:
        app = App()

        result, asked = self._turning(app, {**SIZES, "playfield": (1080, 1920)},
                                      "bottom_right")

        self.assertEqual(asked, [90])
        self.assertEqual([one["kind"] for one in result.placed], ["playfield_video"])
        self.assertEqual(Path(app.placed[0][3]).parent.name, drawn_session.TURNED)

    def test_a_playfield_already_the_way_chosen_is_not_turned(self) -> None:
        for sizes, orientation in (({"playfield": (1920, 1080)}, "bottom_right"),
                                   ({"playfield": (1080, 1920)}, "upright")):
            with self.subTest(sizes=sizes, orientation=orientation):
                result, asked = self._turning(App(), {**SIZES, **sizes}, orientation)

                self.assertEqual(asked, [])
                self.assertEqual(result.state, session.RECORDED)

    def test_a_playfield_that_cannot_be_turned_is_failed_and_not_placed(self) -> None:
        app = App()

        result, _ = self._turning(app, {**SIZES, "playfield": (1080, 1920)}, "bottom_left",
                                  fails=True)

        self.assertEqual(app.placed, [])
        self.assertEqual([(one["kind"], one["reason"]["key"]) for one in result.failed],
                         [("playfield_video", session.NOT_TURNED)])

    def test_the_windows_beside_the_cabinet_playfield_are_not_turned(self) -> None:
        for kinds in (("backglass_video",), ("playfield_desktop_video",)):
            with self.subTest(kinds=kinds):
                _, asked = self._turning(App(), {**SIZES, "playfield": (1080, 1920)},
                                         "bottom_left", kinds=kinds)

                self.assertEqual(asked, [])

    def test_a_size_keeps_its_shape_and_is_even(self) -> None:
        self.assertEqual(drawn_session.fitted((3840, 2160), 1920), (1920, 1080))
        self.assertEqual(drawn_session.fitted((1281, 1025), None), (1280, 1024))
        self.assertEqual(drawn_session.fitted(None, 1920), (0, 0))


if __name__ == "__main__":
    unittest.main()
