"""Protects: (a) a person's media files: Undo puts back exactly what a job displaced and
leaves any file that has changed since, and a place-list never writes over a file it did not
see.
"""

from __future__ import annotations

import hashlib
import pathlib
import unittest
from unittest.mock import patch

from common import service_errors
from common.config import paths
from common.games import (
    asset_origin,
    media_fill,
    media_journal,
    media_placement,
    media_places,
    media_undo,
    media_update,
)
from common.online import picture_changes
from common.runtime import jobs
from tests.api.test_media_replace_copy import GAME, OLD, ReplaceCopyCase
from tests.support import vpinmediadb

_RECORD_ORIGIN = media_placement.record_origin
WHEEL = "medias/(Wheel) Taxi.png"


def _md5(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


class UndoCase(ReplaceCopyCase):
    def setUp(self) -> None:
        super().setUp()
        vpinmediadb.present(self)
        for patcher in (patch.object(media_placement, "record_origin", _RECORD_ORIGIN),
                        patch.object(media_journal, "_folder",
                                     return_value=self.state / "journals"),
                        patch.object(paths, "JOBS_DIR", self.state / "jobs")):
            patcher.start()
            self.addCleanup(patcher.stop)
        jobs.reset_for_tests()
        self.addCleanup(jobs.reset_for_tests)

    def run_job(self, kind: str, work) -> str:
        with jobs.track(kind) as job:
            work()
        return job.id

    def ledger(self) -> dict:
        return asset_origin.sources(self.folder)

    def wheel(self) -> pathlib.Path:
        return self.folder / WHEEL


class UndoTests(UndoCase):
    def setUp(self) -> None:
        super().setUp()
        for patcher in (patch("common.online.sources.game_changed"),):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.gaps = patch.object(media_fill, "_gaps", return_value=["flyer"])
        self.gaps.start()
        self.addCleanup(self.gaps.stop)

    def test_a_filled_file_is_taken_away_and_not_fetched_again(self) -> None:
        job = self.run_job(jobs.KIND_MEDIA_FILL, lambda: media_places.apply(GAME, [
            media_places.Place("flyer", "", self.source(data=b"flyer"), "vpinmediadb",
                               _md5(b"flyer"), "v1")]))
        flyer = self.folder / "medias" / "(GameInfo) Taxi.png"
        self.assertTrue(flyer.is_file())

        self.assertEqual(media_undo.undo(job), {"put_back": 1, "left": 0})

        self.assertFalse(flyer.exists())
        self.assertNotIn("medias/(GameInfo) Taxi.png", self.ledger())
        self.assertTrue(media_journal.passed_over(GAME, "flyer", "vpinmediadb", "v1"))

    def test_an_updated_file_is_replaced_and_undo_puts_the_old_one_back(self) -> None:
        before = self.ledger()
        job = self.run_job(jobs.KIND_MEDIA_UPDATE, lambda: media_places.apply(GAME, [
            media_places.Place("wheel", "", self.source(data=b"newer"), "vpinmediadb",
                               _md5(b"newer"), "v2", False,
                               (media_places.Replace(WHEEL, _md5(OLD)),))]))
        self.assertEqual(self.wheel().read_bytes(), b"newer")

        self.assertEqual(media_undo.undo(job), {"put_back": 1, "left": 0})

        self.assertEqual(self.wheel().read_bytes(), OLD)
        self.assertEqual(self.ledger(), before)

    def test_a_newer_file_of_another_type_keeps_the_old_files_name(self) -> None:
        self.run_job(jobs.KIND_MEDIA_UPDATE, lambda: media_places.apply(GAME, [
            media_places.Place("wheel", "", self.source("new.jpg", b"newer"), "vpinmediadb",
                               _md5(b"newer"), "v2", False,
                               (media_places.Replace(WHEEL, _md5(OLD)),))]))

        self.assertFalse(self.wheel().exists())
        self.assertEqual((self.folder / "medias" / "(Wheel) Taxi.jpg").read_bytes(), b"newer")

    def test_a_file_changed_since_is_left_as_it_is_and_counted(self) -> None:
        job = self.run_job(jobs.KIND_MEDIA_UPDATE, lambda: media_places.apply(GAME, [
            media_places.Place("wheel", "", self.source(data=b"newer"), "vpinmediadb",
                               _md5(b"newer"), "v2", False,
                               (media_places.Replace(WHEEL, _md5(OLD)),))]))
        self.wheel().write_bytes(b"edited by hand")

        self.assertEqual(media_undo.undo(job), {"put_back": 0, "left": 1})

        self.assertEqual(self.wheel().read_bytes(), b"edited by hand")

    def test_a_file_put_at_the_old_name_since_is_left_where_it_is(self) -> None:
        job = self.run_job(jobs.KIND_MEDIA_UPDATE, lambda: media_places.apply(GAME, [
            media_places.Place("wheel", "", self.source("new.jpg", b"newer"), "vpinmediadb",
                               _md5(b"newer"), "v2", False,
                               (media_places.Replace(WHEEL, _md5(OLD)),))]))
        self.wheel().write_bytes(b"mine")

        self.assertEqual(media_undo.undo(job), {"put_back": 0, "left": 1})

        self.assertEqual(self.wheel().read_bytes(), b"mine")
        self.assertTrue((self.folder / "medias" / "(Wheel) Taxi.jpg").is_file())

    def test_a_copy_that_cannot_be_put_back_leaves_the_job_open_to_try_again(self) -> None:
        job = self.run_job(jobs.KIND_MEDIA_UPDATE, lambda: media_places.apply(GAME, [
            media_places.Place("wheel", "", self.source(data=b"newer"), "vpinmediadb",
                               _md5(b"newer"), "v2", False,
                               (media_places.Replace(WHEEL, _md5(OLD)),))]))
        with patch.object(media_undo, "_restore", return_value=False):
            with self.assertRaises(service_errors.BlockedError):
                media_undo.undo(job)
        self.assertTrue(media_undo.can_undo(job))
        self.assertEqual(self.wheel().read_bytes(), b"newer")

        self.assertEqual(media_undo.undo(job), {"put_back": 1, "left": 0})
        self.assertEqual(self.wheel().read_bytes(), OLD)

    def test_a_job_still_running_is_not_undone(self) -> None:
        with jobs.track(jobs.KIND_MEDIA_FILL) as job:
            media_places.apply(GAME, [media_places.Place(
                "flyer", "", self.source(data=b"flyer"), "vpinmediadb", _md5(b"flyer"))])
            with self.assertRaises(service_errors.BlockedError):
                media_undo.undo(job.id)

    def test_a_job_is_undone_once(self) -> None:
        job = self.run_job(jobs.KIND_MEDIA_FILL, lambda: media_places.apply(GAME, [
            media_places.Place("flyer", "", self.source(data=b"flyer"), "vpinmediadb",
                               _md5(b"flyer"))]))
        media_undo.undo(job)

        self.assertFalse(media_undo.can_undo(job))


class PlaceListChecksTests(UndoCase):
    def test_a_replace_is_skipped_when_the_file_is_not_the_one_listed(self) -> None:
        self.wheel().write_bytes(b"changed after the list was made")

        done = media_places.apply(GAME, [media_places.Place(
            "wheel", "", self.source(data=b"newer"), "vpinmediadb", _md5(b"newer"), "v2",
            False, (media_places.Replace(WHEEL, _md5(OLD)),))])

        self.assertEqual([one.skipped for one in done], [media_places.CHANGED])
        self.assertEqual(self.wheel().read_bytes(), b"changed after the list was made")

    def test_an_add_is_skipped_when_the_slot_was_filled_since(self) -> None:
        with patch.object(media_fill, "_gaps", return_value=[]):
            done = media_places.apply(GAME, [media_places.Place(
                "flyer", "", self.source(data=b"flyer"), "vpinmediadb", _md5(b"flyer"))])

        self.assertEqual([one.skipped for one in done], [media_places.FILLED])
        self.assertFalse((self.folder / "medias" / "(GameInfo) Taxi.png").exists())


class UpdateAllAsksFirstTests(UndoCase):
    def test_an_unusual_batch_is_refused_until_it_is_confirmed(self) -> None:
        record = {"id": GAME, "path": WHEEL, "have": _md5(OLD)}
        batch = {"vpxmedia": {"changed": 240, "of": 250}}
        with (patch.object(picture_changes, "unchanged", return_value=[record]),
              patch.object(picture_changes, "unusual", return_value=batch),
              patch.object(jobs, "submit") as submit):
            with self.assertRaises(service_errors.BlockedError) as raised:
                media_update.start_update_all()
            submit.assert_not_called()
            media_update.start_update_all(confirmed=True)
            submit.assert_called_once()
        self.assertEqual(raised.exception.details["count"], 1)


if __name__ == "__main__":
    unittest.main()
