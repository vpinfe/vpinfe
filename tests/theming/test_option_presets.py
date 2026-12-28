"""Protects: (a) what a person kept beside a theme's presets (their own look, their saved
presets) is stored outside the theme's package, is never handed to the theme as a setting,
and survives every other write to that theme's settings."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from common.config.config_store import ConfigStore
from common.online import theme_service
from common.settings import config_service, theme_options

OPTIONS: list[dict[str, Any]] = [
    {"key": "color", "name": "Color", "type": "text", "default": "red"},
    {"key": "style", "name": "Style", "type": "select", "default": "a",
     "options": [{"label": "A", "value": "a"}, {"label": "B", "value": "b"}]},
    {"key": "size", "name": "Size", "type": "number", "default": 3},
]
PRESETS = [
    {"id": "one", "name": "One", "image": "one.webp", "values": {"color": "blue", "style": "b"}},
    {"name": "Two", "image": "../outside.png", "values": {"color": "green", "gone": 1}},
    {"name": "Three", "values": {"style": "zzz"}},
    {"name": "", "values": {"color": "x"}},
]


class _Themed(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.theme_dir = root / "Reference"
        self.theme_dir.mkdir()
        (self.theme_dir / "manifest.json").write_text('{"name": "Shown"}', encoding="utf-8")
        (self.theme_dir / "one.webp").write_bytes(b"x")
        (root / "outside.png").write_bytes(b"x")
        (self.theme_dir / "options.json").write_text(
            json.dumps({"options": OPTIONS, "presets": PRESETS}), encoding="utf-8")
        self.config_file = root / "vpinfe.json"
        for target, name, value in (
                (theme_service, "get_installed_theme_dir", lambda *_a, **_k: self.theme_dir),
                (theme_service, "declared_contract", lambda _dir: 2),
                (theme_service, "_folder_for", lambda *_a, **_k: "Reference"),
                (config_service, "get_ini_config", lambda: ConfigStore(self.config_file))):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def stored(self) -> dict[str, Any]:
        return json.loads(self.config_file.read_text(encoding="utf-8"))["theme_options"]


class DeclaredTests(_Themed):
    def test_a_preset_keeps_only_what_the_theme_can_hold_and_a_picture_inside_its_folder(
            self) -> None:
        loaded = theme_service.load_theme_option_schema("Reference")
        assert loaded is not None
        self.assertEqual(
            [{"id": "one", "name": "One", "image": "one.webp",
              "values": {"color": "blue", "style": "b"}},
             {"id": "Two", "name": "Two", "image": "", "values": {"color": "green"}}],
            loaded["presets"])


class PresetGroupsTests(unittest.TestCase):
    OPTIONS = [
        {"key": "a", "group": "Look", "section": ""},
        {"key": "b", "group": "Playfield", "section": ""},
        {"key": "c", "group": "Score View", "section": ""},
        {"key": "d", "group": "Motion", "section": "Advanced"},
    ]

    def test_a_theme_that_lists_none_gets_the_groups_its_presets_set(self) -> None:
        presets = [{"values": {"a": 1}}, {"values": {"c": 2, "d": 3}}]
        self.assertEqual(["Look", "Score View"],
                         theme_service._preset_groups(None, self.OPTIONS, presets))

    def test_a_listed_group_is_kept_unless_the_theme_has_none_such_or_it_is_in_a_section(
            self) -> None:
        self.assertEqual(["Look", "Playfield"], theme_service._preset_groups(
            ["Look", "Playfield", "Nowhere", "Motion"], self.OPTIONS, []))


class KeptTests(_Themed):
    KEPT: dict[str, Any] = {
        "custom": {"color": "pink", "gone": 1},
        "saved": [{"name": "Mine", "values": {"color": "teal", "size": 5, "gone": 1}},
                  {"name": "", "values": {"color": "x"}},
                  {"name": "Mine", "values": {"size": 7}}]}

    def test_what_is_kept_comes_back_checked_and_a_repeated_name_replaces_the_earlier(
            self) -> None:
        kept = theme_service.save_theme_presets("Reference", self.KEPT)
        self.assertEqual({"color": "pink"}, kept["custom"])
        self.assertEqual([{"name": "Mine", "values": {"size": 7}}], kept["saved"])

    def test_it_is_never_among_the_values_a_theme_is_given(self) -> None:
        theme_service.save_theme_presets("Reference", self.KEPT)
        theme_service.save_theme_option_values("Reference", {"color": "red"})
        self.assertEqual({"color": "red"}, theme_options.load("Reference"))
        self.assertNotIn("$presets", theme_service.get_theme_option_values("Reference"))

    def test_saving_the_values_or_writing_them_through_the_config_leaves_it(self) -> None:
        theme_service.save_theme_presets("Reference", self.KEPT)
        theme_service.save_theme_option_values("Reference", {"color": "red", "size": 4})
        config_service.put_theme_options({"Reference": {"color": "gold"}})
        kept = theme_service.get_theme_presets("Reference")
        self.assertEqual({"color": "pink"}, kept["custom"])
        self.assertEqual("Mine", kept["saved"][0]["name"])
        self.assertEqual({"color": "gold"}, theme_options.load("Reference"))

    def test_saving_presets_leaves_the_values_as_they_were(self) -> None:
        theme_service.save_theme_option_values("Reference", {"color": "red"})
        theme_service.save_theme_presets("Reference", self.KEPT)
        self.assertEqual({"color": "red"}, theme_options.load("Reference"))
        self.assertIn("$presets", self.stored()["Reference"])

    def test_an_empty_entry_written_through_the_config_still_leaves_it(self) -> None:
        theme_service.save_theme_presets("Reference", self.KEPT)
        config_service.put_theme_options({"Reference": {}})
        self.assertEqual("Mine", theme_service.get_theme_presets("Reference")["saved"][0]["name"])

    def test_it_comes_through_a_copied_setup_checked_like_any_other_write(self) -> None:
        coerced = theme_service.coerce_option_values(
            "Reference", {"color": "red", "$presets": self.KEPT})
        self.assertEqual({"color": "pink"}, coerced["$presets"]["custom"])
        self.assertEqual([{"name": "Mine", "values": {"size": 7}}], coerced["$presets"]["saved"])


class PictureTests(_Themed):
    def test_a_picture_is_only_a_file_inside_the_theme(self) -> None:
        self.assertIsNotNone(theme_service.preset_picture_path(self.theme_dir, "one.webp"))
        for named in ("../outside.png", "a\0.png", "/etc/x.png", "missing.png"):
            self.assertIsNone(theme_service.preset_picture_path(self.theme_dir, named), named)


if __name__ == "__main__":
    unittest.main()
