"""Protects: (a) Back from the import sheet must throw the staged files away, or they stay in a
temp directory nothing cleans up.

Back closes the sheet, discards the upload and runs what reopens the choice of files.
"""

from __future__ import annotations

import unittest
from typing import Any
from unittest.mock import AsyncMock, Mock, patch

from manager.library import import_dialog
from tests.manager.test_table_sources import _Confirmed, _now
from tests.support.clicks import press


class BackTests(unittest.IsolatedAsyncioTestCase):
    async def _closed_on(self, answer: Any, back: Any) -> Mock:
        library = Mock()
        with patch("manager.kit.offload.run.io_bound", new=_now), \
                patch.object(import_dialog.frame, "opened", return_value=_Confirmed(answer)), \
                patch.object(import_dialog.frame, "footer"), \
                patch.object(import_dialog.frame, "cancel"), \
                patch.object(import_dialog.frame, "quiet"), \
                patch.object(import_dialog.frame, "answer"), \
                patch.object(import_dialog, "ui"):
            await press(import_dialog.open_for, library, "u-1", {"items": [{"index": 0}]},
                        source="Other.vpx", back=back)
        return library

    async def test_back_discards_the_upload_and_reopens_the_choice(self) -> None:
        back = AsyncMock()

        library = await self._closed_on({"back": True}, back)

        library.abort_upload.assert_called_once_with("u-1")
        back.assert_awaited_once_with()

    async def test_cancel_discards_the_upload_and_reopens_nothing(self) -> None:
        back = AsyncMock()

        library = await self._closed_on(False, back)

        library.abort_upload.assert_called_once_with("u-1")
        back.assert_not_called()


if __name__ == "__main__":
    unittest.main()
