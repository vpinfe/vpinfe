"""Protects: (a) a rebuild keeps going past a table whose .info cannot be saved, and says which.

A refused replace of a .info is waited out where Windows may let go of the file, and
names the .info when it does not. One table that cannot be saved costs that table, not the
rest of the run.
"""

from __future__ import annotations

import configparser
import errno
import os
from pathlib import Path
from unittest.mock import MagicMock, patch

from common import atomic_write
from common.failures import why
from common.games import metadata_service
from common.i18n import t
from common.online.vpsdb import VPSdb
from tests.support.library import TempTree, fake_game, game_info, write_game
from tests.support.saved import saved_record

REFUSED = "Fathom (Bally 1981)"
FINE = "Taxi (Williams 1988)"


def _refusal(source: object, target: object) -> None:
    raise PermissionError(errno.EACCES, "Access is denied", str(source))


class RefusedReplaceTests(TempTree):
    def setUp(self) -> None:
        super().setUp()
        self.info = self.root / "Example.info"
        self.info.write_text("{}", encoding="utf-8")
        self.real_replace = os.replace
        patcher = patch.object(atomic_write, "REPLACE_RETRY_FOR", 0.3)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch.object(atomic_write, "REPLACE_RETRY_EVERY", 0.01)
        patcher.start()
        self.addCleanup(patcher.stop)

    def write(self) -> None:
        atomic_write.write_atomic(self.info, lambda handle: handle.write('{"a": 1}'))

    def test_a_refusal_that_clears_is_waited_out(self) -> None:
        refusals = [PermissionError(errno.EACCES, "Access is denied")] * 3

        def replace(source: object, target: object) -> None:
            if refusals:
                raise refusals.pop()
            self.real_replace(source, target)  # type: ignore[arg-type]

        with patch.object(atomic_write, "RETRY_REFUSED_REPLACE", True), \
                patch.object(atomic_write.os, "replace", replace):
            self.write()

        self.assertEqual(self.info.read_text(encoding="utf-8"), '{"a": 1}')

    def test_a_refusal_that_stays_names_the_info_and_leaves_no_debris(self) -> None:
        with patch.object(atomic_write, "RETRY_REFUSED_REPLACE", True), \
                patch.object(atomic_write.os, "replace", _refusal):
            with self.assertRaises(PermissionError) as caught:
                self.write()

        self.assertEqual(why(caught.exception),
                         t("said.why.no_permission_at", path=str(self.info)))
        self.assertEqual([p.name for p in self.root.iterdir()], ["Example.info"])
        self.assertEqual(self.info.read_text(encoding="utf-8"), "{}")

    def test_outside_windows_a_refusal_is_not_waited_for(self) -> None:
        replace = MagicMock(side_effect=_refusal)

        with patch.object(atomic_write, "RETRY_REFUSED_REPLACE", False), \
                patch.object(atomic_write.os, "replace", replace):
            with self.assertRaises(PermissionError):
                self.write()

        self.assertEqual(replace.call_count, 1)


    def test_a_folder_in_the_way_is_not_waited_for(self) -> None:
        self.info.unlink()
        self.info.mkdir()
        replace = MagicMock(side_effect=_refusal)

        with patch.object(atomic_write, "RETRY_REFUSED_REPLACE", True), \
                patch.object(atomic_write.os, "replace", replace):
            with self.assertRaises(PermissionError):
                self.write()

        self.assertEqual(replace.call_count, 1)


class RebuildKeepsGoingTests(TempTree):
    """`--update-all` over two tables, the first of which cannot be saved."""

    def setUp(self) -> None:
        super().setUp()
        self.vps = VPSdb.__new__(VPSdb)
        self.vps.data = [
            {"id": "fathom", "name": "Fathom", "manufacturer": "Bally", "year": 1981},
            {"id": "taxi", "name": "Taxi", "manufacturer": "Williams", "year": 1988}]
        self.vps.download_media_for_game = MagicMock()  # type: ignore[method-assign]
        self.folders = {name: write_game(self.root, name, info=game_info(name))
                        for name in (REFUSED, FINE)}
        self.log: list[str] = []

    def rebuild(self, *, blocked: tuple[str, ...] = ()) -> dict[str, int]:
        config = configparser.ConfigParser()
        config["Settings"] = {"gamerootdir": str(self.root)}
        config["automatic"] = {"update_downloaded_media": "false"}
        parser = MagicMock()
        parser.single_file_extract.return_value = {"filename": "x.vpx"}
        games = [fake_game(folder, name) for name, folder in self.folders.items()]
        refused = [(game, "its share is not mounted") for game in games
                   if game.game_dir_name in blocked]
        with patch("common.games.game_repository.all_games", return_value=games), \
                patch("common.games.library_folders.blocked_games", return_value=refused), \
                patch.object(metadata_service, "VPSdb", return_value=self.vps), \
                patch.object(metadata_service, "VPXParser", return_value=parser):
            return metadata_service.build_metadata(
                update_all=True, iniconfig=config,  # type: ignore[arg-type]
                log_cb=self.log.append)

    def _info(self, name: str) -> Path:
        return self.folders[name] / f"{name}.info"

    def test_a_table_that_cannot_be_saved_is_skipped_and_listed(self) -> None:
        real = os.replace

        def refuse_one(source: object, target: object) -> None:
            if Path(str(target)).name == self._info(REFUSED).name:
                _refusal(source, target)
            real(source, target)  # type: ignore[arg-type]

        with patch.object(atomic_write, "RETRY_REFUSED_REPLACE", False), \
                patch.object(atomic_write.os, "replace", refuse_one):
            result = self.rebuild()

        self.assertEqual(result["failed"], 1)
        self.assertEqual(saved_record(self._info(FINE))["Info"]["VPSId"], "taxi")
        self.assertNotEqual(saved_record(self._info(REFUSED))["Info"].get("VPSId"), "fathom")
        listed = [line for line in self.log if line.startswith(f"  {REFUSED}: ")]
        self.assertEqual(listed, [f"  {REFUSED}: "
                                  + t("said.why.no_permission_at", path=str(self._info(REFUSED)))])
        self.assertEqual(self.log[-2], "Could not save 1 table:")

    def test_a_folder_that_cannot_be_written_to_is_not_tried(self) -> None:
        result = self.rebuild(blocked=(REFUSED,))

        self.assertEqual(result["failed"], 1)
        self.assertEqual(saved_record(self._info(FINE))["Info"]["VPSId"], "taxi")
        self.assertIn(f"  {REFUSED}: its share is not mounted", self.log)

    def test_a_clean_run_lists_nothing(self) -> None:
        result = self.rebuild()

        self.assertEqual(result["failed"], 0)
        self.assertFalse([line for line in self.log if "Could not save" in line])
