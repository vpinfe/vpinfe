"""Protects: (e) a Mac draws the frontend with WebKit unless it chooses Chrome, and every other
system keeps Chrome whatever the setting says.
"""

from __future__ import annotations

import configparser
import unittest
from collections.abc import Mapping
from unittest.mock import patch

from common.config import input_registry
from common.devices import browser_engine
from common.host import frontend_browser
from manager.settings import settings

AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko)"


def _store(engine: str | None) -> configparser.ConfigParser:
    store = configparser.ConfigParser()
    if engine is not None:
        store.read_dict({"browser": {"engine": engine}})
    return store


class InUseTests(unittest.TestCase):
    def test_a_mac_defaults_to_webkit(self) -> None:
        self.assertEqual(browser_engine.in_use(_store(None), platform="darwin"),
                         browser_engine.WEBKIT)

    def test_a_mac_follows_the_setting(self) -> None:
        self.assertEqual(browser_engine.in_use(_store("chromium"), platform="darwin"),
                         browser_engine.CHROMIUM)

    def test_a_word_that_is_not_an_engine_is_the_default(self) -> None:
        self.assertEqual(browser_engine.in_use(_store("gecko"), platform="darwin"),
                         browser_engine.WEBKIT)

    def test_no_other_system_reads_the_setting(self) -> None:
        for system in ("win32", "linux"):
            self.assertEqual(browser_engine.in_use(_store("webkit"), platform=system),
                             browser_engine.CHROMIUM)


class PageTests(unittest.TestCase):
    SCHEMA = [{"name": "browser", "options": [{"key": "engine"}]},
              {"name": "chromium", "options": [{"key": "path"}]}]

    def names(self, system: str, engine: str | None) -> list[str]:
        values = {"browser": {"engine": engine}} if engine else {}
        return [block["name"] for block in
                settings.with_engine(self.SCHEMA, {"system": system}, values)]

    def test_a_mac_on_webkit_shows_the_engine_and_not_the_chrome_settings(self) -> None:
        self.assertEqual(self.names("Darwin", None), ["browser"])

    def test_a_mac_on_chrome_shows_both(self) -> None:
        self.assertEqual(self.names("Darwin", "chromium"), ["browser", "chromium"])

    def test_another_system_shows_only_the_chrome_settings(self) -> None:
        self.assertEqual(self.names("Linux", "webkit"), ["chromium"])
        self.assertEqual(self.names("Windows", None), ["chromium"])


class SwitchWarningTests(unittest.TestCase):
    """A different engine can number a pad's buttons differently, so a player's own pad
    buttons are the only thing the engine choice asks about."""

    def asks(self, stored: Mapping[str, object], system: str = "Darwin") -> bool:
        blocks = settings.with_engine(PageTests.SCHEMA, {"system": system}, {"input": stored})
        return any(option.get("pads_bound") for block in blocks
                   for option in block.get("options") or [])

    def test_a_pad_button_of_their_own_asks(self) -> None:
        self.assertTrue(self.asks({"menu_select": ["pad:0/button:7"]}))
        self.assertTrue(self.asks({"menu_select": "key:Enter,pad:0/button:7"}))

    def test_the_shipped_bindings_and_keys_alone_do_not(self) -> None:
        shipped = {name: list(held) for name, held in input_registry.defaults().items()}
        self.assertFalse(self.asks(shipped))
        self.assertFalse(self.asks({"menu_select": ["key:Enter"]}))
        self.assertFalse(self.asks({}))

    def test_a_system_with_no_choice_never_asks(self) -> None:
        self.assertFalse(self.asks({"menu_select": ["pad:0/button:7"]}, system="Linux"))


class ReportTests(unittest.TestCase):
    def test_the_web_view_is_named_by_the_system_version(self) -> None:
        with patch("platform.mac_ver", return_value=("27.2.1", ("", "", ""), "")):
            self.assertEqual(frontend_browser._browser_name([], AGENT), "WebKit, macOS 27.2")

    def test_a_user_agent_with_no_engine_is_blank(self) -> None:
        self.assertEqual(frontend_browser._browser_name([], ""), "")


if __name__ == "__main__":
    unittest.main()
