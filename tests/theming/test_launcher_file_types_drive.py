"""Protects: (a) a type typed into Files It Plays reaches the list, and a refused one does not.

Slow: boots a real instance and a real browser, once, and walks the panel.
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

LAUNCHER = "fpdrive"
INPUT = ".q-select:has(.q-chip) input"
FIELD = ".q-select:has(.q-chip) .q-select__dropdown-icon"
TEXT = "document.body.innerText"


@unittest.skipIf(chromium_path() is None, "no Chromium on this machine")
class FilesItPlaysDrive(unittest.TestCase):
    seen: dict = {}

    @classmethod
    def setUpClass(cls) -> None:
        binary = chromium_path()
        assert binary is not None
        with TemporaryDirectory() as tmp, LiveInstance(Path(tmp)) as instance:
            write_game(Path(tmp), "Taxi", info=game_info("Taxi", vps_id="", game_id="taxi"),
                       vpx=False, files={"Taxi.fpt": b"fpt"})
            cls.seen = asyncio.run(cls._drive(instance, binary))

    @staticmethod
    def _listed(instance: LiveInstance) -> list[str]:
        every = instance.api("/api/v1/config/launchers")
        found = next(one for one in every if one["id"] == LAUNCHER)
        return list((found.get("settings") or {}).get("table_types") or [])

    @classmethod
    async def _drive(cls, instance: LiveInstance, binary: str) -> dict:
        instance.wait_for_api()
        body = {"id": LAUNCHER, "app": "generic", "enabled": True, "name": "Future Pinball",
                "settings": {"bin_path": "/bin/true", "table_types": [".fpt"]}}
        urllib.request.urlopen(urllib.request.Request(
            instance.manager_url(f"/api/v1/config/launchers/{LAUNCHER}"),
            data=json.dumps(body).encode(), method="PUT",
            headers={"Content-Type": "application/json"}), timeout=10).close()
        seen: dict = {}
        async with BrowserSession(binary) as browser:
            await browser.send("Emulation.setDeviceMetricsOverride",
                               {"width": 1700, "height": 1000, "deviceScaleFactor": 1,
                                "mobile": False})
            walk = ManagerWalk(browser, instance)
            await walk.visit(f"/manager?view=launchers&launcher={LAUNCHER}")
            await browser.wait_for(f"{TEXT}.includes('Files It Plays')")
            await walk.drawn()

            async def type_type(text: str, first: bool = False) -> None:
                if first:
                    await browser.click(INPUT)
                await browser.send("Input.insertText", {"text": text})
                for kind in ("keyDown", "keyUp"):
                    await browser.send("Input.dispatchKeyEvent", {
                        "type": kind, "key": "Enter", "code": "Enter",
                        "windowsVirtualKeyCode": 13, "nativeVirtualKeyCode": 13,
                        **({"text": "\r"} if kind == "keyDown" else {})})
                    await asyncio.sleep(0.05)

            await type_type("VPX", first=True)
            await browser.wait_for(f"{TEXT}.includes('already played by')")
            await walk.drawn()
            seen["other"] = cls._listed(instance)
            await type_type("fp8")
            await cls._saved(instance, ".fp8")
            seen["second"] = cls._listed(instance)
            await type_type("zip")
            await browser.wait_for(f"{TEXT}.includes('Read every .zip as a table?')")
            seen["asked"] = cls._listed(instance)
            await browser.escape()
            await browser.wait_for(f"!{TEXT}.includes('Read every .zip as a table?')")
            await browser.evaluate(f"document.querySelector('{INPUT}').focus()")
            await type_type("a b")
            await browser.wait_for(f"{TEXT}.includes('Not a file type')")
            seen["bad"] = (await browser.evaluate(f"{TEXT}.includes('Not a file type')"),
                           cls._listed(instance))
        seen["final"] = cls._listed(instance)
        return seen

    @classmethod
    async def _saved(cls, instance: LiveInstance, kind: str) -> None:
        for _ in range(100):
            if kind in cls._listed(instance):
                return
            await asyncio.sleep(0.1)
        raise AssertionError(f"{kind} never reached the saved list")

    def test_a_word_that_is_not_a_type_is_refused_and_not_saved(self) -> None:
        said, listed = self.seen["bad"]
        self.assertTrue(said)
        self.assertEqual(listed, [".fpt", ".vpx", ".fp8"])

    def test_a_type_another_program_plays_is_saved_and_noted(self) -> None:
        self.assertEqual(self.seen["other"], [".fpt", ".vpx"])

    def test_a_second_type_added_after_the_first_is_saved_too(self) -> None:
        self.assertEqual(self.seen["second"], [".fpt", ".vpx", ".fp8"])

    def test_a_type_that_is_usually_not_a_table_waits_for_the_answer(self) -> None:
        self.assertEqual(self.seen["asked"], [".fpt", ".vpx", ".fp8"])


if __name__ == "__main__":
    unittest.main()
