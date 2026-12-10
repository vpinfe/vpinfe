"""Protects: (a) a person's own DMD art is never renamed, deleted or overwritten when
VPinMediaDB's downloads move to Full DMD.

The move runs once, on files the ledger or the published hashes prove are VPinMediaDB's own.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from unittest import mock

from common.games import asset_origin, collection_store, full_dmd_migration
from common.games.info_file import MetaConfig
from common.online import vpsdb_media
from tests.support.library import TempTree, fake_game, game_info, write_game

NAME = "Fathom (Bally 1981)"
OURS = b"the picture vpinmediadb publishes"
VIDEO = b"the video vpinmediadb publishes"
THEIRS = b"a picture someone made"


def _md5(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


def _manifest() -> dict:
    return {"vps-1": {"1k": {"dmd": "https://example.invalid/dmd.png", "dmd_md5": _md5(OURS),
                             "dmd_video": "https://example.invalid/dmd.mp4",
                             "dmd_video_md5": _md5(VIDEO)}}}


class MoveTests(TempTree):
    def setUp(self) -> None:
        super().setUp()
        self.folder = write_game(self.root, NAME, info=game_info(NAME))
        self.medias = self.folder / "medias"
        self.medias.mkdir(exist_ok=True)
        self.info = self.folder / f"{NAME}.info"
        self.game = fake_game(self.folder, NAME, meta=game_info(NAME))
        self.collections = collection_store.CollectionStore(str(self.root / "collections.json"))
        patcher = mock.patch("common.games.game_repository.all_games",
                             return_value=[self.game])
        patcher.start()
        self.addCleanup(patcher.stop)
        for target in ("common.games.game_repository.refresh_game",
                       "common.games.media_service.invalidate_media_cache"):
            patcher = mock.patch(target)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _put(self, name: str, data: bytes, host: str | None = None, md5: str = "") -> Path:
        path = self.medias / name
        path.write_bytes(data)
        if host:
            MetaConfig(str(self.info)).add_asset(str(path), host, md5)
        return path

    def _names(self) -> list[str]:
        return sorted(path.name for path in self.medias.iterdir())

    def _ledger(self) -> dict[str, dict]:
        return asset_origin.sources(self.folder)

    def _run(self, manifest: dict | None = None) -> int:
        return full_dmd_migration.run_if_due(self.collections,
                                             _manifest() if manifest is None else manifest)

    def tearDown(self) -> None:
        full_dmd_migration._ledger_only_ran = False
        super().tearDown()

    def test_an_unchanged_download_moves_and_takes_its_record_with_it(self) -> None:
        self._put(f"(ScoreView) {NAME}.png", OURS, vpsdb_media.PUBLISHER, _md5(OURS))
        self._put(f"(ScoreView) {NAME}.mp4", VIDEO, vpsdb_media.PUBLISHER, _md5(VIDEO))

        self.assertEqual(self._run(), 2)

        self.assertEqual(self._names(), [f"(FullDMD) {NAME}.mp4", f"(FullDMD) {NAME}.png"])
        self.assertEqual(sorted(self._ledger()),
                         [f"medias/(FullDMD) {NAME}.mp4", f"medias/(FullDMD) {NAME}.png"])
        self.assertEqual(self._ledger()[f"medias/(FullDMD) {NAME}.png"]["hash"], _md5(OURS))

    def test_a_changed_download_stays_where_it_is(self) -> None:
        self._put(f"(ScoreView) {NAME}.png", THEIRS, vpsdb_media.PUBLISHER, _md5(OURS))

        self.assertEqual(self._run(), 0)

        self.assertEqual(self._names(), [f"(ScoreView) {NAME}.png"])
        self.assertEqual(list(self._ledger()), [f"medias/(ScoreView) {NAME}.png"])

    def test_a_picture_the_person_added_stays_even_when_it_matches_a_published_hash(self) -> None:
        self._put(f"(ScoreView) {NAME}.png", OURS, "user", _md5(OURS))

        self.assertEqual(self._run(), 0)

        self.assertEqual(self._names(), [f"(ScoreView) {NAME}.png"])

    def test_a_file_with_no_record_moves_when_its_hash_is_one_published_for_the_game(self) -> None:
        self._put(f"(ScoreView) {NAME}.png", OURS)
        self._put(f"(ScoreView) {NAME}.mp4", THEIRS)

        self.assertEqual(self._run(), 1)

        self.assertEqual(self._names(), [f"(FullDMD) {NAME}.png", f"(ScoreView) {NAME}.mp4"])
        self.assertEqual(self._ledger()[f"medias/(FullDMD) {NAME}.png"]["host"],
                         vpsdb_media.PUBLISHER)

    def test_a_file_with_no_record_waits_for_the_index_before_the_pass_is_done(self) -> None:
        self._put(f"(ScoreView) {NAME}.png", OURS)

        self.assertEqual(self._run({}), 0)
        self.assertEqual(self._names(), [f"(ScoreView) {NAME}.png"])
        self.assertFalse(self.collections.has_migrated(full_dmd_migration.MIGRATION))

        self.assertEqual(self._run(), 1)
        self.assertEqual(self._names(), [f"(FullDMD) {NAME}.png"])
        self.assertTrue(self.collections.has_migrated(full_dmd_migration.MIGRATION))

    def test_a_recorded_download_moves_without_the_index(self) -> None:
        self._put(f"(ScoreView) {NAME}.png", OURS, vpsdb_media.PUBLISHER, _md5(OURS))

        self.assertEqual(self._run({}), 1)

        self.assertEqual(self._names(), [f"(FullDMD) {NAME}.png"])

    def test_an_existing_full_dmd_stays_and_the_downloaded_copy_goes(self) -> None:
        self._put(f"(FullDMD) {NAME}.png", THEIRS, "user", _md5(THEIRS))
        self._put(f"(ScoreView) {NAME}.png", OURS, vpsdb_media.PUBLISHER, _md5(OURS))

        self.assertEqual(self._run(), 1)

        self.assertEqual(self._names(), [f"(FullDMD) {NAME}.png"])
        self.assertEqual((self.medias / f"(FullDMD) {NAME}.png").read_bytes(), THEIRS)
        self.assertEqual(list(self._ledger()), [f"medias/(FullDMD) {NAME}.png"])
        self.assertEqual(self._ledger()[f"medias/(FullDMD) {NAME}.png"]["host"], "user")

    def test_a_shared_default_moves_to_the_shared_default_name(self) -> None:
        self._put("dmd.png", OURS, vpsdb_media.PUBLISHER, _md5(OURS))

        self.assertEqual(self._run(), 1)

        self.assertEqual(self._names(), ["fulldmd.png"])

    def test_a_table_named_download_moves_at_that_table(self) -> None:
        self._put("(ScoreView) Fathom Remix.png", OURS, vpsdb_media.PUBLISHER, _md5(OURS))

        self.assertEqual(self._run(), 1)

        self.assertEqual(self._names(), ["(FullDMD) Fathom Remix.png"])

    def test_a_game_that_could_not_be_looked_through_leaves_the_pass_open(self) -> None:
        self._put(f"(ScoreView) {NAME}.png", OURS, vpsdb_media.PUBLISHER, _md5(OURS))

        with mock.patch.object(full_dmd_migration, "_move_in", side_effect=OSError("busy")):
            self.assertEqual(self._run(), 0)
        self.assertFalse(self.collections.has_migrated(full_dmd_migration.MIGRATION))

        self.assertEqual(self._run(), 1)
        self.assertTrue(self.collections.has_migrated(full_dmd_migration.MIGRATION))

    def test_it_runs_once(self) -> None:
        self._put(f"(ScoreView) {NAME}.png", OURS, vpsdb_media.PUBLISHER, _md5(OURS))
        self.assertEqual(self._run(), 1)

        self._put(f"(ScoreView) {NAME}.png", OURS, vpsdb_media.PUBLISHER, _md5(OURS))
        self.assertEqual(self._run(), 0)

        self.assertIn(f"(ScoreView) {NAME}.png", self._names())
