"""Protects: (c) a game imported from a file had no table until the library was reloaded.

The table of a new game is a plain copy, so nothing recorded it in the game's `.info`. The
game then showed no table, and had no wheel, until a startup or a Reload from Disk found
the file and gave it an id.
"""

from __future__ import annotations

import json
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from common.games.identity_claims import DeclaredIdentity
from common.games.tables import entry_for_filename, table_filenames
from common.uploads import asset_import_service
from common.uploads.asset_analyzer_service import analyze_path
from common.uploads.asset_import_service import build_import_plan, execute_import_plan
from tests.support.saved import saved_record
from tests.support.uploads import make_zip

NAME = "Foo (Williams 1990)"


class NewGameTableTests(unittest.TestCase):
    def setUp(self) -> None:
        held = TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.tmp = Path(held.name)
        for patched in (mock.patch.object(asset_import_service, "refresh_game"),
                        mock.patch("common.games.library_enrichment.read_one",
                                   return_value={"rom": "foo_12", "version": "1.2"})):
            patched.start()
            self.addCleanup(patched.stop)

    def _import(self, zip_path: Path, declared=None) -> tuple[dict, dict]:
        plan = build_import_plan(analyze_path(zip_path), allow_new_game=True,
                                 games_path=str(self.tmp))
        report = execute_import_plan(plan, zip_path, declared=declared)
        info = Path(report["game_dir"]) / f"{Path(report['game_dir']).name}.info"
        return report, saved_record(info)

    def test_the_new_game_holds_its_table_at_once(self):
        zip_path = self.tmp / "drop.zip"
        make_zip(zip_path, [f"{NAME}.vpx"])

        report, saved = self._import(zip_path)

        self.assertTrue(report["new_game"])
        self.assertEqual(table_filenames(saved["tables"]), [f"{NAME}.vpx"])
        table_id, entry = entry_for_filename(saved["tables"], f"{NAME}.vpx")
        self.assertTrue(table_id)
        self.assertEqual(entry["rom"], "foo_12")

    def test_a_game_info_in_the_drop_does_not_take_the_table_away(self):
        zip_path = self.tmp / "drop.zip"
        with zipfile.ZipFile(zip_path, "w") as archive:
            archive.writestr(f"{NAME}.vpx", b"x")
            archive.writestr(f"{NAME}.info", json.dumps({"Info": {"VPSId": "abc"}}))

        _, saved = self._import(zip_path)

        self.assertEqual(table_filenames(saved["tables"]), [f"{NAME}.vpx"])

    def test_a_second_table_with_a_file_of_its_own_arrives_with_the_first(self):
        zip_path = self.tmp / "drop.zip"
        make_zip(zip_path, [f"{NAME}.vpx", f"{NAME} VR.vpx", f"{NAME} VR.info"])

        report, saved = self._import(zip_path)

        self.assertEqual(sorted(table_filenames(saved["tables"])),
                         [f"{NAME} VR.vpx", f"{NAME}.vpx"])
        self.assertTrue((Path(report["game_dir"]) / f"{NAME} VR.vpx").is_file())

    def test_what_the_sender_said_the_table_is_lands_on_its_entry(self):
        zip_path = self.tmp / "drop.zip"
        make_zip(zip_path, [f"{NAME}.vpx"])
        said = DeclaredIdentity(vps_file_id="file-1", host="user", confirmed_by="user")

        _, saved = self._import(zip_path, {f"{NAME}.vpx": said})

        _, entry = entry_for_filename(saved["tables"], f"{NAME}.vpx")
        self.assertEqual(entry["source"]["vps_file_id"], "file-1")


if __name__ == "__main__":
    unittest.main()
