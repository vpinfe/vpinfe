"""Protects: (a) the install's own source order and switches, which a first key rewrites."""

from __future__ import annotations

import unittest
from unittest.mock import patch

import requests

from common.extensions import contract
from common.online import sources
from common.online.sources import Source
from tests.support.sources import only


def _vpxmedia(state: list[str]) -> Source:
    return Source(id="vpxmedia", name="VPXMedia", extension="vpxmedia",
                  kinds=frozenset({"wheel"}), state=lambda: state[0])


class _Policy:
    def __init__(self, **held: list[str]) -> None:
        self.held = held

    def get(self, key: str) -> list[str]:
        return list(self.held.get(key, []))


def _welcome(state: list[str], policy: _Policy, waiting: frozenset[str]) -> list:
    written: list = []
    with only(_vpxmedia(state)), \
            patch("common.games.library_policy.get_library_policy", return_value=policy), \
            patch("common.settings.config_service.apply", side_effect=written.append):
        return [sources.welcome("vpxmedia", waiting), written]


class WelcomeTests(unittest.TestCase):
    def test_a_source_that_was_waiting_for_a_key_is_put_first_and_switched_on(self) -> None:
        welcomed, written = _welcome(
            ["ready"], _Policy(source_order=["vpinmediadb", "yours"],
                               hidden_sources=["away"]),
            frozenset({"vpxmedia"}))
        self.assertEqual(welcomed, ["vpxmedia"])
        self.assertEqual(written, [{"settings": {"library": {
            "hidden_sources": ["away"],
            "source_order": ["vpxmedia", "vpinmediadb", "yours"]}}}])

    def test_a_source_the_person_already_ordered_or_hid_keeps_their_choice(self) -> None:
        for held in ({"source_order": ["yours", "VPXMedia"]}, {"hidden_sources": ["vpxmedia"]}):
            welcomed, written = _welcome(["ready"], _Policy(**held), frozenset({"vpxmedia"}))
            self.assertEqual((welcomed, written), ([], []))

    def test_a_source_still_waiting_for_a_key_is_left_as_it_is(self) -> None:
        welcomed, written = _welcome(["needs_setup"], _Policy(), frozenset({"vpxmedia"}))
        self.assertEqual((welcomed, written), ([], []))

    def test_a_source_that_was_not_waiting_is_not_moved_by_a_later_change(self) -> None:
        welcomed, written = _welcome(
            ["ready"], _Policy(source_order=["yours", "vpxmedia"]), frozenset())
        self.assertEqual((welcomed, written), ([], []))

    def test_the_sources_waiting_are_those_that_ship_and_report_needs_setup(self) -> None:
        with only(_vpxmedia(["needs_setup"])):
            self.assertEqual(sources.needing_setup("vpxmedia"), frozenset({"vpxmedia"}))
            self.assertEqual(sources.needing_setup("another"), frozenset())
        with only(_vpxmedia(["ready"])):
            self.assertEqual(sources.needing_setup("vpxmedia"), frozenset())


class WaitingSourceTests(unittest.TestCase):
    def test_a_source_waiting_for_a_key_names_its_extension_and_is_not_asked(self) -> None:
        from common.online import game_offers
        from httpapi import mediasources

        waiting = _vpxmedia(["needs_setup"])
        with only(waiting):
            self.assertEqual(mediasources._entry(waiting)["extension"], "vpxmedia")
            self.assertIsNone(game_offers._ask_one(waiting, "wheel", {"vps_id": "abc"}))
        ready = _vpxmedia(["ready"])
        with only(ready):
            self.assertEqual(mediasources._entry(ready)["extension"], "")


class HeadersTests(unittest.TestCase):
    def test_what_an_extension_sends_with_a_request_reaches_the_service(self) -> None:
        seen: dict = {}

        def get(url: str, **kwargs: object) -> requests.Response:
            seen.update(kwargs)
            response = requests.Response()
            response.status_code = 200
            return response

        with patch("common.security.http_client.require_reachable"), \
                patch("common.security.http_client.pinned_certificates.sending",
                      lambda verb, url, trust: get):
            contract.get_response("https://example.test/x", headers={"Authorization": "Bearer k"})
        self.assertEqual(seen["headers"], {"Authorization": "Bearer k"})

    def test_an_extension_can_ask_for_a_body_it_reads_a_piece_at_a_time(self) -> None:
        seen: dict = {}

        def get(url: str, **kwargs: object) -> requests.Response:
            seen.update(kwargs)
            response = requests.Response()
            response.status_code = 200
            return response

        with patch("common.security.http_client.require_reachable"), \
                patch("common.security.http_client.pinned_certificates.sending",
                      lambda verb, url, trust: get):
            contract.get_response("https://example.test/x", stream=True)
        self.assertTrue(seen["stream"])


if __name__ == "__main__":
    unittest.main()
