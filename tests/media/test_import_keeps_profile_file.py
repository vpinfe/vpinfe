"""Protects: (a) a table's profile settings file is not renamed into the shared one on import.

A settings file whose name follows its table's after a dot is a profile's, and keeps what
follows; any other settings file becomes the table's own `<table>.ini`. Renaming a profile
file to `<table>.ini` would make Visual Pinball read it for every profile.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from apps.vpx.config import profile_split as _profile_split
from common.uploads.asset_analyzer_service import analyze_path
from common.uploads.asset_import_service import build_import_plan
from tests.support.library import fake_game, game_info
from tests.support.saved import save_record
from tests.support.swaps import library_of
from tests.support.uploads import make_zip


class ProfileSplitTests(unittest.TestCase):
    def test_a_name_that_follows_a_table_s_after_a_dot_is_its_profile(self) -> None:
        self.assertEqual(_profile_split("Foo 1.2.cab", ["Foo 1.2"]), ("Foo 1.2", ".cab"))

    def test_the_table_is_matched_without_regard_to_case(self) -> None:
        self.assertEqual(_profile_split("FOO.Desk", ["Foo"]), ("Foo", ".Desk"))

    def test_a_table_s_own_name_is_no_profile(self) -> None:
        self.assertEqual(_profile_split("Foo", ["Foo"]), ("", ""))

    def test_a_name_with_no_dot_after_the_table_is_no_profile(self) -> None:
        self.assertEqual(_profile_split("Foocab", ["Foo"]), ("", ""))

    def test_a_name_a_launcher_uses_is_a_profile_without_the_dot(self) -> None:
        self.assertEqual(_profile_split("Foocab", ["Foo"], ["cab"]), ("Foo", "cab"))
        self.assertEqual(_profile_split("Foocab", ["Foo"], ["desk"]), ("", ""))

    def test_a_dot_with_nothing_after_it_is_no_profile(self) -> None:
        self.assertEqual(_profile_split("Foo.", ["Foo"]), ("", ""))

    def test_the_longest_table_name_that_fits_is_the_one_it_belongs_to(self) -> None:
        self.assertEqual(_profile_split("Foo.Two.cab", ["Foo", "Foo.Two"]),
                         ("Foo.Two", ".cab"))

    def test_an_empty_table_name_matches_nothing(self) -> None:
        self.assertEqual(_profile_split("Foo.cab", [""]), ("", ""))


class ImportNamesTests(unittest.TestCase):
    def setUp(self) -> None:
        held = TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.tmp = Path(held.name)
        self.game_dir = self.tmp / "Foo (Bar 1999)"
        self.game_dir.mkdir()
        (self.game_dir / "Foo.vpx").write_bytes(b"x")
        info = game_info("Foo", game_id="Foo00000001", tables={
            "t1": {"id": "t1", "filename": "Foo.vpx"}})
        save_record(self.game_dir / "Foo (Bar 1999).info", info)
        library_of(self, {"Foo00000001": fake_game(self.game_dir, self.game_dir.name,
                                                   meta=info)})

    def _names(self, names: list[str], **options) -> dict[str, str]:
        zip_path = self.tmp / "drop.zip"
        make_zip(zip_path, names)
        plan = build_import_plan(analyze_path(zip_path), game_dir=self.game_dir, **options)
        return {Path(item.asset.entries[0].arcname).name: Path(item.destination).name
                for item in plan.items}

    def test_a_profile_file_arriving_with_its_table_keeps_its_profile(self) -> None:
        names = self._names(["Foo 1.2.vpx", "Foo 1.2.cab.ini", "Foo 1.2.ini"], add_table=True)

        self.assertEqual(names["Foo 1.2.cab.ini"], "Foo 1.2.cab.ini")
        self.assertEqual(names["Foo 1.2.ini"], "Foo 1.2.ini")

    def test_a_settings_file_that_is_not_a_table_s_becomes_the_table_s(self) -> None:
        names = self._names(["Foo 1.2.vpx", "settings.ini"], add_table=True)

        self.assertEqual(names["settings.ini"], "Foo 1.2.ini")

    def test_a_profile_file_of_another_name_than_the_table_arriving_is_the_table_s(self) -> None:
        names = self._names(["Foo 1.2.vpx", "Other.cab.ini"], add_table=True)

        self.assertEqual(names["Other.cab.ini"], "Foo 1.2.ini")

    def test_a_profile_file_dropped_on_a_game_goes_to_the_table_it_names(self) -> None:
        names = self._names(["Foo.cab.ini"])

        self.assertEqual(names["Foo.cab.ini"], "Foo.cab.ini")

    def test_a_name_a_launcher_uses_is_kept_where_the_dot_is_left_out(self) -> None:
        from unittest.mock import patch

        from tests.games.test_table_profile_carry import _launcher_with, _Store

        store = _Store(_launcher_with(self.tmp, "cab"))
        with patch("common.games.launchers.get_launcher_store", return_value=store):
            names = self._names(["Foo 1.2.vpx", "Foo 1.2cab.ini"], add_table=True)

        self.assertEqual(names["Foo 1.2cab.ini"], "Foo 1.2cab.ini")

    def test_a_new_game_keeps_a_profile_file_s_profile(self) -> None:
        zip_path = self.tmp / "new.zip"
        make_zip(zip_path, ["Taxi.vpx", "Taxi.cab.ini"])

        plan = build_import_plan(analyze_path(zip_path), allow_new_game=True,
                                 games_path=str(self.tmp / "library"))

        self.assertEqual(sorted(Path(item.destination).name for item in plan.items),
                         ["Taxi.cab.ini", "Taxi.vpx"])


if __name__ == "__main__":
    unittest.main()
