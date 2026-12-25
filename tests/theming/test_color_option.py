"""Protects: (b) a theme that declares a `color` option is handed a listed value or a #rrggbb."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from common.online import theme_service

SCHEMA = {"options": [
    {"key": "color", "name": "Color", "type": "color", "default": "#22c7d6",
     "options": [{"label": "Blue", "value": "#4a8dff"}]},
    {"key": "segments", "name": "Segment Color", "type": "color", "default": "theme",
     "options": [{"label": "Same as Theme", "value": "theme", "same_as": "color"},
                 {"label": "Orange", "value": "#ff6a14"}]}]}


class ColorOptionTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.theme_dir = root / "Reference"
        self.theme_dir.mkdir()
        (self.theme_dir / "options.json").write_text(json.dumps(SCHEMA), encoding="utf-8")
        (self.theme_dir / "manifest.json").write_text("{}", encoding="utf-8")
        for name, value in (("get_installed_theme_dir", lambda *_a, **_k: self.theme_dir),
                            ("declared_contract", lambda _dir: 2),
                            ("_folder_for", lambda *_a, **_k: "Reference")):
            patch = mock.patch.object(theme_service, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def _schema(self) -> dict:
        schema = theme_service.load_theme_option_schema("Reference")
        assert schema is not None
        return schema

    def test_the_theme_default_is_the_first_dot_unless_the_theme_lists_it(self) -> None:
        dots = self._schema()["options"][0]["options"]

        self.assertEqual([one["value"] for one in dots], ["#22c7d6", "#4a8dff"])
        self.assertEqual(dots[0]["label"], "Default")

    def test_a_dot_keeps_the_setting_it_wears(self) -> None:
        dots = self._schema()["options"][1]["options"]

        self.assertEqual(dots[0]["same_as"], "color")

    def test_a_listed_word_or_any_hex_color_is_kept_and_nothing_else(self) -> None:
        option = self._schema()["options"][1]

        self.assertEqual(theme_service._coerce_theme_option_value(option, "theme"), "theme")
        self.assertEqual(theme_service._coerce_theme_option_value(option, "#AB12ef"), "#ab12ef")
        for bad in ("red", "#abc", "#12345g"):
            with self.assertRaises(ValueError, msg=bad):
                theme_service._coerce_theme_option_value(option, bad)


if __name__ == "__main__":
    unittest.main()
