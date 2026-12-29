"""Protects: (d) a Mac opens its frontend windows with the engine it chose, each window is told
when a table is up and when it is gone, and a launch is never stopped by a window that cannot
be told.
"""

from __future__ import annotations

import io
import json
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest import mock

from common.devices import browser_engine
from frontend import play_events, webkit_host, webkit_manager
from frontend.chromium_manager import ChromiumManager

SCREEN = SimpleNamespace(x=1920, y=-30, width=1080, height=1920.0)


class _Pipe(io.BytesIO):
    def __init__(self, log: list[str] | None = None, name: str = "") -> None:
        super().__init__()
        self._log, self._name = log, name

    def write(self, data: Any, /) -> int:
        if self._log is not None:
            self._log.append(self._name)
        return super().write(data)


class _Helper:
    def __init__(self, alive: bool = True, log: list[str] | None = None, name: str = "") -> None:
        self.stdin: Any = _Pipe(log, name)
        self.stderr = io.BytesIO(b"hello\n")
        self.alive = alive
        self.pid = 99

    def poll(self):
        return None if self.alive else 0

    def orders(self) -> list[dict]:
        return [json.loads(line) for line in self.stdin.getvalue().splitlines()]


class ArgumentTests(unittest.TestCase):
    def test_a_window_is_the_page_on_one_screen(self) -> None:
        args = webkit_manager.helper_arguments("table", "http://127.0.0.1:8000/", SCREEN, False)

        self.assertEqual(args, ["--url", "http://127.0.0.1:8000/", "--frame",
                                "1920,-30,1080,1920", "--name", "table"])

    def test_a_muted_window_and_a_language_are_passed_on(self) -> None:
        args = webkit_manager.helper_arguments("table", "http://x/", SCREEN, True, "fr")

        self.assertIn("--muted", args)
        self.assertEqual(args[-2:], ["-AppleLanguages", "(fr)"])

    def test_only_the_controller_takes_the_keyboard_back_when_a_table_exits(self) -> None:
        controller = webkit_manager.helper_arguments("table", "http://x/", SCREEN, False)
        other = webkit_manager.helper_arguments("bg", "http://x/", SCREEN, True)

        self.assertNotIn("--no-keyboard", controller)
        self.assertIn("--no-keyboard", other)

    def test_a_frozen_build_starts_itself_with_the_flag(self) -> None:
        with mock.patch.object(sys, "frozen", True, create=True):
            self.assertEqual(webkit_manager.helper_command(), [sys.executable, "--webkit-host"])
        self.assertEqual(webkit_manager.helper_command()[1:], ["-m", "frontend.webkit_host"])


    def test_the_flag_reaches_the_helper_and_does_not_start_the_app(self) -> None:
        repo = Path(__file__).resolve().parents[2]
        proc = subprocess.run(
            [sys.executable, str(repo / "main.py"), "--webkit-host", "--help"],
            capture_output=True, text=True, timeout=60, cwd=str(repo))

        self.assertIn("--frame", proc.stdout)


class ChooserTests(unittest.TestCase):
    def test_the_engine_in_use_decides_the_manager(self) -> None:
        for engine, expected in ((browser_engine.WEBKIT, webkit_manager.WebKitManager),
                                 (browser_engine.CHROMIUM, ChromiumManager)):
            with self.subTest(engine=engine), \
                    mock.patch.object(browser_engine, "in_use", return_value=engine):
                self.assertIs(type(webkit_manager.make_manager()), expected)


class WindowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.manager = webkit_manager.WebKitManager()
        self.started: list = []

    def add(self, name: str, alive: bool = True, log: list[str] | None = None) -> _Helper:
        helper = _Helper(alive, log, name)
        self.manager._processes.append((name, cast(Any, helper), "", SCREEN))
        return helper

    def test_a_window_is_a_helper_that_is_given_orders_on_its_input(self) -> None:
        helper = _Helper()
        with mock.patch.object(subprocess, "Popen", return_value=helper) as popen, \
                mock.patch.object(webkit_manager.i18n, "language", return_value="en"):
            got = self.manager.launch_window("table", "http://x/", SCREEN, 1)

        self.assertIs(got, helper)
        self.assertEqual(popen.call_args.kwargs["stdin"], subprocess.PIPE)
        self.assertEqual(self.manager._processes[0][:2], ("table", helper))

    def test_a_table_up_tells_every_window_which_program_it_is(self) -> None:
        one, two = self.add("table"), self.add("bg")

        self.manager.table_started(4242)

        self.assertEqual(one.orders(), [{"play": 4242}])
        self.assertEqual(two.orders(), [{"play": 4242}])

    def test_the_table_gone_brings_the_windows_back_with_the_controller_last(self) -> None:
        self.manager._controller = "controller"
        order: list[str] = []
        for name in ("controller", "table", "bg"):
            self.add(name, log=order)
        self.manager.activate_all_mac()

        self.assertEqual(order[-1], "controller")
        self.assertEqual(sorted(order), ["bg", "controller", "table"])

    def test_a_window_that_has_closed_is_not_told(self) -> None:
        gone = self.add("table", alive=False)

        self.manager.table_started(1)

        self.assertEqual(gone.orders(), [])

    def test_a_window_that_cannot_be_told_does_not_stop_the_others(self) -> None:
        broken = self.add("table")
        broken.stdin = mock.Mock(write=mock.Mock(side_effect=BrokenPipeError))
        fine = self.add("bg")

        self.manager.table_started(1)

        self.assertEqual(fine.orders(), [{"play": 1}])


class LaunchHookTests(unittest.TestCase):
    def tearDown(self) -> None:
        play_events.reset_for_tests()

    def run_launched(self, system: str, **payload) -> mock.Mock:
        browser = mock.Mock()
        play_events.reset_for_tests()
        play_events._browser = browser
        with mock.patch.object(play_events, "_broadcast"), \
                mock.patch.object(play_events.sys, "platform", system):
            play_events.on_launched(**payload)
        return browser

    def test_a_mac_tells_its_windows_the_table_is_up(self) -> None:
        self.run_launched("darwin", pid=77).table_started.assert_called_once_with(77)

    def test_no_other_system_does(self) -> None:
        self.run_launched("linux", pid=77).table_started.assert_not_called()

    def test_a_launch_that_names_no_program_does_not(self) -> None:
        self.run_launched("darwin").table_started.assert_not_called()

    def test_a_window_that_cannot_be_told_does_not_stop_the_launch(self) -> None:
        browser = mock.Mock()
        browser.table_started.side_effect = RuntimeError("no")
        play_events._browser = browser
        with mock.patch.object(play_events, "_broadcast"), \
                mock.patch.object(play_events.sys, "platform", "darwin"), \
                self.assertLogs("vpinfe.frontend.play_events", "ERROR"):
            play_events.on_launched(pid=1)


class CloseTests(unittest.TestCase):
    def test_command_q_is_the_quit_key_and_nothing_else_is(self) -> None:
        command, shift, option = 1 << 20, 1 << 17, 1 << 19
        self.assertTrue(webkit_host.is_quit_key(command, "q"))
        self.assertTrue(webkit_host.is_quit_key(command | 0x100, "Q"))
        self.assertFalse(webkit_host.is_quit_key(0, "q"))
        self.assertFalse(webkit_host.is_quit_key(command | shift, "q"))
        self.assertFalse(webkit_host.is_quit_key(command | option, "q"))
        self.assertFalse(webkit_host.is_quit_key(command, "w"))

    def test_a_helper_that_ends_closes_the_windows_even_while_a_page_is_connected(self) -> None:
        manager = webkit_manager.WebKitManager()
        with mock.patch.object(ChromiumManager, "watch") as watch:
            manager.watch(lambda _name: True, on_lost=print)

        watch.assert_called_once_with(None, print)


class StepAsideTests(unittest.TestCase):
    """The windows sit above every other app's, so they give way when another app is in
    front, or no one can reach a browser from the frontend."""

    def test_another_app_in_front_makes_the_windows_give_way(self) -> None:
        self.assertTrue(webkit_host.steps_aside(500, {10, 11, 12}))

    def test_this_window_a_sibling_or_the_table_in_front_does_not(self) -> None:
        for front in (10, 11, 12):
            self.assertFalse(webkit_host.steps_aside(front, {10, 11, 12}))

    def test_with_no_table_the_empty_pid_is_not_a_reason_to_stay(self) -> None:
        self.assertTrue(webkit_host.steps_aside(500, {10, 0}))


class PresentationTests(unittest.TestCase):
    """The window that takes the keyboard is named and drawn as VPinFE in Command-Tab, and a
    macOS that lacks the naming call never stops it opening."""

    def _appkit(self, bundle_id: str | None) -> Any:
        appkit = mock.MagicMock()
        appkit.NSBundle.mainBundle.return_value.bundleIdentifier.return_value = bundle_id
        return appkit

    def test_a_source_run_gets_the_icon_and_the_name(self) -> None:
        appkit, app = self._appkit(None), mock.MagicMock()
        with mock.patch.object(webkit_host, "set_display_name") as name:
            webkit_host.present_as_app(appkit, app)
        name.assert_called_once_with("VPinFE")
        app.setApplicationIconImage_.assert_called_once()

    def test_a_release_keeps_what_its_bundle_says(self) -> None:
        app = mock.MagicMock()
        with mock.patch.object(webkit_host, "set_display_name") as name:
            webkit_host.present_as_app(self._appkit("com.vpinfe.main"), app)
        name.assert_not_called()
        app.setApplicationIconImage_.assert_not_called()

    def test_the_icon_file_is_there(self) -> None:
        self.assertTrue(Path(webkit_host.ICON_FILE).is_file())

    def test_a_system_without_the_naming_call_is_not_an_error(self) -> None:
        with mock.patch.object(webkit_host.ctypes, "CDLL", side_effect=OSError):
            self.assertFalse(webkit_host.set_display_name("VPinFE"))


if __name__ == "__main__":
    unittest.main()
