"""Protects: (d) several tables ticked in the Add dialog make several games, and the list
then shows only those, so a person can check what came in instead of hunting for it.

Slow: boots a real instance and a real browser.
"""

from __future__ import annotations

import asyncio
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.support import pictures
from tests.support.browser_session import BrowserSession, chromium_path
from tests.support.library import game_info, write_game
from tests.support.live_instance import LiveInstance
from tests.support.manager_walk import ManagerWalk

HAVE = "Medieval Madness"
WHIRLWIND = "Whirlwind (Williams 1990)"
ZONE = "Twilight Zone (Bally 1993)"
SOURCES = ".manager-sources-card"
CARD = ".manager-import-card"
BUTTONS = f"[...document.querySelectorAll('{CARD} .q-btn')]"
API = ("(() => { const el = document.querySelector('.ag-root-wrapper')"
       ".closest('.nicegui-aggrid'); return getElement(Number(el.id.slice(1))).api; })()")
NAMES = (f"(() => {{ const out = []; const api = {API};"
         " api.forEachNodeAfterFilter(n => out.push(n.data.name)); return out; })()")
ARTS = (f"(() => {{ const out = []; const api = {API};"
        " api.forEachNodeAfterFilter(n => out.push(n.data.art || '')); return out; })()")


class JustAddedDrive(unittest.TestCase):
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
            with LiveInstance(library) as instance:
                cls.seen = asyncio.run(cls._drive(instance, drop, library))

    @classmethod
    async def _drive(cls, instance: LiveInstance, drop: Path, library: Path) -> dict:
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
            seen["verb"] = await browser.evaluate(f"{verb}.innerText")
            await browser.evaluate(f"{verb}.click()")
            await browser.wait_for(f"!!document.querySelector('{CARD}')")
            await browser.wait_for(
                f"(b => !!b && !b.disabled && !b.classList.contains('disabled'))"
                f"({BUTTONS}.pop())")
            seen["headings"] = await browser.evaluate(
                f"[...document.querySelectorAll('{CARD} .manager-game-head')]"
                ".map(h => h.querySelector('input')?.value || "
                "h.querySelector('.manager-fact-heading')?.innerText).join('|')")
            await browser.evaluate(f"{BUTTONS}.pop().click()")
            await browser.wait_for(f"!document.querySelector('{CARD}')")
            await browser.wait_for(f"{NAMES}.length === 2")
            seen["rows"] = await browser.evaluate(f"{NAMES}.join('|')")
            seen["view"] = await browser.evaluate("document.body.innerText")
            seen["arts_before"] = await browser.evaluate(f"{ARTS}.join('|')")
            await cls._media_arrives(browser, instance, library)
            seen["rows_after"] = await browser.evaluate(f"{NAMES}.join('|')")
            seen["arts_after"] = await browser.evaluate(f"{ARTS}.join('|')")
            seen["headers"] = await browser.evaluate(
                "[...document.querySelectorAll('.ag-header-cell')].map(c => c.innerText).join('|')")
            seen["options"], seen["picked"] = await cls._view_options(browser)
        seen["tables"] = cls._tables_and_launch(instance)
        return seen

    @staticmethod
    async def _media_arrives(browser: BrowserSession, instance: LiveInstance,
                             library: Path) -> None:
        """A wheel lands in each new game's folder and a fill runs, as when the pictures a
        new game was waiting for are fetched. Waits for the grid to hold a picture address
        on both rows."""
        ids = []
        for folder in library.iterdir():
            if folder.name != HAVE and folder.is_dir():
                (folder / "medias").mkdir(exist_ok=True)
                (folder / "medias" / "wheel.png").write_bytes(pictures.png(40, 40))
        for game in instance.api("/api/v1/games")["games"]:
            if HAVE not in str(game.get("name") or ""):
                ids.append(game["id"])
        instance.post("/api/v1/library/media/fill", {"game_ids": ids, "kinds": ["wheel"]})
        await browser.wait_for(f"{ARTS}.filter(a => a).length === 2", timeout=60)

    @staticmethod
    async def _view_options(browser: BrowserSession) -> tuple[str, str]:
        """The View list after going to Tables and back to Games."""
        opened = "[...document.querySelectorAll('.q-menu .q-item')].map(i => i.innerText.trim())"
        for place in ("tables", "games"):
            await browser.click(f"a[href='/manager?view={place}']")
            await browser.wait_for("!!document.querySelector('.manager-view-picker')")
            await browser.wait_for(API + ".getDisplayedRowCount() > 0")
        await browser.click(".manager-view-picker .q-field__control")
        await browser.wait_for(f"{opened}.length > 1")
        picked = await browser.evaluate(
            "document.querySelector('.manager-view-picker').innerText")
        listed = await browser.evaluate(f"{opened}.join('|')")
        await browser.escape()
        return str(listed), str(picked)

    @staticmethod
    def _tables_and_launch(instance: LiveInstance) -> dict:
        """What the API says of each new game with no reload since: its table is listed, and
        a launch is refused for the launcher the instance does not have, not for a game
        that holds no table. Nothing is started."""
        import json
        import urllib.error
        listing = instance.api("/api/v1/games")
        games = listing["games"] if isinstance(listing, dict) else listing
        found: dict = {}
        for game in games:
            name = str(game.get("name") or game.get("folder") or "")
            if "Whirlwind" not in name and "Twilight" not in name:
                continue
            tables = instance.api(f"/api/v1/games/{game['id']}/tables")
            files = tables["tables"] if isinstance(tables, dict) else tables
            try:
                instance.post(f"/api/v1/games/{game['id']}/launch", {})
                refusal = ""
            except urllib.error.HTTPError as exc:
                refusal = json.dumps(json.loads(exc.read().decode("utf-8")))
                exc.close()
            found[name] = {"tables": len(files), "refusal": refusal}
        return found

    def test_a_new_game_is_playable_before_any_reload(self) -> None:
        found = self.seen["tables"]
        self.assertEqual(len(found), 2)
        for name, one in found.items():
            with self.subTest(game=name):
                self.assertEqual(one["tables"], 1)
                self.assertIn("has no program set", one["refusal"])

    def test_the_button_counts_the_ticked_files(self) -> None:
        self.assertIn("Next, 2 Files", self.seen["verb"])

    def test_the_list_shows_only_the_games_that_came_in(self) -> None:
        self.assertIn("Whirlwind", self.seen["rows"])
        self.assertIn("Twilight Zone", self.seen["rows"])
        self.assertNotIn(HAVE, self.seen["rows"])

    def test_the_sheet_gives_each_game_its_own_heading(self) -> None:
        self.assertIn(WHIRLWIND.lower(), self.seen["headings"].lower())
        self.assertIn(ZONE.lower(), self.seen["headings"].lower())

    def test_the_games_stay_in_the_view_when_their_media_arrives(self) -> None:
        self.assertEqual(self.seen["rows_after"], self.seen["rows"])

    def test_each_row_gets_its_wheel_without_a_reload(self) -> None:
        self.assertEqual(self.seen["arts_before"], "|")
        self.assertEqual(2, len([one for one in self.seen["arts_after"].split("|") if one]))

    def test_the_view_is_named_and_draws_no_column_of_its_own(self) -> None:
        self.assertIn("Just Added", self.seen["view"])
        self.assertNotIn("Just Added", self.seen["headers"])


    def test_the_view_stays_in_the_list_until_the_next_add(self) -> None:
        self.assertIn("Just Added", self.seen["options"].split("|"))

    def test_going_elsewhere_and_back_opens_the_games_as_they_were(self) -> None:
        self.assertNotIn("Just Added", self.seen["picked"])


if __name__ == "__main__":
    unittest.main()
