"""Protects: (a) two versions of a game went in as two games and the add failed with every choice
lost, and a picture named for another game was put on the new one.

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
HELD = "Flash Gordon (Bally 1981)"
GORGAR = "Gorgar (Williams 1979)"
SKATEBALL = "Skateball (Bally 1980)"
SOURCES = ".manager-sources-card"
CARD = ".manager-import-card"
HEADINGS = f"[...document.querySelectorAll('{CARD} .manager-game-head input')]"
BUTTONS = f"[...document.querySelectorAll('{CARD} .q-btn')]"
API = ("(() => { const el = document.querySelector('.ag-root-wrapper')"
       ".closest('.nicegui-aggrid'); return getElement(Number(el.id.slice(1))).api; })()")


class TwoVersionsAndAStrayPictureDrive(unittest.TestCase):
    seen: dict = {}

    @classmethod
    def setUpClass(cls) -> None:
        if not chromium_path():
            raise unittest.SkipTest("no Chromium on this machine")
        with TemporaryDirectory() as tmp:
            library = Path(tmp) / "library"
            library.mkdir()
            write_game(library, HAVE, info=game_info(HAVE, vps_id="", game_id="mm"))
            write_game(library, HELD, info=game_info(HELD, vps_id="", game_id="held"))
            versions = Path(tmp) / "versions"
            versions.mkdir()
            for name in ("Zonk v1", "Zonk v2", GORGAR):
                (versions / f"{name}.vpx").write_bytes(b"table " + name.encode())
            stray = Path(tmp) / "stray"
            stray.mkdir()
            (stray / f"{SKATEBALL}.vpx").write_bytes(b"table")
            (stray / f"{HELD}.png").write_bytes(_see_through_png())
            with LiveInstance(library) as instance:
                cls.seen = asyncio.run(cls._drive(instance, versions, stray))
                cls.seen["files"] = sorted(
                    one.relative_to(library).as_posix() for one in library.rglob("*")
                    if one.is_file() and not one.name.startswith((HAVE, HELD)))

    @staticmethod
    async def _open(browser: BrowserSession, drop: Path, count: int) -> None:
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
        await browser.wait_for(f"document.querySelectorAll('{ticks}').length === {count}")
        for nth in range(count):
            await browser.click(ticks, nth=nth)
        verb = f"[...document.querySelectorAll('{SOURCES} .q-btn')].pop()"
        await browser.wait_for(f"{verb}.innerText.includes('{count} Files')")
        await browser.evaluate(f"{verb}.click()")
        await browser.wait_for(f"!!document.querySelector('{CARD} .manager-import-row')")

    @classmethod
    async def _drive(cls, instance: LiveInstance, versions: Path, stray: Path) -> dict:
        seen: dict = {}
        instance.wait_for_api()
        async with BrowserSession(chromium_path() or "") as browser:
            walk = ManagerWalk(browser, instance)
            await walk.visit("/manager?view=games")
            await browser.wait_for(API + ".getDisplayedRowCount() > 0")

            await cls._open(browser, versions, 3)
            seen["heads"] = await browser.evaluate(f"{HEADINGS}.map(h => h.value)")
            seen["button"] = await browser.evaluate(f"{BUTTONS}.pop().innerText")
            gorgar = await browser.evaluate(
                f"{HEADINGS}.findIndex(h => h.value.includes('Gorgar'))")
            await browser.click(f"{CARD} .manager-game-head input", nth=gorgar)
            await browser.evaluate(
                f"{HEADINGS}[{gorgar}].select()")
            await browser.send("Input.insertText", {"text": "Zonk"})
            await browser.press("Tab", "Tab", 9)
            await browser.evaluate(f"{BUTTONS}.pop().click()")
            await browser.wait_for("document.body.innerText.includes('already there')")
            seen["open_after_failure"] = await browser.evaluate(
                f"!!document.querySelector('{CARD}')")
            seen["head_kept"] = await browser.evaluate(f"{HEADINGS}.map(h => h.value)")
            await browser.evaluate(f"{HEADINGS}[{gorgar}].select()")
            await browser.send("Input.insertText", {"text": GORGAR})
            await browser.press("Tab", "Tab", 9)
            await browser.wait_for(
                f"(b => !!b && !b.disabled && !b.classList.contains('disabled'))"
                f"({BUTTONS}.pop())")
            await browser.evaluate(f"{BUTTONS}.pop().click()")
            await browser.wait_for(f"!document.querySelector('{CARD}')")

            await walk.visit("/manager?view=games")
            await browser.wait_for(API + ".getDisplayedRowCount() > 0")
            await cls._open(browser, stray, 2)
            seen["stray"] = await browser.evaluate(f"document.querySelector('{CARD}').innerText")
            seen["stray_picked"] = await browser.evaluate(
                f"[...document.querySelectorAll('{CARD} .q-select')]"
                ".map(s => s.innerText.trim())")
        return seen

    def test_two_versions_are_one_game_with_one_name(self) -> None:
        self.assertEqual(sorted(self.seen["heads"]), sorted(["Zonk", GORGAR]))
        self.assertIn("Add 2 Games", self.seen["button"])

    def test_a_refused_add_keeps_the_window_and_the_names(self) -> None:
        self.assertTrue(self.seen["open_after_failure"])
        self.assertEqual(sorted(self.seen["head_kept"]), sorted(["Zonk", "Zonk"]))

    def test_the_games_are_added_once_the_name_is_changed(self) -> None:
        files = self.seen["files"]
        self.assertIn("Zonk/Zonk v1.vpx", files)
        self.assertIn("Zonk/Zonk v2.vpx", files)
        self.assertIn(f"{GORGAR}/{GORGAR}.vpx", files)

    def test_a_picture_named_for_another_game_is_asked_about_not_placed(self) -> None:
        self.assertIn(f"{HELD}.png", self.seen["stray"])
        self.assertTrue(self.seen["stray_picked"], self.seen["stray"])
        for shown in self.seen["stray_picked"]:
            self.assertNotIn("Wheel", shown)
            self.assertIn("Select File Type", shown)


def _see_through_png() -> bytes:
    import io

    from PIL import Image

    held = io.BytesIO()
    Image.new("RGBA", (300, 300)).save(held, "PNG")
    return held.getvalue()


if __name__ == "__main__":
    unittest.main()
