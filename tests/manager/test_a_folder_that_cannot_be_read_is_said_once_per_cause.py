"""Protects: (c) a library folder that exists and cannot be read opened the Manager as an error.

The line over every page names each cause once and counts the folders under it.
"""

from __future__ import annotations

import unittest
from typing import Any

from common.config import path_state
from common.i18n import t
from manager.settings import away


def _row(path: str, state: str) -> dict[str, Any]:
    ok = state in (path_state.OK, path_state.READ_ONLY)
    return {"location_id": path, "path": path, "state": state, "reachable": ok}


class WhatIsAway(unittest.TestCase):
    def test_a_folder_that_is_ready_has_no_line(self) -> None:
        found = {"locations": [_row("/a", path_state.OK), _row("/b", path_state.READ_ONLY)]}
        self.assertEqual(away.grouped(found), {})

    def test_folders_are_grouped_under_why_they_are_away(self) -> None:
        found = {"locations": [_row("/a", path_state.NOT_CONNECTED),
                               _row("/b", path_state.MISSING),
                               _row("/c", path_state.WRONG_KIND),
                               _row("/d", path_state.NO_PERMISSION),
                               _row("/e", path_state.NOT_CONNECTED)]}
        grouped = away.grouped(found)
        self.assertEqual(list(grouped), [away.NOT_CONNECTED, away.NOT_FOUND, away.NO_PERMISSION])
        self.assertEqual([r["path"] for r in grouped[away.NOT_CONNECTED]], ["/a", "/e"])
        self.assertEqual(len(grouped[away.NOT_FOUND]), 2)


class WhatTheLineSays(unittest.TestCase):
    def test_one_folder_is_named_by_its_path(self) -> None:
        said = away.said(away.NOT_CONNECTED, [_row("/share", path_state.NOT_CONNECTED)],
                         on_this_mac=False, here=True, device="Cab")
        self.assertEqual(said, "Library folder /share isn't connected")

    def test_several_folders_for_one_cause_are_counted_in_one_line(self) -> None:
        rows = [_row("/a", path_state.NOT_CONNECTED), _row("/b", path_state.NOT_CONNECTED)]
        said = away.said(away.NOT_CONNECTED, rows, on_this_mac=False, here=True, device="Cab")
        self.assertEqual(said, "2 library folders aren't connected")

    def test_a_refused_folder_names_the_device_that_has_to_allow_it(self) -> None:
        rows = [_row("/lib", path_state.NO_PERMISSION)]
        mac = away.said(away.NO_PERMISSION, rows, on_this_mac=True, here=True, device="Cab")
        other = away.said(away.NO_PERMISSION, rows, on_this_mac=True, here=False, device="Cab")
        elsewhere = away.said(away.NO_PERMISSION, rows, on_this_mac=False, here=True,
                              device="Cab")
        self.assertEqual(mac, "macOS hasn't allowed VPinFE to read /lib")
        self.assertEqual(other, "Allow VPinFE to read /lib on Cab")
        self.assertEqual(elsewhere, "VPinFE can't read /lib")

    def test_the_state_has_a_word_for_its_chip(self) -> None:
        self.assertEqual(t("word.no_permission"), "No permission")


if __name__ == "__main__":
    unittest.main()
