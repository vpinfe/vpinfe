"""Protects: (b) the jobs API keeps the targets, items and older rows an extension relies on.

A job records what it ran on and what it did to each thing, the listing carries the counts and
names and the read of one job carries the items, and an extension that still reports `rows` with
an `error` keeps showing those as failed items.
"""

from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from unittest import mock

from fastapi import Request

from common.config import paths
from common.extensions import reach
from common.extensions.context import ExtensionJobs
from common.runtime import jobs
from httpapi import jobs as jobs_api
from tests.support.job_threads import wait_for_job_threads


def _request() -> Request:
    return cast(Request, SimpleNamespace(
        state=SimpleNamespace(identity=SimpleNamespace(tier=reach.PROTECTED))))


def _wait(job: jobs.Job) -> None:
    for _ in range(500):
        if job.state != jobs.RUNNING:
            return
        time.sleep(0.01)


class _Registry(unittest.TestCase):
    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        patched = mock.patch.object(paths, "JOBS_DIR", Path(holder.name) / "jobs")
        patched.start()
        self.addCleanup(patched.stop)
        jobs.reset_for_tests()
        self.addCleanup(jobs.reset_for_tests)
        wait_for_job_threads(self)

    def _read(self, job: jobs.Job):
        return jobs_api.get_job(job.id, _request()).model_dump(by_alias=True)

    def _listed(self, job: jobs.Job) -> dict:
        found = jobs_api.list_jobs(_request(), kind="", limit=20)
        return next(one.model_dump(by_alias=True) for one in found.jobs if one.id == job.id)


class RecordingTests(_Registry):
    def test_what_a_job_records_is_on_both_reads_and_the_items_only_on_the_single_one(
            self) -> None:
        def work(job: jobs.Job) -> None:
            job.add_target("game", "Taxi (Williams 1988)", id="g1")
            job.add_item("file", "taxi.vpx", note=["table", "backglass"], section="Added")
            job.add_item("table", "Taxi", state=jobs.ITEM_FAILED,
                         error={"text": "No room", "detail": "OSError 28"},
                         actions=[{"label": "Try Again", "link": "?view=jobs"}])
            job.source = {"name": "VPinMediaDB", "link": "https://example.test/db"}

        job = jobs.submit("probe", work, started_by={"by": "setting",
                                                     "setting": "automatic.keep_jobs_for"})
        _wait(job)

        listed = self._listed(job)
        self.assertEqual([one["name"] for one in listed["target"]], ["Taxi (Williams 1988)"])
        self.assertEqual(listed["counts"], {"done": 1, "needs_you": 0, "failed": 1,
                                            "skipped": 0})
        self.assertEqual(listed["names"], ["Taxi (Williams 1988)", "taxi.vpx", "Taxi"])
        self.assertEqual(listed["started_by"]["setting"], "automatic.keep_jobs_for")
        self.assertEqual(listed["source"]["name"], "VPinMediaDB")
        self.assertEqual(listed["problems"], 1)
        self.assertIsNone(listed["items"])

        read = self._read(job)
        self.assertEqual([one["name"] for one in read["items"]], ["taxi.vpx", "Taxi"])
        self.assertEqual(read["items"][0]["note"], ["table", "backglass"])
        self.assertEqual(read["items"][1]["error"], {"text": "No room", "detail": "OSError 28"})
        self.assertEqual(read["items"][1]["actions"][0]["label"], "Try Again")

    def test_a_running_job_shows_what_it_has_recorded_so_far(self) -> None:
        recorded, release = threading.Event(), threading.Event()

        def work(job: jobs.Job) -> None:
            job.add_item("game", "Taxi")
            recorded.set()
            release.wait(5)

        job = jobs.submit("probe", work)
        self.addCleanup(release.set)
        recorded.wait(5)

        self.assertEqual(self._read(job)["counts"]["done"], 1)
        self.assertEqual(len(self._read(job)["items"]), 1)

    def test_a_job_that_raises_keeps_what_it_recorded(self) -> None:
        def work(job: jobs.Job) -> None:
            job.add_item("game", "Taxi", state=jobs.ITEM_NEEDS_YOU)
            raise RuntimeError("stopped here")

        job = jobs.submit("probe", work)
        _wait(job)
        jobs.reset_for_tests()
        jobs._loaded = False

        read = self._read(job)
        self.assertEqual(read["state"], "failed")
        self.assertEqual([one["name"] for one in read["items"]], ["Taxi"])
        self.assertEqual(read["counts"]["needs_you"], 1)

    def test_a_thing_of_an_unknown_type_or_an_other_without_a_link_is_refused(self) -> None:
        with jobs.track("probe") as job:
            with self.assertRaises(ValueError):
                job.add_target("planet", "Mars")
            with self.assertRaises(ValueError):
                job.add_item("other", "Something")
            with self.assertRaises(ValueError):
                job.add_item("game", "Taxi", state="great")
            with self.assertRaises(ValueError):
                job.add_item("game", "Taxi", actions=[{"label": "a", "link": "?view=media"}] * 3)
            with self.assertRaises(ValueError):
                job.add_item("game", "Taxi", link="javascript:alert(1)")
            with self.assertRaises(ValueError):
                job.add_item("game", "Taxi", actions=[{"label": "a", "link": "//elsewhere.test"}])
            with self.assertRaises(ValueError):
                job.add_item("game", "Taxi", actions=[{"label": "a"}])
            job.add_item("other", "Something", link="https://example.test")

        self.assertEqual(job.counts["done"], 1)

    def test_a_job_that_asked_is_named_for_the_work_it_started(self) -> None:
        seen: list[str] = []

        def work(job: jobs.Job) -> None:
            current = jobs.current()
            seen.append(current.id if current else "")

        job = jobs.submit("probe", work)
        _wait(job)

        self.assertEqual(seen, [job.id])
        self.assertIsNone(jobs.current())


class OlderRowsTests(_Registry):
    def test_an_extension_s_rows_with_an_error_show_as_failed_items_and_the_rest_do_not(
            self) -> None:
        job = jobs.submit("probe", lambda _job: {
            "imported": 2, "rows": [{"name": "a.vpx", "error": "bad zip"},
                                    {"name": "b.vpx"}]})
        _wait(job)

        read = self._read(job)
        self.assertEqual([(one["type"], one["name"], one["state"], one["error"]["text"])
                          for one in read["items"]],
                         [("other", "a.vpx", "failed", "bad zip")])
        self.assertEqual(read["counts"]["failed"], 1)
        self.assertEqual(read["result"]["imported"], 2)

    def test_an_older_kept_file_with_no_items_still_reads_that_way(self) -> None:
        job = jobs.submit("probe", lambda _job: {"rows": [{"name": "a", "error": "no"}]})
        _wait(job)
        path = paths.JOBS_DIR / f"{job.id}.json"
        said = path.read_text(encoding="utf-8")
        old = json.loads(said)
        for key in ("items", "target", "counts", "names", "started_by", "source"):
            old.pop(key, None)
        path.write_text(json.dumps(old), encoding="utf-8")
        jobs.reset_for_tests()
        jobs._loaded = False

        listed = self._listed(job)
        self.assertEqual(listed["counts"]["failed"], 1)
        self.assertEqual(listed["started_by"],
                         {"by": "person", "setting": None, "job": None})
        self.assertEqual([one["name"] for one in self._read(job)["items"]], ["a"])


class ExtensionJobTests(_Registry):
    def test_an_extension_job_takes_a_title_and_is_started_by_a_person_or_a_schedule(
            self) -> None:
        submit = ExtensionJobs("tool").submit

        def work(job: jobs.Job) -> None:
            job.add_target("game", "Taxi")
            job.add_item("file", "taxi.vpx")

        scheduled = submit("download", work, title="Download", started_by="schedule")
        _wait(scheduled)
        asked = submit("other", work, started_by="startup")
        _wait(asked)

        read = self._read(scheduled)
        self.assertEqual((read["title"], read["started_by"]["by"]), ("Download", "schedule"))
        self.assertEqual(len(read["items"]), 1)
        self.assertEqual(self._read(asked)["started_by"]["by"], "person")


if __name__ == "__main__":
    unittest.main()
