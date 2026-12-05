"""Protects: (a) Create Profile File copies a table's shared file and Delete Profile File removes
only the copy, after asking, from a table's Settings page.

Slow: boots a real instance and a real browser.
"""

from __future__ import annotations

import asyncio
import json
import unittest
import urllib.request
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.support.browser_session import BrowserSession, chromium_path
from tests.support.library import game_info, write_game
from tests.support.live_instance import LiveInstance
from tests.support.manager_walk import ManagerWalk

INI = """[Version]
VPinball = 10906400

[Global]
ProfileName = cab
"""
SHARED = "[Backglass]\nBackglassOutput = 1\n"
WRITE_WAIT_S = 20.0
CLICK = ("[...document.querySelectorAll('.q-btn')]"
         ".filter(b => b.innerText.replace(/^\\w+\\n/, '').trim() === '%s').pop().click()")


@unittest.skipIf(chromium_path() is None, "no Chromium on this machine")
class TableProfileFileDrive(unittest.TestCase):
    seen: dict = {}

    @classmethod
    def setUpClass(cls) -> None:
        binary = chromium_path()
        assert binary is not None
        with TemporaryDirectory() as tmp, TemporaryDirectory() as program:
            tables = {"t1": {"id": "t1", "filename": "Alpha.vpx"}}
            folder = write_game(Path(tmp), "Alpha", info=game_info(
                "Alpha", vps_id="", game_id="alpha", tables=tables))
            (folder / "Alpha.ini").write_text(SHARED, encoding="utf-8")
            with LiveInstance(Path(tmp)) as instance:
                cls.seen = asyncio.run(cls._drive(instance, folder, Path(program), binary))

    @classmethod
    async def _drive(cls, instance: LiveInstance, folder: Path, program: Path,
                     binary: str) -> dict:
        instance.wait_for_api()
        ini = program / "VPinballX.ini"
        ini.write_text(INI, encoding="utf-8")
        bin_path = program / "VPinballX_BGFX"
        bin_path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        bin_path.chmod(0o755)  # posix-only
        listing = json.load(urllib.request.urlopen(
            instance.manager_url("/api/v1/config/launchers"), timeout=10))
        launcher = next(one["id"] for one in listing if one["app"] == "vpx")
        body = {"id": launcher, "app": "vpx", "enabled": True, "name": "Drive",
                "settings": {"bin_path": str(bin_path), "ini_path": str(ini)}}
        urllib.request.urlopen(urllib.request.Request(
            instance.manager_url(f"/api/v1/config/launchers/{launcher}"),
            data=json.dumps(body).encode(), method="PUT",
            headers={"Content-Type": "application/json"}), timeout=10).close()
        seen: dict = {}
        profile = folder / "Alphacab.ini"

        async def until(present: bool) -> None:
            waited = 0.0
            while profile.exists() != present and waited < WRITE_WAIT_S:
                await asyncio.sleep(0.05)
                waited += 0.05

        async with BrowserSession(binary) as browser:
            await browser.send("Emulation.setDeviceMetricsOverride",
                               {"width": 1700, "height": 1000, "deviceScaleFactor": 1,
                                "mobile": False})
            walk = ManagerWalk(browser, instance)
            await walk.visit("/manager?view=tables&game=alpha&table=t1&section=table_settings")
            await walk.drawn()

            async def text() -> str:
                return await browser.evaluate("document.body.innerText")

            await browser.wait_for(
                "document.body.innerText.includes('Create Profile File')", timeout=90.0)
            seen["before"] = await text()
            await browser.evaluate(CLICK % "Create Profile File")
            await until(True)
            seen["made"] = profile.read_text(encoding="utf-8") if profile.exists() else ""
            await browser.wait_for(
                "document.body.innerText.includes('Delete Profile File')", timeout=30.0)
            seen["after_create"] = await text()
            await browser.evaluate(CLICK % "Delete Profile File")
            await browser.wait_for("!!document.querySelector('.q-dialog')")
            seen["asked"] = await browser.evaluate(
                "document.querySelector('.q-dialog').innerText")
            seen["held_while_asking"] = profile.exists()
            await browser.evaluate(CLICK % "Delete Profile File")
            await until(False)
            await browser.wait_for(
                "document.body.innerText.includes('Create Profile File')", timeout=30.0)
            seen["gone"] = not profile.exists()
            seen["shared_after"] = (folder / "Alpha.ini").read_text(encoding="utf-8")
        return seen

    def test_the_page_says_the_profile_and_the_file_a_change_goes_to(self) -> None:
        self.assertIn("cab, from the", self.seen["before"])
        self.assertIn("Alpha.ini", self.seen["before"])

    def test_create_copies_the_shared_file_and_the_page_then_names_the_copy(self) -> None:
        self.assertEqual(self.seen["made"], SHARED)
        self.assertIn("Alphacab.ini", self.seen["after_create"])

    def test_delete_asks_first_and_leaves_the_shared_file_as_it_was(self) -> None:
        self.assertIn("Alphacab.ini", self.seen["asked"])
        self.assertTrue(self.seen["held_while_asking"])
        self.assertTrue(self.seen["gone"])
        self.assertEqual(self.seen["shared_after"], SHARED)


if __name__ == "__main__":
    unittest.main()
