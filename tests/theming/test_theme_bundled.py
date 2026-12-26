"""Protects: (d) a first start with no connection has the default theme, and a copy that
lost a file is never placed, because the online check would then find it up to date.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from unittest import mock

from common.online import theme_bundled, theme_sources, theme_upgrade
from common.security import accepted
from tests.support import accepted as accepted_support
from tests.support.library import TempTree


class PlaceTests(TempTree):
    def setUp(self) -> None:
        super().setUp()
        accepted_support.isolated(self)
        self.bundled = self.root / "bundled_themes"
        self.themes = self.root / "frontend_themes"
        for name in ("THEMES_DIR", "BUNDLED_DIR"):
            patcher = mock.patch.object(theme_bundled, name,
                                        self.themes if name == "THEMES_DIR" else self.bundled)
            patcher.start()
            self.addCleanup(patcher.stop)
        (self.bundled / "Revolution" / "img").mkdir(parents=True)
        (self.bundled / "Revolution" / "manifest.json").write_text(
            json.dumps({"version": "2.0.0"}), encoding="utf-8")
        (self.bundled / "Revolution" / "img" / "back.png").write_bytes(b"png")
        theme_bundled.write_list(self.bundled, {"Revolution": "2.0.0"})

    def test_a_first_start_gets_the_theme_without_a_connection(self) -> None:
        self.assertEqual(theme_bundled.place(), ["Revolution"])

        self.assertEqual((self.themes / "Revolution" / "img" / "back.png").read_bytes(), b"png")
        self.assertEqual([one.name for one in self.themes.iterdir()], ["Revolution"])
        self.assertTrue(accepted.theme_accepted("Revolution", theme_sources.stock_list(),
                                                stock=False))

    def test_the_placed_theme_lets_the_windows_open_before_any_theme_list_is_read(self) -> None:
        (self.bundled / "Revolution" / "manifest.json").write_text(
            json.dumps({"version": "2.0.0", "min_vpinfe": "3.0"}), encoding="utf-8")
        theme_bundled.write_list(self.bundled, {"Revolution": "2.0.0"})
        with (mock.patch.object(theme_upgrade, "THEMES_DIR", self.themes),
              mock.patch.object(theme_upgrade, "_active_theme", return_value="Revolution")):
            self.assertFalse(theme_upgrade.settled(), "nothing installed yet")

            theme_bundled.place()

            self.assertTrue(theme_upgrade.settled())

    def test_a_theme_already_installed_is_left_as_it_is(self) -> None:
        (self.themes / "Revolution").mkdir(parents=True)
        (self.themes / "Revolution" / "theme.js").write_text("mine", encoding="utf-8")

        self.assertEqual(theme_bundled.place(), [])

        self.assertEqual([one.name for one in (self.themes / "Revolution").iterdir()],
                         ["theme.js"])

    def test_a_copy_that_lost_a_file_is_not_placed(self) -> None:
        (self.bundled / "Revolution" / "img" / "back.png").unlink()

        self.assertEqual(theme_bundled.place(), [])

        self.assertFalse((self.themes / "Revolution").exists())

    def test_a_copy_with_a_changed_file_is_not_placed(self) -> None:
        (self.bundled / "Revolution" / "img" / "back.png").write_bytes(b"other")

        self.assertEqual(theme_bundled.place(), [])

    def test_a_copy_that_fails_halfway_leaves_nothing_in_the_themes_folder(self) -> None:
        real = shutil.copytree

        def write_one_then_fail(source, destination, **kwargs):
            real(source / "img", Path(destination) / "img", **kwargs)
            raise OSError("disk full")

        with mock.patch.object(shutil, "copytree", side_effect=write_one_then_fail):
            self.assertEqual(theme_bundled.place(), [])

        self.assertEqual(list(self.themes.iterdir()), [])

    def test_a_checkout_with_no_list_places_nothing(self) -> None:
        (self.bundled / theme_bundled.LIST_NAME).unlink()

        self.assertEqual(theme_bundled.place(), [])
        self.assertFalse(self.themes.exists())

