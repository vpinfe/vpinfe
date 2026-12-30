"""Protects: (c) a panel redraw must not move the scroller while its rows are replaced, and
one that starts during another must not take the moved place as the person's own, which jumped
the settings panel in WebKit."""

from __future__ import annotations

import asyncio
import json
import unittest
from urllib.parse import quote

from manager.kit import scroll
from tests.support.browser_session import BrowserSession, chromium_path

PAGE = ("<!doctype html><html><body style='margin:0'>"
        "<div id='s' style='height:300px;overflow:auto'>"
        "<div id='c' style='height:3000px'></div></div></body></html>")

SELECTOR = json.dumps("#s")

# The content shrinks and grows back, as a redraw does, and a second redraw starts in between.
OVERLAP = f"""(async () => {{
  const s = document.getElementById('s'), c = document.getElementById('c');
  const frame = () => new Promise((go) => requestAnimationFrame(() => go()));
  s.scrollTop = 1000;
  {(scroll._STORE % SELECTOR)};
  let lowest = s.scrollTop;
  c.style.height = '400px';
  await frame();
  lowest = Math.min(lowest, s.scrollTop);
  {(scroll._STORE % SELECTOR)};
  c.style.height = '3000px';
  {(scroll._PUT % SELECTOR)};
  {(scroll._PUT % SELECTOR)};
  for (let i = 0; i < 20; i++) {{ await frame(); lowest = Math.min(lowest, s.scrollTop); }}
  return JSON.stringify({{lowest, now: s.scrollTop}});
}})()"""

# A redraw after the first one has finished starts from where the person is by then.
AFTERWARDS = f"""(async () => {{
  const s = document.getElementById('s');
  const frame = () => new Promise((go) => requestAnimationFrame(() => go()));
  s.scrollTop = 1000;
  {(scroll._STORE % SELECTOR)};
  {(scroll._PUT % SELECTOR)};
  for (let i = 0; i < 20; i++) await frame();
  s.scrollTop = 1800;
  {(scroll._STORE % SELECTOR)};
  s.scrollTop = 0;
  {(scroll._PUT % SELECTOR)};
  for (let i = 0; i < 20; i++) await frame();
  return s.scrollTop;
}})()"""


class HeldOverlapTests(unittest.TestCase):
    def _run(self, script: str):
        binary = chromium_path()
        if not binary:
            self.skipTest("no Chromium on this machine")

        async def drive():
            async with BrowserSession(binary) as browser:
                await browser.navigate("data:text/html," + quote(PAGE))
                await browser.wait_for("!!document.getElementById('s')")
                return await browser.evaluate(script)

        return asyncio.run(drive())

    def test_a_redraw_never_moves_the_scroller_and_a_second_one_keeps_the_place(self) -> None:
        answer = json.loads(self._run(OVERLAP))

        self.assertEqual(answer, {"lowest": 1000, "now": 1000})

    def test_a_redraw_after_the_first_one_has_finished_stores_the_new_place(self) -> None:
        self.assertEqual(self._run(AFTERWARDS), 1800)


if __name__ == "__main__":
    unittest.main()
