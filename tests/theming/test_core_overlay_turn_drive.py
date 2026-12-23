"""Protects: (d) the menu, the quit question and the sign-in card face the player.

Opened in a real browser because the answer is geometry: the box the menu frame, the quit
question and the notice end up in on screen after the quarter turn, in each of the cabinet setups,
and that the sign-in card takes no turn of its own on top of the one its holder gives it.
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
  const ROOT = '<div id="overlay-root"></div>';
  const WITH_ROOT = %s;
  const style = document.createElement('style');
  style.textContent = 'body{margin:0} .vpinfe-upright{width:100vw;height:100vh;overflow:hidden}';
  const link = document.createElement('link');
  link.rel = 'stylesheet';
  link.href = '/core/common/vpinfe-style.css';
  document.head.append(link, style);
  document.body.insertAdjacentHTML('beforeend',
    '<div class="vpinfe-upright"></div>' + (WITH_ROOT ? ROOT : ''));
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
          own: [frame.offsetWidth, frame.offsetHeight],
          upright: document.documentElement.dataset.vpinfeUpright,
          page: turn('.vpinfe-upright'), overlay: turn('#overlay-root')};
})()
"""

# The quit question and the notice another window gets, drawn by core over the page, and where
# each ends up on screen. Only the controller's turn applies, so this runs in the playfield window.
SHOW_CORE_DRAWN = """
(async () => {
  vpin.call = async (method) =>
    method === 'lifecycle_needs_confirmation' ? {confirm: true, description: 'Quit VPinFE'} : true;
  vpin.requestLifecycle('vpinfe', 'stop');
  await vpin.handleEvent({type: 'LifecycleActing', description: 'Quitting VPinFE'});
  const wait = (ms) => new Promise((done) => setTimeout(done, ms));
  for (let i = 0; i < 50 && !document.querySelector('.vpinfe-confirm-card'); i++) await wait(100);
  const box = (selector) => {
    const element = document.querySelector(selector);
    if (!element) return null;
    const found = element.getBoundingClientRect();
    return {left: found.left, top: found.top, width: found.width, height: found.height};
  };
  return {confirm: box('.vpinfe-confirm-card'), notice: box('.vpinfe-notice')};
})()
"""

# The sign-in card, drawn in its own frame inside the holder that turns. Its own turn would be a
# second one, so the card must read as not turned within its frame.
SHOW_SIGN_IN = """
(async () => {
  await vpin.handleEvent({type: 'SignInRequest', request: {id: 'r1', address: '192.168.1.20',
    state: 'shown', code: '482915', expires_in: 600, kind: 'pair'}});
  const wait = (ms) => new Promise((done) => setTimeout(done, ms));
  const drawn = () => {
    const frame = document.getElementById('signin-frame');
    const card = frame && frame.contentDocument && frame.contentDocument.getElementById('vm-panel');
    return card && frame.contentDocument.getElementById('vm-title')
      && !frame.contentDocument.body.classList.contains('closed') ? [frame, card] : null;
  };
  for (let i = 0; i < 400 && !drawn(); i++) await wait(100);
  const found = drawn();
  if (!found) return null;
  const [frame, card] = found;
  const answer = frame.contentWindow.getComputedStyle(card).transform;
  await vpin.handleEvent({type: 'SignInRequest', request: null});
  return answer;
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


def screen_h_w(box: dict) -> list:
    return [box["screen"][1], box["screen"][0]]


@unittest.skipIf(chromium_path() is None, "no Chromium on this machine")
class CoreOverlayTurnDriveTests(TempTree):
    BOOTS_PER_TEST = "One instance per setup, opening the menu once."

    def setUp(self) -> None:
        super().setUp()
        write_game(self.root, "Alpha", info={"Info": {"Name": "Alpha"}, "VPinFE": {}, "User": {}})

    def _menu_box(self, setup: dict, own_root: bool = True) -> dict:
        async def run(instance: LiveInstance):
            theme = instance.config_dir / "frontend_themes" / instance.theme
            (theme / "config.json").write_text(json.dumps({"layout": {"enabled": own_root}}))
            width, height = setup["viewport"]
            async with BrowserSession(chromium_path() or "") as browser:
                await browser.send("Emulation.setDeviceMetricsOverride", {
                    "width": width, "height": height, "deviceScaleFactor": 1, "mobile": False})
                await browser.navigate(instance.theme_url("playfield"))
                await browser.wait_for("document.body.dataset.ready === 'true'", timeout=90.0)
                await browser.evaluate(STAGE.replace("%s", "true" if own_root else "false"))
                sign_in = await browser.evaluate(SHOW_SIGN_IN)
                await browser.evaluate(OPEN_MENU)
                menu = await browser.wait_for(MEASURE, timeout=30.0)
                return {**menu, "sign_in": sign_in, **await browser.evaluate(SHOW_CORE_DRAWN)}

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
                self.assertAlmostEqual(box["width"], screen_w, delta=2, msg=f"{box}")
                self.assertAlmostEqual(box["height"], screen_h, delta=2, msg=f"{box}")
                sideways = setup["rotation"] in ("90", "270")
                self.assertEqual(box["own"], screen_h_w(box) if sideways else box["screen"],
                                 msg=f"{box}")
                self.assertGreaterEqual(box["left"], -1, msg=f"{box}")
                self.assertGreaterEqual(box["top"], -1, msg=f"{box}")
                self.assertLessEqual(box["left"] + box["width"], screen_w + 1, msg=f"{box}")
                self.assertLessEqual(box["top"] + box["height"], screen_h + 1, msg=f"{box}")
                self._assert_core_drawn_faces_the_player(box, str(setup["rotation"]))
                self.assertEqual(box["sign_in"], "none", msg="the sign-in card turns itself too")

    def test_a_menu_core_mounts_itself_faces_the_player_too(self) -> None:
        for name in ("app_rotated_90", "app_rotated_180", "app_rotated_270"):
            setup = SETUPS[name]
            with self.subTest(setup=name):
                box = self._menu_box(setup, own_root=False)
                screen_w, screen_h = box["screen"]
                self.assertEqual(box["own"][1] > box["own"][0], setup["portrait"], msg=f"{box}")
                self.assertGreaterEqual(box["left"], -1, msg=f"{box}")
                self.assertGreaterEqual(box["top"], -1, msg=f"{box}")
                self.assertLessEqual(box["left"] + box["width"], screen_w + 1, msg=f"{box}")
                self.assertLessEqual(box["top"] + box["height"], screen_h + 1, msg=f"{box}")

    def _assert_core_drawn_faces_the_player(self, box: dict, rotation: str) -> None:
        screen_w, screen_h = box["screen"]
        centre = (screen_w / 2, screen_h / 2)

        def middle(found: dict) -> tuple[float, float]:
            return (found["left"] + found["width"] / 2, found["top"] + found["height"] / 2)

        card = box["confirm"]
        self.assertIsNotNone(card, msg="the quit question was not drawn")
        self.assertAlmostEqual(middle(card)[0], centre[0], delta=2, msg=f"{card}")
        self.assertAlmostEqual(middle(card)[1], centre[1], delta=2, msg=f"{card}")
        sideways = rotation in ("90", "270")
        self.assertEqual(card["height"] > card["width"], sideways, msg=f"quit card {card}")

        notice = box["notice"]
        self.assertIsNotNone(notice, msg="the notice was not drawn")
        self.assertEqual(notice["height"] > notice["width"], sideways, msg=f"notice {notice}")
        # The player's down, as a direction on the screen.
        down = {"0": (0, 1), "90": (-1, 0), "180": (0, -1), "270": (1, 0)}[rotation]
        offset = (middle(notice)[0] - centre[0], middle(notice)[1] - centre[1])
        along = offset[0] * down[0] + offset[1] * down[1]
        across = offset[0] * down[1] - offset[1] * down[0]
        self.assertGreater(along, 150, msg=f"the notice is not at the bottom of the page: {notice}")
        self.assertAlmostEqual(across, 0, delta=2, msg=f"the notice is off the middle: {notice}")
        self.assertGreaterEqual(notice["left"], -1, msg=f"{notice}")
        self.assertGreaterEqual(notice["top"], -1, msg=f"{notice}")
        self.assertLessEqual(notice["left"] + notice["width"], screen_w + 1, msg=f"{notice}")
        self.assertLessEqual(notice["top"] + notice["height"], screen_h + 1, msg=f"{notice}")


if __name__ == "__main__":
    unittest.main()
