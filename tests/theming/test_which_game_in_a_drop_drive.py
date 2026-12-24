"""Protects: (a) a picture dropped with several tables goes to the game its sender names and
is not put in the first one, and the import waits until each such file has a game.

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

HAVE = "Medieval Madness"
WHIRLWIND = "Whirlwind (Williams 1990)"
ZONE = "Twilight Zone (Bally 1993)"
PICTURE = "IMG_2041.png"
SOURCES = ".manager-sources-card"
CARD = ".manager-import-card"
BUTTONS = f"[...document.querySelectorAll('{CARD} .q-btn')]"
API = ("(() => { const el = document.querySelector('.ag-root-wrapper')"
       ".closest('.nicegui-aggrid'); return getElement(Number(el.id.slice(1))).api; })()")


class WhichGameInADropDrive(unittest.TestCase):
    seen: dict = {}

    @classmethod
    def setUpClass(cls) -> None:
        if not chromium_path():
            raise unittest.SkipTest("no Chromium on this machine")
        with TemporaryDirectory() as tmp:
            library = Path(tmp) / "library"
            library.mkdir()
            write_game(library, HAVE, info=game_info(HAVE, vps_id="", game_id="mm"))
            drop = Path(tmp) / "incoming"
            drop.mkdir()
            for name in (WHIRLWIND, ZONE):
                (drop / f"{name}.vpx").write_bytes(b"table")
            (drop / PICTURE).write_bytes(_png())
            with LiveInstance(library) as instance:
                cls.seen = asyncio.run(cls._drive(instance, drop))
                cls.seen["where"] = sorted(
                    one.relative_to(library).as_posix() for one in library.rglob("*")
                    if one.is_file() and not one.name.startswith(HAVE)
                    and one.suffix in (".png", ".webp", ".jpg"))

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
            await browser.wait_for(f"document.querySelectorAll('{ticks}').length === 3")
            for nth in (0, 1, 2):
                await browser.click(ticks, nth=nth)
            verb = f"[...document.querySelectorAll('{SOURCES} .q-btn')].pop()"
            await browser.wait_for(f"{verb}.innerText.includes('3 Files')")
            await browser.evaluate(f"{verb}.click()")
            await browser.wait_for(f"!!document.querySelector('{CARD} .q-select')")
            seen["headings"] = await browser.evaluate(
                f"[...document.querySelectorAll('{CARD} .manager-fact-heading')]"
                ".map(h => h.innerText).join('|')")
            seen["waiting"] = await browser.evaluate(f"{BUTTONS}.pop().innerText")
            await cls._choose(browser, 0, WHIRLWIND)
            await browser.wait_for(f"document.querySelectorAll('{CARD} .q-select').length === 2")
            await cls._choose(browser, 1, "Wheel")
            await browser.wait_for(
                f"(b => !!b && !b.disabled && !b.classList.contains('disabled'))"
                f"({BUTTONS}.pop())")
            seen["ready"] = await browser.evaluate(f"{BUTTONS}.pop().innerText")
            await browser.evaluate(f"{BUTTONS}.pop().click()")
            await browser.wait_for(f"!document.querySelector('{CARD}')")
        return seen

    @staticmethod
    async def _choose(browser: BrowserSession, nth: int, text: str) -> None:
        await browser.click(f"{CARD} .q-select", nth=nth)
        await browser.wait_for("!!document.querySelector('.q-menu .q-item')")
        await browser.evaluate(
            "[...document.querySelectorAll('.q-menu .q-item')]"
            f".find(i => i.innerText.trim() === {json.dumps(text)}).click()")

    def test_the_picture_is_asked_which_game_it_is_for(self) -> None:
        self.assertIn("which game?", self.seen["headings"].lower())

    def test_the_button_says_which_file_is_waiting_for_a_game(self) -> None:
        self.assertIn(f"Choose a Game for “{PICTURE}”", self.seen["waiting"])

    def test_the_button_counts_the_games_once_it_is_answered(self) -> None:
        self.assertIn("Add 2 Games", self.seen["ready"])

    def test_the_picture_lands_in_the_game_it_was_given_to(self) -> None:
        files = self.seen["where"]
        self.assertTrue(files, files)
        for one in files:
            self.assertTrue(one.startswith(WHIRLWIND), one)


def _png() -> bytes:
    import base64
    return base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


if __name__ == "__main__":
    unittest.main()
