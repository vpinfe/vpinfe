"""Protects: (d) a device with its frontend off is never offered a start that opens it.

Slow: boots a real instance and a real browser. The choice of what a start opens on
Settings > Identity drops "Open the Frontend" when the Frontend switch is thrown off and
offers it again when it is thrown back on, without the switch being drawn again.
"""

from __future__ import annotations

import asyncio
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.support.browser_session import BrowserSession, chromium_path
from tests.support.live_instance import LiveInstance
from tests.support.manager_walk import ManagerWalk

SWITCH = ".manager-fact-switch"
FRONTEND_SWITCH = 1
LABEL = "When VPinFE Starts"
TAG = (
    "(() => { const label = [...document.querySelectorAll('.manager-fact-label')]"
    f".find(el => el.textContent.trim() === {LABEL!r});"
    " const select = label && label.nextElementSibling.querySelector('.q-select');"
    " if (!select) return false; select.dataset.start = '1'; return true; })()")
STARTS = '[data-start="1"]'
OPTIONS = "[...document.querySelectorAll('.q-menu .q-item')].map(el => el.innerText.trim())"
FRONTEND_OFFERED = "Open the Frontend"
SETTLE_S = 20.0


class StartChoiceFollowsTheFrontendSwitchDrive(unittest.TestCase):
    seen: dict = {}

    @classmethod
    def setUpClass(cls) -> None:
        binary = chromium_path()
        if binary is None:
            raise unittest.SkipTest("no Chromium on this machine")
        with TemporaryDirectory() as tmp, LiveInstance(Path(tmp)) as instance:
            cls.seen = asyncio.run(cls._drive(instance, binary))

    @staticmethod
    async def _offered(browser: BrowserSession) -> list[str]:
        await browser.evaluate(TAG)
        await browser.click(STARTS)
        await browser.wait_for(f"{OPTIONS}.length > 0", timeout=SETTLE_S)
        options = await browser.evaluate(OPTIONS)
        await browser.escape()
        await browser.wait_for(f"{OPTIONS}.length === 0", timeout=SETTLE_S)
        return options

    @classmethod
    async def _drive(cls, instance: LiveInstance, binary: str) -> dict:
        instance.wait_for_api()
        seen: dict = {}
        async with BrowserSession(binary) as browser:
            await browser.send("Emulation.setDeviceMetricsOverride",
                               {"width": 1700, "height": 1000, "deviceScaleFactor": 1,
                                "mobile": False})
            walk = ManagerWalk(browser, instance)
            await walk.visit("/manager?view=settings")
            await browser.wait_for(f"document.querySelectorAll('{SWITCH}').length > 0")
            await browser.wait_for(TAG)
            seen["on"] = await cls._offered(browser)

            await browser.click(SWITCH, nth=FRONTEND_SWITCH)
            await walk.drawn()
            seen["off"] = await cls._offered(browser)

            await browser.click(SWITCH, nth=FRONTEND_SWITCH)
            await walk.drawn()
            seen["on again"] = await cls._offered(browser)
        return seen

    def test_the_frontend_is_offered_only_while_it_is_on(self) -> None:
        self.assertIn(FRONTEND_OFFERED, self.seen["on"])
        self.assertNotIn(FRONTEND_OFFERED, self.seen["off"])
        self.assertEqual(self.seen["off"], [one for one in self.seen["on"]
                                            if one != FRONTEND_OFFERED])
        self.assertEqual(self.seen["on again"], self.seen["on"])


if __name__ == "__main__":
    unittest.main()
