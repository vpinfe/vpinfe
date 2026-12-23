"""Protects: (a) a file from a lower source never replaces what a higher source may yet
give, and (b) `library.source_order`, the order a theme or extension sees sources asked in."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

from common.config.config_store import ConfigStore
from common.games import library_policy
from common.online import sources
from common.online.sources import Offer, Source
from tests.support.sources import only


def _source(source_id: str, has: bool = True, **given: Any) -> Source:
    def offers(who: dict, kind: str) -> list[Offer]:
        asked.append(source_id)
        if not has:
            return []
        return [Offer(source=source_id, name=f"{source_id}.png",
                      url=f"https://example.invalid/{source_id}.png", kind=kind)]

    asked: list[str] = given.pop("asked", [])
    fields: dict[str, Any] = {"id": source_id, "name": source_id.title(),
                              "kinds": frozenset({"wheel"}), "offers": offers,
                              "hosts": frozenset({"example.invalid"})}
    fields.update(given)
    return Source(**fields)


class OrderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.policy = library_policy.reset_for_tests(
            ConfigStore(str(Path(self.dir.name) / "vpinfe.ini")))
        self.addCleanup(library_policy.reset_for_tests)

    def test_sources_are_in_the_order_set_with_the_rest_after(self) -> None:
        self.policy.set("source_order", ["c", "A", "nobody"])
        with only(_source("a"), _source("b"), _source("c"), _source("d")):
            self.assertEqual([one.id for one in sources.catalogs()], ["c", "a", "b", "d"])

    def test_with_no_order_set_sources_stay_as_declared(self) -> None:
        with only(_source("b"), _source("a")):
            self.assertEqual([one.id for one in sources.catalogs()], ["b", "a"])

    def test_the_first_source_with_a_file_gives_it_and_lower_ones_are_not_asked(self) -> None:
        asked: list[str] = []
        self.policy.set("source_order", ["one", "two"])
        with only(_source("two", asked=asked), _source("one", asked=asked)):
            found, held = sources.first_offers("wheel", "vps-1")
        self.assertEqual([one.source for one in found], ["one"])
        self.assertIsNone(held)
        self.assertEqual(asked, ["one"])

    def test_a_source_with_none_passes_the_slot_down(self) -> None:
        self.policy.set("source_order", ["one", "two"])
        with only(_source("one", has=False), _source("two")):
            found, held = sources.first_offers("wheel", "vps-1")
        self.assertEqual([one.source for one in found], ["two"])
        self.assertIsNone(held)

    def test_a_source_that_could_not_be_asked_holds_the_slot_from_those_below(self) -> None:
        asked: list[str] = []
        self.policy.set("source_order", ["one", "two"])
        with only(_source("one", state=lambda: sources.UNREACHABLE),
                  _source("two", asked=asked)):
            found, held = sources.first_offers("wheel", "vps-1")
        self.assertEqual(found, [])
        self.assertEqual(held.id if held else "", "one")
        self.assertEqual(asked, [])

    def test_a_source_that_needs_setup_is_passed_over(self) -> None:
        self.policy.set("source_order", ["one", "two"])
        with only(_source("one", state=lambda: sources.NEEDS_SETUP), _source("two")):
            found, held = sources.first_offers("wheel", "vps-1")
        self.assertEqual([one.source for one in found], ["two"])
        self.assertIsNone(held)

    def test_a_source_that_is_switched_off_is_not_asked(self) -> None:
        asked: list[str] = []
        with only(_source("one", asked=asked), _source("two")):
            found, held = sources.first_offers("wheel", "vps-1", ("two",))
        self.assertEqual([one.source for one in found], ["two"])
        self.assertEqual(asked, [])
        self.assertIsNone(held)

    def test_a_source_the_person_switched_off_is_left_out_of_the_fill(self) -> None:
        self.policy.set("hidden_sources", ["one"])
        with only(_source("one"), _source("two"),
                  _source("three", roles=frozenset({sources.SEARCH}))):
            self.assertEqual(sources.enabled_ids(), ("two", "three"))
            self.assertEqual(sources.filling_ids(), ("two",))

    def test_a_source_whose_limit_is_spent_holds_the_slot_from_those_below(self) -> None:
        self.policy.set("source_order", ["one", "two"])
        with only(_source("one", limits=3), _source("two")):
            for _ in range(2):
                found, held = sources.first_offers("wheel", "vps-1", automatic=True)
                self.assertEqual([one.source for one in found], ["one"])
            found, held = sources.first_offers("wheel", "vps-1", automatic=True)
        self.assertEqual(found, [])
        self.assertEqual(held.id if held else "", "one")

    def test_a_fill_waits_only_for_a_source_that_answers_within_the_hour(self) -> None:
        from common.games.media_fill import Waiting, _pause
        from common.online import source_limits

        with only(_source("one"), _source("two", state=lambda: sources.UNREACHABLE)):
            source_limits.wait_until("one", source_limits.WINDOW * 2)
            self.assertFalse(_pause(Waiting("One", "one"), None, lambda: True, 0, 1))
            self.assertFalse(_pause(Waiting("Two", "two"), None, lambda: True, 0, 1))

    def test_a_source_with_several_files_of_one_size_is_asked_for_the_one_chosen(self) -> None:
        def several(who: dict, kind: str) -> list[Offer]:
            return [Offer(source="many", name=f"{name}.png", url=f"https://example.invalid/{name}",
                          kind=kind, version=name, main=name == "second")
                    for name in ("first", "second", "third")]

        with only(_source("many", offers=several)):
            default = sources.url_for("many", "wheel", "v")
            chosen = sources.url_for("many", "wheel", "v", version="third")
            assert default is not None and chosen is not None
            self.assertEqual(default.version, "second")
            self.assertEqual(chosen.version, "third")
            self.assertIsNone(sources.url_for("many", "wheel", "v", version="gone"))

    def test_a_slot_passes_down_past_a_source_whose_only_file_is_refused(self) -> None:
        self.policy.set("source_order", ["one", "two"])
        with only(_source("one"), _source("two")):
            found, _ = sources.first_offers("wheel", "vps-1",
                                            usable=lambda offer: offer.source != "one")
        self.assertEqual([one.source for one in found], ["two"])

    def test_a_refreshed_list_is_not_answered_from_what_it_replaced(self) -> None:
        held = {"files": ["old"]}

        def answers(who: dict) -> dict[str, list[Offer]]:
            return {"wheel": [Offer(source="listed", name=name, url=f"https://example.invalid/{name}",
                                    kind="wheel") for name in held["files"]]}

        def refresh(config: Any) -> bool:
            held["files"] = ["new"]
            return True

        listed = Source(id="listed", name="Listed", kinds=frozenset({"wheel"}),
                        offers_all=answers, refresh=refresh, hosts=frozenset({"example.invalid"}))
        with only():
            sources.register(listed)
            self.assertEqual([one.name for one in sources.offers("wheel", "v")], ["old"])
            kept = sources.get("listed")
            assert kept is not None
            sources.refresh_source(kept, MagicMock())
            self.assertEqual([one.name for one in sources.offers("wheel", "v")], ["new"])


if __name__ == "__main__":
    unittest.main()
