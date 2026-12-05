"""Protects: (a) a table's settings are read and written in the file Visual Pinball uses.

From the 10.9 line a profile in the launcher's Settings File puts `<table><profile>.ini`
first in the order Visual Pinball reads a table's settings, and it writes back to the file
it read. A setting saved anywhere else is ignored by the program that plays the table.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from apps.vpx.config import (
    SCOPE_ENTRY,
    SCOPE_FOLDER,
    VPXConfig,
    path_for,
    profile_of,
    table_layer,
)

KEY = "Backglass.BackglassOutput"
# `[Version] VPinball` is the line's digits and then the Rev: profiles arrive at Rev 6305.
WITH_PROFILES = "10906400"
WITHOUT_PROFILES = "10815353"


def _settings_file(profile: str | None, version: str | None = WITH_PROFILES) -> str:
    text = "[Backglass]\nBackglassOutput = 1\n\n"
    if profile is not None:
        text += f"[Global]\nProfileName = {profile}\n\n"
    if version is not None:
        text += f"[Version]\nVPinball = {version}\n"
    return text


class _Case(unittest.TestCase):
    def setUp(self) -> None:
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.app_ini = self.root / "VPinballX.ini"
        self.game = self.root / "Medieval Madness"
        self.game.mkdir()
        self.table = self.game / "MM (VPW 1.2).vpx"
        self.table.write_text("", encoding="utf-8")
        self.config = VPXConfig()
        self.launcher("cab")

    def launcher(self, profile: str | None, version: str | None = WITH_PROFILES) -> None:
        self.app_ini.write_text(_settings_file(profile, version), encoding="utf-8")
        self.settings = {"ini_path": str(self.app_ini)}

    def file(self, name: str, output: str = "0") -> Path:
        made = self.game / name
        made.write_text(f"[Backglass]\nBackglassOutput = {output}\n", encoding="utf-8")
        return made

    def layer(self) -> Path | None:
        return table_layer(str(self.table), profile_of(self.settings))

    def layer_found(self) -> Path:
        found = self.layer()
        assert found is not None
        return found

    def read(self, scope: str = SCOPE_ENTRY):
        return self.config.read(scope, str(self.table), self.settings)[KEY]


class ProfileOfTests(_Case):
    def test_it_is_the_name_the_settings_file_gives(self) -> None:
        self.assertEqual(profile_of(self.settings), "cab")

    def test_a_settings_file_naming_none_gives_none(self) -> None:
        self.launcher(None)

        self.assertEqual(profile_of(self.settings), "")

    def test_a_name_left_blank_gives_none(self) -> None:
        self.launcher("")

        self.assertEqual(profile_of(self.settings), "")

    def test_a_build_before_profiles_ignores_the_name_as_the_program_does(self) -> None:
        self.launcher("cab", WITHOUT_PROFILES)

        self.assertEqual(profile_of(self.settings), "")

    def test_the_1081_line_has_them_from_the_rev_that_added_them(self) -> None:
        for version, expected in (("10815436", ""), ("10816304", ""), ("10816305", "cab")):
            with self.subTest(version):
                self.launcher("cab", version)
                self.assertEqual(profile_of(self.settings), expected)

    def test_a_build_of_an_earlier_line_ignores_the_name_as_the_program_does(self) -> None:
        for version in ("10802052", "10705000"):
            with self.subTest(version):
                self.launcher("cab", version)
                self.assertEqual(profile_of(self.settings), "")

    def test_a_build_of_a_rev_not_known_is_taken_to_have_them(self) -> None:
        self.launcher("cab", None)

        self.assertEqual(profile_of(self.settings), "cab")

    def test_a_name_that_is_a_path_is_no_file_name(self) -> None:
        for name in ("../elsewhere", "a/b", "a\\b"):
            with self.subTest(name):
                self.launcher(name)
                self.assertEqual(profile_of(self.settings), "")

    def test_no_settings_file_gives_none(self) -> None:
        self.assertEqual(profile_of({"ini_path": str(self.root / "missing.ini")}), "")


class ReadOrderTests(_Case):
    def setUp(self) -> None:
        super().setUp()
        self.files = [self.file("MM (VPW 1.2)cab.ini"), self.file("MM (VPW 1.2).ini"),
                      self.file("Medieval Madnesscab.ini"), self.file("Medieval Madness.ini")]

    def test_each_file_is_read_in_turn_as_the_ones_before_it_go(self) -> None:
        for gone in self.files:
            with self.subTest(gone.name):
                self.assertEqual(self.layer(), gone)
                gone.unlink()
        self.assertIsNone(self.layer())

    def test_a_profile_file_is_matched_without_regard_to_case(self) -> None:
        for one in self.files[:2]:
            one.unlink()
        folder_profile = self.files[2]
        folder_profile.rename(self.game / "MEDIEVAL MADNESSCAB.INI")

        self.assertEqual(self.layer_found().name.lower(), "medieval madnesscab.ini")

    def test_a_table_profile_file_is_matched_without_regard_to_case(self) -> None:
        self.files[0].rename(self.game / "mm (vpw 1.2)CAB.ini")

        self.assertEqual(self.layer_found().name.lower(), "mm (vpw 1.2)cab.ini")

    def test_without_a_profile_the_profile_files_are_not_read(self) -> None:
        self.launcher(None)

        self.assertEqual(self.layer(), self.files[1])

    def test_on_a_build_before_profiles_the_profile_files_are_not_read(self) -> None:
        self.launcher("cab", WITHOUT_PROFILES)

        self.assertEqual(self.layer(), self.files[1])

    def test_a_value_is_the_one_in_the_file_read(self) -> None:
        self.files[0].write_text("[Backglass]\nBackglassOutput = 2\n", encoding="utf-8")

        found = self.read()
        self.assertEqual((found.value, found.scope), ("2", SCOPE_ENTRY))

    def test_the_file_a_profile_hides_is_what_clearing_falls_back_to(self) -> None:
        found = self.read()

        self.assertEqual((found.fallback, found.fallback_scope), ("0", SCOPE_ENTRY))

    def test_the_game_s_file_is_what_clearing_falls_back_to_once_the_table_has_none(self) -> None:
        for one in self.files[:2]:
            one.unlink()

        found = self.read()

        self.assertEqual(found.scope, SCOPE_FOLDER)
        self.assertEqual(self.config.held_for_table(str(self.table), self.settings)["scope"],
                         SCOPE_FOLDER)


class WriteTargetTests(_Case):
    def test_a_table_with_no_file_makes_the_profile_s(self) -> None:
        self.config.write(SCOPE_ENTRY, str(self.table), {KEY: "2"}, self.settings)

        self.assertEqual(sorted(p.name for p in self.game.glob("*.ini")),
                         ["MM (VPW 1.2)cab.ini"])
        self.assertEqual(self.read().value, "2")

    def test_a_table_that_follows_its_game_makes_the_profile_s_and_not_the_game_s(self) -> None:
        game = self.file("Medieval Madness.ini", "1")

        self.config.write(SCOPE_ENTRY, str(self.table), {KEY: "2"}, self.settings)

        self.assertEqual(sorted(p.name for p in self.game.glob("*.ini")),
                         ["MM (VPW 1.2)cab.ini", "Medieval Madness.ini"])
        self.assertIn("BackglassOutput = 1", game.read_text(encoding="utf-8"))

    def test_a_table_with_its_own_plain_file_keeps_writing_to_it(self) -> None:
        """Visual Pinball reads `<table>.ini` here, so a new file for the profile would
        split a file the program does not split."""
        own = self.file("MM (VPW 1.2).ini", "1")

        self.config.write(SCOPE_ENTRY, str(self.table), {KEY: "2"}, self.settings)

        self.assertEqual(sorted(p.name for p in self.game.glob("*.ini")), [own.name])
        self.assertEqual(self.read().value, "2")

    def test_a_profile_file_is_written_in_place(self) -> None:
        self.file("MM (VPW 1.2).ini", "1")
        profile = self.file("MM (VPW 1.2)cab.ini", "1")

        self.config.write(SCOPE_ENTRY, str(self.table), {KEY: "2"}, self.settings)

        self.assertEqual(self.read().value, "2")
        self.assertIn("BackglassOutput = 2", profile.read_text(encoding="utf-8"))
        self.assertIn("BackglassOutput = 1",
                      (self.game / "MM (VPW 1.2).ini").read_text(encoding="utf-8"))

    def test_what_is_written_is_read_back_as_the_value_in_force(self) -> None:
        """A write to a file the program ignores would read back as the old value."""
        for existing in ("MM (VPW 1.2)cab.ini", "MM (VPW 1.2).ini", "Medieval Madnesscab.ini",
                         "Medieval Madness.ini", None):
            with self.subTest(existing):
                for stale in self.game.glob("*.ini"):
                    stale.unlink()
                if existing:
                    self.file(existing, "1")

                self.config.write(SCOPE_ENTRY, str(self.table), {KEY: "2"}, self.settings)

                self.assertEqual(self.layer_found().read_text(encoding="utf-8").count("= 2"), 1)
                self.assertEqual(self.read().value, "2")

    def test_the_game_s_scope_never_makes_a_profile_file(self) -> None:
        self.assertEqual(path_for(SCOPE_FOLDER, str(self.table), self.settings),
                         self.game / "Medieval Madness.ini")

    def test_the_game_s_scope_is_the_game_s_profile_file_where_there_is_one(self) -> None:
        profile = self.file("Medieval Madnesscab.ini")

        self.assertEqual(path_for(SCOPE_FOLDER, str(self.table), self.settings), profile)

    def test_without_a_profile_it_is_as_before(self) -> None:
        self.launcher(None)

        self.assertEqual(path_for(SCOPE_ENTRY, str(self.table), self.settings),
                         self.game / "MM (VPW 1.2).ini")
        self.assertEqual(path_for(SCOPE_FOLDER, str(self.table), self.settings),
                         self.game / "Medieval Madness.ini")

    def test_on_a_build_before_profiles_it_is_as_before(self) -> None:
        self.launcher("cab", WITHOUT_PROFILES)
        self.file("MM (VPW 1.2)cab.ini", "1")

        self.config.write(SCOPE_ENTRY, str(self.table), {KEY: "2"}, self.settings)

        self.assertEqual(sorted(p.name for p in self.game.glob("*.ini")),
                         ["MM (VPW 1.2).ini", "MM (VPW 1.2)cab.ini"])

    def test_a_table_named_after_its_folder_has_one_file_for_both(self) -> None:
        named = self.game / "Medieval Madness.vpx"
        named.write_text("", encoding="utf-8")
        self.file("Medieval Madness.ini")

        self.assertTrue(self.config.shared_with_game(str(named), self.settings))

    def test_a_profile_file_is_not_shared_with_the_game(self) -> None:
        self.file("MM (VPW 1.2)cab.ini")
        self.file("Medieval Madness.ini")

        self.assertFalse(self.config.shared_with_game(str(self.table), self.settings))


class HeldForTableTests(_Case):
    def test_the_profile_s_file_is_the_table_s_own(self) -> None:
        self.file("MM (VPW 1.2)cab.ini")

        held = self.config.held_for_table(str(self.table), self.settings)

        self.assertEqual((held["scope"], held["keys"]), (SCOPE_ENTRY, [KEY]))

    def test_without_the_profile_it_is_not_there(self) -> None:
        self.file("MM (VPW 1.2)cab.ini")
        self.launcher("desk")

        held = self.config.held_for_table(str(self.table), self.settings)

        self.assertEqual((held["scope"], held["keys"]), ("", []))

    def test_table_options_are_listed_from_the_file_read(self) -> None:
        (self.game / "MM (VPW 1.2)cab.ini").write_text("[TableOption]\nLights = 1\n",
                                                       encoding="utf-8")

        groups = self.config.held_groups(str(self.table), self.settings)

        self.assertEqual([f.key for g in groups for f in g.settings], ["TableOption.Lights"])


class ProfileNameScopeTests(_Case):
    def test_it_is_not_offered_in_a_table_s_own_file(self) -> None:
        self.assertNotIn(SCOPE_ENTRY, self.config.scopes_for("Global.ProfileName"))


if __name__ == "__main__":
    unittest.main()
