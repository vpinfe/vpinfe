"""Protects: (c) a pairing that works closes the code dialog and says so, though the pair
call answers nothing."""

from __future__ import annotations

import asyncio
import unittest
from unittest.mock import ANY, Mock, patch

from nicegui import core, ui

from common.i18n import t
from manager.devices import pairing
from manager.kit import dialog as frame
from tests.support.clicks import press, said

# Made at import, outside any task, where NiceGUI still hands out the script's own page.
_PAGE = ui.element()


async def _opened(known: set[int]) -> frame.Dialog:
    for _ in range(200):
        for one in list(_PAGE.client.elements.values()):
            if isinstance(one, frame.Dialog) and one.id not in known:
                return one
        await asyncio.sleep(0.01)
    raise AssertionError("the pairing dialog never opened")


class TypingTheCode(unittest.TestCase):
    def test_a_code_the_other_install_takes_closes_the_dialog_as_paired(self) -> None:
        client = Mock(pair_ask=Mock(return_value="request-1"), pair=Mock(return_value=None))

        async def run() -> bool:
            core.loop = asyncio.get_running_loop()
            known = {one.id for one in _PAGE.client.elements.values()}
            waiting = asyncio.create_task(press(pairing.pair, client, "Cab"))
            box = await _opened(known)
            inside = list(box.descendants())
            next(one for one in inside if isinstance(one, ui.input)).value = "123456"
            go = next(one for one in inside if isinstance(one, ui.button)
                      and one.text == t("manager.pairing.pair"))
            said(go, "click")
            return await asyncio.wait_for(waiting, timeout=5)

        was = core.loop
        try:
            with patch.object(ui, "run_javascript"), \
                    patch.object(pairing, "display_name", return_value="Here"):
                paired = asyncio.run(run())
        finally:
            core.loop = was

        self.assertTrue(paired)
        client.pair.assert_called_once_with("request-1", "123456", ANY)


if __name__ == "__main__":
    unittest.main()
