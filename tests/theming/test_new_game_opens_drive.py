"""Protects: (d) a table added from the Add menu opens its game, and a tag made in the
editor opens its panel, so adding something never leaves a person hunting for it.

Slow: boots a real instance and a real browser.
"""

from __future__ import annotations

import asyncio
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.support.browser_session import BrowserSession, chromium_path
from tests.support.library import game_info, write_game
from tests.support.live_instance import LiveInstance
from tests.support.manager_walk import ManagerWalk

GAME = "Medieval Madness"
ADDED = "Brand New Table"
SECOND = "Second New Table"
SOURCES = ".manager-sources-card"
CARD = ".manager-import-card"
BUTTONS = f"[...document.querySelectorAll('{CARD} .q-btn')]"
API = ("(() => { const el = document.querySelector('.ag-root-wrapper')"
       ".closest('.nicegui-aggrid'); return getElement(Number(el.id.slice(1))).api; })()")


class NewGameOpensDrive(unittest.TestCase):
    seen: dict = {}

    @classmethod
    def setUpClass(cls) -> None:
        if not chromium_path():
            raise unittest.SkipTest("no Chromium on this machine")
        with TemporaryDirectory() as tmp:
            library = Path(tmp) / "library"
            library.mkdir()
            write_game(library, GAME, info=game_info(GAME, vps_id="", game_id="mm"))
            added = Path(tmp) / f"{ADDED}.vpx"
            added.write_bytes(b"not really a vpx")
            with LiveInstance(library) as instance:
                cls.seen = asyncio.run(cls._drive(instance, added))

    @classmethod
    async def _drive(cls, instance: LiveInstance, added: Path) -> dict:
        seen: dict = {}
        instance.wait_for_api()
        async with BrowserSession(chromium_path() or "") as browser:
            walk = ManagerWalk(browser, instance)
            await walk.visit("/manager?view=games")
            await browser.wait_for(API + ".getDisplayedRowCount() > 0")
            await cls._add(browser, added)
            seen["panel"] = await browser.evaluate("document.body.innerText")
            seen["focused"] = await browser.evaluate(
                "[...document.querySelectorAll('.ag-row.manager-row-focus')]"
                ".map(r => r.innerText).join('|')")

            second = added.with_name(f"{SECOND}.vpx")
            second.write_bytes(b"not really a vpx either")
            await walk.visit("/manager?view=tables")
            await browser.wait_for(API + ".getDisplayedRowCount() > 0")
            await cls._add(browser, second)
            seen["tables_panel"] = await browser.evaluate("document.body.innerText")
            seen["tables_focused"] = await browser.evaluate(
                "[...document.querySelectorAll('.ag-row.manager-row-focus')]"
                ".map(r => r.innerText).join('|')")

            instance.post("/api/v1/library/tags/classic", {"description": "", "color": ""},
                          method="PUT")
            await walk.visit("/manager?view=tags")
            await browser.wait_for(API + ".getDisplayedRowCount() > 0")
            await browser.evaluate(
                "[...document.querySelectorAll('.manager-page-bar .q-btn')]"
                ".find(b => b.innerText.trim().startsWith('add')).click()")
            await browser.wait_for("!!document.querySelector('.q-dialog input')")
            await browser.click(".q-dialog input")
            await browser.send("Input.insertText", {"text": "Zebra"})
            await browser.evaluate(
                "[...document.querySelectorAll('.q-dialog .q-btn')]"
                ".filter(b => b.innerText.trim().endsWith('Add')).pop().click()")
            await browser.wait_for("!document.querySelector('.q-dialog')")
            await browser.wait_for(
                "[...document.querySelectorAll('.ag-row.manager-row-focus')]"
                ".some(r => r.innerText.includes('Zebra')) && "
                "document.body.innerText.includes('Games (0)')")
            seen["tag_panel"] = await browser.evaluate("document.body.innerText")
            seen["tag_focused"] = await browser.evaluate(
                "[...document.querySelectorAll('.ag-row.manager-row-focus')]"
                ".map(r => r.innerText).join('|')")
        return seen

    @staticmethod
    async def _add(browser: BrowserSession, added: Path) -> None:
        name = added.stem
        await browser.evaluate(
            "(() => { const click = HTMLInputElement.prototype.click;"
            " HTMLInputElement.prototype.click = function () {"
            " if (this.type === 'file') { window.__asked = this; return; }"
            " return click.call(this); }; })()")
        await browser.evaluate(
            "[...document.querySelectorAll('.manager-page-bar .q-btn')]"
            ".find(b => b.innerText.trim().startsWith('add')).click()")
        await browser.wait_for("!!document.querySelector('.q-menu .q-item')")
        await browser.evaluate("document.querySelector('.q-menu .q-item').click()")
        await browser.wait_for(f"!!document.querySelector('{SOURCES} .manager-split .q-btn')")
        await browser.evaluate(f"document.querySelector('{SOURCES} .manager-split .q-btn')"
                               ".click()")
        await browser.wait_for("!!window.__asked")
        document = await browser.send("Runtime.evaluate", {"expression": "window.__asked"})
        await browser.send("DOM.setFileInputFiles", {
            "objectId": document["result"]["objectId"], "files": [str(added)]})
        verb = f"[...document.querySelectorAll('{SOURCES} .q-btn')].pop()"
        await browser.wait_for(
            f"(b => !!b && !b.disabled && !b.classList.contains('disabled'))({verb})")
        await browser.evaluate(f"{verb}.click()")
        await browser.wait_for(f"!!document.querySelector('{CARD}')")
        await browser.wait_for(
            f"(b => !!b && !b.disabled && !b.classList.contains('disabled'))"
            f"({BUTTONS}.pop())")
        await browser.evaluate(f"{BUTTONS}.pop().click()")
        await browser.wait_for(f"!document.querySelector('{CARD}')")
        await browser.wait_for(
            "[...document.querySelectorAll('.ag-row.manager-row-focus')]"
            f".some(r => r.innerText.includes('{name}')) && "
            "document.body.innerText.includes('YOURS')")

    def test_the_new_game_is_the_one_open_and_yours_comes_second(self) -> None:
        text = self.seen["panel"]
        self.assertIn(ADDED, self.seen["focused"])
        self.assertLess(text.index("GAME ON VPS"), text.index("YOURS"))
        self.assertLess(text.index("YOURS"), text.index("DETAILS"))

    def test_on_the_tables_page_the_new_table_is_the_one_open(self) -> None:
        self.assertIn(SECOND, self.seen["tables_focused"])
        self.assertIn(SECOND, self.seen["tables_panel"])

    def test_the_new_tag_is_the_one_open(self) -> None:
        text = self.seen["tag_panel"]
        self.assertIn("Games (0)", text)
        self.assertIn("Zebra", self.seen["tag_focused"])


if __name__ == "__main__":
    unittest.main()
