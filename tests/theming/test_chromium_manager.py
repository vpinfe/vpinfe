from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from typing import Any
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from common.config.config_store import ConfigStore
from frontend import chromium_manager, theme_windows
from frontend.chromium_manager import ChromiumManager

_SEED_PROFILE = chromium_manager.seed_profile


class ChromiumManagerTests(unittest.TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("frontend.chromium_manager.notification_guard", return_value=[])
        patcher.start()
        self.addCleanup(patcher.stop)
        seeding = mock.patch("frontend.chromium_manager.seed_profile")
        self.seeded = seeding.start()
        self.addCleanup(seeding.stop)

    def test_the_score_view_address_carries_the_opening_and_the_screen_size(self) -> None:
        screen = types.SimpleNamespace(width=1920, height=1080)
        url = "http://127.0.0.1:8000/index.html?window=scoreview"
        query = chromium_manager.opening_query(url, "0, 195, 1920, 480", screen)
        self.assertEqual(parse_qs(urlsplit(url + query).query)["opening"], ["0,195,1920,480"])
        self.assertEqual(parse_qs(urlsplit(url + query).query)["screensize"], ["1920,1080"])

    def test_an_opening_past_the_screen_is_held_inside_it(self) -> None:
        screen = types.SimpleNamespace(width=1920, height=1080)
        query = chromium_manager.opening_query("http://x/", "1900, 1000, 500, 500", screen)
        self.assertEqual(parse_qs(urlsplit("http://x/" + query).query)["opening"],
                         ["1420,580,500,500"])

    def test_no_opening_adds_nothing_to_the_address(self) -> None:
        screen = types.SimpleNamespace(width=1920, height=1080)
        for stored in ("", "0, 0, 100", "a, b, c, d", "0, 0, 0, 0", "0, 0, 5, -5",
                       "0, 0, \u00b2, 4"):
            self.assertEqual(chromium_manager.opening_query("http://x/?window=scoreview",
                                                            stored, screen), "")

    def test_windows_get_chromium_path_prefers_bundled_when_present(self) -> None:
        bundled = r"C:\vpinfe\chromium\windows\chrome-win\chrome.exe"

        with mock.patch("frontend.chromium_manager.platform.system", return_value="Windows"), \
            mock.patch("frontend.chromium_manager.resource_path", return_value=bundled), \
            mock.patch("frontend.chromium_manager.os.path.expandvars") as expandvars, \
            mock.patch("frontend.chromium_manager.os.path.isfile", return_value=True):
            self.assertEqual(
                chromium_manager.get_chromium_path(),
                chromium_manager.ChromiumPath(bundled, False),
            )
            expandvars.assert_not_called()

    def test_windows_get_chromium_path_uses_system_browser_for_slim_build(self) -> None:
        bundled = r"C:\vpinfe\chromium\windows\chrome-win\chrome.exe"
        chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"

        def exists(path: str) -> bool:
            return path == chrome

        def expandvars(value: str) -> str:
            return chrome if "Google\\Chrome" in value else value

        with (
            mock.patch("frontend.chromium_manager.platform.system", return_value="Windows"),
            mock.patch("frontend.chromium_manager.resource_path", return_value=bundled),
            mock.patch("frontend.chromium_manager.os.path.expandvars",
                       side_effect=expandvars),
            mock.patch("frontend.chromium_manager.os.path.isfile", side_effect=exists),
        ):
            self.assertEqual(
                chromium_manager.get_chromium_path(),
                chromium_manager.ChromiumPath(chrome, True),
            )

    def test_windows_get_chromium_path_does_not_use_edge_for_slim_build(self) -> None:
        bundled = r"C:\vpinfe\chromium\windows\chrome-win\chrome.exe"
        edge = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"

        def exists(path: str) -> bool:
            return path == edge

        def expandvars(value: str) -> str:
            return edge if "Microsoft\\Edge" in value else value

        with (
            mock.patch("frontend.chromium_manager.platform.system", return_value="Windows"),
            mock.patch("frontend.chromium_manager.resource_path", return_value=bundled),
            mock.patch("frontend.chromium_manager.os.path.expandvars",
                       side_effect=expandvars),
            mock.patch("frontend.chromium_manager.os.path.isfile", side_effect=exists),
        ):
            self.assertEqual(
                chromium_manager.get_chromium_path(),
                chromium_manager.ChromiumPath(bundled, False),
            )

    def test_linux_get_chromium_path_finds_google_chrome_stable(self) -> None:
        chrome = "/usr/bin/google-chrome-stable"
        bundled = "/opt/vpinfe/chromium/linux/chrome/chrome"

        def which(binary_name: str) -> str | None:
            return chrome if binary_name == "google-chrome-stable" else None

        with mock.patch("frontend.chromium_manager.platform.system", return_value="Linux"), \
            mock.patch("frontend.chromium_manager.which", side_effect=which), \
            mock.patch("frontend.chromium_manager.resource_path", return_value=bundled):
            self.assertEqual(
                chromium_manager.get_chromium_path(),
                chromium_manager.ChromiumPath(chrome, True),
            )

    def test_browser_program_wins_over_the_bundled_copy(self) -> None:
        chosen = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
        bundled = r"C:\vpinfe\chromium\windows\chrome-win\chrome.exe"

        with mock.patch("frontend.chromium_manager.platform.system", return_value="Windows"), \
            mock.patch("frontend.chromium_manager.resource_path", return_value=bundled), \
            mock.patch("frontend.chromium_manager.os.path.isfile", return_value=True):
            self.assertEqual(chromium_manager.get_chromium_path(chosen),
                             chromium_manager.ChromiumPath(chosen, True))

    def test_browser_program_that_is_missing_is_still_the_answer(self) -> None:
        # Quietly falling back to another browser would hide that the setting is wrong.
        with mock.patch("frontend.chromium_manager.os.path.isfile", return_value=False):
            self.assertEqual(chromium_manager.get_chromium_path("/nowhere/chrome"),
                             chromium_manager.ChromiumPath(str(Path("/nowhere/chrome")), True))

    def test_blank_browser_program_finds_one_as_before(self) -> None:
        chrome = "/usr/bin/google-chrome-stable"

        def which(binary_name: str) -> str | None:
            return chrome if binary_name == "google-chrome-stable" else None

        with mock.patch("frontend.chromium_manager.platform.system", return_value="Linux"), \
            mock.patch("frontend.chromium_manager.which", side_effect=which):
            self.assertEqual(chromium_manager.get_chromium_path("  "),
                             chromium_manager.ChromiumPath(chrome, True))

    def test_browser_program_is_read_from_the_config_when_not_given(self) -> None:
        with mock.patch("frontend.chromium_manager.configured_browser_path",
                        return_value="/opt/chrome/chrome"):
            self.assertEqual(chromium_manager.get_chromium_path(),
                             chromium_manager.ChromiumPath(str(Path("/opt/chrome/chrome")), True))

    def test_a_mac_app_bundle_resolves_to_the_program_inside(self) -> None:
        app = "/Applications/Google Chrome.app"
        with mock.patch("common.launcher_path.sys.platform", "darwin"):
            self.assertEqual(chromium_manager.get_chromium_path(app).path,
                             str(Path(app, "Contents", "MacOS", "Google Chrome")))

    def test_google_chrome_path_finds_it_on_linux_and_answers_none_without_it(self) -> None:
        chrome = "/usr/bin/google-chrome"
        with mock.patch("frontend.chromium_manager.platform.system", return_value="Linux"), \
            mock.patch("frontend.chromium_manager.which",
                       side_effect=lambda name: chrome if name == "google-chrome" else None), \
            mock.patch("frontend.chromium_manager.os.path.isfile", return_value=True):
            self.assertEqual(chromium_manager.google_chrome_path(), chrome)
        with mock.patch("frontend.chromium_manager.platform.system", return_value="Linux"), \
            mock.patch("frontend.chromium_manager.which", return_value=None):
            self.assertIsNone(chromium_manager.google_chrome_path())

    def test_google_chrome_path_on_windows_never_offers_chromium_or_edge(self) -> None:
        chromium = r"C:\Program Files\Chromium\Application\chrome.exe"

        def expandvars(value: str) -> str:
            return chromium if "Chromium" in value else value

        with mock.patch("frontend.chromium_manager.platform.system", return_value="Windows"), \
            mock.patch("frontend.chromium_manager.os.path.expandvars", side_effect=expandvars), \
            mock.patch("frontend.chromium_manager.os.path.isfile",
                       side_effect=lambda path: path == chromium):
            self.assertIsNone(chromium_manager.google_chrome_path())

    def test_linux_and_mac_keep_passwords_out_of_the_keyring_and_the_keychain(self) -> None:
        """Protects: (d) a first launch stopped on a dialog nobody is there to answer."""
        import importlib.util
        import platform

        def flags_on(system: str) -> list[str]:
            spec = importlib.util.spec_from_file_location(
                "chromium_manager_probe", chromium_manager.__file__)
            assert spec is not None and spec.loader is not None
            probe = importlib.util.module_from_spec(spec)
            with mock.patch.object(platform, "system", return_value=system):
                spec.loader.exec_module(probe)
            return list(probe.CHROMIUM_BASE_FLAGS)

        self.assertIn("--password-store=basic", flags_on("Linux"))
        self.assertNotIn("--use-mock-keychain", flags_on("Linux"))
        for flag in ("--use-mock-keychain", "--password-store=basic"):
            self.assertIn(flag, flags_on("Darwin"))
        for flag in ("--use-mock-keychain", "--password-store=basic"):
            self.assertNotIn(flag, flags_on("Windows"))

    def test_parse_additional_chromium_options_supports_multiple_flags(self) -> None:
        options = chromium_manager.parse_additional_chromium_options(
            '--disable-accelerated-video-decode\n'
            '--ozone-platform=x11 --user-agent="VPinFE Test"'
        )

        self.assertEqual(
            options,
            [
                "--disable-accelerated-video-decode",
                "--ozone-platform=x11",
                "--user-agent=VPinFE Test",
            ],
        )

    def test_launch_window_appends_additional_chromium_options(self) -> None:
        manager = ChromiumManager()
        proc = types.SimpleNamespace()
        monitor = types.SimpleNamespace(x=10, y=20, width=800, height=600)

        chromium = chromium_manager.ChromiumPath("/usr/bin/chromium", True)
        with (
            mock.patch("frontend.chromium_manager.get_chromium_path", return_value=chromium),
            mock.patch("frontend.chromium_manager.os.path.exists", return_value=True),
            mock.patch("frontend.chromium_manager.tempfile.mkdtemp",
                       return_value="/tmp/vpinfe-profile"),
            mock.patch("frontend.chromium_manager.subprocess.Popen", return_value=proc) as popen,
        ):
            manager.launch_window(
                "table",
                "http://127.0.0.1:8001/app/table",
                monitor,
                0,
                additional_options="--disable-accelerated-video-decode\n--ozone-platform=x11",
            )

        args = popen.call_args.args[0]
        self.assertIn("--disable-accelerated-video-decode", args)
        self.assertIn("--ozone-platform=x11", args)

    def _library_path_a_window_gets(self, local_install: bool) -> str | None:
        chromium = chromium_manager.ChromiumPath("/usr/bin/chromium", local_install)
        monitor = types.SimpleNamespace(x=10, y=20, width=800, height=600)
        with (
            mock.patch("frontend.chromium_manager.get_chromium_path", return_value=chromium),
            mock.patch("frontend.chromium_manager.os.path.exists", return_value=True),
            mock.patch("frontend.chromium_manager.tempfile.mkdtemp",
                       return_value="/tmp/vpinfe-profile"),
            mock.patch("frontend.chromium_manager.subprocess.Popen",
                       return_value=types.SimpleNamespace()) as popen,
            mock.patch("sys.frozen", True, create=True),
            mock.patch("platform.system", return_value="Linux"),
            mock.patch.dict("os.environ", {"LD_LIBRARY_PATH": "/opt/vpinfe/_internal"}),
        ):
            ChromiumManager().launch_window("table", "http://127.0.0.1:8001/app/table",
                                            monitor, 0)
        return popen.call_args.kwargs["env"].get("LD_LIBRARY_PATH")

    def test_a_local_chromium_does_not_get_the_bundled_library_path(self) -> None:
        self.assertIsNone(self._library_path_a_window_gets(local_install=True))

    def test_the_built_in_chromium_keeps_the_bundled_library_path(self) -> None:
        self.assertEqual(self._library_path_a_window_gets(local_install=False),
                         "/opt/vpinfe/_internal")

    def test_an_added_disable_features_is_folded_into_the_one_a_window_gets(self) -> None:
        manager = ChromiumManager()
        monitor = types.SimpleNamespace(x=10, y=20, width=800, height=600)

        chromium = chromium_manager.ChromiumPath("/usr/bin/chromium", True)
        with (
            mock.patch("frontend.chromium_manager.get_chromium_path", return_value=chromium),
            mock.patch("frontend.chromium_manager.os.path.exists", return_value=True),
            mock.patch("frontend.chromium_manager.tempfile.mkdtemp",
                       return_value="/tmp/vpinfe-profile"),
            mock.patch("frontend.chromium_manager.subprocess.Popen",
                       return_value=types.SimpleNamespace()) as popen,
        ):
            manager.launch_window(
                "table", "http://127.0.0.1:8001/app/table", monitor, 0,
                additional_options="--disable-features=HardwareMediaKeyHandling",
            )

        args = popen.call_args.args[0]
        features = [arg for arg in args if arg.startswith("--disable-features=")]
        self.assertEqual(len(features), 1)
        self.assertTrue(features[0].endswith(",HardwareMediaKeyHandling"))
        self.assertIn("CalculateNativeWindowOcclusion", features[0])
        self.assertIn("Translate", features[0])

    def test_every_window_gets_a_seeded_profile(self) -> None:
        monitor = types.SimpleNamespace(x=10, y=20, width=800, height=600)
        chromium = chromium_manager.ChromiumPath("/usr/bin/chromium", True)
        with (
            mock.patch("frontend.chromium_manager.get_chromium_path", return_value=chromium),
            mock.patch("frontend.chromium_manager.os.path.exists", return_value=True),
            mock.patch("frontend.chromium_manager.tempfile.mkdtemp",
                       return_value="/tmp/vpinfe-profile"),
            mock.patch("frontend.chromium_manager.subprocess.Popen",
                       return_value=types.SimpleNamespace()),
        ):
            ChromiumManager().launch_window("table", "http://127.0.0.1:8001/app/table",
                                            monitor, 0)
        self.seeded.assert_called_once_with("/tmp/vpinfe-profile")

    def test_a_new_profile_starts_with_the_offer_to_translate_switched_off(self) -> None:
        with tempfile.TemporaryDirectory() as profile:
            _SEED_PROFILE(profile)
            stored = json.loads((Path(profile) / "Default" / "Preferences")
                                .read_text(encoding="utf-8"))
        self.assertIs(stored["translate"]["enabled"], False)

    def test_a_profile_that_cannot_be_written_does_not_stop_the_launch(self) -> None:
        with (
            mock.patch("frontend.chromium_manager.os.makedirs", side_effect=OSError("full")),
            self.assertLogs(chromium_manager.logger, "WARNING"),
        ):
            _SEED_PROFILE("/tmp/vpinfe-profile")

    def test_a_stray_quote_in_the_exclusions_does_not_stop_the_launch(self) -> None:
        """A typo in a text field cost the whole frontend. `chrome_options` was
        guarded and `chrome_options_exclude` was not, though both are the same
        setting shape parsed by the same function - so an unbalanced quote in the
        second raised out of the args list and every window went with it."""
        manager = ChromiumManager()
        proc = types.SimpleNamespace()
        monitor = types.SimpleNamespace(x=10, y=20, width=800, height=600)

        chromium = chromium_manager.ChromiumPath("/usr/bin/chromium", True)
        with (
            mock.patch("frontend.chromium_manager.get_chromium_path", return_value=chromium),
            mock.patch("frontend.chromium_manager.os.path.exists", return_value=True),
            mock.patch("frontend.chromium_manager.tempfile.mkdtemp",
                       return_value="/tmp/vpinfe-profile"),
            mock.patch("frontend.chromium_manager.subprocess.Popen", return_value=proc) as popen,
        ):
            manager.launch_window(
                "table",
                "http://127.0.0.1:8001/app/table",
                monitor,
                0,
                mute_audio=True,
                exclude_options='--mute-audio "',
            )

        args = popen.call_args.args[0]
        self.assertTrue(args, "the window still launches")
        # The exclusion is ignored rather than half-applied: nothing was excluded,
        # so the default it named is still there.
        self.assertIn("--mute-audio", args)

    def test_a_stray_quote_in_the_options_does_not_stop_the_launch(self) -> None:
        manager = ChromiumManager()
        proc = types.SimpleNamespace()
        monitor = types.SimpleNamespace(x=10, y=20, width=800, height=600)

        chromium = chromium_manager.ChromiumPath("/usr/bin/chromium", True)
        with (
            mock.patch("frontend.chromium_manager.get_chromium_path", return_value=chromium),
            mock.patch("frontend.chromium_manager.os.path.exists", return_value=True),
            mock.patch("frontend.chromium_manager.tempfile.mkdtemp",
                       return_value="/tmp/vpinfe-profile"),
            mock.patch("frontend.chromium_manager.subprocess.Popen", return_value=proc) as popen,
        ):
            manager.launch_window(
                "table",
                "http://127.0.0.1:8001/app/table",
                monitor,
                0,
                additional_options='--ozone-platform=x11 "',
            )

        self.assertTrue(popen.call_args.args[0])

    def test_launch_window_can_disable_default_chromium_options(self) -> None:
        manager = ChromiumManager()
        proc = types.SimpleNamespace()
        monitor = types.SimpleNamespace(x=10, y=20, width=800, height=600)

        chromium = chromium_manager.ChromiumPath("/usr/bin/chromium", True)
        with (
            mock.patch("frontend.chromium_manager.get_chromium_path", return_value=chromium),
            mock.patch("frontend.chromium_manager.os.path.exists", return_value=True),
            mock.patch("frontend.chromium_manager.tempfile.mkdtemp",
                       return_value="/tmp/vpinfe-profile"),
            mock.patch("frontend.chromium_manager.subprocess.Popen", return_value=proc) as popen,
        ):
            manager.launch_window(
                "table",
                "http://127.0.0.1:8001/app/table",
                monitor,
                0,
                include_default_options=False,
            )

        args = popen.call_args.args[0]
        self.assertIn("--app=http://127.0.0.1:8001/app/table", args)
        self.assertIn("--window-size=800,600", args)
        self.assertNotIn("--kiosk", args)
        self.assertNotIn("--disable-background-networking", args)

    def test_every_window_carries_a_class_named_for_it(self) -> None:
        for window_name in ("table", "bg", "dmd"):
            options = chromium_manager.get_builtin_chromium_options(
                window_name, include_default_options=False)
            self.assertIn(f"--class=vpinfe-{window_name}", options)
            self.assertIn(f"--window-name=vpinfe-{window_name}", options)

    def test_wait_ignores_exited_launcher_while_window_connected(self) -> None:
        manager = ChromiumManager()
        proc = types.SimpleNamespace(poll=mock.Mock(return_value=0), returncode=0)
        manager._processes = [("table", proc, None, None)]  # type: ignore[list-item]
        connected_states = iter([True, False])
        manager.terminate_all = mock.Mock(  # type: ignore[method-assign]
            side_effect=lambda: manager._exit_event.set())

        manager.wait_for_exit(
            is_window_connected=lambda window_name: next(connected_states, False)
        )

        proc.poll.assert_called()
        manager.terminate_all.assert_called_once()

    def test_request_exit_unblocks_a_wait_without_closing_the_windows(self) -> None:
        manager = ChromiumManager()
        proc = types.SimpleNamespace(poll=mock.Mock(return_value=None), returncode=None)
        manager._processes = [("table", proc, None, None)]  # type: ignore[list-item]
        threading.Timer(0.1, manager.request_exit).start()

        manager.wait_for_exit()

        self.assertEqual(manager._processes, [("table", proc, None, None)])

    def test_terminate_all_is_a_no_op_once_the_windows_are_gone(self) -> None:
        manager = ChromiumManager()

        manager.terminate_all()

        self.assertTrue(manager._exit_event.is_set())


class WindowRoleTests(unittest.TestCase):
    """What each window gets at launch, whichever contract named it."""

    OVERRIDES = {"backglass": "10,20,300,400", "scoreview": "1,2,3,4"}

    def _launch(self, contract: int) -> tuple[ChromiumManager, list[Any]]:
        ini = Path(self.enterContext(tempfile.TemporaryDirectory())) / "vpinfe.ini"
        ini.write_text("[windows.playfield]\nscreen_id = 0\n"
                       "[windows.backglass]\nscreen_id = 1\n"
                       f"override = {self.OVERRIDES['backglass']}\n"
                       "[windows.scoreview]\nscreen_id = 2\n"
                       f"override = {self.OVERRIDES['scoreview']}\n", encoding="utf-8")
        config = ConfigStore(str(ini))
        screens = [types.SimpleNamespace(x=i * 100, y=0, width=100, height=100)
                   for i in range(3)]
        events: list[Any] = []

        def launch(manager: ChromiumManager, name: str, url: str, monitor: Any,
                   index: int, **kwargs: Any) -> None:
            override = parse_qs(urlsplit(url).query).get("override", [""])[0]
            events.append((name, override, kwargs["mute_audio"]))
            manager._processes.append((name, mock.Mock(pid=100 + index), "", monitor))

        # `time.sleep` is the process's, so a thread another test left running would
        # write its pauses into `events` too; only this thread's are the launch's.
        launching, really_sleep = threading.get_ident(), chromium_manager.time.sleep

        def sleep(seconds: float) -> None:
            if threading.get_ident() == launching:
                events.append("pause")
            else:
                really_sleep(seconds)

        with (
            mock.patch.object(theme_windows, "active",
                              return_value=theme_windows.DEFAULT_WINDOWS[contract]),
            mock.patch.object(sys, "platform", "darwin"),
            mock.patch.object(chromium_manager, "get_mac_screens", return_value=screens),
            mock.patch.object(ChromiumManager, "launch_window", launch),
            mock.patch.object(ChromiumManager, "_focus_game_window_mac"),
            mock.patch.object(chromium_manager, "sweep_stale_profiles", return_value=0),
            mock.patch.object(chromium_manager.time, "sleep", side_effect=sleep),
        ):
            manager = ChromiumManager()
            manager.launch_all_windows(config)
        return manager, events

    def test_the_controller_plays_sound_opens_last_and_the_others_get_their_override(
            self) -> None:
        for contract, (controller, backglass, scoreview) in (
                theme_windows.DEFAULT_WINDOWS.items()):
            with self.subTest(contract=contract):
                _manager, events = self._launch(contract)

                self.assertEqual(events, [
                    (scoreview, self.OVERRIDES["scoreview"], True),
                    (backglass, self.OVERRIDES["backglass"], True),
                    "pause",
                    (controller, "", False),
                ])

    def _focused_on_macos(self, contract: int) -> list[int]:
        """The pids macOS was asked to bring forward, after a launch."""
        manager, _events = self._launch(contract)
        activated: list[int] = []
        apps = [types.SimpleNamespace(
                    processIdentifier=lambda pid=pid: pid,
                    activateWithOptions_=lambda _how, pid=pid: activated.append(pid))
                for pid in (100, 101, 102)]
        workspace = types.SimpleNamespace(runningApplications=lambda: apps)
        appkit = types.SimpleNamespace(
            NSWorkspace=types.SimpleNamespace(sharedWorkspace=lambda: workspace),
            NSApplicationActivateIgnoringOtherApps=1)

        with (mock.patch.dict("sys.modules", {"AppKit": appkit}),
              mock.patch.object(chromium_manager.time, "sleep")):
            manager._focus_game_window_mac()
        return activated

    def test_macos_focuses_the_controller(self) -> None:
        for contract in theme_windows.DEFAULT_WINDOWS:
            with self.subTest(contract=contract):
                self.assertEqual(self._focused_on_macos(contract), [100])

    def _keyboard_on_windows(self, held_by: int | None, system: str = "win32",
                             window_pid: int = 100,
                             children: dict[int, list[int]] | None = None,
                             ) -> tuple[bool, list[Any]]:
        """Ask for the controller to have the keyboard, with `held_by` holding it now:
        the pid of whichever window it is, or None for no window. `window_pid` is the
        process that owns the controller's window, `children` the process tree."""
        from common.host import front

        manager, _events = self._launch(2)
        manager._controller = "playfield"
        manager._processes = [
            (name, mock.Mock(pid=pid, **{"poll.return_value": None}), "", None)
            for name, pid in (("playfield", 100), ("backglass", 101))]
        windows = [front.Window(1, window_pid, "VPinFE"), front.Window(2, 101, "Backglass"),
                   front.Window(3, 900, "Notepad")]
        handed: list[Any] = []

        def hand_over(window: Any) -> str:
            handed.append(window)
            return ""

        backend = types.SimpleNamespace(
            windows=lambda: windows,
            holder=lambda: next((one for one in windows if one.pid == held_by), None),
            hand_over=hand_over)

        tree = children or {}
        with (mock.patch.object(sys, "platform", system),
              mock.patch.object(manager, "_get_descendant_pids",
                                side_effect=lambda pid: tree.get(pid, [])),
              mock.patch.object(front, "backend_for_this_system", return_value=backend)):
            return manager.give_controller_keyboard(), handed

    def test_windows_gives_the_controller_the_keyboard_when_another_window_has_it(self) -> None:
        ok, handed = self._keyboard_on_windows(held_by=900)

        self.assertTrue(ok)
        self.assertEqual([one.handle for one in handed], [1])

    def test_windows_leaves_the_keyboard_where_the_controller_already_has_it(self) -> None:
        ok, handed = self._keyboard_on_windows(held_by=100)

        self.assertTrue(ok)
        self.assertEqual(handed, [])

    def test_every_system_with_a_window_backend_can_give_the_controller_the_keyboard(self) -> None:
        for system in ("linux", "darwin", "win32"):
            with self.subTest(system=system):
                ok, handed = self._keyboard_on_windows(held_by=900, system=system)

                self.assertTrue(ok)
                self.assertEqual([one.handle for one in handed], [1])

    def test_a_window_owned_by_a_child_of_the_browser_is_the_controllers(self) -> None:
        """Chromium's window belongs to a child process on Linux, not to the one launched."""
        ok, handed = self._keyboard_on_windows(
            held_by=900, system="linux", window_pid=200, children={100: [150, 200]})

        self.assertTrue(ok)
        self.assertEqual([one.handle for one in handed], [1])

    def test_a_system_with_no_window_backend_gives_nothing(self) -> None:
        manager, _events = self._launch(2)
        from common.host import front

        with mock.patch.object(front, "backend_for_this_system", return_value=None):
            self.assertFalse(manager.give_controller_keyboard())


class NoBrowserTests(unittest.TestCase):
    """A browser that is not there is the same fact for every window."""

    def _launch(self) -> mock.Mock:
        ini = Path(self.enterContext(tempfile.TemporaryDirectory())) / "vpinfe.ini"
        ini.write_text("[windows.playfield]\nscreen_id = 0\n"
                       "[windows.backglass]\nscreen_id = 1\n", encoding="utf-8")
        config = ConfigStore(str(ini))
        screens = [types.SimpleNamespace(x=i * 100, y=0, width=100, height=100)
                   for i in range(2)]
        launch = mock.Mock(side_effect=chromium_manager.BrowserNotFoundError("no chrome"))
        with (
            mock.patch.object(theme_windows, "active",
                              return_value=theme_windows.DEFAULT_WINDOWS[2]),
            mock.patch.object(sys, "platform", "linux"),
            mock.patch("screeninfo.get_monitors", return_value=screens),
            mock.patch.object(ChromiumManager, "launch_window", launch),
            mock.patch.object(chromium_manager.time, "sleep"),
        ):
            self.manager = ChromiumManager()
            self.manager.launch_all_windows(config)
        return launch

    def test_one_plain_line_says_so_and_no_other_window_is_tried(self) -> None:
        with self.assertLogs(chromium_manager.logger, "INFO") as logged:
            launch = self._launch()

        warnings = [record for record in logged.records if record.levelname != "INFO"]
        self.assertEqual([record.levelname for record in warnings], ["WARNING"])
        self.assertIsNone(warnings[0].exc_info)
        launch.assert_called_once()
        self.assertTrue(self.manager.browser_missing)

    def test_a_path_with_nothing_there_raises_the_error_that_says_so(self) -> None:
        monitor = types.SimpleNamespace(x=0, y=0, width=800, height=600)
        gone = chromium_manager.ChromiumPath("/nowhere/chrome", True)
        with mock.patch("frontend.chromium_manager.get_chromium_path", return_value=gone), \
                self.assertRaises(chromium_manager.BrowserNotFoundError):
            ChromiumManager().launch_window("table", "http://127.0.0.1:8001/", monitor, 0)

    def test_a_window_that_fails_for_another_reason_still_leaves_the_rest(self) -> None:
        launch = mock.Mock(side_effect=[RuntimeError("no"), None])
        ini = Path(self.enterContext(tempfile.TemporaryDirectory())) / "vpinfe.ini"
        ini.write_text("[windows.playfield]\nscreen_id = 0\n"
                       "[windows.backglass]\nscreen_id = 1\n", encoding="utf-8")
        screens = [types.SimpleNamespace(x=i * 100, y=0, width=100, height=100)
                   for i in range(2)]
        with (
            mock.patch.object(theme_windows, "active",
                              return_value=theme_windows.DEFAULT_WINDOWS[2]),
            mock.patch.object(sys, "platform", "linux"),
            mock.patch("screeninfo.get_monitors", return_value=screens),
            mock.patch.object(ChromiumManager, "launch_window", launch),
            mock.patch.object(chromium_manager.time, "sleep"),
            self.assertLogs(chromium_manager.logger, "ERROR"),
        ):
            ChromiumManager().launch_all_windows(ConfigStore(str(ini)))

        self.assertEqual(launch.call_count, 2)


class ScreenWaitTests(unittest.TestCase):
    """Three windows on screens 0, 1 and 2, and a screen list that is short at first."""

    def _launch(self, platform: str, answers: list[int]) -> tuple[list[str], int]:
        ini = Path(self.enterContext(tempfile.TemporaryDirectory())) / "vpinfe.ini"
        ini.write_text("[windows.playfield]\nscreen_id = 0\n"
                       "[windows.backglass]\nscreen_id = 1\n"
                       "[windows.scoreview]\nscreen_id = 2\n", encoding="utf-8")
        config = ConfigStore(str(ini))
        counts = iter(answers)
        asked = 0
        clock = [0.0]

        def screens() -> list[Any]:
            nonlocal asked
            asked += 1
            count = next(counts, answers[-1])
            return [types.SimpleNamespace(x=i * 100, y=0, width=100, height=100)
                    for i in range(count)]

        def sleep(seconds: float) -> None:
            clock[0] += seconds

        placed: list[str] = []

        def launch(manager: ChromiumManager, name: str, url: str, monitor: Any,
                   index: int, **kwargs: Any) -> None:
            placed.append(name)

        with (
            mock.patch.object(theme_windows, "active",
                              return_value=theme_windows.DEFAULT_WINDOWS[2]),
            mock.patch.object(sys, "platform", platform),
            mock.patch("screeninfo.get_monitors", screens),
            mock.patch.object(chromium_manager, "get_mac_screens", screens),
            mock.patch.object(ChromiumManager, "launch_window", launch),
            mock.patch.object(ChromiumManager, "_focus_game_window_mac"),
            mock.patch.object(chromium_manager.time, "sleep", sleep),
            mock.patch.object(chromium_manager.time, "monotonic", lambda: clock[0]),
        ):
            ChromiumManager().launch_all_windows(config)
        return sorted(placed), asked

    def test_a_screen_list_that_fills_in_late_places_every_window(self) -> None:
        placed, asked = self._launch("linux", [1, 1, 3])

        self.assertEqual(placed, ["backglass", "playfield", "scoreview"])
        self.assertEqual(asked, 3)

    def test_screens_that_never_arrive_end_the_wait_and_the_rest_still_open(self) -> None:
        placed, asked = self._launch("linux", [1])

        self.assertEqual(placed, ["playfield"])
        self.assertEqual(asked, 1 + round(chromium_manager.SCREEN_WAIT_S
                                          / chromium_manager.SCREEN_POLL_S))

    def test_macos_takes_the_first_answer(self) -> None:
        placed, asked = self._launch("darwin", [1, 3])

        self.assertEqual(placed, ["playfield"])
        self.assertEqual(asked, 1)


class PlayfieldFallbackTests(unittest.TestCase):
    """The playfield's screen is gone: the table still has to be playable."""

    def _launch(self, platform: str, screens: list[Any]) -> list[tuple[str, Any]]:
        ini = Path(self.enterContext(tempfile.TemporaryDirectory())) / "vpinfe.ini"
        ini.write_text("[windows.playfield]\nscreen_id = 3\n"
                       "[windows.backglass]\nscreen_id = 4\n", encoding="utf-8")
        clock = [0.0]
        placed: list[tuple[str, Any]] = []

        def sleep(seconds: float) -> None:
            clock[0] += seconds

        def launch(manager: ChromiumManager, name: str, url: str, monitor: Any,
                   index: int, **kwargs: Any) -> None:
            placed.append((name, monitor))

        with (
            mock.patch.object(theme_windows, "active",
                              return_value=theme_windows.DEFAULT_WINDOWS[2]),
            mock.patch.object(sys, "platform", platform),
            mock.patch("screeninfo.get_monitors", lambda: screens),
            mock.patch.object(chromium_manager, "get_mac_screens", lambda: screens),
            mock.patch.object(ChromiumManager, "launch_window", launch),
            mock.patch.object(ChromiumManager, "_focus_game_window_mac"),
            mock.patch.object(chromium_manager.time, "sleep", sleep),
            mock.patch.object(chromium_manager.time, "monotonic", lambda: clock[0]),
            self.assertLogs(chromium_manager.logger, "WARNING"),
        ):
            ChromiumManager().launch_all_windows(ConfigStore(str(ini)))
        return placed

    def test_a_number_past_the_end_opens_on_the_main_screen_the_system_names(self) -> None:
        screens = [types.SimpleNamespace(x=0, y=0, width=100, height=100, is_primary=False),
                   types.SimpleNamespace(x=100, y=0, width=100, height=100, is_primary=True)]

        placed = self._launch("linux", screens)

        self.assertEqual(placed, [("playfield", screens[1])])

    def test_on_a_mac_the_main_screen_is_the_first(self) -> None:
        screens = [types.SimpleNamespace(x=0, y=0, width=100, height=100),
                   types.SimpleNamespace(x=100, y=0, width=100, height=100)]

        placed = self._launch("darwin", screens)

        self.assertEqual(placed, [("playfield", screens[0])])

    def test_another_window_whose_screen_is_gone_stays_closed(self) -> None:
        screens = [types.SimpleNamespace(x=0, y=0, width=100, height=100, is_primary=True)]

        placed = self._launch("darwin", screens)

        self.assertEqual([name for name, _ in placed], ["playfield"])


class LibraryEndpointTests(unittest.TestCase):
    """Reading `network.library_url` into the three values a window url carries."""

    @staticmethod
    def _network(library_url: str = "", http_port: int = 8001):
        return types.SimpleNamespace(library_url=library_url, http_port=http_port)

    def _resolve(self, *args, **kwargs):
        return chromium_manager._library_endpoint(self._network(*args, **kwargs))

    def test_no_library_set_and_both_ports_are_this_install(self) -> None:
        for value in ("", "   "):
            with self.subTest(value=value):
                self.assertEqual(self._resolve(value), ("", 8001, 8001))

    def test_a_library_url_yields_its_host_and_port(self) -> None:
        self.assertEqual(self._resolve("http://cab.local:8001"), ("cab.local", 8001, 8001))

    def test_the_library_port_and_this_machine_s_port_are_answered_separately(self) -> None:
        """The one that would misdial in both directions if a single number were sent."""
        self.assertEqual(self._resolve("https://library.example:9000"),
                         ("library.example", 9000, 8001))

    def test_a_url_with_no_port_falls_back_to_this_install_s(self) -> None:
        self.assertEqual(self._resolve("http://cab.local", 8005), ("cab.local", 8005, 8005))


class WindowUrlTests(unittest.TestCase):
    """A window has to be told where the services are: it cannot ask, because asking
    needs the bridge and finding the bridge needs a port. A port missing here is a
    frontend dialling the wrong one forever, which is why every form is checked."""

    def _url(self, system: str, *, splash: bool = False, library_host: str = "",
             http_port: int = 9001, device_port: int = 9001,
             opening: tuple[str, ...] = ()) -> str:
        with mock.patch("frontend.chromium_manager.platform.system", return_value=system):
            return chromium_manager._build_window_url(
                base_url="http://127.0.0.1",
                theme_assets_port=9000,
                theme_name="Some Theme",
                window_name="playfield",
                splash_enabled=splash,
                ws_port=9002,
                http_port=http_port,
                library_host=library_host,
                device_port=device_port,
                opening=opening,
            )

    def test_every_window_url_carries_every_port(self) -> None:
        for system, splash, label in (("Linux", False, "the /app/ bootstrap"),
                                      ("Darwin", True, "the splash page"),
                                      ("Darwin", False, "a theme page")):
            with self.subTest(label):
                url = self._url(system, splash=splash)

                self.assertIn("wsPort=9002", url)
                self.assertIn("themeAssetsPort=9000", url)
                self.assertIn("libraryPort=9001", url)

    def test_the_windows_this_start_opens_travel_in_every_window_url(self) -> None:
        """Every form of the address carries the list, and it is absent when none is given."""
        for system, splash, label in (("Linux", False, "the /app/ bootstrap"),
                                      ("Darwin", True, "the splash page"),
                                      ("Darwin", False, "a theme page")):
            with self.subTest(label):
                url = self._url(system, splash=splash, opening=("playfield", "backglass"))

                self.assertIn("windowsOpening=playfield,backglass", url)
        self.assertNotIn("windowsOpening", self._url("Darwin"))

    def test_the_windows_opening_are_the_ones_with_a_screen_that_exists(self) -> None:
        """The playfield stays when its screen is gone, because it falls back to the main one."""
        screens = {"p": "0", "b": "1", "s": "", "t": "5"}
        displays = mock.Mock()
        displays.window_screen_id.side_effect = lambda key: screens[key]
        configs = [("playfield", "p"), ("backglass", "b"), ("scoreview", "s"), ("topper", "t")]

        self.assertEqual(chromium_manager._windows_opening(configs, displays, 2),
                         ["playfield", "backglass"])
        screens["p"] = "4"
        self.assertEqual(chromium_manager._windows_opening(configs, displays, 2),
                         ["playfield", "backglass"])

    def test_no_library_host_leaves_the_url_as_it_was(self) -> None:
        """Every single-machine install. The page keeps assuming loopback for everything,
        so a setting nobody set cannot change what a window opens with."""
        for system, splash, label in (("Linux", False, "the /app/ bootstrap"),
                                      ("Darwin", True, "the splash page"),
                                      ("Darwin", False, "a theme page")):
            with self.subTest(label):
                url = self._url(system, splash=splash)

                self.assertNotIn("libraryHost", url)
                self.assertNotIn("devicePort", url)

    def test_a_remote_library_travels_in_every_window_url(self) -> None:
        """A page cannot ask where its library is for the same reason it cannot ask for a
        port, so the host takes the same route."""
        for system, splash, label in (("Linux", False, "the /app/ bootstrap"),
                                      ("Darwin", True, "the splash page"),
                                      ("Darwin", False, "a theme page")):
            with self.subTest(label):
                url = self._url(system, splash=splash, library_host="library.example")

                self.assertIn("libraryHost=library.example", url)

    def test_the_library_port_and_this_machine_s_port_travel_separately(self) -> None:
        """A library on 9000 is not this machine on 9000. Sending one number would make an
        install dial its own api at the library's port, or the library's at its own."""
        url = self._url("Darwin", library_host="library.example", http_port=9000,
                        device_port=8001)

        self.assertIn("libraryPort=9000", url)
        self.assertIn("devicePort=8001", url)

    def test_a_host_that_needs_encoding_is_encoded(self) -> None:
        url = self._url("Darwin", library_host="library name")

        self.assertIn("libraryHost=library%20name", url)

    def test_the_ports_are_query_parameters_of_the_page(self) -> None:
        """Appended to whatever the form already asks for, not replacing it."""
        url = self._url("Darwin")

        self.assertIn("index_playfield.html?window=playfield&", url)

    def test_a_given_page_replaces_the_theme_s_own(self) -> None:
        with mock.patch("frontend.chromium_manager.platform.system", return_value="Darwin"):
            url = chromium_manager._build_window_url(
                base_url="http://127.0.0.1", theme_assets_port=9000,
                theme_name="Some Theme", window_name="topper", splash_enabled=False,
                page="core/index_topper.html")

        self.assertTrue(url.startswith(
            "http://127.0.0.1:9000/core/index_topper.html?window=topper&wsPort="), url)


def _process_list_that_fails(*_args: Any, **_kwargs: Any) -> Any:
    raise SystemError("<built-in function proc_cmdline> returned a result with an "
                      "exception set")
    yield


class StaleProfileSweepTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.leftover = Path(tmp.name) / f"{chromium_manager.PROFILE_PREFIX}leftover"
        self.leftover.mkdir()
        patcher = mock.patch("frontend.chromium_manager.tempfile.gettempdir",
                             return_value=tmp.name)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_process_list_that_cannot_be_read_sweeps_nothing(self) -> None:
        with mock.patch("psutil.process_iter", side_effect=_process_list_that_fails):
            ChromiumManager()

        self.assertTrue(self.leftover.is_dir())

    def test_a_profile_no_process_holds_is_swept(self) -> None:
        with mock.patch("psutil.process_iter", return_value=iter(())):
            ChromiumManager()

        self.assertFalse(self.leftover.exists())


class NotificationGuardTests(unittest.TestCase):
    def setUp(self) -> None:
        chromium_manager.notification_guard.cache_clear()
        self.addCleanup(chromium_manager.notification_guard.cache_clear)

    def _guard(self, system: str, run: Any = None) -> list[str]:
        run = run or mock.Mock()
        with (
            mock.patch("frontend.chromium_manager.platform.system", return_value=system),
            mock.patch("frontend.chromium_manager.subprocess.run", run),
        ):
            return chromium_manager.notification_guard()

    def test_a_mac_starts_chromium_with_the_notification_services_out_of_reach(self) -> None:
        guard = self._guard("Darwin")

        self.assertEqual(guard[:2], [chromium_manager._SANDBOX_EXEC, "-p"])
        self.assertIn("com.apple.usernotifications", guard[2])
        self.assertIn("com.apple.usernoted", guard[2])

    def test_windows_and_linux_start_chromium_as_they_did(self) -> None:
        for system in ("Windows", "Linux"):
            chromium_manager.notification_guard.cache_clear()
            run = mock.Mock()
            self.assertEqual(self._guard(system, run), [])
            run.assert_not_called()

    def test_a_mac_that_cannot_use_sandbox_exec_starts_chromium_as_it_did(self) -> None:
        for failure in (FileNotFoundError("sandbox-exec"),
                        subprocess.CalledProcessError(71, "sandbox-exec"),
                        subprocess.TimeoutExpired("sandbox-exec", 10)):
            chromium_manager.notification_guard.cache_clear()
            with self.assertLogs("vpinfe.frontend.chromium_manager", "WARNING"):
                self.assertEqual(self._guard("Darwin", mock.Mock(side_effect=failure)), [])

    GUARD = ["/usr/bin/sandbox-exec", "-p", "profile"]

    def _command_line(self, **launch: Any) -> list[str]:
        chromium = chromium_manager.ChromiumPath("/Applications/Chromium.app/x", True)
        monitor = types.SimpleNamespace(x=0, y=0, width=800, height=600)
        with (
            mock.patch("frontend.chromium_manager.get_chromium_path", return_value=chromium),
            mock.patch("frontend.chromium_manager.os.path.exists", return_value=True),
            mock.patch("frontend.chromium_manager.tempfile.mkdtemp",
                       return_value="/tmp/vpinfe-profile"),
            mock.patch("frontend.chromium_manager.notification_guard", return_value=self.GUARD),
            mock.patch("frontend.chromium_manager.subprocess.Popen",
                       return_value=types.SimpleNamespace()) as popen,
        ):
            ChromiumManager().launch_window("table", "http://127.0.0.1:8001/app/table",
                                            monitor, 0, **launch)
        return list(popen.call_args.args[0])

    def test_the_guard_goes_in_front_of_the_browser_program(self) -> None:
        args = self._command_line()

        self.assertEqual(args[:4], [*self.GUARD, "/Applications/Chromium.app/x"])

    def test_a_browser_left_to_sandbox_itself_is_started_without_the_guard(self) -> None:
        for dropped in ("--no-sandbox", "--disable-gpu-sandbox"):
            args = self._command_line(exclude_options=dropped)

            self.assertEqual(args[0], "/Applications/Chromium.app/x")
            self.assertNotIn(dropped, args)

        args = self._command_line(include_default_options=False)
        self.assertEqual(args[0], "/Applications/Chromium.app/x")


if __name__ == "__main__":
    unittest.main()
