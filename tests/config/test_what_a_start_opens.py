"""Protects: (d) a start opens what the device can show, and Quit ends a run only where it should.

A stored choice a device cannot honor reads as the nearest thing it can do, Setup always
opens the frontend, and the quit setting is read when the quit arrives.
"""

from __future__ import annotations

import unittest
from configparser import ConfigParser
from unittest import mock

from common.devices import startup
from common.host import system_actions


def _config(start: str | None = None, quit_: str | None = None) -> ConfigParser:
    parser = ConfigParser()
    parser.add_section("device")
    parser.add_section("behavior")
    if start is not None:
        parser["device"]["start_with"] = start
    if quit_ is not None:
        parser["behavior"]["on_frontend_quit"] = quit_
    return parser


class _Device(unittest.TestCase):
    def device(self, *, frontend: bool = True, browser: bool = True, vpinos: bool = False,
               setup: bool = False) -> None:
        self.enterContext(mock.patch.object(startup.vpinos, "detected", return_value=vpinos))
        self.enterContext(mock.patch.object(
            startup.browser_opener, "can_open", return_value=browser))
        self.enterContext(mock.patch.object(
            startup.install_setup, "pending", return_value=setup))
        self.enterContext(mock.patch.object(
            startup.install_identity, "has_feature", return_value=frontend))


class StartTests(_Device):
    def test_what_is_stored_is_what_a_start_opens(self) -> None:
        self.device()
        for stored in startup.STARTS:
            with self.subTest(stored=stored):
                self.assertEqual(startup.start(_config(stored)), stored)

    def test_a_start_with_nothing_stored_opens_the_frontend(self) -> None:
        self.device()
        self.assertEqual(startup.start(_config()), startup.FRONTEND)
        self.assertEqual(startup.start(_config("nonsense")), startup.FRONTEND)

    def test_headless_opens_nothing_whatever_is_stored(self) -> None:
        self.device()
        for stored in startup.STARTS:
            with self.subTest(stored=stored):
                self.assertEqual(startup.start(_config(stored), headless=True),
                                 startup.BACKGROUND)

    def test_setup_opens_the_frontend_whatever_is_stored(self) -> None:
        self.device(setup=True)
        for stored in startup.STARTS:
            with self.subTest(stored=stored):
                self.assertEqual(startup.start(_config(stored)), startup.FRONTEND)

    def test_a_device_with_no_frontend_reads_the_frontend_as_the_manager(self) -> None:
        self.device(frontend=False)
        self.assertEqual(startup.start(_config(startup.FRONTEND)), startup.MANAGER)

    def test_a_device_that_cannot_open_a_link_runs_in_the_background(self) -> None:
        self.device(frontend=False, browser=False)
        self.assertEqual(startup.start(_config(startup.FRONTEND)), startup.BACKGROUND)
        self.device(browser=False)
        self.assertEqual(startup.start(_config(startup.MANAGER)), startup.BACKGROUND)

    def test_vpinos_always_opens_the_frontend(self) -> None:
        self.device(vpinos=True)
        for stored in startup.STARTS:
            with self.subTest(stored=stored):
                self.assertEqual(startup.start(_config(stored)), startup.FRONTEND)


class QuitTests(_Device):
    def keeps(self, config: ConfigParser, *, frontend_start: bool = True) -> bool:
        return startup.quit_keeps_running(config, started_with_frontend=frontend_start)

    def test_quit_ends_the_run_unless_the_setting_keeps_it(self) -> None:
        self.device()
        self.assertFalse(self.keeps(_config()))
        self.assertFalse(self.keeps(_config(quit_=startup.QUIT)))
        self.assertTrue(self.keeps(_config(quit_=startup.KEEP)))

    def test_a_run_that_began_without_the_frontend_keeps_going(self) -> None:
        self.device()
        for stored in startup.QUITS:
            with self.subTest(stored=stored):
                self.assertTrue(self.keeps(_config(quit_=stored), frontend_start=False))

    def test_a_change_is_seen_the_next_time_a_quit_arrives(self) -> None:
        self.device()
        config = _config(quit_=startup.QUIT)
        self.assertFalse(self.keeps(config))
        config["behavior"]["on_frontend_quit"] = startup.KEEP
        self.assertTrue(self.keeps(config))

    def test_vpinos_always_quits(self) -> None:
        self.device(vpinos=True)
        self.assertFalse(self.keeps(_config(quit_=startup.KEEP)))


class PlainStartTests(unittest.TestCase):
    def test_only_a_start_with_no_command_is_plain(self) -> None:
        self.assertTrue(startup.is_plain_start([]))
        self.assertTrue(startup.is_plain_start(["--configdir", "/x"]))
        self.assertTrue(startup.is_plain_start(["--configdir=/x"]))
        for flags in (["--headless"], ["--version"], ["--support-package"],
                      ["--buildmeta", "--game", "a"], ["--configdir", "/x", "--listres"]):
            self.assertFalse(startup.is_plain_start(flags), flags)


class RestartMarkTests(unittest.TestCase):
    def test_a_restart_is_seen_once(self) -> None:
        row: dict = {}

        def write(**fields: object) -> None:
            for name, value in fields.items():
                if value is None:
                    row.pop(name, None)
                else:
                    row[name] = value

        registry = mock.Mock()
        registry.self_get.side_effect = lambda name, default=None: row.get(name, default)
        registry.set_self.side_effect = write
        with mock.patch.object(system_actions.device_registry, "get_device_registry",
                               return_value=registry):
            self.assertFalse(system_actions.was_restarted())
            write(**{system_actions.RESTARTED_KEY: True})
            self.assertTrue(system_actions.was_restarted())
            self.assertFalse(system_actions.was_restarted())


if __name__ == "__main__":
    unittest.main()
