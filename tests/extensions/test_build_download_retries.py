"""Protects: (d) a build is not lost to one answer of 5xx from the host that serves its downloads.

A fake server answers with an error, then the file. The app's own client keeps making one
attempt, so a window never waits on the internet.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import logging
import tempfile
import threading
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

import requests

from common.online.theme_registry_client import (
    BUILD_ATTEMPTS,
    ThemeRegistryClient,
    ThemeRegistryError,
)

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def _script(name: str):
    spec = importlib.util.spec_from_file_location(f"{name}_script", SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Scripted(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        server = self.server
        server.asked += 1  # type: ignore[attr-defined]
        script = server.script  # type: ignore[attr-defined]
        status = script[min(server.asked, len(script)) - 1]  # type: ignore[attr-defined]
        body = server.body if status == 200 else b""  # type: ignore[attr-defined]
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


class _Host:
    """Answers each request with the next status in `script`, the last one for ever after."""

    def __init__(self, script: list[int], body: bytes = b'{"ok": true}') -> None:
        self.httpd = HTTPServer(("127.0.0.1", 0), _Scripted)
        self.httpd.asked = 0  # type: ignore[attr-defined]
        self.httpd.script = script  # type: ignore[attr-defined]
        self.httpd.body = body  # type: ignore[attr-defined]
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/file"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def asked(self) -> int:
        return self.httpd.asked  # type: ignore[attr-defined]

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join()


class BuildDownloadRetryTests(unittest.TestCase):
    def setUp(self) -> None:
        """A handler on the logger keeps the warnings a test provokes off the test run's
        output; `assertLogs` still sees them."""
        quiet = logging.NullHandler()
        log = logging.getLogger("vpinfe.common.online.theme_registry_client")
        log.addHandler(quiet)
        self.addCleanup(log.removeHandler, quiet)

    def host(self, script: list[int], body: bytes = b'{"ok": true}') -> _Host:
        host = _Host(script, body)
        self.addCleanup(host.stop)
        return host

    def test_a_5xx_then_the_file_gives_the_file(self) -> None:
        host = self.host([503, 502, 200])

        got = ThemeRegistryClient(attempts=3).fetch_json(host.url)

        self.assertEqual(got, {"ok": True})
        self.assertEqual(host.asked, 3)

    def test_a_download_is_asked_again_too(self) -> None:
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as archive:
            archive.writestr("a.txt", "x")
        host = self.host([500, 200], out.getvalue())

        got = ThemeRegistryClient(attempts=2).download_zip(host.url)

        self.assertEqual(zipfile.ZipFile(got).namelist(), ["a.txt"])
        self.assertEqual(host.asked, 2)

    def test_it_gives_up_after_the_attempts_it_was_given(self) -> None:
        host = self.host([503])

        with self.assertRaises(ThemeRegistryError) as caught:
            ThemeRegistryClient(attempts=3).fetch_json(host.url)

        self.assertEqual(host.asked, 3)
        self.assertIn("having trouble", str(caught.exception))

    def test_every_failure_is_logged_with_its_status(self) -> None:
        host = self.host([503, 502, 200])

        with self.assertLogs("vpinfe.common.online.theme_registry_client", "WARNING") as logged:
            ThemeRegistryClient(attempts=3).fetch_json(host.url)

        self.assertEqual(len(logged.records), 2)
        self.assertIn("HTTP 503", logged.output[0])
        self.assertIn("HTTP 502", logged.output[1])

    def test_an_answer_that_says_no_is_not_asked_again(self) -> None:
        host = self.host([404, 200])

        with self.assertRaises(ThemeRegistryError):
            ThemeRegistryClient(attempts=4).fetch_json(host.url)

        self.assertEqual(host.asked, 1)

    def test_a_request_to_wait_is_not_asked_again(self) -> None:
        host = self.host([429, 200])

        with self.assertRaises(ThemeRegistryError):
            ThemeRegistryClient(attempts=4).fetch_json(host.url)

        self.assertEqual(host.asked, 1)

    def test_a_host_that_does_not_answer_is_asked_again(self) -> None:
        host = _Host([200])
        url = host.url
        host.stop()

        with mock.patch("common.online.theme_registry_client.time.sleep"), \
                self.assertLogs("vpinfe.common.online.theme_registry_client", "WARNING") as logged:
            with self.assertRaises(ThemeRegistryError):
                ThemeRegistryClient(attempts=3).fetch_json(url)

        self.assertEqual(len(logged.records), 3)

    def test_a_certificate_that_changed_is_not_asked_again(self) -> None:
        with mock.patch("common.online.theme_registry_client.get_json",
                        side_effect=requests.exceptions.SSLError("changed")) as asked:
            with self.assertRaises(ThemeRegistryError):
                ThemeRegistryClient(attempts=4).fetch_json("https://example.invalid/x")

        self.assertEqual(asked.call_count, 1)

    def test_the_apps_own_client_makes_one_attempt(self) -> None:
        host = self.host([503, 200])

        with self.assertRaises(ThemeRegistryError):
            ThemeRegistryClient().fetch_json(host.url)

        self.assertEqual(host.asked, 1)

    def test_the_pause_grows_with_each_attempt(self) -> None:
        host = self.host([503, 503, 200])

        with mock.patch("common.online.theme_registry_client.time.sleep") as slept:
            ThemeRegistryClient(attempts=3, pause=2.0).fetch_json(host.url)

        self.assertEqual([call.args[0] for call in slept.call_args_list], [2.0, 4.0])

    def test_both_build_scripts_ask_again(self) -> None:
        seen: list[ThemeRegistryClient] = []

        def fetched(client: ThemeRegistryClient, *_: object) -> dict:
            seen.append(client)
            return {}

        extensions = _script("fetch_extensions")
        theme = _script("fetch_default_theme")
        def fetched_theme(client: ThemeRegistryClient, *_: object) -> tuple[str, str]:
            seen.append(client)
            return "name", "1"

        with tempfile.TemporaryDirectory() as out, \
                contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(extensions, "fetch_included", fetched), \
                mock.patch.object(theme, "fetch_default", fetched_theme):
            extensions.main(["--outdir", out])
            theme.main(["--outdir", out])

        self.assertEqual([one.attempts for one in seen], [BUILD_ATTEMPTS, BUILD_ATTEMPTS])
        self.assertGreater(BUILD_ATTEMPTS, 1)


if __name__ == "__main__":
    unittest.main()
