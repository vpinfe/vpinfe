"""Protects: (b) a theme's choice pictures: what a theme may name, and what is served."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from common.online import theme_ops, theme_service
from tests.support.library import TempTree

OPTIONS = {"options": [
    {"key": "view", "name": "View", "type": "select", "default": "a",
     "options": [{"label": "A", "value": "a"}, {"label": "B", "value": "b"}]},
    {"key": "order", "name": "Order", "type": "select", "default": "x", "control": "tiles",
     "image_follows": "view",
     "options": [
         {"label": "X", "value": "x", "image": {"a": "art/x-a.png", "b": "art\\x-b.PNG"}},
         {"label": "Y", "value": "y", "image": "art/y.svg"},
         {"label": "Z", "value": "z", "image": "../outside.png"},
         {"label": "W", "value": "w", "image": "art/notes.txt"},
         {"label": "V", "value": "v", "image": "/etc/passwd.png"},
     ]},
]}


class PictureTests(TempTree):
    def setUp(self) -> None:
        super().setUp()
        self.theme = self.root / "Tiled"
        (self.theme / "art").mkdir(parents=True)
        (self.theme / "theme.json").write_text(json.dumps(OPTIONS), encoding="utf-8")
        (self.theme / "manifest.json").write_text("{}", encoding="utf-8")
        for name in ("x-a.png", "x-b.PNG", "y.svg", "notes.txt", "hidden.png"):
            (self.theme / "art" / name).write_bytes(b"x")
        (self.root / "outside.png").write_bytes(b"x")
        registry = mock.Mock()
        registry.is_installed.return_value = True
        registry.get_installed_folder.return_value = "Tiled"
        for patcher in (mock.patch.object(theme_service, "THEMES_DIR", self.root),
                        mock.patch.object(theme_ops, "_readable", return_value=registry)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def choices(self) -> dict:
        schema = theme_service.load_theme_option_schema("Tiled")
        assert schema is not None
        order = schema["options"][1]
        return {one["value"]: one.get("image") for one in order["options"]}

    def test_a_choice_keeps_a_picture_inside_the_theme_in_either_form(self) -> None:
        found = self.choices()

        self.assertEqual(found["x"], {"a": "art/x-a.png", "b": "art/x-b.PNG"})
        self.assertEqual(found["y"], "art/y.svg")

    def test_a_picture_that_leaves_the_theme_or_is_not_an_image_is_dropped(self) -> None:
        found = self.choices()

        for value in ("z", "w", "v"):
            self.assertIsNone(found[value])

    def test_the_setting_the_pictures_follow_is_kept(self) -> None:
        schema = theme_service.load_theme_option_schema("Tiled")
        assert schema is not None

        self.assertEqual(schema["options"][1]["image_follows"], "view")
        self.assertNotIn("image_follows", schema["options"][0])

    def test_only_a_picture_a_setting_names_is_served(self) -> None:
        self.assertEqual(theme_ops.option_picture("Tiled", "art/x-a.png"),
                         (self.theme / "art" / "x-a.png").resolve())
        self.assertEqual(theme_ops.option_picture("Tiled", "art/y.svg"),
                         (self.theme / "art" / "y.svg").resolve())
        for asked in ("art/hidden.png", "../outside.png", "art/../../outside.png",
                      "theme.json", "art/notes.txt", ""):
            self.assertIsNone(theme_ops.option_picture("Tiled", asked), asked)

    def test_a_named_picture_missing_from_the_folder_is_not_served(self) -> None:
        Path(self.theme / "art" / "y.svg").unlink()

        self.assertIsNone(theme_ops.option_picture("Tiled", "art/y.svg"))


if __name__ == "__main__":
    unittest.main()
