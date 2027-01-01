"""Protects: (d) a Mac started with every display asleep wakes them and opens its windows."""

from __future__ import annotations

import subprocess
import sys
import types
import unittest
from typing import Any
from unittest import mock

from common.host import mac_screens
from frontend import chromium_manager


def _quartz(online: dict[int, bool], *, error: int = 0) -> types.SimpleNamespace:
    """Core Graphics as PyObjC answers it: every online display and whether it sleeps."""
    return types.SimpleNamespace(
        CGGetOnlineDisplayList=lambda *_: (error, tuple(online), len(online)),
        CGDisplayIsAsleep=lambda one: online[one])


class AsleepTests(unittest.TestCase):
    def _asleep(self, quartz: types.SimpleNamespace) -> bool:
        with mock.patch.dict(sys.modules, {"Quartz": quartz}):
            return mac_screens.asleep()

    def test_every_display_sleeping_is_asleep(self) -> None:
        self.assertTrue(self._asleep(_quartz({5: True, 1: True})))

    def test_one_display_awake_is_not(self) -> None:
        self.assertFalse(self._asleep(_quartz({5: True, 1: False})))

    def test_no_display_at_all_is_not_asleep(self) -> None:
        self.assertFalse(self._asleep(_quartz({})))

    def test_core_graphics_that_will_not_answer_is_an_error(self) -> None:
        with self.assertRaises(OSError):
            self._asleep(_quartz({}, error=1001))


class WakeTests(unittest.TestCase):
    def test_the_displays_are_woken_with_caffeinate(self) -> None:
        with mock.patch.object(subprocess, "Popen") as start:
            held = mac_screens.wake()

        self.assertIs(held, start.return_value)
        self.assertEqual(start.call_args.args[0][:2], ["caffeinate", "-u"])

    def test_a_wake_that_cannot_start_is_none_and_not_an_error(self) -> None:
        with mock.patch.object(subprocess, "Popen", side_effect=FileNotFoundError):
            self.assertIsNone(mac_screens.wake())


def _screen(at: int) -> chromium_manager.MonitorInfo:
    return chromium_manager.MonitorInfo(x=at * 1920, y=0, width=1920, height=1080, id=at + 1)


class ScreensOnAMacTests(unittest.TestCase):
    """`_screens` with the displays asleep, on a clock that only the waiting moves."""

    def _read(self, wanted: int, answers: list[list[Any]], *, asleep: bool = True,
              holding: Any = None) -> tuple[list[Any], mock.Mock, mock.Mock, list[float]]:
        """The screens `_screens` returns, the wake and the asleep check it used, and how
        long it waited. Core Graphics gives each answer in turn and the last one after."""
        clock = [0.0]
        remaining = list(answers)

        def read() -> list[Any]:
            return remaining.pop(0) if len(remaining) > 1 else remaining[0]

        def sleep(seconds: float) -> None:
            clock[0] += seconds

        wake = mock.Mock(return_value=holding)
        asleep_check = mock.Mock(return_value=asleep)
        with (
            mock.patch.object(sys, "platform", "darwin"),
            mock.patch.object(chromium_manager, "get_mac_screens", read),
            mock.patch.object(mac_screens, "asleep", asleep_check),
            mock.patch.object(mac_screens, "wake", wake),
            mock.patch.object(chromium_manager.time, "sleep", sleep),
            mock.patch.object(chromium_manager.time, "monotonic", lambda: clock[0]),
        ):
            found = chromium_manager._screens(wanted)
        return found, wake, asleep_check, clock

    def test_displays_that_are_awake_are_read_once_and_nothing_is_woken(self) -> None:
        found, wake, asleep, clock = self._read(2, [[_screen(0), _screen(1)]])

        self.assertEqual(len(found), 2)
        wake.assert_not_called()
        asleep.assert_not_called()
        self.assertEqual(clock[0], 0.0)

    def test_a_failed_asleep_check_is_not_asleep_and_does_not_end_startup(self) -> None:
        clock = [0.0]
        with (
            mock.patch.object(sys, "platform", "darwin"),
            mock.patch.object(chromium_manager, "get_mac_screens", return_value=[]),
            mock.patch.object(mac_screens, "asleep", side_effect=OSError),
            mock.patch.object(mac_screens, "wake") as wake,
            mock.patch.object(chromium_manager.time, "monotonic", lambda: clock[0]),
        ):
            found = chromium_manager._screens(1)

        self.assertEqual(found, [])
        wake.assert_not_called()

    def test_a_mac_with_no_display_at_all_is_not_woken_or_waited_on(self) -> None:
        found, wake, _, clock = self._read(1, [[]], asleep=False)

        self.assertEqual(found, [])
        wake.assert_not_called()
        self.assertEqual(clock[0], 0.0)

    def test_asleep_displays_are_woken_and_the_screens_that_come_back_are_returned(self) -> None:
        both = [_screen(0), _screen(1)]

        found, wake, _, _ = self._read(2, [[], [], both, both])

        self.assertEqual(found, both)
        wake.assert_called_once()

    def test_a_list_that_is_still_changing_is_not_taken(self) -> None:
        main = [_screen(0)]
        both = [_screen(0), _screen(1)]

        found, _, _, _ = self._read(1, [[], main, both, both])

        self.assertEqual(found, both)

    def test_displays_that_never_wake_end_the_wait_with_nothing(self) -> None:
        found, _, _, clock = self._read(1, [[]])

        self.assertEqual(found, [])
        self.assertAlmostEqual(clock[0], chromium_manager.SCREEN_WAKE_WAIT_S, delta=0.3)

    def test_fewer_screens_than_wanted_are_returned_when_the_wait_is_up(self) -> None:
        main = [_screen(0)]

        found, _, _, _ = self._read(3, [[], main])

        self.assertEqual(found, main)

    def test_the_wake_is_let_go_when_the_reading_ends(self) -> None:
        holding = mock.Mock()
        holding.poll.return_value = None
        main = [_screen(0)]

        self._read(1, [[], main, main], holding=holding)

        holding.terminate.assert_called_once()
        holding.wait.assert_called_once()

    def test_a_wake_that_could_not_start_still_waits_for_the_screens(self) -> None:
        main = [_screen(0)]

        found, wake, _, _ = self._read(1, [[], main, main], holding=None)

        self.assertEqual(found, main)
        wake.assert_called_once()


if __name__ == "__main__":
    unittest.main()
