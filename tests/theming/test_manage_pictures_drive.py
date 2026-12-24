"""Protects: (a) a picture a player chose to keep stays kept through the viewer, a delete and
its undo, and a delete from the Pictures page removes only the pictures that were selected.

Driven as a person would: the Overview link to the pictures of the last play, a game's
Pictures section and its viewer, and Library > Pictures with a search, a selection and its
delete.

Slow: boots a real instance and a real browser.
"""

from __future__ import annotations

import asyncio
import json
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote

from PIL import Image

from common.games import pictures
from common.i18n import t
from tests.support.browser_session import BrowserSession, chromium_path
from tests.support.library import game_info, write_game
from tests.support.live_instance import LiveInstance
from tests.support.manager_walk import ManagerWalk

DAY = timedelta(days=1)
API = ("(() => { const el = document.querySelector('.ag-root-wrapper')"
       ".closest('.nicegui-aggrid'); return getElement(Number(el.id.slice(1))).api; })()")
SHOWN_IDS = ("(() => { const out = []; " + API + ".forEachNodeAfterFilterAndSort("
             "n => out.push(n.data.id)); return out; })()")
TILES = "document.querySelectorAll('.manager-mediatile').length"
LOCKS = ("[...document.querySelectorAll('.manager-mediatile-kept')]"
         ".filter(el => el.getClientRects().length > 0).length")
CHECKBOX = ".ag-row[row-id=%s] .ag-selection-checkbox input"
PAGE_TEXT = "document.body.innerText"


def tag(selector: str, text: str, name: str) -> str:
    """JavaScript that marks the first element of `selector` holding `text` as `name`, so
    a click can find it; true once it has."""
    return ("(() => { const el = [...document.querySelectorAll(" + json.dumps(selector)
            + ")].find(e => e.textContent.includes(" + json.dumps(text) + "));"
            f" if (!el) return false; el.setAttribute('data-drive', {json.dumps(name)});"
            " return true; })()")


class ManagePicturesDrive(unittest.TestCase):
    seen: dict = {}

    @classmethod
    def setUpClass(cls) -> None:
        binary = chromium_path()
        if not binary:
            raise unittest.SkipTest("no Chromium on this machine")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            now = datetime.now(UTC).replace(microsecond=0)
            played = int((now - 2 * DAY).timestamp())
            folders = {}
            for title in ("Alpha", "Bravo"):
                extra = {"User": {"LastRun": played}} if title == "Alpha" else {}
                folders[title.lower()] = write_game(
                    root, title, info=game_info(title, vps_id="", game_id=title.lower(),
                                                **extra))
            image = Image.new("RGB", (64, 48), (30, 120, 200))
            for when in (now - 3 * DAY, now - 2 * timedelta(hours=1), now):
                pictures.keep(image, folders["alpha"], table_id="", taken=when)
            pictures.keep(image, folders["bravo"], table_id="", taken=now - 5 * DAY)
            pictures.set_kept(folders["alpha"], pictures.listed(folders["alpha"])[1]["name"],
                              True)
            with LiveInstance(root) as instance:
                cls.seen = asyncio.run(cls._drive(instance, binary))

    @classmethod
    async def _drive(cls, instance: LiveInstance, binary: str) -> dict:
        seen: dict = {}
        instance.wait_for_api()

        def listed(game: str) -> list[dict]:
            return instance.api(f"/api/v1/games/{quote(game)}/pictures")["pictures"]

        def library() -> list[dict]:
            return instance.api("/api/v1/pictures")["pictures"]

        def kept(game: str) -> list[str]:
            return sorted(one["name"] for one in listed(game) if one["kept"])

        async with BrowserSession(binary) as browser:
            await browser.send("Emulation.setDeviceMetricsOverride",
                               {"width": 1600, "height": 1000, "deviceScaleFactor": 1,
                                "mobile": False})
            walk = ManagerWalk(browser, instance)

            async def press(selector: str, text: str, name: str) -> None:
                await browser.wait_for(tag(selector, text, name))
                await browser.click(f"[data-drive={name}]")

            async def said(text: str) -> bool:
                try:
                    await browser.wait_for(
                        "[...document.querySelectorAll('.q-notification')]"
                        f".some(n => n.innerText.includes({json.dumps(text)}))")
                except TimeoutError:
                    return False
                return True

            await walk.visit("/manager?view=overview")
            link = t("manager.front.pictures", count=2)
            await browser.wait_for(f"{PAGE_TEXT}.includes({json.dumps(link)})")
            seen["overview_href"] = await browser.evaluate(
                "(() => { const a = [...document.querySelectorAll('a')].find(a =>"
                f" a.innerText.includes({json.dumps(link)})); return a ? a.href : ''; }})()")

            await walk.visit("/manager?view=games&game=alpha&section=pictures")
            await browser.wait_for(f"{TILES} === 3")
            seen["tiles"] = await browser.evaluate(TILES)
            seen["locks"] = await browser.evaluate(LOCKS)

            await browser.click(".manager-mediatile-cap", nth=0)
            await browser.wait_for("!!document.getElementById('manager-viewer-keep')")
            seen["viewer_of"] = await browser.wait_for(
                "document.getElementById('manager-viewer-pages').textContent.trim()")
            await browser.click("#manager-viewer-keep")
            await browser.wait_for("document.getElementById('manager-viewer-keep')"
                                   ".getAttribute('aria-pressed') === 'true'")
            seen["kept_after_keep"] = kept("alpha")

            await browser.click("#manager-viewer-next")
            await browser.wait_for("document.getElementById('manager-viewer-keep')"
                                   ".getAttribute('aria-pressed') === 'true'")
            seen["second_of"] = await browser.evaluate(
                "document.getElementById('manager-viewer-pages').textContent.trim()")
            await press(".manager-viewer-bar .q-btn", "delete", "viewer-delete")
            await browser.wait_for("!document.getElementById('manager-viewer-keep')")
            seen["after_delete"] = [one["name"] for one in listed("alpha")]
            await press(".q-notification .q-btn", t("word.undo"), "undo")
            await browser.wait_for(f"{TILES} === 3")
            seen["after_undo"] = [one["name"] for one in listed("alpha")]
            seen["kept_after_undo"] = kept("alpha")

            await walk.visit("/manager?view=pictures")
            await browser.wait_for(f"{SHOWN_IDS}.length === 4")
            seen["library_rows"] = len(await browser.evaluate(SHOWN_IDS))
            off = t("manager.pictures.cleanup_off")
            seen["cleanup_link"] = await browser.evaluate(
                f"{PAGE_TEXT}.includes({json.dumps(off)})")
            await browser.evaluate(
                "(() => { const box = document.querySelector('input[placeholder="
                f"{json.dumps(t('manager.pictures.search'))}]'); box.value = 'Bravo';"
                " box.dispatchEvent(new Event('input', {bubbles: true})); })()")
            await browser.wait_for(f"{SHOWN_IDS}.length === 1")
            seen["searched"] = await browser.evaluate(SHOWN_IDS)
            await browser.evaluate(
                "(() => { const box = document.querySelector('input[placeholder="
                f"{json.dumps(t('manager.pictures.search'))}]'); box.value = '';"
                " box.dispatchEvent(new Event('input', {bubbles: true})); })()")
            await browser.wait_for(f"{SHOWN_IDS}.length === 4")

            unkept = [f"{one['game_id']}/{one['name']}" for one in library()
                      if not one["kept"]]
            seen["unkept_before"] = len(unkept)
            for one in unkept:
                await browser.click(CHECKBOX % json.dumps(one))
            await browser.wait_for(f"{API}.getSelectedNodes().length === {len(unkept)}")
            await press(".manager-grid-bar .q-btn:not(.manager-view-more)", "more_vert",
                        "selection")
            await press(".q-menu .manager-menu-item", t("word.delete"), "bulk-delete")
            question = t("manager.pictures.delete_question", count=len(unkept))
            seen["asked"] = await browser.wait_for(
                f"{PAGE_TEXT}.includes({json.dumps(question)})")
            await press(".q-dialog .q-btn", t("word.delete"), "confirm")
            await browser.wait_for(f"{SHOWN_IDS}.length === {4 - len(unkept)}")
            seen["library_after"] = sorted(f"{one['game_id']}/{one['name']}"
                                           for one in library())
            seen["kept_names"] = sorted(
                f"{one['game_id']}/{one['name']}" for one in library() if one["kept"])
        return seen

    def test_the_overview_links_to_the_pictures_of_the_last_play(self) -> None:
        self.assertIn("game=alpha", self.seen["overview_href"])
        self.assertIn("section=pictures", self.seen["overview_href"])

    def test_a_game_shows_each_picture_and_which_are_kept(self) -> None:
        self.assertEqual(self.seen["tiles"], 3)
        self.assertEqual(self.seen["locks"], 1)
        self.assertEqual(self.seen["viewer_of"], t("manager.mediaview.picture_of", page=1,
                                                   count=3))

    def test_keep_in_the_viewer_marks_only_that_picture(self) -> None:
        self.assertEqual(len(self.seen["kept_after_keep"]), 2)

    def test_a_deleted_kept_picture_comes_back_kept(self) -> None:
        self.assertEqual(self.seen["second_of"], t("manager.mediaview.picture_of", page=2,
                                                   count=3))
        self.assertEqual(len(self.seen["after_delete"]), 2)
        self.assertEqual(len(self.seen["after_undo"]), 3)
        self.assertEqual(len(self.seen["kept_after_undo"]), 2)

    def test_the_pictures_page_lists_every_game_and_narrows_to_one(self) -> None:
        self.assertEqual(self.seen["library_rows"], 4)
        self.assertEqual(len(self.seen["searched"]), 1)
        self.assertTrue(self.seen["searched"][0].startswith("bravo/"))
        self.assertTrue(self.seen["cleanup_link"])

    def test_deleting_the_selection_leaves_the_rest(self) -> None:
        self.assertTrue(self.seen["asked"])
        self.assertEqual(self.seen["unkept_before"], 2)
        self.assertEqual(self.seen["library_after"], self.seen["kept_names"])
        self.assertEqual(len(self.seen["library_after"]), 2)


if __name__ == "__main__":
    unittest.main()
