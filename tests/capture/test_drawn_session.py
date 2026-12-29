"""Protects: (d) a table recorded by the app that plays it is placed, closed or failed as it ended.

The app draws each window itself and says so on its output, so these runs stand in for it
with a launch that prints what it prints and writes what it writes.
"""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from apps.vpx.capture import VPXCapture
from common.apps.contract import Drawing
from common.capture import drawn_session, session, settings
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
               halt: threading.Event | None = None) -> session.Result:
        target = session.Target("game1", SimpleNamespace(full_path_game=""), "", None, kinds,
                                view=view)
        return drawn_session.DrawnSession(
            target, QUICK, hears=VPXCapture().draw_heard, sizes=SIZES, work=self.work,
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

    def test_a_size_keeps_its_shape_and_is_even(self) -> None:
        self.assertEqual(drawn_session.fitted((3840, 2160), 1920), (1920, 1080))
        self.assertEqual(drawn_session.fitted((1281, 1025), None), (1280, 1024))
        self.assertEqual(drawn_session.fitted(None, 1920), (0, 0))


if __name__ == "__main__":
    unittest.main()
