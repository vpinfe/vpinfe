"""Protects: (a) a replaced image can be told apart and put back from the Backups page.

A person who replaced a game's backglass opens Backups, ticks the old one, sees it beside
what is there now, and the other backups of that image open on a click.

Slow: boots a real instance and a real browser.
"""

from __future__ import annotations

import asyncio
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from tests.support.browser_session import BrowserSession, chromium_path
from tests.support.library import game_info, write_game
from tests.support.live_instance import LiveInstance
from tests.support.manager_walk import ManagerWalk

ROW = (".ag-center-cols-container .ag-row[row-index=\"%d\"] "
       ".ag-cell:not([col-id=\"ag-Grid-SelectionColumn\"])")
ROWS = "document.querySelectorAll('.ag-center-cols-container .ag-row').length"
COMPARE = "document.querySelectorAll('.manager-backup-compare img').length"
OTHERS = "document.querySelectorAll('.manager-member-row[role=button]').length"


def picture(path: Path, color: str, size: tuple[int, int]) -> str:
    Image.new("RGB", size, color).save(path)
    return str(path)


class BackupsPicturesDrive(unittest.TestCase):
    seen: dict[str, int] = {}

    @classmethod
    def setUpClass(cls) -> None:
        if not chromium_path():
            raise unittest.SkipTest("no Chromium on this machine")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_game(root, "Alpha", info=game_info("Alpha", vps_id="", game_id="alpha"))
            with LiveInstance(root) as instance:
                cls.seen = asyncio.run(cls._drive(instance, root))

    @classmethod
    async def _drive(cls, instance: LiveInstance, root: Path) -> dict[str, int]:
        seen: dict[str, int] = {}
        instance.wait_for_api()
        for color, size in (("red", (640, 480)), ("green", (320, 200)), ("blue", (400, 300))):
            instance.post("/api/v1/games/alpha/media/backglass/import",
                          {"path": picture(root / "new.png", color, size)})
        async with BrowserSession(chromium_path() or "") as browser:
            walk = ManagerWalk(browser, instance)
            await walk.visit("/manager?view=backups")
            await browser.wait_for(f"{ROWS} >= 2")
            seen["rows"] = await browser.evaluate(ROWS)
            await browser.click(ROW % 0)
            await browser.wait_for(f"{COMPARE} === 2")
            seen["pictures"] = await browser.evaluate(COMPARE)
            await browser.wait_for(f"{OTHERS} >= 1")
            seen["others"] = await browser.evaluate(OTHERS)
            await browser.click(".manager-member-row[role=button]")
            await browser.wait_for(f"{COMPARE} === 2")
            seen["opened another"] = await browser.evaluate(COMPARE)
        return seen

    def test_a_ticked_backup_is_beside_what_is_there_and_the_others_open(self) -> None:
        self.assertGreaterEqual(self.seen["rows"], 2)
        self.assertEqual(self.seen["pictures"], 2)
        self.assertGreaterEqual(self.seen["others"], 1)
        self.assertEqual(self.seen["opened another"], 2)


if __name__ == "__main__":
    unittest.main()
