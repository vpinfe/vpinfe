"""Protects: (a) a table dropped on one game's row that names another game is not put
into the wrong game without the person saying which."""

from __future__ import annotations

import unittest
from typing import Any
from unittest.mock import AsyncMock, Mock, patch

from common.i18n import t
from manager import page
from manager.kit import confirm
from manager.library import uploads
from manager.library.drop_target import Where
from tests.support.clicks import press


async def _now(callback: Any, *args: Any, **kwargs: Any) -> Any:
    return callback(*args, **kwargs)


class ATableForAnotherGameDroppedOnARow(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.library = Mock(games=[
            {"id": "g-1", "name": "4 Queens", "folder": "/games/4 Queens"},
            {"id": "g-2", "name": "Alley Cats", "folder": "/games/Alley Cats"}])
        self.library.tables_for.return_value = []
        self.confirmed = AsyncMock()
        self.asked = AsyncMock(return_value=confirm.Answer.CONFIRM)
        self.analysis = {"has_game": True, "names_game": "g-2", "files": ["Alley Cats v2.vpx"]}
        for patched in (patch("manager.kit.offload.run.io_bound", new=_now),
                        patch.object(uploads, "analyzed",
                                     new=AsyncMock(side_effect=lambda *a, **k: self.analysis)),
                        patch.object(uploads, "confirmed_import", new=self.confirmed),
                        patch.object(page.confirm, "ask", new=self.asked)):
            patched.start()
            self.addCleanup(patched.stop)

    async def _dropped(self) -> None:
        drop = uploads.Drop(where=Where(row_id="g-1"), upload_id="u-1", name="Alley Cats v2.vpx")
        await press(page._took_a_drop, self.library, {"view": "games"}, Mock(), drop)

    def _confirmed(self):  # type: ignore[no-untyped-def]
        awaited = self.confirmed.await_args
        assert awaited is not None
        return awaited

    async def test_it_asks_which_of_the_two_games(self) -> None:
        await self._dropped()

        awaited = self.asked.await_args
        assert awaited is not None
        question = awaited.args[0]
        self.assertEqual(question, t("manager.drop.row_or_named", name="Alley Cats v2.vpx",
                                     game="4 Queens", other="Alley Cats"))
        self.assertEqual(awaited.kwargs["confirm"],
                         t("manager.drop_sheet.add_to", game="Alley Cats"))

    async def test_the_game_its_name_points_at_is_the_one_enter_takes(self) -> None:
        await self._dropped()

        self.assertEqual(self._confirmed().kwargs["game_dir"], "/games/Alley Cats")

    async def test_the_other_button_keeps_it_on_the_row_it_landed_on(self) -> None:
        self.asked.return_value = confirm.Answer.SECOND

        await self._dropped()

        self.assertEqual(self._confirmed().kwargs["game_dir"], "/games/4 Queens")

    async def test_cancel_imports_nothing_and_lets_go_of_the_upload(self) -> None:
        self.asked.return_value = confirm.Answer.CANCEL

        await self._dropped()

        self.confirmed.assert_not_awaited()
        self.library.abort_upload.assert_called_once_with("u-1")

    async def test_a_table_that_names_the_row_it_landed_on_asks_nothing(self) -> None:
        self.analysis["names_game"] = "g-1"

        await self._dropped()

        self.asked.assert_not_awaited()
        self.assertEqual(self._confirmed().kwargs["game_dir"], "/games/4 Queens")


if __name__ == "__main__":
    unittest.main()
