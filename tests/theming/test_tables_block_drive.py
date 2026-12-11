"""Protects: (c) a game's Tables block reading as one list under Details, a table named in words,
and Newest marking only what Automatic plays and moving off when a table is chosen.

Slow: boots a real instance and a real browser.
"""

from __future__ import annotations

import asyncio
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from tests.support.browser_session import BrowserSession, chromium_path
from tests.support.library import game_info, write_game
from tests.support.live_instance import LiveInstance
from tests.support.manager_walk import ManagerWalk

PANEL = "document.querySelector('.manager-section-work')"
LIST = "[...document.querySelectorAll('.manager-ruled-rows .manager-member-row')]"
LINES = (f"{LIST}.map(r => r.innerText.split('\\n').map(s => s.trim())"
         ".filter(s => s && !s.startsWith('radio_button')))")
# The page's words in order, to see where the block sits among the facts around it.
TEXT = f"({PANEL} ? {PANEL}.innerText : '')"
NEWEST = f"{LIST}.filter(r => r.innerText.includes('Newest')).length"
# The row, after Automatic's own, that does not play, and so the one to choose.
OTHER = f"{LIST}.slice(1).findIndex(r => !r.innerText.includes('Newest')) + 1"
MARK = ".manager-ruled-rows .manager-default-mark"
SHOWN_S = 60.0


class TablesBlockDrive(unittest.TestCase):
    seen: dict[str, Any] = {}

    @classmethod
    def setUpClass(cls) -> None:
        if not chromium_path():
            raise unittest.SkipTest("no Chromium on this machine")
        with TemporaryDirectory() as tmp:
            several: dict[str, dict[str, Any]] = {
                "t1": {"id": "t1", "filename": "Sample Game - Knorr 1.4.vpx",
                       "version": "1.4", "authors": ["Knorr", "Clark Kent"]},
                "t2": {"id": "t2", "filename": "Sample Game - Knorr 1.2.vpx",
                       "version": "v1.2", "authors": ["Knorr"]}}
            write_game(Path(tmp), "Sample Game", vpx=False,
                       info=game_info("Sample Game", vps_id="", game_id="sample",
                                      tables=several),
                       files={one["filename"]: b"x" for one in several.values()})
            name = "'300' loserman76 (1) - VPF_13236.vpx"
            single = {"t1": {"id": "t1", "filename": name, "version": "1.0"}}
            write_game(Path(tmp), "300", vpx=False,
                       info=game_info("'300'", vps_id="", game_id="threehundred",
                                      tables=single),
                       files={name: b"x"})
            with LiveInstance(Path(tmp)) as instance:
                cls.seen = asyncio.run(cls._drive(instance))

    @classmethod
    async def _drive(cls, instance: LiveInstance) -> dict[str, Any]:
        seen: dict[str, Any] = {}
        instance.wait_for_api()
        async with BrowserSession(chromium_path() or "") as browser:
            walk = ManagerWalk(browser, instance)
            await walk.visit("/manager?view=games&game=sample")
            await browser.wait_for(f"{LIST}.length === 3", timeout=SHOWN_S)
            seen["lines"] = await browser.evaluate(LINES)
            seen["text"] = await browser.evaluate(TEXT)
            seen["newest"] = await browser.evaluate(NEWEST)

            await browser.click(MARK, nth=int(await browser.evaluate(OTHER)))
            await browser.wait_for(f"{NEWEST} === 0", timeout=SHOWN_S)
            seen["chosen"] = await browser.evaluate(NEWEST)
            await browser.click(MARK, nth=0)
            await browser.wait_for(f"{NEWEST} === 1", timeout=SHOWN_S)

            await walk.visit("/manager?view=games&game=threehundred")
            await browser.wait_for(f"{TEXT}.includes('Version 1.0')", timeout=SHOWN_S)
            seen["single"] = await browser.evaluate(TEXT)
        return seen

    def test_automatic_is_the_first_row_on_one_line(self) -> None:
        self.assertEqual(["Automatic", "Most recently added"], self.seen["lines"][0])

    def test_a_table_is_named_in_words_with_its_file_under_it(self) -> None:
        names = [row[0] for row in self.seen["lines"][1:]]
        self.assertCountEqual(["Version 1.4 by Knorr, Clark Kent", "Version 1.2 by Knorr"],
                              names)
        self.assertIn("Knorr 1.4.vpx", [line for row in self.seen["lines"] for line in row])

    def test_exactly_one_table_is_marked_newest_and_a_choice_clears_it(self) -> None:
        self.assertEqual(1, self.seen["newest"])
        self.assertEqual(0, self.seen["chosen"])

    def test_the_block_sits_under_details_and_before_the_frontend_facts(self) -> None:
        text = self.seen["text"].lower()
        self.assertLess(text.index("folder"), text.index("tables (2)"))
        self.assertLess(text.index("tables (2)"), text.index("frontend"))

    def test_a_single_table_reads_the_same_row_with_the_file_trimmed(self) -> None:
        text = self.seen["single"]
        self.assertIn("Version 1.0", text)
        self.assertIn("loserman76 (1) - VPF_13236.vpx", text)
        self.assertNotIn("Newest", text)
        self.assertNotIn("Automatic", text)


if __name__ == "__main__":
    unittest.main()
