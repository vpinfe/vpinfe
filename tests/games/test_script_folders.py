"""Protects: (b, c) the folders a table's script names are found, for an import and the API.

A missed folder is one an import leaves behind, and `declared` is what the API promises.

One script per way a table writes a folder: out in full, built from a name, from the
current directory, in an array, a loose track, a path the old way, a wildcard.
"""

from __future__ import annotations

import unittest

from common.games.formats import script_folders as sf
from common.games.formats.script_folders import folders_in
from common.games.tables import SCRIPT_FOLDERS_KEY, entry_from_parsed


class DmdTests(unittest.TestCase):
    def test_a_project_folder_written_out(self) -> None:
        found = folders_in('Set FlexDMD = CreateObject("FlexDMD.FlexDMD")\n'
                           'FlexDMD.ProjectFolder = "./MFDOOMDMD/"\n')

        self.assertEqual(found["dmd"], ["MFDOOMDMD"])

    def test_a_set_project_folder_call_takes_the_same_form(self) -> None:
        found = folders_in('UltraDMD.SetProjectFolder "Taxi.UltraDMD"')

        self.assertEqual(found["dmd"], ["Taxi.UltraDMD"])

    def test_a_folder_built_from_a_name_the_script_holds(self) -> None:
        found = folders_in('Const cGameName = "gotX"\n'
                           'FlexDMD.ProjectFolder = cGameName & ".FlexDMD"\n')

        self.assertEqual(found["dmd"], ["gotX.FlexDMD"])

    def test_the_current_directory_adds_nothing(self) -> None:
        found = folders_in('FlexDMD.ProjectFolder = curDir & "\\Skull.UltraDMD"')

        self.assertEqual(found["dmd"], ["Skull.UltraDMD"])

    def test_a_name_it_cannot_read_becomes_a_wildcard(self) -> None:
        found = folders_in('FlexDMD.ProjectFolder = GetThePath() & ".FlexDMD"')

        self.assertEqual(found["dmd"], ["*.FlexDMD"])

    def test_a_second_statement_on_the_line_is_read(self) -> None:
        colon = folders_in('a = "x" : d = "My.UltraDMD"\nUltraDMD.SetProjectFolder d')
        either = folders_in('If a Then d = "A.UltraDMD" Else d = "B.UltraDMD"\n'
                            'SetProjectFolder d')
        music = folders_in('If a Then PlayMusic "m\\x.mp3" Else PlayMusic "n\\y.mp3"')

        self.assertEqual(colon["dmd"], ["My.UltraDMD"])
        self.assertEqual(either["dmd"], ["A.UltraDMD", "B.UltraDMD"])
        self.assertEqual(music["music"], ["m", "n"])

    def test_a_broken_script_never_stops_the_read(self) -> None:
        wild = folders_in('FlexDMD.ProjectFolder = "a" & Chr(99999999)')
        chain = "\n".join([f"v{i} = v{i + 1} & v{i + 1}" for i in range(12) for _ in range(4)]
                          + ['v12 = "x"', "FlexDMD.ProjectFolder = v0"])

        self.assertEqual(wild["dmd"], ["a*"])
        self.assertIsInstance(folders_in(chain)["dmd"], list)

    def test_a_line_break_constant_adds_nothing_to_a_name(self) -> None:
        self.assertEqual(folders_in('FlexDMD.ProjectFolder = "A.FlexDMD" & vbCrLf')["dmd"],
                         ["A.FlexDMD"])

    def test_a_comment_is_not_a_call(self) -> None:
        found = folders_in('\' FlexDMD.ProjectFolder = "Old.FlexDMD"\n'
                           'FlexDMD.ProjectFolder = "New.FlexDMD"')

        self.assertEqual(found["dmd"], ["New.FlexDMD"])

    def test_a_script_that_says_nothing_names_nothing(self) -> None:
        self.assertEqual(folders_in("Sub Table1_Init\nEnd Sub"), sf.empty())
        self.assertEqual(folders_in(""), sf.empty())


class MusicTests(unittest.TestCase):
    def test_a_track_in_a_folder_names_the_folder(self) -> None:
        found = folders_in('PlayMusic "Zeppelin\\Kashmir.mp3"')

        self.assertEqual(found["music"], ["Zeppelin"])
        self.assertEqual(found["music_files"], [])

    def test_a_loose_track_is_a_file(self) -> None:
        found = folders_in('PlayMusic "DPIntro.mp3"')

        self.assertEqual(found["music_files"], ["DPIntro.mp3"])
        self.assertEqual(found["music"], [])

    def test_a_music_directory_names_the_folder(self) -> None:
        found = folders_in('Dim d: d = MusicDirectory("KISS")')

        self.assertEqual(found["music"], ["KISS"])

    def test_an_array_of_folders(self) -> None:
        found = folders_in('Dim a: a = Array("One", "Two")\nPlayMusic a(0) & "\\song.mp3"')

        self.assertEqual(found["music"], ["One", "Two"])

    def test_a_music_folder_is_never_a_wildcard(self) -> None:
        found = folders_in('PlayMusic Pick() & "\\song.mp3"')

        self.assertEqual(found["music"], [])

    def test_a_script_with_its_own_play_music_names_no_folder(self) -> None:
        found = folders_in('Sub PlayMusic(x)\nEnd Sub\nPlayMusic "Zeppelin\\a.mp3"')

        self.assertEqual(found["music"], [])

    def test_the_old_path_is_flagged(self) -> None:
        old = folders_in('PlayMusic Left(a, Len(a) - 6) & "..\\Music\\x.mp3"')
        plain = folders_in('PlayMusic "x.mp3"')

        self.assertTrue(old["old_music_path"])
        self.assertFalse(plain["old_music_path"])


class PupTests(unittest.TestCase):
    def test_the_pack_handed_to_the_player(self) -> None:
        found = folders_in('Set PuPlayer = CreateObject("PinUpPlayer.PinDisplay")\n'
                           'PuPlayer.Init pBackglass, "ledzeppelin"')

        self.assertEqual(found["pup"], ["ledzeppelin"])

    def test_a_pack_through_a_name_the_script_holds(self) -> None:
        found = folders_in('Const cPuPPack = "Hobbit"\nPuPlayer.Init pBackglass, cPuPPack')

        self.assertEqual(found["pup"], ["Hobbit"])


class MatchingTests(unittest.TestCase):
    def test_a_name_picks_the_folder_in_any_case(self) -> None:
        self.assertEqual(sf.folders_matching("mfdoomdmd", ["MFDOOMDMD", "Other"]), ["MFDOOMDMD"])

    def test_a_wildcard_counts_only_where_it_fits_one(self) -> None:
        self.assertEqual(sf.dmd_named(["*.FlexDMD"], ["got.FlexDMD", "a"]), ["got.FlexDMD"])
        self.assertEqual(sf.dmd_named(["*.FlexDMD"], ["got.FlexDMD", "x.FlexDMD"]), [])

    def test_a_written_out_name_picks_every_case_variant(self) -> None:
        self.assertEqual(sf.dmd_named(["Taxi"], ["Taxi"]), ["Taxi"])

    def test_a_suffix_marks_a_folder_as_dmd_content(self) -> None:
        self.assertTrue(sf.is_dmd_folder("Taxi.ultradmd"))
        self.assertTrue(sf.is_dmd_folder("got.FlexDMD"))
        self.assertFalse(sf.is_dmd_folder("pinmame"))


class StoredTests(unittest.TestCase):
    def test_a_stored_answer_is_made_whole(self) -> None:
        self.assertEqual(sf.tidy(None), sf.empty())
        self.assertEqual(sf.tidy({"dmd": ["A", 3], "old_music_path": "true"})["dmd"], ["A", "3"])
        self.assertTrue(sf.tidy({"old_music_path": "true"})["old_music_path"])
        self.assertEqual(sf.tidy({"dmd": "A"})["dmd"], [])

    def test_a_parse_is_kept_on_the_entry(self) -> None:
        entry = entry_from_parsed({"script_folders": {"dmd": ["A"]}})

        self.assertEqual(entry[SCRIPT_FOLDERS_KEY]["dmd"], ["A"])
        self.assertEqual(entry[SCRIPT_FOLDERS_KEY]["pup"], [])


if __name__ == "__main__":
    unittest.main()
