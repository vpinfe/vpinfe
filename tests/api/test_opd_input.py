"""Protects: (d) a cabinet driven by an Open Pinball Device can browse and launch.

Its buttons reach the windows while the frontend is up. While a table runs the board is let
go (tests/host/test_opd.py), so nothing is answered here then. Nothing here reads a board."""

from __future__ import annotations

import unittest
from unittest import mock

from common import events
from common.host import frontend_state, opd_reader
from frontend import opd_input


class _Bridge:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    def send_event_all_with_iframe(self, message: dict) -> None:
        self.sent.append(message)


class _Case(unittest.TestCase):
    def setUp(self) -> None:
        self.bridge = _Bridge()
        opd_input.reset_for_tests()
        self.addCleanup(opd_input.reset_for_tests)
        self.listened: list[object] = []
        for patch in (mock.patch.object(opd_reader, "listen",
                                        side_effect=lambda heard: self.listened.append(heard)
                                        or len(self.listened)),
                      mock.patch.object(opd_reader, "unlisten",
                                        side_effect=lambda _h: self.listened.pop())):
            patch.start()
            self.addCleanup(patch.stop)


class WhileTheWheelIsUp(_Case):
    def test_a_button_goes_to_every_window_as_it_goes_down_and_up(self) -> None:
        opd_input.register(self.bridge)  # type: ignore[arg-type]
        opd_input.heard("opd:left_flipper", True)
        opd_input.heard("opd:left_flipper", False)

        self.assertEqual(self.bridge.sent, [
            {"type": "HostInput", "token": "opd:left_flipper", "phase": "down"},
            {"type": "HostInput", "token": "opd:left_flipper", "phase": "up"}])


class ReadingFollowsTheWindows(_Case):
    def test_the_board_is_read_while_the_frontend_is_up_and_not_otherwise(self) -> None:
        with mock.patch.object(frontend_state, "current",
                               return_value=frontend_state.FrontendState(running=False)):
            opd_input.register(self.bridge)  # type: ignore[arg-type]
        self.assertEqual(self.listened, [])

        events.emit(events.FRONTEND_STATE_CHANGED, state={"running": True})
        self.assertEqual(self.listened, [opd_input.heard])
        events.emit(events.FRONTEND_STATE_CHANGED, state={"running": True})
        self.assertEqual(len(self.listened), 1)

        events.emit(events.FRONTEND_STATE_CHANGED, state={"running": False})
        self.assertEqual(self.listened, [])


if __name__ == "__main__":
    unittest.main()
