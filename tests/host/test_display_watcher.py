"""Protects: (c) a screen list read at start and changed later is what Take Picture and
Restart Frontend see, which is the failure of a picture aimed at one screen after the
others woke.
"""

from __future__ import annotations

import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from common.host import display_service, screen_names

ONE = SimpleNamespace(x=0, y=0, width=1920, height=1080, is_primary=True, name="A")
TWO = SimpleNamespace(x=1920, y=0, width=1280, height=390, is_primary=False, name="B")
THREE = SimpleNamespace(x=3200, y=0, width=1280, height=390, is_primary=False, name="C")
SETTLE = display_service.SETTLE_SECONDS


class WatcherTests(unittest.TestCase):
    def setUp(self) -> None:
        self.found = [ONE]
        self.enterContext(mock.patch.object(
            display_service, "_query_monitors", side_effect=lambda: list(self.found)))
        for name in ("_monitors_cache", "_names_cache", "_pending"):
            self.addCleanup(setattr, display_service, name, None)
            setattr(display_service, name, None)
        display_service.get_display_monitors()

    def test_a_list_read_at_start_gives_way_to_the_one_that_has_held(self) -> None:
        self.found = [ONE, TWO, THREE]

        self.assertFalse(display_service.poll(0))
        self.assertEqual(len(display_service.get_display_monitors()), 1)
        self.assertFalse(display_service.poll(SETTLE - 1))
        self.assertTrue(display_service.poll(SETTLE))

        self.assertEqual(len(display_service.get_display_monitors()), 3)

    def test_a_list_that_changes_again_starts_the_wait_over(self) -> None:
        self.found = [ONE, TWO]
        display_service.poll(0)
        self.found = [ONE, TWO, THREE]
        display_service.poll(2)

        self.assertFalse(display_service.poll(2 + SETTLE - 1))
        self.assertTrue(display_service.poll(2 + SETTLE))

    def test_a_blip_that_comes_back_is_no_change(self) -> None:
        self.found = [ONE, TWO]
        display_service.poll(0)
        self.found = [ONE]
        display_service.poll(2)
        self.found = [ONE, TWO]

        self.assertFalse(display_service.poll(2 + SETTLE))
        self.assertEqual(len(display_service.get_display_monitors()), 1)

    def test_no_screens_at_all_keeps_the_last_list(self) -> None:
        self.found = []

        for at in (0, SETTLE, 2 * SETTLE):
            self.assertFalse(display_service.poll(at))

        self.assertEqual(len(display_service.get_display_monitors()), 1)

    def test_a_read_that_fails_keeps_the_last_list(self) -> None:
        with mock.patch.object(display_service, "_query_monitors", side_effect=OSError):
            for at in (0, SETTLE, 2 * SETTLE):
                self.assertFalse(display_service.poll(at))

        self.assertEqual(len(display_service.get_display_monitors()), 1)

    def test_a_display_swapped_for_another_in_the_same_place_is_a_change(self) -> None:
        self.found = [SimpleNamespace(x=0, y=0, width=1920, height=1080, id=7)]
        display_service.poll(0)

        self.assertTrue(display_service.poll(SETTLE))

    def test_a_read_for_a_caller_never_runs_beside_the_watcher(self) -> None:
        held: list[bool] = []

        def query() -> list[SimpleNamespace]:
            held.append(display_service._monitors_lock.locked())
            return [ONE]

        with mock.patch.object(display_service, "_query_monitors", query):
            display_service.read_screens()
            display_service.poll(0)

        self.assertEqual(held, [True, True])

    def test_an_unchanged_list_is_left_alone(self) -> None:
        self.assertFalse(display_service.poll(0))
        self.assertFalse(display_service.poll(SETTLE * 10))

    def test_the_names_are_read_again_for_the_new_list(self) -> None:
        names = self.enterContext(mock.patch.object(
            screen_names, "model_names",
            side_effect=lambda monitors: [f"Model {at}" for at, _ in enumerate(monitors)]))
        display_service.get_display_names()
        self.found = [ONE, TWO]
        display_service.poll(0)
        display_service.poll(SETTLE)

        self.assertEqual(display_service.get_display_names(), ["Model 0", "Model 1"])
        self.assertEqual(names.call_count, 2)

    def test_a_list_never_read_is_left_for_the_first_reader(self) -> None:
        display_service._monitors_cache = None
        self.found = [ONE, TWO]

        self.assertFalse(display_service.poll(0))
        self.assertFalse(display_service.poll(SETTLE))
        self.assertIsNone(display_service._monitors_cache)

    def test_starting_the_watcher_twice_runs_one_thread(self) -> None:
        release = threading.Event()
        self.addCleanup(release.set)
        self.addCleanup(setattr, display_service, "_watcher", None)
        self.enterContext(mock.patch.object(display_service, "_watch", release.wait))

        display_service.start_watching()
        first = display_service._watcher
        display_service.start_watching()

        self.assertIs(display_service._watcher, first)
        assert first is not None
        self.assertTrue(first.daemon)


if __name__ == "__main__":
    unittest.main()
