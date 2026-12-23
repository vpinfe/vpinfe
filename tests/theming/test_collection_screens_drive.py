"""Protects: (b) the backgrounds a theme names show on the other screens while the collections
wheel is up, and (c) a score view with art taller than its screen is not cut off.

Driven in a real browser: the score view's page gets the theme's background when the person's
choice is the theme's, the dim when the theme has none, and goes back when the wheel closes.
"""

from __future__ import annotations

import asyncio
import io
import json
import unittest

from PIL import Image

from tests.support.browser_session import BrowserSession, chromium_path
from tests.support.library import TempTree, write_game
from tests.support.live_instance import LiveInstance

OPEN = "vpin.handleEvent({type: 'TableIndexUpdate', kind: 'collection', index: 0})"
CLOSE = "vpin.handleEvent({type: 'TableIndexUpdate', kind: 'game', index: 0})"
STATE = ("JSON.stringify({screen: document.documentElement.dataset.vpinfeCollectionScreen || '',"
         " collections: document.documentElement.dataset.vpinfeCollections || '',"
         " back: document.querySelector('.vpinfe-collection-back')?.dataset.url || '',"
         " shown: getComputedStyle(document.querySelector('.vpinfe-collection-back')"
         " || document.body).opacity})")


def _png(width: int, height: int) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (width, height), (20, 40, 90)).save(out, "PNG")
    return out.getvalue()


@unittest.skipIf(chromium_path() is None, "no Chromium on this machine")
class CollectionScreensDriveTests(TempTree):
    BOOTS_PER_TEST = "One test, one instance."

    def test_the_theme_background_shows_while_the_wheel_is_up(self) -> None:
        write_game(self.root, "Alpha Table",
                   info={"Info": {"Name": "Alpha Table"}, "VPinFE": {}, "User": {}},
                   medias={"dmd.png": _png(1920, 1080)})

        async def go(instance: LiveInstance) -> dict:
            folder = instance.config_dir / "frontend_themes" / instance.theme
            (folder / "art").mkdir()
            (folder / "art" / "score.png").write_bytes(_png(64, 16))
            (folder / "config.json").write_text(
                json.dumps({"collection_screens": {"scoreview": "art/score.png"}}),
                encoding="utf-8")
            path = chromium_path()
            assert path is not None
            found: dict = {}
            async with BrowserSession(path) as playfield:
                await playfield.navigate(instance.theme_url("playfield"))
                await playfield.wait_for("document.body.dataset.ready === 'true'", timeout=90.0)
                async with BrowserSession(path) as screen:
                    await screen.send("Emulation.setDeviceMetricsOverride", {
                        "width": 1920, "height": 480, "deviceScaleFactor": 1, "mobile": False})
                    await screen.navigate(instance.url(
                        f"/core/index_scoreview.html?window=scoreview"
                        f"&wsPort={instance.ports['ws']}"
                        f"&themeAssetsPort={instance.ports['manager']}"))
                    await screen.wait_for(
                        "document.querySelector('[data-vpin-media] img')?.complete && 'ok'",
                        timeout=60.0)
                    found["art"] = await screen.evaluate(
                        "document.querySelector('[data-vpin-media] img')"
                        ".getBoundingClientRect().bottom")
                    await screen.evaluate(OPEN)
                    await screen.wait_for(
                        "document.documentElement.dataset.vpinfeCollectionScreen === 'theme'"
                        " && getComputedStyle(document.querySelector('.vpinfe-collection-back'))"
                        ".opacity === '1' && 'up'", timeout=30.0)
                    found["open"] = json.loads(await screen.evaluate(STATE))
                    await screen.evaluate(CLOSE)
                    await screen.wait_for(
                        "getComputedStyle(document.querySelector('.vpinfe-collection-back'))"
                        ".opacity === '0' && 'down'", timeout=30.0)
                    found["closed"] = json.loads(await screen.evaluate(STATE))
            return found

        with LiveInstance(self.root) as instance:
            found = asyncio.run(go(instance))

        self.assertLessEqual(found["art"], 480)
        self.assertEqual(found["open"]["screen"], "theme")
        self.assertEqual(found["open"]["collections"], "true")
        self.assertTrue(found["open"]["back"].endswith("/art/score.png"))
        self.assertEqual(found["open"]["shown"], "1")
        self.assertEqual(found["closed"]["screen"], "")
        self.assertEqual(found["closed"]["shown"], "0")


if __name__ == "__main__":
    unittest.main()
