"""Protects: (a) a newer table dropped for each of two games replaces the table of the game
it was asked for and is kept beside the other's, not both treated alike.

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

WHIRLWIND = "Whirlwind (Williams 1990)"
ZONE = "Twilight Zone (Bally 1993)"
SOURCES = ".manager-sources-card"
CARD = ".manager-import-card"
BUTTONS = f"[...document.querySelectorAll('{CARD} .q-btn')]"
TOGGLES = f"[...document.querySelectorAll('{CARD} .manager-segmented .q-btn')]"
API = ("(() => { const el = document.querySelector('.ag-root-wrapper')"
       ".closest('.nicegui-aggrid'); return getElement(Number(el.id.slice(1))).api; })()")


class EachGameInADropSwapDrive(unittest.TestCase):
    seen: dict = {}

    @classmethod
    def setUpClass(cls) -> None:
        if not chromium_path():
            raise unittest.SkipTest("no Chromium on this machine")
        with TemporaryDirectory() as tmp:
            library = Path(tmp) / "library"
            library.mkdir()
            for number, name in enumerate((WHIRLWIND, ZONE)):
                write_game(library, name, info=game_info(
                    name, vps_id="", game_id=f"game{number}",
                    tables={"t1": {"id": "t1", "filename": f"{name}.vpx"}}))
            drop = Path(tmp) / "incoming"
            drop.mkdir()
            for name in (WHIRLWIND, ZONE):
                (drop / f"{name} v2.vpx").write_bytes(b"a newer table")
            with LiveInstance(library) as instance:
                cls.seen = asyncio.run(cls._drive(instance, drop))
                cls.seen["tables"] = {
                    name: sorted(one.name for one in (library / name).glob("*.vpx"))
                    for name in (WHIRLWIND, ZONE)}

    @classmethod
    async def _drive(cls, instance: LiveInstance, drop: Path) -> dict:
        seen: dict = {}
        instance.wait_for_api()
        async with BrowserSession(chromium_path() or "") as browser:
            walk = ManagerWalk(browser, instance)
            await walk.visit("/manager?view=games")
            await browser.wait_for(API + ".getDisplayedRowCount() > 0")
            await browser.evaluate(
                "[...document.querySelectorAll('.manager-page-bar .q-btn')]"
                ".find(b => b.innerText.trim().startsWith('add')).click()")
            await browser.wait_for("!!document.querySelector('.q-menu .q-item')")
            await browser.evaluate("document.querySelector('.q-menu .q-item').click()")
            where = f"{SOURCES} input.manager-path-input"
            await browser.wait_for(f"!!document.querySelector('{where}')")
            await browser.click(where)
            await browser.evaluate(f"document.querySelector({json.dumps(where)}).select()")
            await browser.send("Input.insertText", {"text": str(drop)})
            await browser.press("Enter", "Enter", 13)
            ticks = f"{SOURCES} .manager-source-list .q-checkbox"
            await browser.wait_for(f"document.querySelectorAll('{ticks}').length === 2")
            for nth in (0, 1):
                await browser.click(ticks, nth=nth)
            verb = f"[...document.querySelectorAll('{SOURCES} .q-btn')].pop()"
            await browser.wait_for(f"{verb}.innerText.includes('2 Files')")
            await browser.evaluate(f"{verb}.click()")
            await browser.wait_for(
                f"document.querySelectorAll('{CARD} .manager-segmented').length === 2")
            seen["cards"] = await browser.evaluate(
                f"document.querySelectorAll('{CARD} .manager-segmented').length")
            seen["first"] = await browser.evaluate(
                f"{TOGGLES}.map(b => b.innerText.trim()).join('|')")
            await browser.evaluate(
                f"{TOGGLES}.filter(b => b.innerText.trim().startsWith('Replace')).pop().click()")
            await browser.wait_for(
                f"document.querySelector('{CARD}').innerText.includes('Backups')")
            await browser.wait_for(f"!{BUTTONS}.pop().disabled")
            await browser.evaluate(f"{BUTTONS}.pop().click()")
            await browser.wait_for(f"!document.querySelector('{CARD}')")
        return seen

    def test_each_game_is_asked_in_its_own_card(self) -> None:
        self.assertEqual(self.seen["cards"], 2)

    def test_the_game_replaced_has_one_table_and_the_other_two(self) -> None:
        counts = sorted(len(files) for files in self.seen["tables"].values())
        self.assertEqual(counts, [1, 2], self.seen["tables"])


if __name__ == "__main__":
    unittest.main()
