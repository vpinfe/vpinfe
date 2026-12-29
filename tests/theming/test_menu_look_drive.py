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


# Core builds the menu in idle time once the wheel is up. A test that needs the first open to
# build it itself, the way a press that comes before that finishes does, drops the built one.
BUILT = "document.getElementById('menu-frame') && !vpin._overlayBuilds.menu"
DROP_BUILT = ("document.getElementById('menu-frame').remove();"
              " document.getElementById('menu-frame-layer').remove();")


@unittest.skipIf(chromium_path() is None, "no Chromium on this machine")
class MenuOpensSettledDriveTests(TempTree):
    """Protects: (c) the first open showing the menu before its code panels, then growing."""

    BOOTS_PER_TEST = "One test, one instance."

    def test_the_first_menu_is_shown_at_its_final_size(self) -> None:
        write_game(self.root, "Alpha Table",
                   info={"Info": {"Name": "Alpha Table"}, "VPinFE": {}, "User": {}})

        async def go(instance: LiveInstance) -> list[str]:
            path = chromium_path()
            assert path is not None
            async with BrowserSession(path) as browser:
                await browser.navigate(instance.theme_url("playfield"))
                await browser.wait_for("document.body.dataset.ready === 'true'", timeout=90.0)
                await browser.evaluate(
                    "window.__seen = new Set(); setInterval(() => {"
                    " const f = document.getElementById('menu-frame');"
                    " if (!f || f.style.display !== 'block' || !f.contentDocument) return;"
                    " const l = f.contentDocument.getElementById('vm-lines');"
                    " const c = f.contentDocument.getElementById('vm-codes');"
                    " if (l) window.__seen.add(Math.round(l.getBoundingClientRect().y) + '/'"
                    " + (c && !c.hidden)); }, 4)")
                await browser.evaluate("vpin.toggleOverlay('menu')")
                await browser.wait_for("window.__seen.size > 0", timeout=30.0)
                await browser.evaluate("window.__shown = performance.now()")
                await browser.wait_for("performance.now() > window.__shown + 3000", timeout=30.0)
                return json.loads(await browser.evaluate("JSON.stringify([...window.__seen])"))

        with LiveInstance(self.root) as instance:
            seen = asyncio.run(go(instance))

        self.assertEqual(len(seen), 1, f"the menu moved after it was shown: {seen}")

    def _open_with_offer(self, delay_ms: int,
                         settle_ms: int) -> tuple[list[str], list[str], list[str]]:
        """Open the menu while the Record row's answer takes `delay_ms`; returns the
        positions seen while it was open, then the rows on the next open."""
        write_game(self.root, "Alpha Table",
                   info={"Info": {"Name": "Alpha Table"}, "VPinFE": {}, "User": {}})

        async def go(instance: LiveInstance) -> tuple[list[str], list[str], list[str]]:
            path = chromium_path()
            assert path is not None
            async with BrowserSession(path) as browser:
                await browser.navigate(instance.theme_url("playfield"))
                await browser.wait_for("document.body.dataset.ready === 'true'", timeout=90.0)
                await browser.wait_for(BUILT, timeout=30.0)
                await browser.evaluate(DROP_BUILT)
                await browser.evaluate(
                    "(() => { const was = vpin.callInternal.bind(vpin);"
                    " vpin.callInternal = async (method, ...args) => {"
                    f" if (method !== 'recording_offer') return was(method, ...args);"
                    f" await new Promise(done => setTimeout(done, {delay_ms}));"
                    " return { game_id: 'g', label: 'Record Missing Media',"
                    " choices: [{ existing: 'fill', label: 'Missing only' }] }; }; })()")
                await browser.evaluate(
                    "window.__rows = () => { const f = document.getElementById('menu-frame');"
                    " const d = f && f.contentDocument;"
                    " const l = d && d.getElementById('vm-lines');"
                    " return l ? [...l.children].map(c => c.textContent.trim()) : []; };"
                    "window.__seen = new Set(); setInterval(() => {"
                    " const f = document.getElementById('menu-frame');"
                    " if (!f || f.style.display !== 'block' || !f.contentDocument) return;"
                    " const l = f.contentDocument.getElementById('vm-lines');"
                    " if (l) window.__seen.add(Math.round(l.getBoundingClientRect().y) + '/'"
                    " + l.children.length); }, 4)")
                await browser.evaluate("vpin.toggleOverlay('menu')")
                await browser.wait_for("window.__seen.size > 0", timeout=30.0)
                first = await browser.evaluate("window.__rows()")
                await browser.evaluate("window.__shown = performance.now()")
                await browser.wait_for(
                    f"performance.now() > window.__shown + {settle_ms}", timeout=60.0)
                seen = json.loads(await browser.evaluate("JSON.stringify([...window.__seen])"))
                await browser.evaluate("vpin.toggleOverlay('menu')")
                await browser.evaluate("vpin.toggleOverlay('menu')")
                await browser.wait_for("window.__rows().length > 0", timeout=30.0)
                return seen, first, await browser.evaluate("window.__rows()")

        with LiveInstance(self.root) as instance:
            return asyncio.run(go(instance))

    def test_a_row_that_arrives_before_the_first_open_is_there_from_the_start(self) -> None:
        seen, first, _ = self._open_with_offer(delay_ms=400, settle_ms=2000)
        self.assertEqual(len(seen), 1, f"the menu moved after it was shown: {seen}")
        self.assertIn("Record Missing Media", first)

    def test_a_row_that_arrives_after_the_menu_is_open_waits_for_the_next_open(self) -> None:
        seen, first, again = self._open_with_offer(delay_ms=2500, settle_ms=5000)
        self.assertNotIn("Record Missing Media", first)
        self.assertEqual(len(seen), 1, f"the open menu changed size: {seen}")
        self.assertIn("Record Missing Media", again)

    def test_the_menu_is_built_before_the_first_press(self) -> None:
        write_game(self.root, "Alpha Table",
                   info={"Info": {"Name": "Alpha Table"}, "VPinFE": {}, "User": {}})

        async def go(instance: LiveInstance) -> str:
            path = chromium_path()
            assert path is not None
            async with BrowserSession(path) as browser:
                await browser.navigate(instance.theme_url("playfield"))
                await browser.wait_for("document.body.dataset.ready === 'true'", timeout=90.0)
                await browser.wait_for(BUILT, timeout=30.0)
                return await browser.evaluate(
                    "(() => { vpin.toggleOverlay('menu');"
                    " return document.getElementById('menu-frame').style.display; })()")

        with LiveInstance(self.root) as instance:
            shown = asyncio.run(go(instance))

        self.assertEqual(shown, "block", "the first press waited for the menu to load")

    def test_a_second_press_while_the_first_open_loads_does_not_close_it(self) -> None:
        write_game(self.root, "Alpha Table",
                   info={"Info": {"Name": "Alpha Table"}, "VPinFE": {}, "User": {}})

        async def go(instance: LiveInstance) -> list[str]:
            path = chromium_path()
            assert path is not None
            async with BrowserSession(path) as browser:
                await browser.navigate(instance.theme_url("playfield"))
                await browser.wait_for("document.body.dataset.ready === 'true'", timeout=90.0)
                await browser.wait_for(BUILT, timeout=30.0)
                await browser.evaluate(DROP_BUILT)
                # The menu holds its first show for the Record row's answer.  Holding that
                # answer keeps the open loading for as long as the two presses need.
                await browser.evaluate(
                    "(() => { const was = vpin.callInternal.bind(vpin);"
                    " window.__hold = new Promise(done => { window.__release = done; });"
                    " vpin.callInternal = async (method, ...args) => {"
                    " if (method === 'recording_offer') await window.__hold;"
                    " return was(method, ...args); }; })()")
                # A press is not waited on: the open it starts is the thing being held.
                await browser.evaluate("(() => { vpin.toggleOverlay('menu'); })()")
                await browser.wait_for("vpin._overlayLoading === 'menu'", timeout=30.0)
                await browser.evaluate("(() => { vpin.toggleOverlay('menu'); })()")
                await browser.evaluate("window.__release()")
                await browser.wait_for(
                    "document.getElementById('menu-frame')?.style.display === 'block'",
                    timeout=30.0)
                await browser.evaluate("window.__shown = performance.now()")
                await browser.wait_for("performance.now() > window.__shown + 2000", timeout=30.0)
                return json.loads(await browser.evaluate(
                    "JSON.stringify([document.getElementById('menu-frame').style.display,"
                    " vpin.overlay])"))

        with LiveInstance(self.root) as instance:
            shown, overlay = asyncio.run(go(instance))

        self.assertEqual((shown, overlay), ("block", "menu"), "the second press closed the menu")
