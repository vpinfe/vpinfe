"""Protects: (a) a person's media files and privacy: Sync sends nothing of a game marked
Private and nothing beyond the listing it says it sends, and writes only what a scan sent and
a plan chose, with a Backups copy of every file it replaces and one Undo for the run.
"""

from __future__ import annotations

import hashlib
import json
import os
import pathlib
import time
from types import SimpleNamespace
from typing import cast
from unittest.mock import patch

from common import service_errors
from common.extensions.context import ExtensionFiles
from common.extensions.contract import ContractError
from common.extensions.games import ExtensionGames
from common.games import media_fill, media_journal, media_sync, media_undo
from common.online import sources
from common.runtime import jobs
from common.security import http_client
from tests.api.test_media_replace_copy import GAME, NAME, OLD
from tests.api.test_media_undo import UndoCase
from tests.support.library import write_game

HOST = "media.example.test"
KINDS = {"wheel": "Wheel", "flyer": "GameInfo", "topper": "Topper"}
CLIENT = {"name": "vpinfe-vpxmedia", "version": "1.0"}
WHEEL = "medias/(Wheel) Taxi.png"


def _sha1(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()  # noqa: S324 - the site's fingerprint


class SyncCase(UndoCase):
    def setUp(self) -> None:
        super().setUp()
        self.files: dict[str, bytes] = {}
        self.fetched: list[dict] = []
        self.broken: set[str] = set()
        self.vpxmedia = SimpleNamespace(id="vpxmedia", hosts=frozenset({HOST}))
        for patcher in (
                patch.object(media_sync, "_folder", return_value=self.state / "syncs"),
                patch.object(sources, "get", return_value=self.vpxmedia),
                patch.object(sources, "game_changed"),
                patch.object(http_client, "download_checked", side_effect=self._download),
                patch.object(media_fill, "_gaps", return_value=["flyer", "topper"])):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _download(self, url, dest, *, hosts, size=0, digest="", algorithm="md5", **_kw):
        self.fetched.append({"url": url, "hosts": hosts, "size": size, "digest": digest,
                             "algorithm": algorithm})
        if url in self.broken:
            raise http_client.DamagedDownloadError("damaged")
        data = self.files[url]
        dest.write_bytes(data)
        return SimpleNamespace(md5=hashlib.md5(data).hexdigest())  # noqa: S324

    def secret(self) -> pathlib.Path:
        return write_game(self.library, "Secret", vpx=True, info={
            "Info": {"Title": "Secret"},
            "vpinfe": {"schema": 2, "game_id": "id-Secret", "private": True}},
            medias={"(Wheel) Secret.png": b"private picture"})

    def scan(self) -> media_sync.Scan:
        return media_sync.scan(KINDS, "Cabinet 1", CLIENT)

    def item(self, number: int, kind_type: str, action: str, data: bytes, *,
             extension: str = "png", replaces: tuple[str, ...] = (), table: str = NAME,
             name: str = "", root: str = "library") -> dict:
        url = f"https://{HOST}/media/{number}.{extension}"
        self.files[url] = data
        return {"n": number, "folder": f"{root}/{table}", "root": root, "table": table,
                "action": action, "type": kind_type, "url": url, "size": len(data),
                "sha1": _sha1(data), "replaces": list(replaces),
                "name": name or f"({kind_type}) {table}.{extension}"}

    def sync(self, scan: media_sync.Scan, plan: list[dict]) -> dict:
        return media_sync.apply(scan.token, plan, "vpxmedia")

    def results(self, done: dict) -> dict[int, str]:
        return {one["n"]: one["result"] for one in done["items"]}


class InsideAnExtensionsJobTests(SyncCase):
    def games(self) -> ExtensionGames:
        return ExtensionGames("vpxmedia", ("games:read", "games:write"),
                              cast(ExtensionFiles, SimpleNamespace()))

    def run_sync_job(self, work) -> jobs.Job:
        started = self.games().sync_job(work, title="Sync with VPXMedia", started_by="schedule")
        for _ in range(500):
            if not jobs.active(jobs.KIND_MEDIA_SYNC):
                break
            time.sleep(0.01)
        found = jobs.get(started.id)
        return found if found is not None else started

    def test_the_plan_is_written_inside_the_job_the_extension_started(self) -> None:
        scan = self.scan()
        plan = [self.item(1, "GameInfo", "add", b"flyer"),
                self.item(2, "Wheel", "replace", b"newer", replaces=("(Wheel) Taxi.png",))]
        seen: dict[str, str] = {}

        def work(job: jobs.Job) -> None:
            seen["job"] = self.sync(scan, plan)["job"]

        done = self.run_sync_job(work)

        self.assertEqual(seen["job"], done.id)
        self.assertEqual(done.title, "Sync with VPXMedia")
        self.assertEqual(done.started_by, {"by": "schedule"})
        self.assertEqual(done.result, {"games": 1, "added": 1, "replaced": 1,
                                       "skipped": 0, "failed": 0})
        self.assertEqual(done.detail, "1 game, 1 added, 1 replaced")
        self.assertTrue(media_journal.has_journal(done.id))
        self.assertEqual([one["note"] for one in done.items], [["Flyer", "Wheel replaced"]])

    def test_a_run_that_found_nothing_is_not_listed(self) -> None:
        done = self.run_sync_job(lambda job: None)

        self.assertNotIn(done.id, [one.id for one in jobs.recent()])
        self.assertEqual(jobs.active(jobs.KIND_MEDIA_SYNC), [])

    def test_a_run_that_left_a_game_out_or_failed_is_listed(self) -> None:
        def left(job: jobs.Job) -> None:
            job.add_item("game", "Taxi", state=jobs.ITEM_SKIPPED, note="too many files")

        def fails(job: jobs.Job) -> None:
            raise RuntimeError("VPXMedia didn't accept this key")

        listed = self.run_sync_job(left)
        with self.assertLogs(level="ERROR"):
            broke = self.run_sync_job(fails)

        self.assertIn(listed.id, [one.id for one in jobs.recent()])
        self.assertEqual((broke.state, broke.error),
                         (jobs.FAILED, "VPXMedia didn't accept this key"))

    def test_a_choice_that_could_not_be_used_is_listed_with_its_game(self) -> None:
        scan = self.scan()
        plan = [self.item(1, "GameInfo", "add", b"flyer", table="Gone Table")]
        first = self.item(2, "GameInfo", "add", b"flyer")
        self.broken.add(first["url"])

        done = self.run_sync_job(lambda job: self.sync(scan, plan + [first]))

        self.assertIn(done.id, [one.id for one in jobs.recent()])
        self.assertEqual([(one["name"], one["state"]) for one in done.items],
                         [("Gone Table", jobs.ITEM_SKIPPED), (NAME, jobs.ITEM_FAILED)])
        self.assertEqual(done.items[0]["note"], "Changed since the list was sent")

    def test_the_extension_needs_the_games_scopes(self) -> None:
        with self.assertRaises(ContractError):
            ExtensionGames("vpxmedia", ("games:read",),
                           cast(ExtensionFiles, SimpleNamespace())).sync_job(lambda job: None)

    def test_a_sync_is_refused_while_other_media_work_runs(self) -> None:
        with jobs.track(jobs.KIND_MEDIA_FILL), self.assertRaises(jobs.JobBusyError):
            self.games().sync_job(lambda job: None)


class GamesTheListLeftOutTests(SyncCase):
    def add(self, name: str) -> None:
        write_game(self.library, name, vpx=True, info={
            "Info": {"Title": name}, "vpinfe": {"schema": 2, "game_id": f"id-{name}"}})

    def test_a_game_added_since_is_counted(self) -> None:
        scan = self.scan()
        self.assertEqual(media_sync.unsent(scan.token), 0)

        self.add("Other")

        self.assertEqual(media_sync.unsent(scan.token), 1)

    def test_a_private_game_and_a_game_left_out_for_a_reason_are_not(self) -> None:
        scan = self.scan()
        self.secret()
        self.add("Other")
        with patch.object(media_sync, "MAX_FILES", 0):
            again = self.scan()
        self.assertEqual(media_sync.unsent(again.token), 0)

        self.add("Third")
        self.assertEqual(media_sync.unsent(scan.token), 2)
        self.assertEqual(media_sync.unsent(again.token), 1)

    def test_a_list_no_longer_remembered_counts_none(self) -> None:
        self.assertEqual(media_sync.unsent("0" * 32), 0)

    def test_a_list_is_kept_longer_than_the_longest_schedule(self) -> None:
        self.assertGreater(media_sync._KEPT_DAYS, 28)


class WhatIsSentTests(SyncCase):
    def test_a_private_game_is_not_sent_or_remembered(self) -> None:
        self.secret()

        scan = self.scan()

        sent = json.dumps(scan.payload)
        self.assertNotIn("Secret", sent)
        self.assertEqual([one["folder"] for one in scan.payload["tables"]], [NAME])
        remembered = (self.state / "syncs" / f"{scan.token}.json").read_text(encoding="utf-8")
        self.assertNotIn("Secret", remembered)

    def test_only_the_listing_the_line_describes_is_sent(self) -> None:
        write_game(self.library, "Other", vpx=True, info={
            "Info": {"Title": "Other", "VPSId": "vps-9"},
            "vpinfe": {"schema": 2, "game_id": "id-Other"}},
            medias={"(Flyer) Other.png": b"flyer"})

        payload = self.scan().payload

        self.assertLessEqual(set(payload), media_sync.PAYLOAD_KEYS)
        self.assertLessEqual(set(payload["client"]), media_sync.CLIENT_KEYS)
        for root in payload["roots"]:
            self.assertLessEqual(set(root), media_sync.ROOT_KEYS)
        for table in payload["tables"]:
            self.assertLessEqual(set(table), media_sync.TABLE_KEYS)
            for media in table.get("media", []):
                self.assertLessEqual(set(media), media_sync.MEDIA_KEYS)
        self.assertNotIn(str(self.library), json.dumps(payload))
        other = next(one for one in payload["tables"] if one["folder"] == "Other")
        self.assertEqual(other["vps_id"], "vps-9")
        self.assertEqual(other["media"], [{"file": "(GameInfo) Other.png", "size": 5,
                                           "sha1": _sha1(b"flyer")}])

    def test_a_file_is_listed_under_the_name_the_site_reads(self) -> None:
        folder = self.library / NAME
        (folder / "wheel.png").write_bytes(b"fixed")
        (folder / "medias" / "(Flyer 2) Taxi.png").write_bytes(b"page two")
        (folder / "medias" / "notes.txt").write_bytes(b"mine")

        table = self.scan().payload["tables"][0]

        self.assertEqual(sorted(one["file"] for one in table["media"]),
                         ["(Wheel) Taxi 2.png", "(Wheel) Taxi.png"])

    def test_a_second_scan_does_not_read_a_file_that_has_not_changed(self) -> None:
        self.scan()
        wheel = self.library / NAME / WHEEL
        stat = wheel.stat()
        wheel.write_bytes(b"x" * len(OLD))
        os.utime(wheel, ns=(stat.st_atime_ns, stat.st_mtime_ns))

        table = self.scan().payload["tables"][0]

        self.assertEqual(table["media"][0]["sha1"], _sha1(OLD))

    def test_a_scan_that_cannot_be_sent_is_refused_before_anything_is_sent(self) -> None:
        write_game(self.library, "Other", vpx=True, info={
            "Info": {"Title": "Other"}, "vpinfe": {"schema": 2, "game_id": "id-Other"}})
        with patch.object(media_sync, "MAX_TABLES", 1):
            with self.assertRaises(service_errors.RefusedError) as caught:
                self.scan()
        self.assertEqual(str(caught.exception),
                         "Sync handles up to 1 tables; this library has 2")
        with patch.object(media_sync, "MAX_BYTES", 100):
            with self.assertRaises(service_errors.RefusedError):
                self.scan()
        with patch.object(media_sync, "MAX_ROOTS", 0):
            with self.assertRaises(service_errors.RefusedError):
                self.scan()
        self.assertEqual([one.name for one in (self.state / "syncs").glob("*.json")
                          if len(one.stem) == 32], [])

    def test_the_size_measured_is_the_size_of_what_the_client_sends(self) -> None:
        scan = self.scan()

        self.assertEqual(scan.bytes, len(json.dumps(scan.payload).encode("utf-8")))

    def test_a_table_with_too_many_files_is_left_out_and_named(self) -> None:
        write_game(self.library, "Other", vpx=True, info={
            "Info": {"Title": "Other"}, "vpinfe": {"schema": 2, "game_id": "id-Other"}})
        (self.library / "Other" / "medias").mkdir(exist_ok=True)
        for number in range(2):
            (self.library / "Other" / "medias" / f"(Wheel) Other {number}.png").write_bytes(
                b"x")

        with patch.object(media_sync, "MAX_FILES", 1):
            scan = self.scan()

        self.assertEqual([one["folder"] for one in scan.payload["tables"]], [NAME])
        self.assertEqual(scan.left_out, [{"folder": "Other",
                                          "reason": media_sync.LEFT_OUT_FILES}])


class WhatIsWrittenTests(SyncCase):
    def test_a_file_is_added_under_the_name_the_kinds_settings_give(self) -> None:
        scan = self.scan()
        plan = [self.item(1, "GameInfo", "add", b"flyer",
                          name="(GameInfo) A Different Name.png")]

        done = self.sync(scan, plan)

        self.assertEqual(self.results(done), {1: "ok"})
        written = sorted(one.name for one in (self.library / NAME / "medias").iterdir())
        self.assertIn("(GameInfo) Taxi.png", written)
        self.assertNotIn("(GameInfo) A Different Name.png", written)
        self.assertEqual(self.ledger()["medias/(GameInfo) Taxi.png"]["host"], "vpxmedia")

    def test_the_download_is_made_from_the_sources_hosts_and_checked(self) -> None:
        scan = self.scan()
        plan = [self.item(1, "GameInfo", "add", b"flyer")]

        self.sync(scan, plan)

        self.assertEqual(self.fetched, [{
            "url": plan[0]["url"], "hosts": frozenset({HOST}), "size": 5,
            "digest": _sha1(b"flyer"), "algorithm": "sha1"}])

    def test_a_replace_takes_over_the_file_and_keeps_the_old_one_in_backups(self) -> None:
        scan = self.scan()
        plan = [self.item(1, "Wheel", "replace", b"newer",
                          replaces=("(Wheel) Taxi.png",))]

        done = self.sync(scan, plan)

        self.assertEqual(self.results(done), {1: "ok"})
        self.assertEqual((self.library / NAME / WHEEL).read_bytes(), b"newer")
        kept = self.media_copies()
        self.assertEqual(len(kept), 1)
        self.assertEqual(pathlib.Path(kept[0]["path"]).read_bytes(), OLD)

    def test_a_replace_takes_the_name_the_site_gave_when_the_cabinet_has_it(self) -> None:
        (self.library / NAME / "wheel.png").write_bytes(b"fixed")
        scan = self.scan()
        plan = [self.item(1, "Wheel", "replace", b"newer",
                          replaces=("(Wheel) Taxi 2.png", "(Wheel) Taxi.png"))]

        done = self.sync(scan, plan)

        self.assertEqual(self.results(done), {1: "ok"})
        self.assertEqual((self.library / NAME / "wheel.png").read_bytes(), b"newer")
        self.assertEqual(len(self.media_copies()), 2)

    def test_only_an_item_chosen_as_a_replace_takes_over_a_file(self) -> None:
        scan = self.scan()
        plan = [self.item(1, "Wheel", "add", b"newer", replaces=("(Wheel) Taxi.png",))]

        done = self.sync(scan, plan)

        self.assertEqual(self.results(done), {1: "skipped"})
        self.assertEqual((self.library / NAME / WHEEL).read_bytes(), OLD)
        self.assertEqual(self.media_copies(), [])

    def test_a_file_changed_since_the_scan_is_left_as_it_is(self) -> None:
        scan = self.scan()
        (self.library / NAME / WHEEL).write_bytes(b"edited by hand")

        done = self.sync(scan, [self.item(1, "Wheel", "replace", b"newer",
                                          replaces=("(Wheel) Taxi.png",))])

        self.assertEqual(self.results(done), {1: "skipped"})
        self.assertEqual((self.library / NAME / WHEEL).read_bytes(), b"edited by hand")

    def test_a_file_the_scan_did_not_list_is_never_replaced(self) -> None:
        scan = self.scan()
        (self.library / NAME / "medias" / "(Wheel) Mine.png").write_bytes(b"made later")

        done = self.sync(scan, [self.item(1, "Wheel", "replace", b"newer",
                                          replaces=("(Wheel) Mine.png",))])

        self.assertEqual(self.results(done), {1: "skipped"})
        self.assertEqual((self.library / NAME / "medias" / "(Wheel) Mine.png").read_bytes(),
                         b"made later")
        self.assertEqual(self.fetched, [])

    def test_an_add_for_a_slot_filled_since_is_dropped(self) -> None:
        scan = self.scan()
        with patch.object(media_fill, "_gaps", return_value=[]):
            done = self.sync(scan, [self.item(1, "GameInfo", "add", b"flyer")])

        self.assertEqual(self.results(done), {1: "skipped"})
        self.assertFalse((self.library / NAME / "medias" / "(GameInfo) Taxi.png").exists())

    def test_an_item_naming_somewhere_the_scan_did_not_is_refused_unfetched(self) -> None:
        self.secret()
        scan = self.scan()
        plan = [
            self.item(1, "GameInfo", "add", b"a", table="Secret"),
            self.item(2, "GameInfo", "add", b"b", root="elsewhere"),
            self.item(3, "GameInfo", "add", b"c", table="../Taxi"),
            self.item(4, "GameInfo", "add", b"d", name="../escape.png"),
            self.item(5, "GameInfo", "add", b"e", name=".hidden.png"),
            self.item(6, "Wheel", "replace", b"f", replaces=("../Taxi.info",)),
            self.item(7, "Unknown", "add", b"g"),
        ]

        done = self.sync(scan, plan)

        self.assertEqual(set(self.results(done).values()), {"skipped"})
        self.assertEqual(self.fetched, [])
        self.assertEqual(sorted(one.name for one in (self.library / NAME).iterdir()),
                         [f"{NAME}.info", f"{NAME}.vpx", "medias"])

    def test_a_download_that_fails_does_not_stop_the_others(self) -> None:
        scan = self.scan()
        first = self.item(1, "GameInfo", "add", b"flyer")
        self.broken.add(first["url"])

        done = self.sync(scan, [first, self.item(2, "Wheel", "replace", b"newer",
                                                 replaces=("(Wheel) Taxi.png",))])

        self.assertEqual(self.results(done), {1: "failed", 2: "ok"})
        self.assertNotIn("damaged", json.dumps(done))

    def test_one_undo_puts_the_whole_run_back(self) -> None:
        scan = self.scan()
        done = self.sync(scan, [
            self.item(1, "GameInfo", "add", b"flyer"),
            self.item(2, "Wheel", "replace", b"newer", replaces=("(Wheel) Taxi.png",))])

        self.assertEqual(media_undo.undo(done["job"]), {"put_back": 2, "left": 0})

        self.assertFalse((self.library / NAME / "medias" / "(GameInfo) Taxi.png").exists())
        self.assertEqual((self.library / NAME / WHEEL).read_bytes(), OLD)
        self.assertTrue(media_journal.has_journal(done["job"]))

    def test_nothing_is_fetched_while_other_media_work_is_running(self) -> None:
        scan = self.scan()
        with jobs.track(jobs.KIND_MEDIA_FILL):
            with self.assertRaises(jobs.JobBusyError):
                self.sync(scan, [self.item(1, "GameInfo", "add", b"flyer")])
        self.assertEqual(self.fetched, [])

    def test_a_scan_is_remembered_by_its_token_alone(self) -> None:
        scan = self.scan()

        self.assertTrue(media_sync.known(scan.token))
        self.assertFalse(media_sync.known("../../etc/passwd"))
        with self.assertRaises(service_errors.NotFoundError):
            media_sync.apply("0" * 32, [], "vpxmedia")
        self.assertEqual(GAME, "id-Taxi")
