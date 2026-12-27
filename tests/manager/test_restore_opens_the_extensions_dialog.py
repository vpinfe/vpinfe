"""Protects: (b) an extension that names a dialog for its copies is asked, not bypassed, when a
person restores one in Backups, and the dialog is handed only its own id."""

from __future__ import annotations

import unittest
from typing import Any
from unittest import mock

from common.backups import copies as kept_copies
from manager.backups import backups
from manager.extensions import ext_action
from tests.manager.test_dialog_for_a_game import _on_the_page
from tests.manager.test_wizard_welcome import _ran

OWN = kept_copies.make_extension_id("ext", "build 3")


def _row(**over: Any) -> dict[str, Any]:
    return {"id": OWN, "gone": False, "subject_kind": "extension", "holds_records": False,
            "name": "Example 3.0", "dialog": "restore", **over}


async def _direct(callback: Any, *args: Any, **_kw: Any) -> Any:
    return callback(*args)


class RestoreOpensTheDialog(unittest.TestCase):
    def setUp(self) -> None:
        self.library = mock.Mock()
        self.library.restore_backup.return_value = {"kept": []}
        self.refreshed = mock.AsyncMock()
        for patcher in (mock.patch.object(backups.run, "io_bound", _direct),
                        mock.patch.object(backups.offload, "io", _direct)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def restore(self, rows: list[dict[str, Any]], opened: mock.AsyncMock) -> None:
        with mock.patch.object(ext_action, "open_action", opened):
            _ran(lambda: _on_the_page(
                lambda: backups.restore(self.library, rows, self.refreshed)))

    def test_the_extension_is_asked_over_its_own_id_and_the_core_restore_is_not_called(
            self) -> None:
        opened = mock.AsyncMock(return_value=True)

        self.restore([_row()], opened)

        extension, action = opened.call_args.args
        self.assertEqual(("ext", "restore", "/actions/restore", ["build 3"]),
                         (extension, action["key"], action["base"],
                          opened.call_args.kwargs["rows"]))
        self.library.restore_backup.assert_not_called()
        self.refreshed.assert_awaited_once()

    def test_a_dialog_that_was_cancelled_changes_nothing_and_asks_for_no_more(self) -> None:
        opened = mock.AsyncMock(return_value=False)

        self.restore([_row(), _row(id=kept_copies.make_extension_id("ext", "b"))], opened)

        opened.assert_awaited_once()
        self.refreshed.assert_not_awaited()

    def test_a_copy_with_no_dialog_is_restored_at_once(self) -> None:
        opened = mock.AsyncMock(return_value=True)

        self.restore([_row(dialog="")], opened)

        opened.assert_not_awaited()
        self.library.restore_backup.assert_called_once_with(OWN)

    def test_a_cancelled_dialog_leaves_the_other_copies_of_the_choice_alone(self) -> None:
        opened = mock.AsyncMock(return_value=False)

        self.restore([_row(), _row(id="x", dialog="")], opened)

        self.library.restore_backup.assert_not_called()

    def test_a_dialog_that_cannot_open_is_said_and_stops_the_restore(self) -> None:
        opened = mock.AsyncMock(side_effect=RuntimeError("gone"))
        said = mock.Mock()

        with mock.patch.object(backups.ui, "notify", said):
            self.restore([_row(), _row(id="x", dialog="")], opened)

        said.assert_called_once()
        self.library.restore_backup.assert_not_called()
