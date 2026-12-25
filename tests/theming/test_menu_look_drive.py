"""Protects: (b) a theme's menu stylesheet reaches the menus a person sees, and no script does.

Driven in a real browser: the main menu and the sign-in card each get the sheet the theme names,
with the files it names made whole, and none of the theme's scripts.
"""

from __future__ import annotations

import asyncio
import json
import unittest

from tests.support.browser_session import BrowserSession, chromium_path
from tests.support.library import TempTree, write_game
from tests.support.live_instance import LiveInstance

SHEET = (".vpinfe-menu { --menu-frame: url(art/frame.webp);"
         " --other: url(data:image/png;base64,AA); --icons: url(art/icons.svg#frame); }")
REQUEST = {"id": "a1", "kind": "pair", "place": "den.lan", "name": "Den", "state": "shown",
           "code": "295713", "grant": 0, "expires_in": 600}


def _look_in(frame_id: str) -> str:
    return ("(() => { const d = document.getElementById('" + frame_id + "').contentDocument;"
            " const s = d.getElementById('theme-menu-look');"
            " return JSON.stringify({sheet: s ? s.textContent : null,"
            " own: d.body.classList.contains('own'),"
            " scripts: [...d.scripts].map(n => n.src).filter(u => u.includes('/themes/'))}); })()")


@unittest.skipIf(chromium_path() is None, "no Chromium on this machine")
class MenuLookDriveTests(TempTree):
    BOOTS_PER_TEST = "One test, one instance."

    def test_the_named_sheet_reaches_the_menu_and_the_card(self) -> None:
        write_game(self.root, "Alpha Table",
                   info={"Info": {"Name": "Alpha Table"}, "VPinFE": {}, "User": {}})

        async def go(instance: LiveInstance) -> list[dict]:
            folder = instance.config_dir / "frontend_themes" / instance.theme
            (folder / "art").mkdir()
            (folder / "art" / "frame.webp").write_bytes(b"x")
            (folder / "menus.css").write_text(SHEET, encoding="utf-8")
            (folder / "config.json").write_text(
                json.dumps({"menus": {"stylesheet": "menus.css"}}), encoding="utf-8")
            path = chromium_path()
            assert path is not None
            async with BrowserSession(path) as browser:
                await browser.navigate(instance.theme_url("playfield"))
                await browser.wait_for("document.body.dataset.ready === 'true'", timeout=90.0)
                await browser.evaluate("vpin.toggleOverlay('menu')")
                await browser.wait_for(
                    "(() => { const f = document.getElementById('menu-frame');"
                    " return f && f.contentDocument && f.contentDocument.getElementById('vm-lines')"
                    " && 'drawn'; })()", timeout=30.0)
                found = [json.loads(await browser.evaluate(_look_in("menu-frame")))]
                await browser.evaluate("vpin.toggleOverlay('menu')")
                await browser.evaluate(
                    "vpin.handleEvent({type: 'SignInRequest', request: "
                    + json.dumps(REQUEST) + "})")
                await browser.wait_for(
                    "(() => { const f = document.getElementById('signin-frame');"
                    " return f && f.contentDocument && f.contentDocument.getElementById('vm-title')"
                    " && 'drawn'; })()", timeout=30.0)
                found.append(json.loads(await browser.evaluate(_look_in("signin-frame"))))
                return found

        with LiveInstance(self.root) as instance:
            found = asyncio.run(go(instance))

        for seen in found:
            self.assertIn("url(/themes/Harness/art/frame.webp)", seen["sheet"])
            self.assertIn("url(data:image/png;base64,AA)", seen["sheet"])
            self.assertIn("url(/themes/Harness/art/icons.svg#frame)", seen["sheet"])
            self.assertEqual(seen["scripts"], [])
            self.assertTrue(seen["own"])


@unittest.skipIf(chromium_path() is None, "no Chromium on this machine")
class MenuFollowsThemeDriveTests(TempTree):
    BOOTS_PER_TEST = "One test, one instance."

    def test_a_color_reaches_an_open_menu_and_the_places_follow_the_selection(self) -> None:
        write_game(self.root, "Alpha Table",
                   info={"Info": {"Name": "Alpha Table"}, "VPinFE": {}, "User": {}})

        async def go(instance: LiveInstance) -> dict:
            folder = instance.config_dir / "frontend_themes" / instance.theme
            (folder / "menus.css").write_text(".vpinfe-menu { --menu-text: #eeeeee; }",
                                              encoding="utf-8")
            (folder / "config.json").write_text(
                json.dumps({"menus": {"stylesheet": "menus.css"}}), encoding="utf-8")
            path = chromium_path()
            assert path is not None
            async with BrowserSession(path) as browser:
                await browser.navigate(instance.theme_url("playfield"))
                await browser.wait_for("document.body.dataset.ready === 'true'", timeout=90.0)
                await browser.evaluate(
                    "window.__placed = []; vpin.registerMenuFrame((places) => {"
                    " if (places) window.__placed.push(JSON.parse(JSON.stringify(places)));"
                    " return false; })")
                await browser.evaluate("vpin.toggleOverlay('menu')")
                await browser.wait_for(
                    "(() => { const f = document.getElementById('menu-frame');"
                    " return f && f.contentDocument && f.contentDocument.getElementById('vm-lines')"
                    " && window.__placed.length; })()", timeout=30.0)
                await browser.evaluate("vpin.setMenuLook({'--menu-text': '#123456'})")
                color = await browser.evaluate(
                    "getComputedStyle(document.getElementById('menu-frame').contentDocument"
                    ".querySelector('#vm-lines .line:not(.on)')).color")
                before = await browser.evaluate(
                    "window.__placed.at(-1).lines.findIndex((l) => l.selected)")
                await browser.evaluate("vpin.overlayHandlers.menu.forEach((h) => h('next'))")
                await browser.wait_for(
                    "window.__placed.at(-1).lines.findIndex((l) => l.selected) !== "
                    + str(before), timeout=10.0)
                placed = await browser.evaluate("JSON.stringify(window.__placed.at(-1))")
                return {"color": color, "placed": json.loads(placed)}

        with LiveInstance(self.root) as instance:
            seen = asyncio.run(go(instance))

        self.assertEqual(seen["color"], "rgb(18, 52, 86)")
        placed = seen["placed"]
        self.assertEqual(placed["overlay"], "menu")
        self.assertTrue(placed["lines"])
        strings = [value for value in _everything(placed) if isinstance(value, str)]
        self.assertEqual(strings, ["menu"], "the places hold numbers and flags, never a word")


def _everything(value):
    if isinstance(value, dict):
        for one in value.values():
            yield from _everything(one)
    elif isinstance(value, list):
        for one in value:
            yield from _everything(one)
    else:
        yield value
