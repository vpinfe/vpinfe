"""A Missing asset row in the panel opens the same dialog the Assets page does."""

from __future__ import annotations

import unittest
from unittest import mock

from manager.kit import data, panel
from manager.library import mediasource
from manager.workbench import game_assets, game_table

CONTEXT = {"rebuild": object()}


def _opens(kind: str):
    with mock.patch.object(panel, "action") as action:
        game_table._add_action(CONTEXT, kind)
    if not action.called:
        return None
    return action.call_args.args[1].func


class PanelAssetAddTests(unittest.TestCase):
    def test_a_whole_folder_kind_opens_the_folder_dialog(self) -> None:
        for kind in ("music", "pup_pack", "alt_sound", "alt_color", "rom", "dmd_content"):
            self.assertIs(_opens(kind), mediasource.open_folder_sources, kind)

    def test_a_file_vpx_finds_by_name_opens_the_slot_dialog(self) -> None:
        for kind in ("backglass", "b2spro", "ini", "pov", "scv", "nix"):
            self.assertIs(_opens(kind), mediasource.open_asset_sources, kind)

    def test_authors_notes_open_the_notes_dialog(self) -> None:
        self.assertIs(_opens("readme"), mediasource.open_notes_sources)

    def test_a_kind_the_assets_page_offers_nothing_for_gets_no_add(self) -> None:
        self.assertIsNone(_opens("table"))

    def test_alt_color_and_alt_sound_have_a_row_to_add_from(self) -> None:
        folder = {"alt_color": {"present": False}, "alt_sound": {"present": False}}

        self.assertEqual(folder, game_assets._only_kept(folder, data._kept_of({})["asset"]))


class DmdRowTests(unittest.TestCase):
    def _row(self, flex: dict | None, kept: tuple[str, ...] = ("dmd_content",)):
        library = mock.Mock()
        library.kept_kinds.return_value = {"asset": set(kept)}
        table = {"dependencies": {"flexdmd": flex}} if flex is not None else {}
        with mock.patch.object(game_table, "_state") as state, \
                mock.patch.object(game_table, "_with_add") as with_add:
            shown = game_table._dmd_state({"library": library}, table)
        return shown, state, with_add

    def test_a_table_that_never_reads_a_dmd_has_no_row(self) -> None:
        flex = {"detected": False, "declared": [], "content": []}

        self.assertIsNone(self._row(flex)[0])
        self.assertIsNone(self._row(None)[0])

    def test_a_library_that_does_not_collect_them_has_no_row(self) -> None:
        flex = {"detected": True, "declared": ["MFDOOMDMD"], "content": []}

        self.assertIsNone(self._row(flex, kept=("music",))[0])

    def test_a_folder_the_script_names_and_the_table_lacks_is_named_with_the_way_to_add_it(
            self) -> None:
        flex = {"detected": True, "declared": ["MFDOOMDMD"], "content": []}

        _, state, with_add = self._row(flex)

        state.assert_called_once_with("Not Installed", "warn", beside="MFDOOMDMD")
        self.assertEqual(with_add.call_args.args[1], "dmd_content")

    def test_a_dmd_the_script_names_no_folder_for_can_still_be_added_to(self) -> None:
        flex = {"detected": True, "declared": [], "content": []}

        _, state, with_add = self._row(flex)

        state.assert_called_once_with("Not Installed", "off", beside="")
        with_add.assert_called_once()

    def test_a_folder_that_is_there_says_so_with_no_add(self) -> None:
        flex = {"detected": True, "declared": ["mfdoomdmd"], "content": ["MFDOOMDMD"]}

        _, state, with_add = self._row(flex)

        state.assert_called_once_with("Installed", "on", beside="MFDOOMDMD")
        with_add.assert_not_called()

    def test_one_of_two_named_folders_missing_names_only_that_one(self) -> None:
        flex = {"detected": True, "declared": ["One", "Two"], "content": ["One"]}

        _, state, _ = self._row(flex)

        state.assert_called_once_with("Not Installed", "warn", beside="Two")


if __name__ == "__main__":
    unittest.main()
