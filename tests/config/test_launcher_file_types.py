"""Protects: (a) a type taken off a launcher and put back leaves the table's own record as it was.

Which files are tables, which Generic launcher plays one, and what VPS is asked for, all
follow the file types a Generic launcher lists.
"""

from __future__ import annotations

import unittest
from unittest.mock import patch

from common import apps
from common.apps import file_types
from common.games import launchers, table_types, tables
from tests.support.library import TempTree
from tests.support.saved import saved_record


def _generic(launcher_id: str, kinds=(), **kwargs) -> launchers.Launcher:
    return launchers.Launcher(launcher_id=launcher_id, app="generic", display_name=launcher_id,
                              settings={file_types.KEY: list(kinds)}, **kwargs)


def _listing(*kinds: str):
    return patch.object(apps, "_generic_types", lambda: tuple(kinds))


class ParseTests(unittest.TestCase):
    def test_a_type_is_the_same_however_it_is_typed(self) -> None:
        for typed in ("fpt", "FPT", ".fpt", "*.fpt", " .Fpt "):
            with self.subTest(typed=typed):
                self.assertEqual(file_types.parse(typed), ".fpt")

    def test_what_is_not_a_type_is_nothing(self) -> None:
        for typed in ("", ".", "*", "a b", "a/b", "a\\b", "*.f*"):
            with self.subTest(typed=typed):
                self.assertEqual(file_types.parse(typed), "")

    def test_a_stored_list_reads_clean_in_order_without_repeats(self) -> None:
        self.assertEqual(file_types.clean(["FPT", ".vpt", "fpt", "a b", ""]), [".fpt", ".vpt"])

    def test_a_stored_value_that_is_not_a_list_is_empty(self) -> None:
        stored: object
        for stored in (None, "fpt", 3, {}):
            with self.subTest(stored=stored):
                self.assertEqual(file_types.clean(stored), [])


class DefaultByTypeTests(unittest.TestCase):
    def test_a_type_goes_to_the_first_enabled_launcher_listing_it(self) -> None:
        held = [_generic("plain"), _generic("one", [".fpt"]), _generic("two", [".fpt"])]

        self.assertEqual(launchers.default_for("generic", held, "Taxi.FPT"), held[1])

    def test_a_type_nobody_enabled_lists_plays_with_none(self) -> None:
        held = [_generic("plain"), _generic("one", [".fpt"], enabled=False)]

        self.assertIsNone(launchers.default_for("generic", held, "Taxi.fpt"))

    def test_an_unlisted_type_and_no_file_go_to_the_launcher_without_types(self) -> None:
        held = [_generic("one", [".fpt"]), _generic("plain")]

        self.assertEqual(launchers.default_for("generic", held, "Taxi.zzz"), held[1])
        self.assertEqual(launchers.default_for("generic", held), held[1])

    def test_with_every_launcher_listing_types_the_first_enabled_one_takes_the_rest(self) -> None:
        held = [_generic("off", [".a"], enabled=False), _generic("one", [".fpt"])]

        self.assertEqual(launchers.default_for("generic", held, "Taxi.zzz"), held[1])

    def test_the_longest_type_wins(self) -> None:
        held = [_generic("gz", [".gz"]), _generic("tar", [".tar.gz"])]

        self.assertEqual(launchers.default_for("generic", held, "x.tar.gz"), held[1])

    def test_a_table_naming_its_own_launcher_gets_it(self) -> None:
        held = [_generic("one", [".fpt"]), _generic("two")]

        got = launchers.launcher_for_entry("generic", "t1", held, {"t1": "two"}, "Taxi.fpt")

        self.assertEqual(got, held[1])


class WhatPlaysATypeTests(unittest.TestCase):
    def test_visual_pinball_keeps_a_type_it_plays_when_generic_lists_it_too(self) -> None:
        with _listing(".vpx", ".fpt"):
            self.assertEqual(getattr(apps.app_for("Taxi.vpx"), "id", ""), "vpx")
            self.assertEqual(getattr(apps.app_for("Taxi.fpt"), "id", ""), "generic")

    def test_a_type_nobody_lists_is_claimed_by_no_app(self) -> None:
        with _listing():
            self.assertIsNone(apps.app_for("Taxi.fpt"))

    def test_an_extension_is_told_every_type_played_here_once(self) -> None:
        from common.extensions.context import ExtensionApps

        with _listing(".fpt", ".vpx"):
            found = ExtensionApps("quiet", ()).suffixes()

        self.assertEqual(found.count(".vpx"), 1)
        self.assertIn(".fpt", found)


class VpsFormatTests(unittest.TestCase):
    def test_the_format_follows_the_file_type(self) -> None:
        self.assertEqual(apps.vps_format_of_kind(".vpx"), "VPX")
        self.assertEqual(apps.vps_format_of_kind(".vpt"), "VP9")
        self.assertEqual(apps.vps_format_of_kind(".fpt"), "FP")
        self.assertEqual(apps.vps_format_of_kind(".zzz"), "")

    def test_a_launcher_with_no_types_or_a_type_with_no_format_opens_every_release(self) -> None:
        self.assertEqual(launchers.playable_formats([_generic("a")]), ())
        self.assertEqual(launchers.playable_formats([_generic("a", [".fpt", ".zzz"])]), ())

    def test_listed_types_narrow_the_release_to_their_formats(self) -> None:
        self.assertEqual(launchers.playable_formats([_generic("a", [".fpt", ".vpt"])]),
                         ("FP", "VP9"))


class TableTypesTests(unittest.TestCase):
    def test_what_is_not_usually_a_table_covers_archives_and_media(self) -> None:
        found = table_types.not_usually_a_table()

        for kind in (".zip", ".png", ".directb2s"):
            self.assertIn(kind, found)
        self.assertNotIn(".fpt", found)

    def test_tables_are_counted_by_the_type_they_play_as(self) -> None:
        held = [_generic("a", [".fpt", ".vpt"])]
        files = [("generic", "A.fpt"), ("generic", "B.FPT"), ("generic", "C.vpt"),
                 ("vpx", "D.vpx"), ("generic", "E.zzz")]

        self.assertEqual(table_types.tables_of_each_kind(files, held), {".fpt": 2, ".vpt": 1})


class ATypeTakenOffAndPutBackTests(TempTree):
    NAME = "Taxi (Williams 1988)"

    def test_a_table_file_is_a_table_on_every_system_while_its_type_is_listed(self) -> None:
        with _listing(".fpt"):
            self.assertEqual(tables.table_names(["Taxi.FPT", "Taxi.txt"]), ["Taxi.FPT"])

    def test_the_record_beside_the_table_is_untouched_while_the_type_is_off(self) -> None:
        from tests.support.library import write_game

        folder = write_game(self.root, self.NAME, info={"Info": {"Name": "Taxi"}}, vpx=False,
                            files={"Taxi.fpt": b"fpt"})
        record = folder / f"{self.NAME}.info"
        before = saved_record(record)

        with _listing():
            self.assertEqual(tables.table_names(["Taxi.fpt"]), [])
            self.assertTrue(tables.is_game_folder(folder))
        with _listing(".fpt"):
            self.assertEqual(tables.table_names(["Taxi.fpt"]), ["Taxi.fpt"])

        self.assertEqual(saved_record(record), before)


if __name__ == "__main__":
    unittest.main()
