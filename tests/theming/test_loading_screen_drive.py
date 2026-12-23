"""Protects: (d) a launch shows the table's own picture while it starts, and is never left covered.

Driven in a real browser: the playfield page has to take the screen from the launch message
the backend sends, show the table's picture, and give the screen back when the table runs.
"""

from __future__ import annotations

import asyncio
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.support.browser_session import BrowserSession, chromium_path
from tests.support.library import write_game
from tests.support.live_instance import LiveInstance

PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
    "890000000a49444154789c6360000002000100fd5c9a6b0000000049454e44ae426082")
# Two pixels wide and one tall.
WIDE_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000002000000010800000000d14920"
    "560000000b49444154789c636868000001830101183522150000000049454e44"
    "ae426082")

FIRST_TABLE = "vpin.tableData[0] && vpin._reader.identity(vpin.tableData[0])"
SCREEN = "document.querySelectorAll('.vpinfe-loading-screen')"
PLAYFIELD = {"from": "table", "media": "playfield", "kind": "image"}


def _info(name: str) -> dict:
    return {"Info": {"Name": name}, "VPinFE": {}, "User": {}}


@unittest.skipIf(chromium_path() is None, "no Chromium on this machine")
class LoadingScreenDriveTests(unittest.TestCase):
    instance: LiveInstance
    wide: LiveInstance

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        write_game(Path(tmp.name), "Alpha Table", info=_info("Alpha Table"),
                   medias={"wheel.png": PNG, "table.png": PNG,
                           "bg.png": PNG, "dmd.png": PNG})
        cls.instance = cls.enterClassContext(LiveInstance(Path(tmp.name)))
        wide = TemporaryDirectory()
        cls.addClassCleanup(wide.cleanup)
        write_game(Path(wide.name), "Wide Table", info=_info("Wide Table"),
                   medias={"table.png": WIDE_PNG})
        cls.wide = cls.enterClassContext(LiveInstance(Path(wide.name)))

    def _counts(self, settings: dict | None) -> tuple[int, int, str]:
        """Screens shown after a launch message, after the table runs, and what it shows."""
        async def run(instance: LiveInstance):
            async with BrowserSession(chromium_path() or "") as browser:
                await browser.navigate(instance.theme_url("playfield"))
                await browser.wait_for("document.body.dataset.ready === 'true'", timeout=90.0)
                table = await browser.evaluate(f"JSON.stringify({FIRST_TABLE})")
                message = {"type": "TableLaunching", "table_id": json.loads(table)}
                if settings is not None:
                    message["loading_screen"] = settings
                await browser.evaluate(f"vpin.handleEvent({json.dumps(message)})")
                shown = await browser.evaluate(f"{SCREEN}.length")
                what = await browser.evaluate(
                    f"{SCREEN}[0]?.firstElementChild?.tagName || ''")
                await browser.evaluate("vpin.handleEvent({type: 'TableRunning'})")
                after = await browser.evaluate(f"{SCREEN}.length")
                return shown, after, what

        return asyncio.run(run(self.instance))

    def test_a_table_with_a_picture_shows_it_and_it_comes_down_when_the_table_runs(self) -> None:
        shown, after, what = self._counts({"mode": "image", "repeat": False, "audio": [],
                                           "rungs": [PLAYFIELD]})

        self.assertEqual((shown, after, what), (1, 0, "IMG"))

    def test_a_wide_playfield_picture_fills_a_portrait_screen(self) -> None:
        async def run(instance: LiveInstance):
            async with BrowserSession(chromium_path() or "") as browser:
                await browser.send("Emulation.setDeviceMetricsOverride", {
                    "width": 540, "height": 960, "deviceScaleFactor": 1, "mobile": False})
                await browser.navigate(instance.theme_url("playfield"))
                await browser.wait_for("document.body.dataset.ready === 'true'", timeout=90.0)
                # The stylesheet every theme links, which the test theme does not.
                await browser.evaluate(
                    "new Promise((done) => { const link = document.createElement('link');"
                    " Object.assign(link, {rel: 'stylesheet', onload: done,"
                    " href: '/core/common/vpinfe-style.css'}); document.head.append(link); })"
                    ".then(() => true)")
                await browser.evaluate(
                    "vpin.layout = {cabinet: true, uprightRotation: 0, surface: 'portrait'}")
                table = await browser.evaluate(f"JSON.stringify({FIRST_TABLE})")
                message = {"type": "TableLaunching", "table_id": json.loads(table),
                           "loading_screen": {"mode": "image", "repeat": False, "audio": [],
                                              "rungs": [PLAYFIELD]}}
                await browser.evaluate(f"vpin.handleEvent({json.dumps(message)})")
                await browser.wait_for(f"{SCREEN}[0]?.firstElementChild?.style.transform")
                return json.loads(await browser.evaluate(
                    f"(() => {{ const r = {SCREEN}[0].firstElementChild.getBoundingClientRect();"
                    " return JSON.stringify([r.left, r.top, r.width, r.height]"
                    ".map(Math.round)); })()"))

        self.assertEqual(asyncio.run(run(self.wide)), [0, 0, 540, 960])

    def test_off_shows_no_screen(self) -> None:
        shown, _, _ = self._counts({"mode": "off", "repeat": False, "audio": [], "rungs": []})

        self.assertEqual(shown, 0)

    def test_a_launch_message_without_the_choice_shows_no_screen(self) -> None:
        shown, _, _ = self._counts(None)

        self.assertEqual(shown, 0)


if __name__ == "__main__":
    unittest.main()
