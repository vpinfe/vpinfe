"""Protects: (a) a drop of several games where some are already in the library adds the new ones
and puts each picture with the game it is named for.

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
HELD = ("Flash Gordon (Bally 1981)", "Eight Ball (Bally 1977)")
NEW = ("Gorgar (Williams 1979)", "Taxi (Williams 1988)")
SAME = b"not really a vpx"
SOURCES = ".manager-sources-card"
CARD = ".manager-import-card"
BUTTONS = f"[...document.querySelectorAll('{CARD} .q-btn')]"
API = ("(() => { const el = document.querySelector('.ag-root-wrapper')"
       ".closest('.nicegui-aggrid'); return getElement(Number(el.id.slice(1))).api; })()")


class SeveralFilesOneHeldDrive(unittest.TestCase):
    seen: dict = {}

    @classmethod
    def setUpClass(cls) -> None:
        if not chromium_path():
            raise unittest.SkipTest("no Chromium on this machine")
        with TemporaryDirectory() as tmp:
            library = Path(tmp) / "library"
            library.mkdir()
            write_game(library, HAVE, info=game_info(HAVE, vps_id="", game_id="mm"))
            for number, name in enumerate(HELD):
                write_game(library, name, info=game_info(name, vps_id="", game_id=f"held{number}"))
            drop = Path(tmp) / "incoming"
            drop.mkdir()
            for name in HELD:
                (drop / f"{name}.vpx").write_bytes(SAME)
            for name in NEW:
                (drop / f"{name}.vpx").write_bytes(b"table " + name.encode())
                (drop / f"{name}.png").write_bytes(_png())
            with LiveInstance(library) as instance:
                cls.seen = asyncio.run(cls._drive(instance, drop))
                cls.seen["files"] = sorted(
                    one.relative_to(library).as_posix() for one in library.rglob("*")
                    if one.is_file() and not one.name.startswith((HAVE, *HELD)))

    @classmethod
    async def _drive(cls, instance: LiveInstance, drop: Path) -> dict:
        seen: dict = {}
        instance.wait_for_api()
        async with BrowserSession(chromium_path() or "") as browser:
            walk = ManagerWalk(browser, instance)
            await walk.visit("/manager?view=games")
            await browser.wait_for(API + ".getDisplayedRowCount() > 0")
            await browser.evaluate(
                "[...document.querySelectorAll('.manager-grid-bar .q-btn')]"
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
            await browser.wait_for(f"document.querySelectorAll('{ticks}').length === 6")
            for nth in range(6):
                await browser.click(ticks, nth=nth)
            verb = f"[...document.querySelectorAll('{SOURCES} .q-btn')].pop()"
            await browser.wait_for(f"{verb}.innerText.includes('6 Files')")
            await browser.evaluate(f"{verb}.click()")
            await browser.wait_for(f"!!document.querySelector('{CARD} .q-select')")
            seen["card"] = await browser.evaluate(
                f"document.querySelector('{CARD}').innerText")
            await browser.evaluate(
                f"{BUTTONS}.find(b => b.innerText.includes('Back')).click()")
            await browser.wait_for(f"!document.querySelector('{CARD}')"
                                   f" && document.querySelectorAll('{ticks}').length === 6")
            await browser.wait_for(f"{verb}.innerText.includes('6 Files')")
            seen["ticked_again"] = await browser.evaluate(
                f"document.querySelectorAll('{ticks}[aria-checked=\"true\"]').length")
            await browser.evaluate(f"{verb}.click()")
            await browser.wait_for(f"!!document.querySelector('{CARD} .q-select')")
            seen["selects"] = await browser.evaluate(
                f"document.querySelectorAll('{CARD} .q-select').length")
            for _ in range(2):
                await cls._choose_kind(browser)
                await browser.wait_for("!document.querySelector('.q-menu .q-item')")
            await browser.wait_for(
                f"(b => !!b && !b.disabled && !b.classList.contains('disabled'))"
                f"({BUTTONS}.pop())")
            seen["ready"] = await browser.evaluate(f"{BUTTONS}.pop().innerText")
            await browser.evaluate(f"{BUTTONS}.pop().click()")
            await browser.wait_for(f"!document.querySelector('{CARD}')")
        return seen

    @staticmethod
    async def _choose_kind(browser: BrowserSession) -> None:
        asking = (f"[...document.querySelectorAll('{CARD} .q-select')]"
                  ".findIndex(s => s.innerText.includes('Select File Type')"
                  " && !s.innerText.includes('Wheel'))")
        nth = await browser.evaluate(asking)
        await browser.click(f"{CARD} .q-select", nth=nth)
        await browser.wait_for("!!document.querySelector('.q-menu .q-item')")
        await browser.evaluate(
            "[...document.querySelectorAll('.q-menu .q-item')]"
            ".find(i => i.innerText.trim() === 'Wheel').click()")

    def test_the_window_opens_for_both_new_games_and_names_the_held_ones(self) -> None:
        card = self.seen["card"]
        for name in NEW:
            self.assertIn(f"{name}.vpx", card)
        for name in HELD:
            self.assertIn(f"{name}.vpx is already in the library", card)

    def test_back_from_the_window_finds_the_files_still_ticked(self) -> None:
        self.assertEqual(self.seen["ticked_again"], 6)

    def test_each_picture_starts_on_the_game_it_is_named_for(self) -> None:
        self.assertEqual(self.seen["selects"], 4)

    def test_the_button_counts_the_games_it_adds(self) -> None:
        self.assertIn("Add 2 Games", self.seen["ready"])

    def test_each_new_game_holds_its_table_and_its_own_picture(self) -> None:
        files = self.seen["files"]
        for name in NEW:
            self.assertIn(f"{name}/{name}.vpx", files)
            pictures = [one for one in files if one.startswith(f"{name}/medias/")]
            self.assertEqual(len(pictures), 1, files)

    def test_nothing_is_put_in_a_game_the_library_already_holds(self) -> None:
        for name in HELD:
            self.assertEqual([one for one in self.seen["files"] if one.startswith(f"{name}/")],
                             [])


def _png() -> bytes:
    import base64
    return base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


if __name__ == "__main__":
    unittest.main()
