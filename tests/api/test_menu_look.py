"""Protects: (b) a theme changes the look of VPinFE's menus through one stylesheet and nothing else.

A theme names a `.css` file in its own folder under `menus.stylesheet`; a name that is not one,
or that leaves the folder, is ignored, and the person can turn the look off.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from common.media import theme_menus
from common.online import theme_service
from frontend import theme_api


def _theme(config: dict | None, *files: str) -> tuple[tempfile.TemporaryDirectory, Path]:
    held = tempfile.TemporaryDirectory()
    root = Path(held.name) / "Neon"
    root.mkdir()
    for name in files:
        target = root.joinpath(*name.split("/"))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("body {}", encoding="utf-8")
    if config is not None:
        (root / "config.json").write_text(json.dumps(config), encoding="utf-8")
    return held, root


def _naming(name: str) -> dict:
    return {"menus": {"stylesheet": name}}


class StylesheetTests(unittest.TestCase):
    def test_a_css_file_in_the_folder_is_used(self) -> None:
        held, root = _theme(None, "look/menus.css")
        self.addCleanup(held.cleanup)

        self.assertEqual(theme_menus.stylesheet(root, _naming("look/menus.css")), "look/menus.css")

    def test_a_name_that_leaves_the_folder_is_no_name(self) -> None:
        held, root = _theme(None)
        self.addCleanup(held.cleanup)
        (root.parent / "out.css").write_text("x", encoding="utf-8")

        self.assertEqual(theme_menus.stylesheet(root, _naming("../out.css")), "")

    def test_a_script_is_no_name(self) -> None:
        held, root = _theme(None, "menus.js")
        self.addCleanup(held.cleanup)

        self.assertEqual(theme_menus.stylesheet(root, _naming("menus.js")), "")

    def test_a_drive_letter_and_a_missing_file_are_no_name(self) -> None:
        held, root = _theme(None)
        self.addCleanup(held.cleanup)

        self.assertEqual(theme_menus.stylesheet(root, _naming("C:/menus.css")), "")
        self.assertEqual(theme_menus.stylesheet(root, _naming("menus.css")), "")


class AddressTests(unittest.TestCase):
    def _address(self, root: Path, chosen: dict) -> str:
        with mock.patch.object(theme_api, "get_theme_name", return_value=root.name), \
                mock.patch.object(theme_api, "resolve_theme_dir", return_value=root), \
                mock.patch.object(theme_api.theme_options, "load", return_value=chosen):
            return theme_api.get_menu_stylesheet(mock.Mock())

    def test_the_theme_s_look_is_the_address_of_its_stylesheet(self) -> None:
        held, root = _theme(_naming("menus.css"), "menus.css")
        self.addCleanup(held.cleanup)

        self.assertEqual(self._address(root, {}), "/themes/Neon/menus.css")

    def test_choosing_the_look_of_vpinfe_gives_no_address(self) -> None:
        held, root = _theme(_naming("menus.css"), "menus.css")
        self.addCleanup(held.cleanup)

        self.assertEqual(self._address(root, {"menus.look": "vpinfe"}), "")

    def test_a_theme_that_names_nothing_gives_no_address(self) -> None:
        held, root = _theme({}, "menus.css")
        self.addCleanup(held.cleanup)

        self.assertEqual(self._address(root, {}), "")


class OptionTests(unittest.TestCase):
    def _schema(self, root: Path) -> dict | None:
        with mock.patch.object(theme_service, "get_installed_theme_dir", return_value=root):
            return theme_service.load_theme_option_schema("Neon")

    def test_the_choice_appears_only_for_a_theme_with_a_stylesheet(self) -> None:
        held, root = _theme(_naming("menus.css"), "menus.css")
        self.addCleanup(held.cleanup)
        bare_held, bare = _theme({}, "menus.css")
        self.addCleanup(bare_held.cleanup)

        keys = [one["key"] for one in (self._schema(root) or {}).get("options", [])]

        self.assertEqual(keys, [theme_menus.LOOK_KEY])
        self.assertIsNone(self._schema(bare))
