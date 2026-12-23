"""Protects: (a) Update All asks before it replaces files a source says all changed at once,
and a no leaves every file as it was."""

from __future__ import annotations

import unittest
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from manager.kit.api import ApiError
from manager.library import discovery_update

UNUSUAL = {"unusual": {"vpinmediadb": {"changed": 300, "of": 400}}, "count": 300}


class AskFirst(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.calls: list[bool] = []
        self.library = MagicMock()
        self.answer = True

        async def finished(state: dict[str, Any], start: Any) -> dict[str, Any]:
            start()
            if not self.calls[-1] and self.refuse:
                raise ApiError("blocked", UNUSUAL)
            return {"updated": 3}

        self.refuse = True
        def started(game: Any, confirmed: Any) -> dict[str, str]:
            self.calls.append(confirmed)
            return {"id": "j"}

        self.library.update_media.side_effect = started
        self.enterContext(patch.object(discovery_update, "_finished", new=finished))
        self.ask = self.enterContext(patch.object(
            discovery_update.confirm, "ask",
            new=AsyncMock(side_effect=lambda *a, **k: self.answer)))

    async def test_an_unusual_batch_is_asked_about_and_taken_on_a_yes(self) -> None:
        result = await discovery_update._take_all(self.library, {}, 300)

        self.assertEqual({"updated": 3}, result)
        self.assertEqual([False, True], self.calls)
        self.assertIn("300", self.ask.call_args.args[0])

    async def test_a_no_takes_nothing(self) -> None:
        self.answer = False

        self.assertIsNone(await discovery_update._take_all(self.library, {}, 300))
        self.assertEqual([False], self.calls)

    async def test_a_usual_batch_is_not_asked_about(self) -> None:
        self.refuse = False

        await discovery_update._take_all(self.library, {}, 5)

        self.assertEqual([False], self.calls)
        self.ask.assert_not_called()


class TheLine(unittest.TestCase):
    def test_the_source_name_is_set_in_bold_and_escaped(self) -> None:
        self.assertEqual("Wheel images, from <strong>A &amp; B</strong>",
                         discovery_update.bold(f"Wheel images, from {discovery_update.NAME_MARK}",
                                               "A & B"))
