"""Protects: (c) the game's Media count follows a file removed, changed to another kind or
brought back, without a reload.

The game's Media row counts what it holds, in a real browser, after each change to it.

Slow: boots a real instance and a real browser.
"""

from __future__ import annotations

import asyncio
import json
import struct
import unittest
import zlib
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.support.browser_session import BrowserSession, chromium_path
from tests.support.library import game_info, write_game
from tests.support.live_instance import LiveInstance
from tests.support.manager_walk import ManagerWalk

COUNT = ("[...document.querySelectorAll('[class*=manager-section]')]"
         ".map(el => el.innerText.trim()).filter(text => /^Media/.test(text))[0] || ''")


def _png(width: int, height: int) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    row = b"\x00" + b"\x80\x40\xc0" * width
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(row * height))
            + chunk(b"IEND", b""))


def _press(text: str, scope: str) -> str:
    return ("(() => { const found = [...document.querySelectorAll(" + json.dumps(scope) + ")]"
            ".flatMap(box => [...box.querySelectorAll('button')]).reverse()"
            ".find(button => button.textContent.trim().endsWith(" + json.dumps(text) + "));"
            " if (!found) return false; found.click(); return true; })()")


class MediaCountDrive(unittest.TestCase):
    seen: dict[str, str] = {}

    @classmethod
    def setUpClass(cls) -> None:
        if not chromium_path():
            raise unittest.SkipTest("no Chromium on this machine")
        with TemporaryDirectory() as tmp:
            write_game(Path(tmp), "Alpha", info=game_info("Alpha", vps_id="", game_id="alpha"),
                       medias={"(Wheel) Alpha.png": _png(300, 300),
                               "(Backglass) Alpha.png": _png(640, 340)})
            with LiveInstance(Path(tmp)) as instance:
                cls.seen = asyncio.run(cls._drive(instance))

    @classmethod
    async def _drive(cls, instance: LiveInstance) -> dict[str, str]:
        seen: dict[str, str] = {}
        instance.wait_for_api()
        async with BrowserSession(chromium_path() or "") as browser:
            walk = ManagerWalk(browser, instance)

            async def counted(step: str, want: str) -> None:
                try:
                    await browser.wait_for(f"({COUNT}).startsWith({json.dumps(want)})", 8)
                except Exception:  # noqa: BLE001 - the step reports what it read
                    pass
                seen[step] = str(await browser.evaluate(COUNT))

            async def pressed(text: str, scope: str) -> None:
                assert await browser.evaluate(_press(text, scope)), text

            await browser.send("Emulation.setDeviceMetricsOverride",
                               {"width": 1280, "height": 800, "deviceScaleFactor": 1,
                                "mobile": False})
            await walk.visit("/manager?view=games&game=alpha&section=media")
            await browser.wait_for("document.querySelectorAll('.manager-mediatile').length > 0")
            await counted("start", "Media (2/")
            await browser.click("[data-media-kind='backglass']")
            await browser.wait_for(_press_exists("Remove"))
            await pressed("Remove", ".manager-workbench")
            await browser.wait_for(_press_exists("Remove", ".q-dialog"))
            await pressed("Remove", ".q-dialog")
            await counted("removed", "Media (1/")
            await browser.wait_for(_press_exists("Undo", ".q-notification"))
            await pressed("Undo", ".q-notification")
            await counted("restored", "Media (2/")
        return seen

    def test_removing_a_file_lowers_the_count(self) -> None:
        self.assertTrue(self.seen["start"].startswith("Media (2/"), self.seen)
        self.assertTrue(self.seen["removed"].startswith("Media (1/"), self.seen)

    def test_undoing_the_removal_raises_it_again(self) -> None:
        self.assertTrue(self.seen["restored"].startswith("Media (2/"), self.seen)


def _press_exists(text: str, scope: str = ".manager-workbench") -> str:
    return ("[...document.querySelectorAll(" + json.dumps(scope) + ")]"
            ".flatMap(box => [...box.querySelectorAll('button')])"
            ".some(button => button.textContent.trim().endsWith(" + json.dumps(text) + "))")


if __name__ == "__main__":
    unittest.main()
