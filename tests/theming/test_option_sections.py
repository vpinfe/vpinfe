"""Protects: (b) a theme's `section` and `sections` words in options.json put settings behind
a line that starts closed or open, and a theme that names none is drawn as before."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from nicegui import ui

from common.online import theme_service
from manager.frontend import theme_shown, themes
from manager.kit import panel
from tests.theming.test_theme_shown_when import _PAGE, _ran, _settled

COLOR: dict[str, Any] = {"key": "color", "name": "Color", "type": "text", "group": "Look"}
CURVE: dict[str, Any] = {"key": "curve", "name": "Curve", "type": "text",
                         "section": "Advanced", "group": "Bars"}
SPACING: dict[str, Any] = {"key": "spacing", "name": "Spacing", "type": "text",
                           "section": "Advanced", "group": "Bars",
                           "shown": {"follows": "curve", "for": ["on"]}}
CLOSED = [{"name": "Advanced", "closed": True}]


class SchemaTests(unittest.TestCase):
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

    def _load(self, options: list[dict[str, Any]], **top: Any) -> dict[str, Any]:
        (self.theme_dir / "options.json").write_text(
            json.dumps({"options": options, **top}), encoding="utf-8")
        loaded = theme_service.load_theme_option_schema("Reference")
        assert loaded is not None
        return loaded

    def test_an_option_keeps_the_section_it_names_and_the_file_says_which_start_closed(
            self) -> None:
        loaded = self._load([COLOR, {**CURVE, "section": " Advanced "}], sections=CLOSED)
        self.assertEqual(["", "Advanced"], [one["section"] for one in loaded["options"]])
        self.assertEqual([{"name": "Advanced", "closed": True}], loaded["sections"])

    def test_a_section_the_file_does_not_list_is_open_and_one_no_option_names_is_dropped(
            self) -> None:
        loaded = self._load([COLOR, {**CURVE, "section": "More"}],
                            sections=[{"name": "Nothing", "closed": True}])
        self.assertEqual([{"name": "More", "closed": False}], loaded["sections"])

    def test_a_plain_name_lists_a_section_that_stays_open_and_order_follows_the_file(
            self) -> None:
        other = {**CURVE, "key": "other", "section": "Second"}
        loaded = self._load([other, CURVE], sections=["Advanced", {"name": "Second"}])
        self.assertEqual([("Advanced", False), ("Second", False)],
                         [(one["name"], one["closed"]) for one in loaded["sections"]])

    def test_a_theme_with_no_section_has_none(self) -> None:
        loaded = self._load([COLOR])
        self.assertEqual([], loaded["sections"])
        self.assertEqual("", loaded["options"][0]["section"])


class DrawnTests(unittest.TestCase):
    @staticmethod
    def _page(options: list[dict[str, Any]], wanted: dict[str, Any],
              sections: list[dict[str, Any]]) -> tuple[theme_shown.Shown, ui.element]:
        shown = theme_shown.Shown(options, wanted, sections)

        async def keep() -> bool:
            return True

        with _PAGE:
            holder = ui.element("div")
            with holder:
                panel.facts(ui, themes._rows(options, wanted, keep, shown=shown))
        shown.reconcile()
        return shown, holder

    @staticmethod
    def _wrapped(holder: ui.element) -> list[ui.element]:
        return [one for one in holder.descendants() if "manager-fact-group" in one.classes]

    def test_settings_with_no_section_come_first_and_are_never_wrapped(self) -> None:
        order = [(name, [one["key"] for one in members])
                 for name, members in themes._sectioned([CURVE, COLOR], ["Advanced"])]
        self.assertEqual([("", ["color"]), ("Advanced", ["curve"])], order)

        async def run() -> int:
            _shown, holder = self._page([COLOR], {"color": "x"}, [])
            found = len(self._wrapped(holder))
            holder.delete()
            return found

        self.assertEqual(0, _ran(run))

    def test_a_closed_section_hides_its_settings_until_it_is_opened_and_closed_again(
            self) -> None:
        async def run() -> list[bool]:
            shown, holder = self._page([COLOR, CURVE], {"color": "x", "curve": "y"}, CLOSED)
            wrapped = self._wrapped(holder)
            seen = [any(one.visible for one in wrapped if one is not wrapped[0])]
            seen.append(wrapped[0].visible)
            opener = next(one for one in holder.descendants()
                          if isinstance(one, ui.expansion))
            opener.set_value(True)
            await _settled()
            seen.append(all(one.visible for one in wrapped))
            opener.set_value(False)
            await _settled()
            seen.append(any(one.visible for one in wrapped[1:]))
            holder.delete()
            return seen

        self.assertEqual([False, True, True, False], _ran(run))

    def test_a_rule_still_hides_a_setting_in_an_open_section_and_its_heading_with_it(
            self) -> None:
        shown = theme_shown.Shown([CURVE, SPACING], {"curve": "off"}, [])
        self.assertFalse(shown.is_shown("spacing"))
        self.assertTrue(shown.is_shown("curve"))
        follows_color = {**SPACING, "shown": {"follows": "color", "for": ["on"]}}
        alone = theme_shown.Shown([follows_color, COLOR], {"color": "off"}, [])
        self.assertTrue(alone.hides("Bars", "Advanced"))

    def test_the_section_stays_as_it_was_left_when_the_page_is_drawn_again(self) -> None:
        kept: dict[str, bool] = {}
        theme_shown.Shown([CURVE], {}, CLOSED, opened=kept)
        self.assertEqual({"Advanced": False}, kept)
        kept["Advanced"] = True
        again = theme_shown.Shown([CURVE], {}, CLOSED, opened=kept)
        self.assertTrue(again._opened["Advanced"])

    def test_the_page_drawn_again_keeps_what_a_person_did_to_the_section(self) -> None:
        library = mock.Mock()
        library.theme_options.return_value = {
            "options": [COLOR, CURVE], "values": {}, "sections": CLOSED}
        library.config_waiting.return_value = {}
        state: dict[str, Any] = {}
        context = {"theme": {"key": "Reference"}, "library": library, "state": state,
                   "rebuild": mock.AsyncMock()}

        async def direct(callback: Any, *args: Any, **kwargs: Any) -> Any:
            return callback(*args, **kwargs)

        async def run() -> list[bool]:
            seen = []
            for opened in (True, None):
                with _PAGE:
                    holder = ui.element("div")
                    with holder:
                        await themes.settings_section(context)
                wrapped = self._wrapped(holder)
                if opened:
                    next(one for one in holder.descendants()
                         if isinstance(one, ui.expansion)).set_value(True)
                    await _settled()
                seen.append(all(one.visible for one in wrapped))
                holder.delete()
            return seen

        with mock.patch.object(themes.offload, "io", direct):
            self.assertEqual([True, True], _ran(run))


if __name__ == "__main__":
    unittest.main()
