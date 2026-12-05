"""Protects: (d) a PUP pack or music added by hand is placed where the table looks for it.

PuPlayer only looks in `pupvideos/<name>/`, and a script that plays `Zeppelin/one.mp3` looks in
`music/Zeppelin/`, so a pack or a set of tracks that lost its folder on the way in does not
play.  The `.opus` case is here because a folder holding one is not music without it.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from common.i18n import t
from common.uploads import arrival, asset_import_service
from common.uploads.asset_analyzer_service import analyze_path
from common.uploads.asset_import_service import (
    ImportPlan,
    build_import_plan,
    execute_import_plan,
)
from tests.support.library import fake_game, game_info
from tests.support.saved import save_record
from tests.support.swaps import library_of
from tests.support.uploads import blocked_reasons, make_zip


class _Game(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.game = self.root / "Foo (Bar 1999)"
        self.game.mkdir()
        (self.game / "Foo.vpx").write_bytes(b"x")
        self.source = self.root / "incoming"
        self.source.mkdir()

    def script_names(self, **named: list[str]) -> None:
        """The game's record, holding a table whose script names these folders."""
        table = {"id": "t1", "filename": "Foo.vpx", "script_folders": named}
        info = game_info("Foo", game_id="Foo00000001", tables={"t1": table})
        save_record(self.game / "Foo (Bar 1999).info", info)
        library_of(self, {"Foo00000001": fake_game(self.game, self.game.name, meta=info)})

    def drop(self, kind: str, *members: str, rom: str = "", picked: str = "") -> ImportPlan:
        for member in members:
            path = self.source / member
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"x" * 16)
        found = arrival.read(self.source, game_dir=self.game, asset_kind=kind, rom_name=rom)
        return arrival.plan(found, game_dir=self.game, picked_folder=picked)

    def landed(self, built: ImportPlan) -> set[str]:
        with mock.patch.object(asset_import_service, "refresh_game"):
            execute_import_plan(built, self.source)
        return {path.relative_to(self.game).as_posix()
                for path in self.game.rglob("*")
                if path.is_file() and path.suffix not in {".vpx", ".info"}}


class PackFolderTests(_Game):
    def test_a_pack_picked_as_a_folder_keeps_its_folder(self) -> None:
        built = self.drop("pup_pack", "ledzeppelin/screens.pup", "ledzeppelin/s1/a.mp4")

        self.assertEqual(self.landed(built), {"pupvideos/ledzeppelin/screens.pup",
                                              "pupvideos/ledzeppelin/s1/a.mp4"})

    def test_a_pack_found_inside_a_larger_drop_keeps_its_own_folder(self) -> None:
        make_zip(self.root / "drop.zip", ["Packs/Led Zeppelin/screens.pup",
                                          "Packs/Led Zeppelin/s1/a.mp4"])

        built = build_import_plan(analyze_path(self.root / "drop.zip"), game_dir=self.game)

        self.assertEqual([Path(item.destination).relative_to(self.game).as_posix()
                          for item in built.items], ["pupvideos/Led Zeppelin"])

    def test_two_packs_in_one_drop_each_have_a_place(self) -> None:
        make_zip(self.root / "drop.zip", ["one/screens.pup", "one/s/a.mp4",
                                          "two/screens.pup", "two/s/a.mp4"])

        built = build_import_plan(analyze_path(self.root / "drop.zip"), game_dir=self.game)

        self.assertEqual(sorted(Path(item.destination).name for item in built.items),
                         ["one", "two"])
        self.assertEqual(built.blocked, ())

    def test_a_pack_with_no_folder_takes_the_name_the_script_hands_puplayer(self) -> None:
        self.script_names(pup=["ledzeppelin"])

        built = self.drop("pup_pack", "screens.pup", "s1/a.mp4", rom="zep_l1")

        self.assertEqual(self.landed(built), {"pupvideos/ledzeppelin/screens.pup",
                                              "pupvideos/ledzeppelin/s1/a.mp4"})

    def test_a_pack_with_no_folder_and_no_name_in_the_script_takes_the_rom(self) -> None:
        self.script_names(pup=[])

        built = self.drop("pup_pack", "screens.pup", rom="zep_l1")

        self.assertEqual(self.landed(built), {"pupvideos/zep_l1/screens.pup"})

    def test_a_script_naming_two_packs_refuses_a_pack_with_no_folder(self) -> None:
        self.script_names(pup=["one", "two"])

        built = self.drop("pup_pack", "screens.pup", rom="zep_l1")

        self.assertEqual(built.items, ())
        self.assertEqual([one.reason for one in built.blocked],
                         [t("error.uploads.pack_needs_name")])

    def test_a_pack_with_no_folder_and_nothing_to_name_it_is_refused(self) -> None:
        built = self.drop("pup_pack", "screens.pup")

        self.assertEqual(built.items, ())
        self.assertIn("pup_pack", blocked_reasons(built))

    def test_a_pack_inside_a_folder_named_for_the_kind_is_not_nested_again(self) -> None:
        built = self.drop("pup_pack", "pupvideos/ledzeppelin/screens.pup",
                          "pupvideos/ledzeppelin/s1/a.mp4")

        self.assertEqual(self.landed(built), {"pupvideos/ledzeppelin/screens.pup",
                                              "pupvideos/ledzeppelin/s1/a.mp4"})

    def test_a_pack_inside_any_wrapping_folder_is_named_for_the_pack(self) -> None:
        built = self.drop("pup_pack", "Packs/Led Zeppelin/screens.pup",
                          "Packs/Led Zeppelin/s1/a.mp4")

        self.assertEqual(self.landed(built), {"pupvideos/Led Zeppelin/screens.pup",
                                              "pupvideos/Led Zeppelin/s1/a.mp4"})

    def test_packs_in_a_folder_named_for_the_kind_each_keep_their_folder(self) -> None:
        built = self.drop("pup_pack", "pupvideos/one/screens.pup", "pupvideos/two/screens.pup")

        self.assertEqual(self.landed(built), {"pupvideos/one/screens.pup",
                                              "pupvideos/two/screens.pup"})

    def test_a_pack_with_no_folder_and_nothing_to_name_it_says_why(self) -> None:
        built = self.drop("pup_pack", "screens.pup")

        self.assertEqual([one.reason for one in built.blocked],
                         [t("error.uploads.pack_needs_name")])

    def test_a_name_that_is_more_than_one_folder_is_not_used(self) -> None:
        self.script_names(pup=["../elsewhere"])

        built = self.drop("pup_pack", "screens.pup", rom="zep_l1")

        self.assertEqual(self.landed(built), {"pupvideos/zep_l1/screens.pup"})


class PickedFolderTests(_Game):
    """A folder chosen on this device is read from inside, so its name is not in the paths."""

    def test_a_picked_pack_keeps_the_name_of_its_folder(self) -> None:
        built = self.drop("pup_pack", "screens.pup", "s1/a.mp4", picked="ledzeppelin")

        self.assertEqual(self.landed(built), {"pupvideos/ledzeppelin/screens.pup",
                                              "pupvideos/ledzeppelin/s1/a.mp4"})

    def test_a_picked_folder_named_for_the_kind_adds_nothing_to_its_packs(self) -> None:
        built = self.drop("pup_pack", "one/screens.pup", "two/screens.pup", picked="pupvideos")

        self.assertEqual(self.landed(built), {"pupvideos/one/screens.pup",
                                              "pupvideos/two/screens.pup"})

    def test_a_picked_folder_of_several_packs_adds_nothing_to_them(self) -> None:
        built = self.drop("pup_pack", "one/screens.pup", "two/screens.pup", picked="Packs")

        self.assertEqual(self.landed(built), {"pupvideos/one/screens.pup",
                                              "pupvideos/two/screens.pup"})

    def test_picked_music_keeps_the_name_of_its_folder(self) -> None:
        built = self.drop("music", "one.mp3", "two.mp3", picked="Zeppelin")

        self.assertEqual(self.landed(built), {"music/Zeppelin/one.mp3", "music/Zeppelin/two.mp3"})

    def test_picked_music_keeps_its_name_when_everything_in_it_is_in_one_subfolder(self) -> None:
        built = self.drop("music", "Album/one.mp3", "Album/two.mp3", picked="Zeppelin")

        self.assertEqual(self.landed(built),
                         {"music/Zeppelin/Album/one.mp3", "music/Zeppelin/Album/two.mp3"})

    def test_a_picked_pack_is_named_for_the_one_folder_the_script_names(self) -> None:
        self.script_names(pup=["ledzeppelin"])

        built = self.drop("pup_pack", "screens.pup", picked="Led Zeppelin Pack")

        self.assertEqual(self.landed(built), {"pupvideos/ledzeppelin/screens.pup"})

    def test_picked_music_is_named_for_the_one_folder_the_script_names(self) -> None:
        self.script_names(music=["Zeppelin"])

        built = self.drop("music", "one.mp3", picked="Zeppelin Album")

        self.assertEqual(self.landed(built), {"music/Zeppelin/one.mp3"})

    def test_a_picked_folder_keeps_its_name_when_the_script_names_several(self) -> None:
        self.script_names(pup=["one", "two"], music=["One", "Two"])

        pack = self.drop("pup_pack", "screens.pup", picked="Chosen")

        self.assertEqual(self.landed(pack), {"pupvideos/Chosen/screens.pup"})

    def test_picked_music_the_script_plays_loose_keeps_its_name(self) -> None:
        self.script_names(music=["Zeppelin"], music_files=["one.mp3"])

        built = self.drop("music", "one.mp3", picked="Chosen")

        self.assertEqual(self.landed(built), {"music/Chosen/one.mp3"})

    def test_a_picked_music_folder_named_for_the_kind_stays_at_the_top(self) -> None:
        built = self.drop("music", "Artist/one.mp3", picked="Music")

        self.assertEqual(self.landed(built), {"music/Artist/one.mp3"})


class MusicFolderTests(_Game):
    def test_music_picked_as_a_folder_keeps_its_folder(self) -> None:
        built = self.drop("music", "Zeppelin/one.mp3", "Zeppelin/two.ogg")

        self.assertEqual(self.landed(built), {"music/Zeppelin/one.mp3", "music/Zeppelin/two.ogg"})

    def test_music_inside_a_folder_named_for_the_kind_is_not_nested_again(self) -> None:
        built = self.drop("music", "music/Zeppelin/one.mp3", "music/Zeppelin/two.ogg")

        self.assertEqual(self.landed(built), {"music/Zeppelin/one.mp3", "music/Zeppelin/two.ogg"})

    def test_music_in_a_deeper_folder_keeps_its_folders(self) -> None:
        built = self.drop("music", "Music/Artist/Album/one.mp3")

        self.assertEqual(self.landed(built), {"music/Artist/Album/one.mp3"})

    def test_music_with_no_folder_goes_where_the_script_plays_from(self) -> None:
        self.script_names(music=["Zeppelin"])

        built = self.drop("music", "one.mp3", "two.mp3")

        self.assertEqual(self.landed(built), {"music/Zeppelin/one.mp3", "music/Zeppelin/two.mp3"})

    def test_loose_tracks_stay_at_the_top_when_nothing_names_a_folder(self) -> None:
        built = self.drop("music", "one.mp3")

        self.assertEqual(self.landed(built), {"music/one.mp3"})

    def test_a_track_the_script_plays_from_the_top_stays_there(self) -> None:
        self.script_names(music=["Zeppelin"], music_files=["Intro.mp3"])

        built = self.drop("music", "intro.MP3")

        self.assertEqual(self.landed(built), {"music/intro.MP3"})

    def test_a_script_naming_two_folders_leaves_loose_tracks_at_the_top(self) -> None:
        self.script_names(music=["One", "Two"])

        built = self.drop("music", "one.mp3")

        self.assertEqual(self.landed(built), {"music/one.mp3"})


class OpusTests(_Game):
    def test_a_folder_with_an_opus_track_is_music(self) -> None:
        make_zip(self.root / "drop.zip", ["Zeppelin/one.opus", "Zeppelin/two.mp3"])

        found = analyze_path(self.root / "drop.zip")

        self.assertEqual([(asset.kind, asset.root) for asset in found.assets],
                         [("music", "Zeppelin")])


if __name__ == "__main__":
    unittest.main()
