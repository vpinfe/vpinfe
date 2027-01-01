"""Protects: (b) a window turned in the Manager is turned on the page core draws for it.

Opened in a real browser because the answer is geometry: the box the page's picture ends up in
on screen after the quarter turn, for each window and each turn.
"""

from __future__ import annotations

import asyncio
import unittest

from tests.support.browser_session import BrowserSession, chromium_path
from tests.support.library import TempTree, write_game
from tests.support.live_instance import LiveInstance

VIEWPORT = (600, 1000)

# The picture sits in the page's turned box, so a quarter turn puts the box's own width along the
# screen's height. `own` is that box before the turn, `seen` is where it ends up.
MEASURE = """
(() => {
  const page = document.querySelector('.vpinfe-upright');
  if (!page) return null;
  const box = page.getBoundingClientRect();
  return {upright: document.documentElement.dataset.vpinfeUpright,
          own: [page.offsetWidth, page.offsetHeight],
          seen: [Math.round(box.width), Math.round(box.height)],
          centre: [Math.round(box.left + box.width / 2), Math.round(box.top + box.height / 2)],
          screen: [innerWidth, innerHeight]};
})()
"""

# One instance for all three: each window gets a different turn.
TURNS = {"backglass": "90", "scoreview": "270", "topper": "180"}


@unittest.skipIf(chromium_path() is None, "no Chromium on this machine")
class WindowRotationDriveTests(TempTree):
    BOOTS_PER_TEST = "One instance, each window opened in turn."

    def setUp(self) -> None:
        super().setUp()
        write_game(self.root, "Alpha", info={"Info": {"Name": "Alpha"}, "VPinFE": {}, "User": {}})

    def test_each_window_turns_by_its_own_rotation(self) -> None:
        async def measure(instance: LiveInstance, window: str) -> dict:
            url = instance.url(f"/core/index_{window}.html?window={window}"
                               f"&wsPort={instance.ports['ws']}"
                               f"&themeAssetsPort={instance.ports['manager']}")
            async with BrowserSession(chromium_path() or "") as browser:
                await browser.send("Emulation.setDeviceMetricsOverride", {
                    "width": VIEWPORT[0], "height": VIEWPORT[1],
                    "deviceScaleFactor": 1, "mobile": False})
                await browser.navigate(url)
                return await browser.wait_for(
                    f"document.documentElement.dataset.vpinfeUpright === "
                    f"'{TURNS[window]}' && ({MEASURE})", timeout=60.0)

        async def run(instance: LiveInstance) -> dict:
            return {window: await measure(instance, window) for window in TURNS}

        settings = {(f"windows.{window}", "rotation"): turn for window, turn in TURNS.items()}
        with LiveInstance(self.root, extra_settings=settings,
                          windows=("playfield", "backglass", "scoreview", "topper")) as instance:
            found = asyncio.run(run(instance))

        width, height = VIEWPORT
        for window, turn in TURNS.items():
            with self.subTest(window=window, rotation=turn):
                self.assertEqual(found[window]["seen"], [width, height], msg=f"{found[window]}")
                sideways = turn in ("90", "270")
                self.assertEqual(found[window]["own"],
                                 [height, width] if sideways else [width, height],
                                 msg=f"{found[window]}")
                self.assertEqual(found[window]["centre"], [width // 2, height // 2],
                                 msg=f"{found[window]}")


if __name__ == "__main__":
    unittest.main()
