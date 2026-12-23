"""Protects: (a) a table dropped on a game's row in a list is asked about, not guessed, so
it never lands in a game it was not meant for or makes a game nobody wanted.

Slow: boots a real instance and a real browser.
"""

from __future__ import annotations

import asyncio
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.support.browser_session import BrowserSession, chromium_path
from tests.support.library import game_info, write_game
from tests.support.live_instance import LiveInstance
from tests.support.manager_walk import ManagerWalk

GAME = "Alpha"
DROPPED = "Whirlwind (Williams 1990)"
API = ("(() => { const el = document.querySelector('.ag-root-wrapper')"
       ".closest('.nicegui-aggrid'); return getElement(Number(el.id.slice(1))).api; })()")
ROW = ("(() => { const c = document.querySelector('.ag-row[row-id=%s] .ag-cell[col-id=\"name\"]');"
       " if (!c) return null; const r = c.getBoundingClientRect();"
       " return [r.left + r.width / 2, r.top + r.height / 2]; })()")
ASK = ".manager-dialog"
BUTTONS = f"[...document.querySelectorAll('{ASK} .q-btn')]"
CARD = ".manager-import-card"


def _names(listing) -> list[str]:
    games = listing["games"] if isinstance(listing, dict) else listing
    return sorted(str(one.get("name") or one.get("folder") or "") for one in games)


class TableOnARowDrive(unittest.TestCase):
    seen: dict = {}

    @classmethod
    def setUpClass(cls) -> None:
        if not chromium_path():
            raise unittest.SkipTest("no Chromium on this machine")
        with TemporaryDirectory() as tmp:
            library = Path(tmp) / "library"
            library.mkdir()
            write_game(library, GAME, info=game_info(GAME, vps_id="", game_id="alpha"))
            table = Path(tmp) / f"{DROPPED}.vpx"
            table.write_bytes(b"not really a vpx")
            with LiveInstance(library) as instance:
                cls.seen = asyncio.run(cls._drive(instance, table))

    @classmethod
    async def _drive(cls, instance: LiveInstance, table: Path) -> dict:
        seen: dict = {}
        instance.wait_for_api()
        data = {"items": [], "files": [str(table)], "dragOperationsMask": 1}
        async with BrowserSession(chromium_path() or "") as browser:
            walk = ManagerWalk(browser, instance)
            await walk.visit("/manager?view=games")
            await browser.wait_for(API + ".getDisplayedRowCount() > 0")
            x, y = await browser.wait_for(ROW % json.dumps("alpha"))
            for kind in ("dragEnter", "dragOver", "drop"):
                await browser.send("Input.dispatchDragEvent",
                                   {"type": kind, "x": x, "y": y, "data": data})
                await asyncio.sleep(0.15)
            await browser.wait_for(f"!!document.querySelector('{ASK}')")
            seen["question"] = await browser.evaluate(
                f"document.querySelector('{ASK}').innerText")
            seen["buttons"] = await browser.evaluate(f"{BUTTONS}.map(b => b.innerText.trim())")
            await browser.evaluate(
                f"{BUTTONS}.find(b => b.innerText.toLowerCase().includes('new game')).click()")
            await browser.wait_for(f"!!document.querySelector('{CARD}')")
            await browser.wait_for(
                f"(b => !!b && !b.disabled && !b.classList.contains('disabled'))"
                f"([...document.querySelectorAll('{CARD} .q-btn')].pop())")
            await browser.evaluate(f"[...document.querySelectorAll('{CARD} .q-btn')].pop().click()")
            await browser.wait_for(f"!document.querySelector('{CARD}')")
            await browser.wait_for(f"{API}.getDisplayedRowCount() >= 0")
        seen["games"] = _names(instance.api("/api/v1/games"))
        return seen

    def test_the_question_names_the_table_and_the_game(self) -> None:
        self.assertIn(DROPPED, self.seen["question"])
        self.assertIn(GAME, self.seen["question"])

    def test_both_answers_are_offered(self) -> None:
        text = " ".join(self.seen["buttons"]).lower()
        self.assertIn("new game", text)
        self.assertIn(f"add to {GAME}".lower(), text)

    def test_new_game_makes_a_second_game_and_leaves_the_first_alone(self) -> None:
        self.assertEqual(len(self.seen["games"]), 2)
        self.assertIn(GAME, self.seen["games"])


if __name__ == "__main__":
    unittest.main()
