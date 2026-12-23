"""Protects: (d) ticking a file in the Add dialog hid the way to drop or choose more.

Ticked files leave New showing its drop zone and file button, say "Next" with an arrow, and
a folder the list went down into is offered whole while nothing is ticked.
"""

from __future__ import annotations

import unittest
from typing import Any
from unittest.mock import Mock

from common.i18n import t
from manager.kit import verbs
from manager.library import mediasource


def _dialog() -> Any:
    one = mediasource._Library.__new__(mediasource._Library)
    one.committing = False
    one.pending = None
    one.pane = Mock()
    one.verb = Mock()
    one.ticked = {}
    one.here = ""
    one.at = ""
    one.browse_roots = [{"path": "/Volumes/share"}]
    one.label = "Add"
    one.tables = True
    return one


def _file(name: str) -> dict:
    return {"name": name, "path": f"/Volumes/share/Fish/{name}", "size_bytes": 5}


class TickingTests(unittest.TestCase):
    def test_one_ticked_file_says_next_with_an_arrow_and_keeps_the_drop_zone(self) -> None:
        dialog = _dialog()

        dialog._tick(_file("a.vpx"), True)

        dialog.pane.show.assert_called_with(None)
        dialog.verb.set_text.assert_called_with(t("manager.mediasource.next_files", count=1))
        dialog.verb.props.assert_called_with(f"icon={verbs.NEXT}")

    def test_several_ticked_files_say_how_many(self) -> None:
        dialog = _dialog()

        dialog._tick(_file("a.vpx"), True)
        dialog._tick(_file("b.ini"), True)

        dialog.verb.set_text.assert_called_with(t("manager.mediasource.next_files", count=2))

    def test_unticking_the_last_file_switches_the_button_off(self) -> None:
        dialog = _dialog()
        dialog._tick(_file("a.vpx"), True)

        dialog._tick(_file("a.vpx"), False)

        dialog.verb.disable.assert_called()
        dialog.verb.props.assert_called_with(f"icon={verbs.ACCEPT}")


class FolderTests(unittest.TestCase):
    def test_a_folder_with_files_is_offered_whole_while_nothing_is_ticked(self) -> None:
        dialog = _dialog()

        dialog.folder_opened({"path": "/Volumes/share/Fish", "files": [_file("a.vpx")]})

        self.assertEqual("/Volumes/share/Fish", dialog.here)
        self.assertIsNotNone(dialog.pending)
        dialog.verb.set_text.assert_called_with(t("manager.mediasource.table_verb"))
        dialog.verb.enable.assert_called()

    def test_a_place_the_list_starts_in_is_not_offered(self) -> None:
        dialog = _dialog()

        dialog.folder_opened({"path": "/Volumes/share", "files": [_file("a.vpx")]})

        self.assertEqual("", dialog.here)
        self.assertIsNone(dialog.pending)

    def test_a_folder_with_no_files_is_not_offered(self) -> None:
        dialog = _dialog()

        dialog.folder_opened({"path": "/Volumes/share/Empty", "files": []})

        self.assertEqual("", dialog.here)

    def test_ticking_a_file_in_the_folder_takes_the_place_of_the_whole(self) -> None:
        dialog = _dialog()
        dialog.folder_opened({"path": "/Volumes/share/Fish", "files": [_file("a.vpx")]})

        dialog._tick(_file("a.vpx"), True)

        dialog.verb.set_text.assert_called_with(t("manager.mediasource.next_files", count=1))


if __name__ == "__main__":
    unittest.main()
