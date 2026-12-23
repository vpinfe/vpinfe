"""Protects: (a) a downloaded file that is not what its offer said never replaces a person's
file, and (b) the contract a source extension is written against: roles, hosts, limits,
catalogs, the kept id and the retired name."""

from __future__ import annotations

import hashlib
import tempfile
import threading
import time
import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest.mock import patch

from common.online import source_limits, source_notices, sources
from common.online.sources import Offer, Source
from common.security.http_client import (
    CEILINGS,
    DamagedDownloadError,
    HostQuietError,
    download_checked,
)
from tests.support.sources import only

BODY = b"x" * 5000


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        port = int(str(self.headers["Host"]).rsplit(":", 1)[1])
        if self.path == "/file":
            self.send_response(200)
            self.send_header("Content-Length", str(len(BODY)))
            self.end_headers()
            self.wfile.write(BODY)
        elif self.path == "/hop":
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{port}/file")
            self.end_headers()
        elif self.path == "/away":
            self.send_response(302)
            self.send_header("Location", f"http://localhost:{port}/file")
            self.end_headers()
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, *args: Any) -> None:
        pass


@contextmanager
def _served() -> Iterator[int]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


class CheckedDownload(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dest = Path(tmp.name) / "wheel.png"
        self.hosts = {"127.0.0.1"}

    def test_a_file_that_matches_its_offer_is_kept_and_hashed(self) -> None:
        with _served() as port:
            done = download_checked(f"http://127.0.0.1:{port}/file", self.dest,
                                    hosts=self.hosts, size=len(BODY),
                                    digest=hashlib.sha256(BODY).hexdigest(),
                                    algorithm="sha256")
        self.assertEqual(self.dest.read_bytes(), BODY)
        self.assertEqual(done.md5, hashlib.md5(BODY).hexdigest())
        self.assertFalse(self.dest.with_name("wheel.png.part").exists())

    def test_a_declared_redirect_is_followed(self) -> None:
        with _served() as port:
            download_checked(f"http://127.0.0.1:{port}/hop", self.dest, hosts=self.hosts)
        self.assertEqual(self.dest.read_bytes(), BODY)

    def test_a_redirect_to_an_undeclared_host_is_refused(self) -> None:
        with _served() as port, self.assertRaises(DamagedDownloadError):
            download_checked(f"http://127.0.0.1:{port}/away", self.dest, hosts=self.hosts)
        self.assertFalse(self.dest.exists())

    def test_an_undeclared_first_host_is_refused(self) -> None:
        with _served() as port, self.assertRaises(DamagedDownloadError):
            download_checked(f"http://127.0.0.1:{port}/file", self.dest, hosts=set())

    def test_a_wrong_hash_leaves_the_target_as_it_was(self) -> None:
        self.dest.write_bytes(b"theirs")
        with _served() as port, self.assertRaises(DamagedDownloadError):
            download_checked(f"http://127.0.0.1:{port}/file", self.dest, hosts=self.hosts,
                             digest="0" * 32)
        self.assertEqual(self.dest.read_bytes(), b"theirs")
        self.assertFalse(self.dest.with_name("wheel.png.part").exists())

    def test_a_size_other_than_the_declared_one_is_refused(self) -> None:
        for declared in (len(BODY) - 1, len(BODY) + 1):
            with self.subTest(declared=declared), _served() as port, \
                    self.assertRaises(DamagedDownloadError):
                download_checked(f"http://127.0.0.1:{port}/file", self.dest,
                                 hosts=self.hosts, size=declared)
            self.assertFalse(self.dest.exists())

    def test_a_file_over_the_ceiling_is_refused(self) -> None:
        with _served() as port, self.assertRaises(DamagedDownloadError):
            download_checked(f"http://127.0.0.1:{port}/file", self.dest, hosts=self.hosts,
                             ceiling=len(BODY) - 1)
        self.assertFalse(self.dest.exists())

    def test_a_declared_size_above_the_ceiling_is_refused(self) -> None:
        with _served() as port, self.assertRaises(DamagedDownloadError):
            download_checked(f"http://127.0.0.1:{port}/file", self.dest, hosts=self.hosts,
                             size=10 ** 12, ceiling=len(BODY) - 1)
        self.assertFalse(self.dest.exists())

    def test_a_plain_http_address_is_refused_unless_it_is_this_device(self) -> None:
        with self.assertRaises(DamagedDownloadError):
            download_checked("http://example.invalid/a.png", self.dest,
                             hosts={"example.invalid"})

    def test_every_family_has_a_ceiling(self) -> None:
        self.assertEqual(set(CEILINGS), {"image", "video", "audio"})


def _catalog(source_id: str = "files", **given: Any) -> Source:
    def offers(who: dict, kind: str) -> list[Offer]:
        return [Offer(source=source_id, name="a.png", url="https://example.invalid/a.png",
                      kind=kind)]

    fields: dict[str, Any] = {"id": source_id, "name": "Files", "kinds": frozenset({"wheel"}),
                              "offers": offers, "hosts": frozenset({"example.invalid"})}
    fields.update(given)
    return Source(**fields)


class TheContract(unittest.TestCase):
    def test_a_role_that_is_not_one_is_refused(self) -> None:
        with only(), self.assertRaises(ValueError):
            sources.register(_catalog(roles=frozenset({"replace"})))

    def test_a_host_that_is_not_a_bare_name_is_refused(self) -> None:
        for bad in ("https://example.invalid", "Example.invalid", "a b", ""):
            with self.subTest(host=bad), only(), self.assertRaises(ValueError):
                sources.register(_catalog(hosts=frozenset({bad})))

    def test_an_extension_cannot_take_the_kept_id(self) -> None:
        with only(), self.assertRaises(ValueError):
            sources.register(_catalog("vpinmediadb", extension="someone", key="x"))
        self.assertIn("vpinmediadb", sources.reserved_ids())

    def test_an_offer_from_an_undeclared_host_is_dropped(self) -> None:
        elsewhere = _catalog(hosts=frozenset({"other.invalid"}))
        with only(elsewhere):
            self.assertEqual(sources.offers("wheel", "vps-1"), [])

    def test_a_name_outlives_its_source(self) -> None:
        with only():
            sources.register(_catalog("files", name="Wheel Shop"))
            sources._sources.pop("files")
            self.assertEqual(sources.name_of("files"), "Wheel Shop")

    def test_a_row_that_is_not_an_offer_is_not_one(self) -> None:
        for row in ({}, {"url": 3}, {"url": "https://x.invalid/a", "bytes": -1},
                    {"url": "https://x.invalid/a", "main": "yes"}):
            with self.subTest(row=row):
                self.assertIsNone(sources.offer_from("a.b", "wheel", row))
        made = sources.offer_from("a.b", "wheel", {"index_key": "k", "bytes": 12, "hash": "ab",
                                                   "hash_algorithm": "MD5", "main": True,
                                                   "label": "Main"})
        assert made is not None
        self.assertEqual((made.length, made.algorithm, made.main, made.index_key),
                         (12, "md5", True, "k"))


class AnExtensionOffer(unittest.TestCase):
    def test_an_md5_it_publishes_is_the_md5_the_ledger_compares(self) -> None:
        made = sources.offer_from("a.b", "wheel", {"url": "https://x.invalid/a", "hash": "AB"})
        other = sources.offer_from("a.b", "wheel", {"url": "https://x.invalid/a", "hash": "AB",
                                                    "hash_algorithm": "sha256"})
        assert made is not None and other is not None
        self.assertEqual((made.md5, other.md5), ("ab", ""))


class AnswersForEveryKind(unittest.TestCase):
    def _source(self, calls: list[dict]) -> Source:
        def everything(who: dict) -> dict[str, list[Offer]]:
            if not sources.may_fetch():
                return {}
            calls.append(who)
            return {"wheel": [Offer(source="all", name="w.png",
                                    url="https://example.invalid/w.png", kind="wheel")],
                    "logo": [Offer(source="all", name="l.png",
                                   url="https://example.invalid/l.png", kind="logo")]}

        return Source(id="all", name="All", kinds=frozenset({"wheel", "logo"}),
                      offers_all=everything, hosts=frozenset({"example.invalid"}))

    def test_one_ask_answers_every_kind_and_is_kept(self) -> None:
        calls: list[dict] = []
        with only():
            sources.register(self._source(calls))
            for kind in ("wheel", "logo", "wheel"):
                self.assertEqual(len(sources.offers(kind, "vps-1", who={"game_id": "g"})), 1)
        self.assertEqual(len(calls), 1)

    def test_a_change_to_the_game_asks_again(self) -> None:
        calls: list[dict] = []
        with only():
            sources.register(self._source(calls))
            sources.offers("wheel", "vps-1", who={"game_id": "g"})
            sources.game_changed("g")
            sources.offers("wheel", "vps-1", who={"game_id": "g"})
        self.assertEqual(len(calls), 2)

    def test_the_answers_kept_stop_at_a_ceiling(self) -> None:
        calls: list[dict] = []
        with only(), patch.object(sources, "ANSWERS_KEPT", 3):
            sources.register(self._source(calls))
            for number in range(6):
                sources.offers("wheel", "vps-1", who={"game_id": f"g{number}"})
            self.assertEqual(len(sources._answers), 3)

    def test_a_page_that_only_reads_never_asks_the_service(self) -> None:
        calls: list[dict] = []
        with only():
            sources.register(self._source(calls))
            with sources.cached_only():
                self.assertEqual(sources.offers("wheel", "vps-1", who={"game_id": "g"}), [])
            self.assertEqual(calls, [])
            sources.offers("wheel", "vps-1", who={"game_id": "g"})
            with sources.cached_only():
                self.assertEqual(len(sources.offers("logo", "vps-1", who={"game_id": "g"})), 1)
        self.assertEqual(len(calls), 1)

    def test_a_source_holding_a_list_answers_a_page_that_only_reads(self) -> None:
        held = {"wheel": [Offer(source="all", name="w.png",
                                url="https://example.invalid/w.png", kind="wheel")]}
        source = Source(id="all", name="All", kinds=frozenset({"wheel"}),
                        offers_all=lambda who: held, hosts=frozenset({"example.invalid"}))
        with only():
            sources.register(source)
            with sources.cached_only():
                self.assertEqual(len(sources.offers("wheel", "vps-1", who={"game_id": "g"})), 1)
            self.assertEqual(sources._answers, {})

    def test_an_answer_older_than_an_hour_is_asked_again(self) -> None:
        calls: list[dict] = []
        with only():
            sources.register(self._source(calls))
            sources.offers("wheel", "vps-1", who={"game_id": "g"})
            with patch.object(sources, "ANSWER_KEPT_FOR", -1.0):
                sources.offers("wheel", "vps-1", who={"game_id": "g"})
        self.assertEqual(len(calls), 2)


class TheLimit(unittest.TestCase):
    def setUp(self) -> None:
        source_limits.clear()
        self.addCleanup(source_limits.clear)

    def test_an_automatic_ask_stops_at_two_thirds(self) -> None:
        taken = [source_limits.allow("s", 6, automatic=True) for _ in range(6)]
        self.assertEqual(taken, [True] * 4 + [False] * 2)
        self.assertTrue(source_limits.allow("s", 6))
        self.assertTrue(source_limits.allow("s", 6))
        self.assertFalse(source_limits.allow("s", 6))

    def test_a_wait_the_service_gave_is_kept(self) -> None:
        source_limits.wait_until("s", 600)
        self.assertFalse(source_limits.allow("s", 0))
        self.assertGreater(source_limits.seconds_to_wait("s"), 0)

    def test_a_host_that_said_wait_pauses_the_source(self) -> None:
        def quiet(who: dict, kind: str) -> list[Offer]:
            raise HostQuietError("example.invalid", time.time() + 600)

        with only(_catalog(offers=quiet)):
            self.assertEqual(sources.offers("wheel", "vps-1"), [])
            self.assertGreater(source_limits.seconds_to_wait("files"), 0)
            self.assertEqual(sources.offers("wheel", "vps-1"), [])

    def test_a_pause_only_automatic_asks_keep_is_not_said(self) -> None:
        with only(_catalog(limits=3)):
            source_limits.allow("files", 3, automatic=True)
            source_limits.allow("files", 3, automatic=True)
            self.assertEqual(sources.offers("wheel", "vps-1", automatic=True), [])
            self.assertEqual(source_notices.current(), [])
            self.assertEqual(len(sources.offers("wheel", "vps-1")), 1)

    def test_a_spent_limit_is_said_once_and_skips_the_source(self) -> None:
        busy = _catalog(limits=1)
        with only(busy):
            self.assertEqual(len(sources.offers("wheel", "vps-1")), 1)
            for _ in range(3):
                self.assertEqual(sources.offers("wheel", "vps-1"), [])
            held = source_notices.current()
        self.assertEqual(len([one for one in held if one[0] == "files"]), 1)


class NoticesPerCause(unittest.TestCase):
    def test_a_source_that_is_down_is_said_once(self) -> None:
        down = _catalog(state=lambda: sources.UNREACHABLE)
        with only(down):
            for _ in range(4):
                self.assertEqual(sources.offers("wheel", "vps-1"), [])
            held = source_notices.current()
        self.assertEqual(len([one for one in held if one[0] == "files"]), 1)

    def test_a_source_that_needs_setup_is_not_asked(self) -> None:
        asked: list[str] = []

        def offers(who: dict, kind: str) -> list[Offer]:
            asked.append(kind)
            return []

        with only(_catalog(offers=offers, state=lambda: sources.NEEDS_SETUP)):
            self.assertEqual(sources.offers("wheel", "vps-1"), [])
        self.assertEqual(asked, [])


if __name__ == "__main__":
    unittest.main()
