"""Protects: (c) a drop holding tables of two different games became one game.

A folder with Whirlwind and Twilight Zone in it was added as a single game named for the
first table, with the other game's table, backglass and art inside it.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from common.games.tables import table_filenames
from common.uploads import arrival, asset_import_service, upload_ops
from common.uploads.asset_analyzer_service import analyze_path
from common.uploads.asset_import_service import build_import_plan, execute_import_plan, games_of
from common.uploads.game_titles import belongs_to, game_groups, same_game
from tests.support.library import fake_game, game_info
from tests.support.saved import save_record, saved_record
from tests.support.swaps import library_of
from tests.support.uploads import make_zip

WHIRLWIND = "Whirlwind (Williams 1990)"
ZONE = "Twilight Zone (Bally 1993)"


class SameGameTests(unittest.TestCase):
    def test_another_table_of_one_title_is_the_same_game(self):
        for other in ("Foo VR", "Foo v2.1", "Foo (Bally 1990) VR", "Foo 1.2"):
            with self.subTest(other):
                self.assertTrue(same_game("Foo (Bally 1990)", other))

    def test_a_different_title_is_another_game(self):
        for other in ("Foo Fighters", "Bar", "Foo (Stern 2008)", "Foo (Bally 1991)"):
            with self.subTest(other):
                self.assertFalse(same_game("Foo (Bally 1990)", other))

    def test_two_makers_of_one_name_stay_apart_whatever_comes_first(self):
        self.assertEqual(game_groups(["Batman", "Batman (Data East 1991)", "Batman (Sega 1995)"]),
                         [[0, 1], [2]])


class BelongsToTests(unittest.TestCase):
    def test_a_leading_label_is_not_part_of_the_name(self):
        stems = [ZONE, WHIRLWIND]

        self.assertEqual(belongs_to(f"(Wheel) {WHIRLWIND}", stems), 1)
        self.assertEqual(belongs_to(f"[Logo] {ZONE}", stems), 0)
        self.assertIsNone(belongs_to("(Bally 1993)", stems))

    def test_a_closing_word_for_what_the_file_is_is_not_part_of_the_name(self):
        stems = ["Medieval Madness (Williams 1997) VPW v1.4", WHIRLWIND]

        self.assertEqual(belongs_to("Medieval Madness wheel", stems), 0)
        self.assertEqual(belongs_to("Whirlwind playfield video", stems), 1)
        self.assertIsNone(belongs_to("wheel", stems))


class _Held(unittest.TestCase):
    def setUp(self) -> None:
        held = TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.tmp = Path(held.name)
        for patched in (mock.patch.object(asset_import_service, "refresh_game"),
                        mock.patch("common.games.library_enrichment.read_one",
                                   return_value={})):
            patched.start()
            self.addCleanup(patched.stop)

    def _drop(self, *names: str) -> Path:
        zip_path = self.tmp / "drop.zip"
        make_zip(zip_path, list(names))
        return zip_path


class TwoTitlesTests(_Held):
    def _plan(self, zip_path: Path):
        return build_import_plan(analyze_path(zip_path), allow_new_game=True,
                                 games_path=str(self.tmp / "games"))

    def test_each_title_gets_its_own_folder_with_its_own_files(self):
        zip_path = self._drop(f"{WHIRLWIND}.vpx", f"{ZONE}.vpx", f"{ZONE}.directb2s")

        plan = self._plan(zip_path)

        where = {Path(item.asset.entries[0].arcname).name: Path(item.destination).parent.name
                 for item in plan.items}
        self.assertEqual(where, {f"{WHIRLWIND}.vpx": WHIRLWIND, f"{ZONE}.vpx": ZONE,
                                 f"{ZONE}.directb2s": ZONE})
        self.assertEqual(len(plan.also), 1)

    def test_both_games_are_written_each_holding_its_table(self):
        zip_path = self._drop(f"{WHIRLWIND}.vpx", f"{ZONE}.vpx", f"{ZONE}.directb2s")

        report = execute_import_plan(self._plan(zip_path), zip_path)

        games = [report, *report["also"]]
        self.assertEqual([Path(one["game_dir"]).name for one in games], [WHIRLWIND, ZONE])
        for one in games:
            folder = Path(one["game_dir"])
            self.assertTrue(one["new_game"])
            saved = saved_record(folder / f"{folder.name}.info")
            self.assertEqual(table_filenames(saved["tables"]), [f"{folder.name}.vpx"])
        self.assertTrue((self.tmp / "games" / ZONE / f"{ZONE}.directb2s").is_file())
        self.assertFalse((self.tmp / "games" / WHIRLWIND / f"{ZONE}.directb2s").exists())

    def test_every_table_of_one_title_stays_in_one_game(self):
        zip_path = self._drop(f"{ZONE}.vpx", f"{ZONE} VR.vpx", f"{ZONE} VR.directb2s")

        plan = self._plan(zip_path)

        self.assertEqual(plan.also, ())
        self.assertEqual({Path(item.destination).parent.name for item in plan.items}, {ZONE})

    def test_a_file_named_for_no_table_goes_with_the_first_game(self):
        zip_path = self._drop(f"{WHIRLWIND}.vpx", f"{ZONE}.vpx", "notes.txt")

        plan = self._plan(zip_path)

        parts = games_of(plan)
        self.assertEqual([len(one.items) for one in parts], [len(plan.items) - 1, 1])

    def test_a_taken_folder_stops_the_drop_before_anything_is_written(self):
        zip_path = self._drop(f"{WHIRLWIND}.vpx", f"{ZONE}.vpx")
        (self.tmp / "games" / ZONE).mkdir(parents=True)

        with self.assertRaises(ValueError):
            execute_import_plan(self._plan(zip_path), zip_path)

        self.assertFalse((self.tmp / "games" / WHIRLWIND).exists())

    def test_a_game_that_fails_partway_is_named_with_the_one_already_added(self):
        zip_path = self._drop(f"{WHIRLWIND}.vpx", f"{ZONE}.vpx")
        real = asset_import_service._extract_replace

        def fail_for_the_second(source, entry, dest):
            if ZONE in str(dest):
                raise OSError("disk full")
            return real(source, entry, dest)

        with mock.patch.object(asset_import_service, "_extract_replace",
                               side_effect=fail_for_the_second):
            with self.assertRaises(asset_import_service.GamesPartlyAddedError) as caught:
                execute_import_plan(self._plan(zip_path), zip_path)

        said = str(caught.exception)
        self.assertIn(f"Added {WHIRLWIND}", said)
        self.assertIn(f"Not added: {ZONE}", said)
        self.assertIn("disk full", str(caught.exception.__cause__))
        self.assertTrue((self.tmp / "games" / WHIRLWIND / f"{WHIRLWIND}.vpx").is_file())

    def test_leaving_out_every_file_of_a_game_leaves_the_game_out(self):
        zip_path = self._drop(f"{WHIRLWIND}.vpx", f"{ZONE}.vpx")
        plan = self._plan(zip_path)
        first = [number for number, item in enumerate(plan.items) if item.game == 0]

        narrowed = asset_import_service.select_plan_items(plan, first)
        report = execute_import_plan(narrowed, zip_path)

        self.assertEqual(narrowed.also, ())
        self.assertNotIn("also", report)
        self.assertFalse((self.tmp / "games" / ZONE).exists())

    def test_leaving_out_the_first_game_makes_the_next_one_the_plans_own(self):
        zip_path = self._drop(f"{WHIRLWIND}.vpx", f"{ZONE}.vpx")
        plan = self._plan(zip_path)
        second = [number for number, item in enumerate(plan.items) if item.game == 1]

        narrowed = asset_import_service.select_plan_items(plan, second)

        self.assertEqual({item.game for item in narrowed.items}, {0})
        self.assertEqual(Path(narrowed.game_dir).name, ZONE)
        self.assertEqual(narrowed.also, ())

    def test_naming_the_first_game_for_the_second_stops_before_anything_is_written(self):
        zip_path = self._drop(f"{WHIRLWIND}.vpx", f"{ZONE}.vpx")

        with self.assertRaises(ValueError):
            asset_import_service.select_plan_items(self._plan(zip_path), None, ZONE.lower())

        self.assertFalse((self.tmp / "games").exists())

    def test_each_game_can_be_named_and_a_game_left_out_keeps_its_own_name(self):
        zip_path = self._drop(f"{WHIRLWIND}.vpx", f"{ZONE}.vpx", f"{ZONE}.directb2s")
        plan = self._plan(zip_path)
        second = [number for number, item in enumerate(plan.items) if item.game == 1]

        named = asset_import_service.select_plan_items(
            plan, game_names={WHIRLWIND: "Whirlwind", ZONE: "Zone"})
        alone = asset_import_service.select_plan_items(
            plan, second, game_names={WHIRLWIND: "Whirlwind", ZONE: "Zone"})
        report = execute_import_plan(named, zip_path)

        self.assertEqual([Path(one["game_dir"]).name for one in (report, *report["also"])],
                         ["Whirlwind", "Zone"])
        self.assertTrue((self.tmp / "games" / "Zone" / f"{ZONE}.directb2s").is_file())
        self.assertEqual(Path(alone.game_dir).name, "Zone")

    def test_a_game_cannot_be_named_for_the_other_or_nothing(self):
        plan = self._plan(self._drop(f"{WHIRLWIND}.vpx", f"{ZONE}.vpx"))

        for names in ({WHIRLWIND: WHIRLWIND, ZONE: WHIRLWIND.lower()}, {WHIRLWIND: "<>:"}):
            with self.subTest(names), self.assertRaises(ValueError):
                asset_import_service.select_plan_items(plan, game_names=names)


class AFileNoNameTiesToAGameTests(_Held):
    def _planned(self, *assignments: dict):
        zip_path = self._drop(f"{WHIRLWIND}.vpx", f"{ZONE}.vpx", "IMG_2041.png")
        found = arrival.apply(arrival.read(zip_path, game_dir=None), list(assignments))
        return arrival.plan(found, allow_new_game=True, games_path=str(self.tmp / "games"))

    def _home_of(self, plan) -> int:
        return next(item.game for item in plan.items if item.member == "IMG_2041.png")

    def test_a_picture_with_no_game_in_its_name_starts_unplaced(self):
        found = arrival.read(self._drop(f"{WHIRLWIND}.vpx", f"{ZONE}.vpx", "IMG_2041.png"),
                             game_dir=None)

        self.assertEqual([one.member for one in found.unclaimed], ["IMG_2041.png"])

    def test_a_picture_named_for_a_game_starts_on_that_game(self):
        found = arrival.read(self._drop(f"{WHIRLWIND}.vpx", f"{ZONE}.vpx", f"{ZONE}.png",
                                        "IMG_2041.png"), game_dir=None)

        self.assertEqual({one.member: one.game for one in found.unclaimed},
                         {f"{ZONE}.png": ZONE, "IMG_2041.png": None})

    def test_it_goes_with_the_game_the_sender_names(self):
        for number, game in enumerate((WHIRLWIND, ZONE)):
            with self.subTest(game):
                plan = self._planned({"member": "IMG_2041.png", "kind": "media",
                                      "media_kind": "wheel", "game": game})

                self.assertEqual(self._home_of(plan), number)

    def test_with_no_game_named_it_goes_with_the_first(self):
        plan = self._planned({"member": "IMG_2041.png", "kind": "media",
                              "media_kind": "wheel"})

        self.assertEqual(self._home_of(plan), 0)


class AGameEachGetsItsOwnVpsEntryTests(_Held):
    ENTRIES = {"ww": {"id": "ww", "name": "Whirlwind", "manufacturer": "Williams", "year": 1990},
               "tz": {"id": "tz", "name": "Twilight Zone", "manufacturer": "Bally",
                      "year": 1993}}

    def setUp(self) -> None:
        super().setUp()
        patched = mock.patch.object(upload_ops, "find_vps_entry", self.ENTRIES.get)
        patched.start()
        self.addCleanup(patched.stop)

    def _plan(self):
        zip_path = self._drop("whirlwind.vpx", "tz.vpx")
        return build_import_plan(analyze_path(zip_path), allow_new_game=True,
                                 games_path=str(self.tmp / "games"))

    def test_a_chosen_entry_names_that_games_folder_unless_the_name_is_typed(self):
        names = upload_ops._folder_names({"game_vps": {"b": "tz"},
                                          "game_names": {"a": "Mine", "b": "Typed"}})
        self.assertEqual(names, {"a": "Mine", "b": "Typed"})
        names = upload_ops._folder_names({"game_vps": {"a": "ww", "b": "tz"},
                                          "game_names": {"b": "Typed"}})
        self.assertEqual(names, {"a": "Whirlwind (Williams 1990)", "b": "Typed"})

    def test_an_entry_that_is_not_in_the_list_is_refused(self):
        from common import service_errors
        with self.assertRaises(service_errors.RefusedError):
            upload_ops._entries_each({"game_vps": {"b": "nowhere"}})

    def test_the_entries_follow_the_games_that_are_left(self):
        plan = self._plan()
        second = [number for number, item in enumerate(plan.items) if item.game == 1]

        entries = {"tz": "x"}
        both = upload_ops._entries_kept(plan, entries)
        alone = upload_ops._entries_kept(
            asset_import_service.select_plan_items(plan, second), entries)

        self.assertEqual((both, alone), ((None, "x"), ("x",)))


class ATableOfAHeldGameDoesNotTakeTheDropTests(_Held):
    """Protects: (c) the other game's files went into the held game."""

    def _held_zone(self) -> Path:
        folder = self.tmp / "elsewhere" / ZONE
        folder.mkdir(parents=True)
        (folder / f"{ZONE}.vpx").write_bytes(b"x")
        meta = game_info("Twilight Zone", game_id="Zone00000001", tables={
            "t1": {"id": "t1", "filename": f"{ZONE}.vpx"}})
        save_record(folder / f"{ZONE}.info", meta)
        library_of(self, {"Zone00000001": fake_game(folder, folder.name, meta=meta)})
        return folder

    def test_a_drop_of_two_games_names_no_held_game(self):
        self._held_zone()
        zip_path = self._drop(f"{ZONE}.vpx", f"{WHIRLWIND}.vpx", f"{WHIRLWIND}.directb2s")

        said = upload_ops._analysis_to_dict(analyze_path(zip_path))

        self.assertEqual(said["names_game"], "")

    def test_each_game_is_planned_for_itself(self):
        held = self._held_zone()
        zip_path = self._drop(f"{ZONE}.vpx", f"{WHIRLWIND}.vpx", f"{WHIRLWIND}.directb2s")

        plan = build_import_plan(analyze_path(zip_path), allow_new_game=True,
                                 games_path=str(self.tmp / "games"))

        where = {Path(item.asset.entries[0].arcname).name: Path(item.destination).parent
                 for item in plan.items}
        self.assertEqual(Path(plan.game_dir), held)
        self.assertEqual(where[f"{WHIRLWIND}.vpx"].name, WHIRLWIND)
        self.assertEqual(where[f"{WHIRLWIND}.directb2s"].name, WHIRLWIND)
        self.assertNotEqual(where[f"{WHIRLWIND}.vpx"], held)

    def test_a_drop_of_the_held_game_alone_still_names_it(self):
        self._held_zone()
        zip_path = self._drop(f"{ZONE}.vpx", f"{ZONE} VR.vpx")

        said = upload_ops._analysis_to_dict(analyze_path(zip_path))

        self.assertEqual(said["names_game"], "Zone00000001")
