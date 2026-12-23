"""Protects: (a) a saved score or setting a drop would replace is kept, and only on a tick.

PinMAME keeps scores in `pinmame/nvram/` and its settings in `pinmame/cfg/`, so a bundle's parts
have to land there, and one that would replace a file the game already has must not do it
unasked and must leave the old file in Backups when it does.
"""

from __future__ import annotations

import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from common import service_errors
from common.backups import folder as backup_folder
from common.i18n import t
from common.uploads import asset_import_service, upload_ops
from common.uploads.asset_analyzer_service import analyze_path, pinmame_part
from common.uploads.asset_import_service import (
    build_import_plan,
    execute_import_plan,
    select_plan_items,
)
from tests.support.library import fake_game, game_info
from tests.support.swaps import library_of

PARTS = {
    "pinmame/nvram/afm_113b.nv": b"scores",
    "pinmame/cfg/afm_113b.cfg": b"settings",
    "pinmame/cfg/default.cfg": b"defaults",
    "pinmame/alias.txt": b"short,long",
    "pinmame/memmaps/afm.mem": b"map",
    "pinmame/gamedefs/afm.def": b"game",
}


class PinmamePartsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.bundle = self.root / "Foo.vpxz"
        with zipfile.ZipFile(self.bundle, "w") as archive:
            archive.writestr("Foo.vpx", b"table")
            archive.writestr("pinmame/roms/afm_113b.zip", b"rom")
            for name, data in PARTS.items():
                archive.writestr(name, data)

    def existing_game(self) -> tuple[Path, Path]:
        game = self.root / "Foo (Bar 1999)"
        (game / "pinmame" / "nvram").mkdir(parents=True)
        (game / "Foo.vpx").write_bytes(b"x")
        (game / "pinmame" / "nvram" / "afm_113b.nv").write_bytes(b"mine")
        info = game_info("Foo", game_id="Foo00000001")
        backups = library_of(self, {"Foo00000001": fake_game(game, game.name, meta=info)})
        return game, backups

    def run_plan(self, plan, indices=None) -> None:
        chosen = select_plan_items(plan, indices)
        with mock.patch.object(asset_import_service, "refresh_game"):
            execute_import_plan(chosen, self.bundle)

    def test_a_bundle_puts_every_part_where_pinmame_looks_for_it(self) -> None:
        games = self.root / "games"
        games.mkdir()
        plan = build_import_plan(analyze_path(self.bundle), allow_new_game=True,
                                 games_path=str(games))

        self.run_plan(plan)

        game = games / "Foo"
        for name, data in PARTS.items():
            self.assertEqual((game / name).read_bytes(), data, name)
        self.assertTrue((game / "pinmame" / "roms" / "afm_113b.zip").is_file())
        self.assertEqual(sorted(path.name for path in game.iterdir()),
                         ["Foo.info", "Foo.vpx", "pinmame"])

    def test_a_name_windows_reads_as_a_drive_or_a_stream_is_not_a_part(self) -> None:
        for name in ("pinmame/nvram/C:/evil.nv", "pinmame/nvram/C:evil.nv",
                     "pinmame/cfg/afm.cfg:stream", "pinmame/nvram/../../evil.nv"):
            self.assertEqual(pinmame_part(name), "", name)

    def test_a_part_the_game_does_not_have_is_ticked(self) -> None:
        game, _backups = self.existing_game()

        plan = build_import_plan(analyze_path(self.bundle), game_dir=game)

        ticked = {Path(item.destination).relative_to(game).as_posix()
                  for item in plan.items if item.default_enabled}
        parts = {name for name in PARTS if name != "pinmame/nvram/afm_113b.nv"}
        self.assertEqual(ticked, {*parts, "pinmame/roms/afm_113b.zip"})

    def test_a_part_that_would_replace_a_file_waits_for_the_tick_and_says_so(self) -> None:
        game, _backups = self.existing_game()

        plan = build_import_plan(analyze_path(self.bundle), game_dir=game)

        held = next(item for item in plan.items
                    if Path(item.destination) == game / "pinmame" / "nvram" / "afm_113b.nv")
        self.assertFalse(held.default_enabled)
        self.assertEqual(upload_ops._replaces(plan, held), t("asset.plan.replaces_kept"))

    def test_an_unticked_part_leaves_the_file_as_it_is(self) -> None:
        game, backups = self.existing_game()
        plan = build_import_plan(analyze_path(self.bundle), game_dir=game)

        self.run_plan(plan, [index for index, item in enumerate(plan.items)
                             if item.default_enabled])

        self.assertEqual((game / "pinmame" / "nvram" / "afm_113b.nv").read_bytes(), b"mine")
        self.assertEqual(list(backups.rglob("*afm_113b.nv*")), [])
        self.assertEqual((game / "pinmame" / "cfg" / "default.cfg").read_bytes(), b"defaults")

    def test_a_ticked_part_replaces_the_file_and_keeps_the_old_one_in_backups(self) -> None:
        game, backups = self.existing_game()
        plan = build_import_plan(analyze_path(self.bundle), game_dir=game)

        self.run_plan(plan)

        self.assertEqual((game / "pinmame" / "nvram" / "afm_113b.nv").read_bytes(), b"scores")
        kept = [path for path in backups.rglob("*afm_113b.nv*") if path.is_file()]
        self.assertEqual([path.read_bytes() for path in kept], [b"mine"])

    def test_a_backups_folder_that_cannot_be_written_to_leaves_the_file_as_it_is(self) -> None:
        game, _backups = self.existing_game()
        plan = build_import_plan(analyze_path(self.bundle), game_dir=game)
        refusal = service_errors.BlockedError("the backups folder cannot be written to")

        with mock.patch.object(backup_folder, "for_writing", side_effect=refusal):
            with self.assertRaises(service_errors.BlockedError):
                self.run_plan(plan)

        self.assertEqual((game / "pinmame" / "nvram" / "afm_113b.nv").read_bytes(), b"mine")


if __name__ == "__main__":
    unittest.main()
