"""Protects: (d) the menu, a cabinet's way to quit, faces the player when VPinFE turns the page.

Opened in a real browser because the answer is geometry: the box the menu frame ends up in on
screen after the quarter turn, in each of the cabinet setups.
"""

from __future__ import annotations

import asyncio
import json
import unittest

from tests.support.browser_session import BrowserSession, chromium_path
from tests.support.library import TempTree, write_game
from tests.support.live_instance import LiveInstance

# The page a theme would write: the overlay layer sits beside the element that turns.
STAGE = """
(() => {
  const style = document.createElement('style');
  style.textContent = 'body{margin:0} .vpinfe-upright{width:100vw;height:100vh;overflow:hidden}';
  const link = document.createElement('link');
  link.rel = 'stylesheet';
  link.href = '/core/common/vpinfe-style.css';
  document.head.append(link, style);
  document.body.insertAdjacentHTML('beforeend',
    '<div class="vpinfe-upright"></div><div id="overlay-root"></div>');
  return new Promise((done) => link.addEventListener('load', () => done(true)));
})()
"""

OPEN_MENU = "vpin.toggleOverlay('menu').then(() => true)"

# The menu frame's box on screen once every turn is applied.
MEASURE = """
(() => {
  const frame = document.getElementById('menu-frame');
  if (!frame || frame.style.display !== 'block') return null;
  const box = frame.getBoundingClientRect();
  const turn = (selector) => getComputedStyle(document.querySelector(selector)).transform;
  return {width: box.width, height: box.height, left: box.left, top: box.top,
          screen: [innerWidth, innerHeight],
          upright: document.documentElement.dataset.vpinfeUpright,
          page: turn('.vpinfe-upright'), overlay: turn('#overlay-root')};
})()
"""

SETUPS = {
    # The OS turned a portrait monitor, so nothing is turned here.
    "os_rotated_portrait": dict(viewport=(600, 1000), orientation="portrait",
                                rotation="0", portrait=False),
    "landscape": dict(viewport=(1000, 600), orientation="landscape",
                      rotation="0", portrait=False),
    # VPinFE turns the page: the window is wide and the player sees it a quarter turn round.
    "app_rotated_180": dict(viewport=(1000, 600), orientation="portrait",
                            rotation="180", portrait=False),
    "app_rotated_90": dict(viewport=(1000, 600), orientation="portrait",
                           rotation="90", portrait=True),
    "app_rotated_270": dict(viewport=(1000, 600), orientation="portrait",
                            rotation="270", portrait=True),
}


@unittest.skipIf(chromium_path() is None, "no Chromium on this machine")
class CoreOverlayTurnDriveTests(TempTree):
    BOOTS_PER_TEST = "One instance per setup, opening the menu once."

    def setUp(self) -> None:
        super().setUp()
        write_game(self.root, "Alpha", info={"Info": {"Name": "Alpha"}, "VPinFE": {}, "User": {}})

    def _menu_box(self, setup: dict) -> dict:
        async def run(instance: LiveInstance):
            theme = instance.config_dir / "frontend_themes" / instance.theme
            (theme / "config.json").write_text(json.dumps({"layout": {"enabled": True}}))
            width, height = setup["viewport"]
            async with BrowserSession(chromium_path() or "") as browser:
                await browser.send("Emulation.setDeviceMetricsOverride", {
                    "width": width, "height": height, "deviceScaleFactor": 1, "mobile": False})
                await browser.navigate(instance.theme_url("playfield"))
                await browser.wait_for("document.body.dataset.ready === 'true'", timeout=90.0)
                await browser.evaluate(STAGE)
                await browser.evaluate(OPEN_MENU)
                return await browser.wait_for(MEASURE, timeout=30.0)

        settings = {("windows.playfield", "orientation"): setup["orientation"],
                    ("windows.playfield", "rotation"): setup["rotation"]}
        with LiveInstance(self.root, extra_settings=settings) as instance:
            return asyncio.run(run(instance))

    def test_the_menu_faces_the_player_in_every_setup(self) -> None:
        for name, setup in SETUPS.items():
            with self.subTest(setup=name):
                box = self._menu_box(setup)
                screen_w, screen_h = box["screen"]
                self.assertEqual(box["upright"], setup["rotation"], msg="no layout")
                self.assertEqual(box["overlay"], box["page"], msg="the menu turns unlike the page")
                if setup["portrait"]:
                    self.assertGreater(box["height"], box["width"], msg=f"{box}")
                else:
                    self.assertGreater(box["width"], box["height"], msg=f"{box}")
                self.assertGreaterEqual(box["left"], -1, msg=f"{box}")
                self.assertGreaterEqual(box["top"], -1, msg=f"{box}")
                self.assertLessEqual(box["left"] + box["width"], screen_w + 1, msg=f"{box}")
                self.assertLessEqual(box["top"] + box["height"], screen_h + 1, msg=f"{box}")


if __name__ == "__main__":
    unittest.main()
