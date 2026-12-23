"""Protects: (d) first run: a refused key keeps Setup's Media step open and Skip moves past it."""

from __future__ import annotations

import asyncio
import unittest
from typing import Any
from unittest import mock

from common.devices import install_setup
from manager.kit import wizard
from manager.kit.api import ApiError
from manager.setup import setup, setup_media, setup_tables
from tests.manager.test_setup_page import _Fresh


def _ran(coro: Any) -> Any:
    return asyncio.run(coro)


def _session() -> setup.Session:
    session = setup.Session(again=False)
    session.media = setup_media.Media(here=True, url="https://example.invalid/")
    return session


class MediaStepTests(_Fresh):
    def test_the_step_finds_vpxmedia_by_its_id_though_it_is_shown_as_vpinfes_own(self) -> None:
        listed = [{"id": "vpinmediadb", "extension": "", "status": "ready"},
                  {"id": "vpxmedia", "extension": "", "status": "needs_setup",
                   "url": "https://media.vpinplay.com"}]
        client = mock.Mock()
        client.media_sources.return_value = listed
        with mock.patch.object(setup_media, "ApiClient", return_value=client):
            found = setup_media._read()

        self.assertTrue(found.here)
        self.assertFalse(found.held)


    def test_the_step_comes_before_tables_only_where_vpxmedia_is_present(self) -> None:
        with mock.patch.object(setup, "_cabinet", return_value=False):
            here = [one.key for one in setup._applicable(_session())]
            gone = [one.key for one in setup._applicable(setup.Session(again=False))]

        self.assertEqual(here[-2:], [setup.MEDIA, setup.TABLES])
        self.assertNotIn(setup.MEDIA, gone)

    def test_a_refused_key_stays_on_the_step_with_the_reason_under_the_key(self) -> None:
        session = _session()
        client = mock.Mock()
        client.ext_put.side_effect = ApiError("VPXMedia didn't accept this key.")

        with mock.patch.object(setup_media, "ApiClient", return_value=client):
            answer = _ran(setup.calls(session).check({"api_key": "wrong"}, setup.MEDIA))

        self.assertEqual(answer["step"], setup.MEDIA)
        self.assertIn("didn't accept", answer["errors"]["api_key"])
        self.assertNotIn(setup.MEDIA, install_setup.answered())

    def test_skip_moves_on_without_a_key_and_records_the_step(self) -> None:
        session = _session()
        client = mock.Mock()

        with mock.patch.object(setup_media, "ApiClient", return_value=client), \
             mock.patch.object(setup_tables, "ask", mock.AsyncMock(return_value={"step": "x"})):
            answer = _ran(setup.calls(session).act(setup_media.SKIP, {}, setup.MEDIA))

        client.ext_put.assert_not_called()
        self.assertEqual(answer["step"], setup.TABLES)
        self.assertIn(setup.MEDIA, install_setup.answered())

    def test_back_after_skip_returns_to_the_media_step(self) -> None:
        session = _session()
        media = {"step": setup.MEDIA}
        walk = wizard.Walk(setup.calls(session), media)

        with mock.patch.object(setup_tables, "ask", mock.AsyncMock(return_value={"step": "x"})):
            moved = _ran(walk.act(setup_media.SKIP))

        self.assertEqual(moved["step"], setup.TABLES)
        self.assertIs(walk.back(), media)


if __name__ == "__main__":
    unittest.main()
