"""Protects: (a) a file another tool replaced is never credited to the source that placed
the old one, and a file the library already holds is never fetched again to be recorded.

The library scan keeps each game's file records in step with its folder.
"""

from __future__ import annotations

import hashlib
import unittest
from dataclasses import replace
from unittest.mock import patch

from common.games import asset_origin, media_placement, media_records
from common.games.library_discovery import discover
from common.games.tables import MODIFIED_KEY, SIZE_KEY
from common.online import sources
from extensions.vpinmediadb import catalog as vpinmediadb
from tests.support.library import TempTree, fake_game, game_info, write_game
from tests.support.saved import saved_record
from tests.support.vpinmediadb import SOURCE as VPINMEDIADB

NAME = "Fathom (Bally 1981)"
WHEEL = f"medias/(Wheel) {NAME}.png"
PLACED = b"the wheel as placed"
REPLACED = b"another tool's wheel"
WHO = {"game_id": "id000000000", "vps_id": "fathom"}


def _md5(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


def _manifest(data: bytes) -> dict:
    return {"fathom": {"wheel": "https://github.com/media/wheel.png",
                       "wheel_md5": _md5(data)}}


class _Folder(TempTree):
    def setUp(self) -> None:
        super().setUp()
        sources.register(VPINMEDIADB)
        self.addCleanup(sources.unregister, VPINMEDIADB.id)
        self.folder = write_game(self.root, NAME, vpx=False,
                                 info=game_info(NAME, vps_id="fathom", game_id=WHO["game_id"]),
                                 medias={f"(Wheel) {NAME}.png": PLACED})
        self.path = self.folder / WHEEL

    def record(self, host: str = "vpinmediadb", data: bytes = PLACED) -> None:
        media_placement.record_origin(self.folder, self.path, host, _md5(data))

    def entry(self) -> dict:
        return asset_origin.sources(self.folder).get(WHEEL, {})

    def follow(self, listing=(WHEEL,)) -> dict:
        ledger = saved_record(self.folder / f"{NAME}.info").setdefault("assets", {})
        ledger.setdefault(WHEEL, {})
        news = media_records.follow(ledger, self.folder, WHO, listing)
        self.ledger = ledger
        return news


class FollowRecordedTests(_Folder):
    def test_a_placed_file_records_its_size_and_date(self) -> None:
        self.record()

        stamp = media_records.stat_of(self.path)
        assert stamp is not None
        self.assertEqual((self.entry()[SIZE_KEY], self.entry()[MODIFIED_KEY]), stamp)

    def test_a_file_that_has_not_changed_is_not_read_again(self) -> None:
        self.record()

        with patch.object(media_records, "file_md5") as read:
            news = self.follow()

        read.assert_not_called()
        self.assertEqual(news, {"dropped": 0, "stamped": 0, "adopted": 0})

    def test_a_file_replaced_by_other_bytes_loses_its_record(self) -> None:
        self.record()
        self.path.write_bytes(REPLACED)

        news = self.follow()

        self.assertEqual(news["dropped"], 1)
        self.assertNotIn("source", self.ledger[WHEEL])

    def test_a_file_saved_again_with_the_same_bytes_keeps_its_record(self) -> None:
        self.record()
        self.path.write_bytes(PLACED)
        with patch.object(media_records, "stat_of", return_value=(1, 1)) as moved:
            news = self.follow()

        moved.assert_called()
        self.assertEqual(news, {"dropped": 0, "stamped": 1, "adopted": 0})
        self.assertEqual(self.ledger[WHEEL]["source"]["hash"], _md5(PLACED))

    def test_a_record_with_no_size_or_date_is_read_once_and_stamped(self) -> None:
        self.record()
        info = self.folder / f"{NAME}.info"
        ledger = saved_record(info)["assets"]
        del ledger[WHEEL]["source"][SIZE_KEY], ledger[WHEEL]["source"][MODIFIED_KEY]

        news = media_records.follow(ledger, self.folder, WHO, (WHEEL,))

        self.assertEqual(news["stamped"], 1)
        self.assertIn(SIZE_KEY, ledger[WHEEL]["source"])

    def test_what_a_person_said_about_a_file_stays_when_its_record_goes(self) -> None:
        self.record()
        self.path.write_bytes(REPLACED)
        info = self.folder / f"{NAME}.info"
        ledger = saved_record(info)["assets"]
        ledger[WHEEL]["source"]["vps_file_id"] = "vps-file-1"

        media_records.follow(ledger, self.folder, WHO, (WHEEL,))

        self.assertEqual(ledger[WHEEL]["source"], {"vps_file_id": "vps-file-1"})

    def test_a_folder_that_could_not_be_listed_concludes_nothing(self) -> None:
        self.record()
        self.path.write_bytes(REPLACED)

        self.assertEqual(self.follow(listing=None), {"dropped": 0, "stamped": 0, "adopted": 0})
        self.assertIn("source", self.ledger[WHEEL])

    def test_a_file_a_person_or_extension_placed_is_left_alone(self) -> None:
        self.record(host="user")
        self.path.write_bytes(REPLACED)

        self.assertEqual(self.follow()["dropped"], 0)


class AdoptTests(_Folder):
    def setUp(self) -> None:
        super().setUp()
        patcher = patch.object(vpinmediadb, "_MANIFEST", _manifest(PLACED))
        patcher.start()
        self.addCleanup(patcher.stop)
        for found in (patch("common.security.http_client.download_file"),
                      patch("common.security.http_client.download_checked")):
            self.downloads = found.start()
            self.addCleanup(found.stop)

    def test_a_file_a_source_publishes_is_recorded_as_its_own_without_a_download(self) -> None:
        news = self.follow()

        self.assertEqual(news["adopted"], 1)
        block = self.ledger[WHEEL]["source"]
        self.assertEqual((block["host"], block["hash"]), ("vpinmediadb", _md5(PLACED)))
        self.assertNotIn("added", block)
        self.downloads.assert_not_called()

    def test_a_file_the_source_does_not_publish_stays_unrecorded(self) -> None:
        self.path.write_bytes(REPLACED)

        self.assertEqual(self.follow()["adopted"], 0)
        self.assertNotIn("source", self.ledger[WHEEL])

    def test_a_file_whose_recorded_source_is_on_keeps_its_record(self) -> None:
        self.record(host="vpinmediadb", data=PLACED)
        with patch.object(vpinmediadb, "_MANIFEST", _manifest(REPLACED)):
            news = self.follow()

        self.assertEqual(news, {"dropped": 0, "stamped": 0, "adopted": 0})
        self.assertEqual(self.ledger[WHEEL]["source"]["hash"], _md5(PLACED))

    def test_a_file_replaced_by_the_bytes_a_source_publishes_is_recorded_as_that_source_s(
            self) -> None:
        first = b"what was placed first"
        self.path.write_bytes(first)
        self.record(host="vpinmediadb", data=first)
        self.path.write_bytes(PLACED)

        news = self.follow()

        self.assertEqual((news["dropped"], news["adopted"]), (1, 1))
        self.assertEqual(self.ledger[WHEEL]["source"]["hash"], _md5(PLACED))

    def test_a_record_from_a_source_that_is_gone_is_replaced(self) -> None:
        self.record(host="gone")

        with patch.object(sources, "reserved_ids",
                          return_value=sources.reserved_ids() | {"gone"}):
            news = self.follow()

        self.assertEqual(news["adopted"], 1)
        self.assertEqual(self.ledger[WHEEL]["source"]["host"], "vpinmediadb")

    def test_what_a_person_said_about_a_file_stays_when_it_is_recorded_as_a_source_s(
            self) -> None:
        ledger = {WHEEL: {"source": {"host": "gone", "hash": "x", "vps_file_id": "vps-file-1"}}}

        with patch.object(sources, "reserved_ids",
                          return_value=sources.reserved_ids() | {"gone"}):
            media_records.follow(ledger, self.folder, WHO, (WHEEL,))

        block = ledger[WHEEL]["source"]
        self.assertEqual((block["host"], block["vps_file_id"]), ("vpinmediadb", "vps-file-1"))

    def test_a_source_whose_index_is_not_held_is_not_asked_for_it(self) -> None:
        with patch.object(vpinmediadb, "_MANIFEST", None), \
                patch.object(vpinmediadb, "load") as load, \
                patch.object(vpinmediadb, "get_json") as get:
            news = self.follow()

        load.assert_not_called()
        get.assert_not_called()
        self.assertEqual(news["adopted"], 0)

    def test_an_extension_s_source_is_not_asked(self) -> None:
        asked: list[str] = []

        def offers(who: dict, kind: str) -> list:
            asked.append(kind)
            return []

        extension = replace(VPINMEDIADB, id="made-up", extension="made-up", offers=offers)
        with patch.object(sources, "catalogs", return_value=[extension]):
            self.follow()

        self.assertEqual(asked, [])

    def test_a_game_with_no_game_id_is_adopted_on_a_later_scan(self) -> None:
        ledger: dict = {WHEEL: {}}

        news = media_records.follow(ledger, self.folder, {"vps_id": "fathom"}, (WHEEL,))

        self.assertEqual(news["adopted"], 0)


class ScanTests(_Folder):
    def setUp(self) -> None:
        super().setUp()
        for found in (patch.object(vpinmediadb, "_MANIFEST", _manifest(PLACED)),
                      patch("common.security.http_client.download_checked")):
            found.start()
            self.addCleanup(found.stop)

    def _scan(self) -> dict:
        info = saved_record(self.folder / f"{NAME}.info")
        game = fake_game(self.folder, NAME, meta=info, file_listing=[WHEEL])
        return discover([game])

    def test_the_scan_records_the_file_and_a_settled_library_is_not_rewritten(self) -> None:
        first = self._scan()
        info = self.folder / f"{NAME}.info"
        written = info.stat().st_mtime_ns

        second = self._scan()

        self.assertEqual(first["records_adopted"], 1)
        self.assertEqual(second["records_adopted"], 0)
        self.assertEqual(info.stat().st_mtime_ns, written)


if __name__ == "__main__":
    unittest.main()
