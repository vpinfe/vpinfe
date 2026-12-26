"""Protects: (c) clearing the search must drop the filter, and arriving lines must not throw
away a selection.

Slow: boots a real instance and a real browser, and writes lines into the instance's own
log while the page is open.
"""

from __future__ import annotations

import asyncio
import glob
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.support.browser_session import BrowserSession, chromium_path
from tests.support.library import game_info, write_game
from tests.support.live_instance import LiveInstance
from tests.support.manager_walk import DRAWN

PAGE = "/manager?view=logs"
ENTRIES = "document.querySelectorAll('.manager-log-entry').length"
SEARCH = "document.querySelector('.manager-log-search input')"
CLEAR = ".manager-log-search button"
COUNT = "document.querySelector('.manager-log-count').textContent.trim()"
FIRST_MESSAGE = "document.querySelector('.manager-log-entry .manager-log-m')"
SELECTED = "String(window.getSelection())"
SELECT_FIRST = f"""(() => {{
  const range = document.createRange();
  range.selectNodeContents({FIRST_MESSAGE});
  const picked = window.getSelection();
  picked.removeAllRanges();
  picked.addRange(range);
  return String(picked);
}})()"""
WAIT_S = 10.0


def _line(clock: str, text: str) -> str:
    return f"2026-12-26 {clock} INFO [vpinfe.test.drive] {text}\n"


class LogsPageDrive(unittest.TestCase):
    seen: dict = {}

    @classmethod
    def setUpClass(cls) -> None:
        chrome = chromium_path()
        if not chrome:
            raise unittest.SkipTest("no Chromium on this machine")
        with TemporaryDirectory() as tmp:
            write_game(Path(tmp), "Alpha", info=game_info("Alpha", vps_id="", game_id="alpha"))
            with LiveInstance(Path(tmp)) as instance:
                cls.seen = asyncio.run(cls._drive(instance, chrome))

    @classmethod
    async def _drive(cls, instance: LiveInstance, chrome: str) -> dict:
        instance.wait_for_api()
        log = Path(glob.glob(str(instance.config_dir / "**" / "vpinfe.log"),
                             recursive=True)[0])
        with open(log, "a", encoding="utf-8") as handle:
            handle.write(_line("09:00:00", "first needle line"))
            handle.write(_line("09:00:01", "second needle line"))
        seen: dict = {}
        async with BrowserSession(chrome) as page:
            await page.navigate(instance.manager_url(PAGE))
            await page.wait_for(DRAWN)
            await page.wait_for(f"{ENTRIES} > 2", timeout=WAIT_S)
            seen["all"] = await page.evaluate(ENTRIES)

            await page.click(".manager-log-search input")
            await page.send("Input.insertText", {"text": "needle"})
            await page.wait_for(f"{ENTRIES} === 2", timeout=WAIT_S)
            await page.click(CLEAR)
            await page.wait_for(f"{ENTRIES} > 2", timeout=WAIT_S)
            seen["after_clear"] = await page.evaluate(ENTRIES)
            seen["search_after_clear"] = await page.evaluate(f"{SEARCH}.value")
            seen["count_after_clear"] = await page.evaluate(COUNT)

            seen["picked"] = await page.evaluate(SELECT_FIRST)
            with open(log, "a", encoding="utf-8") as handle:
                handle.write(_line("09:00:02", "arrived while selected"))
            await page.wait_for("document.body.innerText.includes('arrived while selected')",
                                timeout=WAIT_S)
            seen["still_picked"] = await page.evaluate(SELECTED)
        return seen

    def test_clearing_the_search_brings_every_entry_back(self) -> None:
        self.assertGreaterEqual(self.seen["after_clear"], self.seen["all"], self.seen)
        self.assertEqual(self.seen["search_after_clear"], "")
        self.assertEqual(self.seen["count_after_clear"], "")

    def test_a_selection_stays_while_new_lines_arrive(self) -> None:
        self.assertTrue(self.seen["picked"], self.seen)
        self.assertEqual(self.seen["still_picked"], self.seen["picked"])


if __name__ == "__main__":
    unittest.main()
