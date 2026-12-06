"""Protects: (e) a Mac's screens are the ones on now, in the order VPinFE numbers them, read
from Core Graphics because AppKit's list never changes in a process that runs no run loop.
"""

from __future__ import annotations

import sys
import types
import unittest
from unittest import mock

from common.host import mac_screens, screen_names
from frontend import chromium_manager


def _quartz(displays: dict[int, tuple[int, int, int, int]], *, main: int,
            mirrors: dict[int, int] | None = None, error: int = 0) -> types.SimpleNamespace:
    """Core Graphics as PyObjC answers it: ids in the order it lists them, bounds in points
    with the origin at the top left of the main screen."""
    mirrors = mirrors or {}

    def bounds(one: int) -> types.SimpleNamespace:
        x, y, width, height = displays[one]
        return types.SimpleNamespace(origin=types.SimpleNamespace(x=x, y=y),
                                     size=types.SimpleNamespace(width=width, height=height))

    return types.SimpleNamespace(
        CGGetActiveDisplayList=lambda *_: (error, tuple(displays), len(displays)),
        CGMainDisplayID=lambda: main,
        CGDisplayMirrorsDisplay=lambda one: mirrors.get(one, 0),
        CGDisplayBounds=bounds,
        CGDisplayScreenSize=lambda one: types.SimpleNamespace(width=600.0, height=340.0))


class ActiveScreensTests(unittest.TestCase):
    def _active(self, quartz: types.SimpleNamespace) -> list[mac_screens.MacScreen]:
        with mock.patch.dict(sys.modules, {"Quartz": quartz}):
            return mac_screens.active()

    def test_the_main_screen_is_first_and_the_rest_keep_their_order(self) -> None:
        found = self._active(_quartz({1: (-1736, 708, 1736, 1133), 5: (0, 0, 2560, 1440),
                                      4: (2560, 0, 2560, 1440)}, main=5))

        self.assertEqual([one.id for one in found], [5, 1, 4])

    def test_bounds_are_the_points_chromium_is_given(self) -> None:
        found = self._active(_quartz({5: (0, 0, 2560, 1440), 1: (-1736, 708, 1736, 1133)},
                                     main=5))

        self.assertEqual([(one.x, one.y, one.width, one.height) for one in found],
                         [(0, 0, 2560, 1440), (-1736, 708, 1736, 1133)])

    def test_the_size_in_millimeters_is_what_the_display_reports(self) -> None:
        found = self._active(_quartz({5: (0, 0, 2560, 1440)}, main=5))

        self.assertEqual((found[0].width_mm, found[0].height_mm), (600.0, 340.0))

    def test_a_display_mirroring_another_is_not_a_screen_of_its_own(self) -> None:
        found = self._active(_quartz({5: (0, 0, 1920, 1080), 4: (0, 0, 1920, 1080)}, main=5,
                                     mirrors={4: 5}))

        self.assertEqual([one.id for one in found], [5])

    def test_get_mac_screens_gives_the_same_list_to_the_window_placer(self) -> None:
        quartz = _quartz({5: (0, 0, 2560, 1440), 1: (-1736, 708, 1736, 1133)}, main=5)

        with mock.patch.dict(sys.modules, {"Quartz": quartz}):
            screens = chromium_manager.get_mac_screens()

        self.assertEqual([(one.id, one.x, one.y, one.width, one.height) for one in screens],
                         [(5, 0, 0, 2560, 1440), (1, -1736, 708, 1736, 1133)])
        self.assertEqual((screens[0].width_mm, screens[0].height_mm), (600.0, 340.0))

    def test_core_graphics_that_will_not_answer_is_an_error_not_an_empty_list(self) -> None:
        with self.assertRaises(OSError):
            self._active(_quartz({}, main=0, error=1001))


class NamesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.addCleanup(mac_screens._held.clear)
        mac_screens._held.clear()

    def test_the_names_are_asked_for_again_only_for_a_screen_not_yet_known(self) -> None:
        ask = self.enterContext(mock.patch.object(
            mac_screens, "_ask_names", return_value={5: "Dell", 1: "Built-in"}))

        self.assertEqual(mac_screens.names_of([5, 1]), ["Dell", "Built-in"])
        self.assertEqual(mac_screens.names_of([1]), ["Built-in"])
        self.assertEqual(ask.call_count, 1)

        ask.return_value = {4: "Dell"}
        self.assertEqual(mac_screens.names_of([5, 4]), ["Dell", "Dell"])
        self.assertEqual(ask.call_count, 2)

    def test_a_screen_the_system_gives_no_name_is_not_asked_about_again(self) -> None:
        ask = self.enterContext(mock.patch.object(
            mac_screens, "_ask_names", return_value={5: "Dell"}))

        self.assertEqual(mac_screens.names_of([5, 9]), ["Dell", ""])
        self.assertEqual(mac_screens.names_of([5, 9]), ["Dell", ""])
        self.assertEqual(ask.call_count, 1)

    def test_a_monitor_is_named_by_the_id_it_carries(self) -> None:
        self.enterContext(mock.patch.object(
            mac_screens, "_ask_names", return_value={5: "Dell", 1: "Built-in"}))
        monitors = [types.SimpleNamespace(id=1), types.SimpleNamespace(id=5)]

        self.assertEqual(screen_names.mac_names(monitors), ["Built-in", "Dell"])

    def test_a_name_that_cannot_be_read_is_blank_and_not_an_error(self) -> None:
        self.enterContext(mock.patch.object(mac_screens, "_ask_names", side_effect=OSError))

        self.assertEqual(mac_screens.names_of([5]), [""])

    def test_a_frozen_build_asks_its_own_executable(self) -> None:
        with mock.patch.object(sys, "frozen", True, create=True):
            self.assertEqual(mac_screens._names_command(),
                             [sys.executable, mac_screens.NAMES_FLAG])

    def test_a_source_run_names_the_module(self) -> None:
        self.assertEqual(mac_screens._names_command(),
                         [sys.executable, "-m", "common.host.mac_screens"])


if __name__ == "__main__":
    unittest.main()
