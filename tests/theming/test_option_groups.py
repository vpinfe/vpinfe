"""Protects: (b) the `group` word in options.json names the heading a setting is listed under."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from common.online import theme_service
from manager.frontend import themes


class OptionGroupTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.theme_dir = Path(folder.name) / "Reference"
        self.theme_dir.mkdir()
        (self.theme_dir / "manifest.json").write_text('{"name": "Shown"}', encoding="utf-8")
        for name, value in (("get_installed_theme_dir", lambda *_a, **_k: self.theme_dir),
                            ("declared_contract", lambda _dir: 2),
                            ("_folder_for", lambda *_a, **_k: "Reference")):
            patch = mock.patch.object(theme_service, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def _load(self, *options: dict) -> list[dict]:
        schema = {"options": [{"key": f"k{i}", "type": "boolean", **one}
                              for i, one in enumerate(options)]}
        (self.theme_dir / "options.json").write_text(json.dumps(schema), encoding="utf-8")
        loaded = theme_service.load_theme_option_schema("Reference")
        assert loaded is not None
        return list(loaded["options"])

    def test_an_option_keeps_the_group_it_names(self) -> None:
        found = self._load({"group": " Look "}, {})
        self.assertEqual([one["group"] for one in found[:2]], ["Look", ""])

    def test_ungrouped_options_come_first_then_groups_in_the_order_met(self) -> None:
        options = [{"key": "a", "group": "B"}, {"key": "b"}, {"key": "c", "group": "A"},
                   {"key": "d", "group": "B"}]
        self.assertEqual([(g, [o["key"] for o in m]) for g, m in themes._grouped(options)],
                         [("", ["b"]), ("B", ["a", "d"]), ("A", ["c"])])

    def test_the_menu_look_choice_carries_the_theme_name(self) -> None:
        look = theme_service._menu_look_option("Shown")
        self.assertEqual(look["options"][0]["label"], "Shown")
        self.assertTrue(look["group"])
