"""Protects: (b) a link to a job, from the toast, the Overview or a shared address, lands on
that job's panel on the Jobs page, and a reload stays there.

Slow: boots a real instance and a real browser. A save with one game that is there and one
that is not makes a job with a Done item and a Failed one; its row is picked, the panel read,
and the address loaded again.
"""

from __future__ import annotations

import asyncio
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from common.i18n import t
from tests.support.browser_session import BrowserSession, chromium_path
from tests.support.library import game_info, write_game
from tests.support.live_instance import LiveInstance
from tests.support.manager_walk import ManagerWalk

# A cell, not the row: the row's middle is past the right edge of the list.
CELL = ".ag-center-cols-container .ag-row[row-index=\"0\"] .ag-cell"
ROWS = "document.querySelectorAll('.ag-center-cols-container .ag-row').length > 0"
PANEL = ("(() => { const area = [...document.querySelectorAll('.manager-section-work')]"
         ".find(el => el.getClientRects().length > 0); return area ? area.innerText : ''; })()")
TITLE = "document.querySelector('.manager-workbench-title')?.innerText || ''"


class JobsPanelDrive(unittest.TestCase):
    seen: dict = {}

    @classmethod
    def setUpClass(cls) -> None:
        if not chromium_path():
            raise unittest.SkipTest("no Chromium on this machine")
        binary = chromium_path() or ""
        with TemporaryDirectory() as tmp:
            write_game(Path(tmp), "Alpha", info=game_info("Alpha", vps_id="", game_id="alpha"))
            with LiveInstance(Path(tmp)) as instance:
                cls.seen = asyncio.run(cls._drive(instance, binary))

    @classmethod
    async def _drive(cls, instance: LiveInstance, binary: str) -> dict:
        seen: dict = {}
        instance.wait_for_api()
        instance.post("/api/v1/library/marks",
                      {"edits": [{"game_id": "alpha", "rating": 4},
                                 {"game_id": "missing", "rating": 3}]}, method="PUT")
        async with BrowserSession(binary) as browser:
            await browser.send("Emulation.setDeviceMetricsOverride",
                               {"width": 1600, "height": 1000, "deviceScaleFactor": 1,
                                "mobile": False})
            walk = ManagerWalk(browser, instance)
            await walk.visit("/manager?view=jobs")
            await browser.wait_for(ROWS)
            await browser.click(CELL)
            await browser.wait_for("location.search.includes('job=')")
            await browser.wait_for(f"({PANEL}).includes('Alpha')")
            seen["address"] = await browser.evaluate("location.search")
            seen["title"] = await browser.evaluate(TITLE)
            seen["panel"] = await browser.evaluate(PANEL)

            await walk.visit("/manager" + seen["address"])
            await browser.wait_for(f"({PANEL}).includes('Alpha')")
            seen["reloaded address"] = await browser.evaluate("location.search")
            seen["reloaded title"] = await browser.evaluate(TITLE)
        return seen

    def test_picking_a_job_puts_it_in_the_address(self) -> None:
        self.assertIn("view=jobs", self.seen["address"])
        self.assertIn("job=", self.seen["address"])

    def test_the_panel_names_the_job_its_target_and_how_it_went(self) -> None:
        self.assertIn(t("manager.jobs.outcome.with_errors"), self.seen["panel"])
        self.assertIn(t("manager.job.title", job=t("manager.jobs.kind.marks"),
                        target=t("manager.jobs.target.type.game", count=2)),
                      self.seen["title"])

    def test_the_panel_lists_the_game_that_failed_and_the_one_that_did_not(self) -> None:
        self.assertIn("missing", self.seen["panel"])
        self.assertIn("Alpha", self.seen["panel"])

    def test_a_reload_lands_on_the_same_job(self) -> None:
        self.assertEqual(self.seen["address"], self.seen["reloaded address"])
        self.assertEqual(self.seen["title"], self.seen["reloaded title"])


if __name__ == "__main__":
    unittest.main()
