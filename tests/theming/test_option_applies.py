"""Protects: (b) the `applies` word in options.json decides which settings a theme follows live."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from common.online import theme_service


def _schema(top: str | None, *options: dict) -> dict:
    schema: dict = {"options": [{"key": f"k{i}", "name": f"K{i}", "type": "boolean", **one}
                                for i, one in enumerate(options)]}
    if top is not None:
        schema["applies"] = top
    return schema


class OptionAppliesTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.theme_dir = Path(folder.name) / "Reference"
        self.theme_dir.mkdir()
        (self.theme_dir / "manifest.json").write_text("{}", encoding="utf-8")
        for name, value in (("get_installed_theme_dir", lambda *_a, **_k: self.theme_dir),
                            ("declared_contract", lambda _dir: 2),
                            ("_folder_for", lambda *_a, **_k: "Reference")):
            patch = mock.patch.object(theme_service, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def _applies(self, schema: dict) -> list[str]:
        (self.theme_dir / "options.json").write_text(json.dumps(schema), encoding="utf-8")
        loaded = theme_service.load_theme_option_schema("Reference")
        assert loaded is not None
        return [one["applies"] for one in loaded["options"]]

    def test_a_theme_that_says_nothing_waits_for_the_next_start(self) -> None:
        self.assertEqual(self._applies(_schema(None, {}, {})), ["windows", "windows"])

    def test_the_word_at_the_top_covers_every_option(self) -> None:
        self.assertEqual(self._applies(_schema("now", {}, {})), ["now", "now"])

    def test_an_option_says_it_for_itself_and_wins(self) -> None:
        self.assertEqual(self._applies(_schema("now", {"applies": "windows"}, {})),
                         ["windows", "now"])
        self.assertEqual(self._applies(_schema(None, {"applies": "now"}, {})),
                         ["now", "windows"])

    def test_a_word_it_does_not_know_waits(self) -> None:
        self.assertEqual(self._applies(_schema("sometime", {})), ["windows"])

    def test_menu_look_follows_a_change_at_once(self) -> None:
        self.assertEqual(theme_service._menu_look_option("Any")["applies"], "now")
