"""How a mod reads, and where it sits in the release picker."""

from __future__ import annotations

import unittest
from functools import partial
from typing import Any
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlparse

from common.i18n import t
from manager.kit import game_tables, panel
from manager.library import release_card
from manager.library.release_match import in_lineage
from manager.workbench import game_table


async def _now(callback: Any, *args: Any, **kwargs: Any) -> Any:
    return callback(*args, **kwargs)


def _mod(parent: str = "", **said: Any) -> dict[str, Any]:
    return {"vps_file_id": parent, "version": "", "authors": [], "game": "", "url": "",
            "release_url": "", "note": "", "game_id": "", "table_id": "", **said}


def _release(own: str, mod_of: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"vps_file_id": own, "mod_of": mod_of}


def _order(releases: list[dict[str, Any]]) -> list[tuple[str, bool]]:
    return [(one["vps_file_id"], under) for one, under in in_lineage(releases)]


class Words(unittest.TestCase):
    def test_a_linked_mod_names_the_version_and_makers(self) -> None:
        self.assertEqual("Mod of 1.2 by VPW", game_tables.mod_line(
            _mod("p", version="1.2", authors=["VPW"])))

    def test_three_makers_are_named_and_the_rest_are_not_counted(self) -> None:
        self.assertEqual("Mod of 1.2 by A, B, C", game_tables.mod_line(
            _mod("p", version="1.2", authors=["A", "B", "C", "D"])))

    def test_the_makers_alone_or_the_version_alone_where_one_is_missing(self) -> None:
        self.assertEqual("Mod of VPW", game_tables.mod_line(_mod("p", authors=["VPW"])))
        self.assertEqual("Mod of 1.2", game_tables.mod_line(_mod("p", version="1.2")))

    def test_the_game_is_named_only_where_it_is_another(self) -> None:
        self.assertEqual("Mod of The Addams Family 1.2 by VPW", game_tables.mod_line(
            _mod("p", version="1.2", authors=["VPW"], game="The Addams Family")))

    def test_a_tagged_mod_reads_as_vps_wrote_it(self) -> None:
        self.assertEqual("Mod · FSS MOD", game_tables.mod_line(_mod(note="FSS MOD")))
        self.assertEqual("FSS MOD", game_tables.mod_of_said(_mod(note="FSS MOD")))

    def test_with_nothing_to_go_on_it_is_a_mod_and_not_a_mod_of_unknown(self) -> None:
        self.assertEqual("Mod", game_tables.mod_line(_mod()))
        self.assertEqual("Unknown", game_tables.mod_of_said(_mod()))

    def test_a_release_that_is_no_mod_says_nothing(self) -> None:
        self.assertEqual(("", ""), (game_tables.mod_line(None),
                                    game_tables.mod_of_said(None)))


class Lineage(unittest.TestCase):
    def test_a_mod_follows_the_release_it_is_based_on_one_step_in(self) -> None:
        releases = [_release("mod", _mod("base")), _release("other"), _release("base")]
        self.assertEqual([("other", False), ("base", False), ("mod", True)],
                         _order(releases))

    def test_a_mod_of_a_mod_is_one_step_in_too_and_follows_its_own(self) -> None:
        releases = [_release("base"), _release("deeper", _mod("mod")),
                    _release("mod", _mod("base")), _release("second", _mod("base"))]
        self.assertEqual([("base", False), ("mod", True), ("deeper", True),
                          ("second", True)], _order(releases))

    def test_a_mod_of_something_not_listed_keeps_its_place(self) -> None:
        releases = [_release("a"), _release("elsewhere", _mod("another-game")),
                    _release("tagged", _mod()), _release("b")]
        self.assertEqual([("a", False), ("elsewhere", False), ("tagged", False),
                          ("b", False)], _order(releases))

    def test_a_loop_of_links_is_listed_once_each(self) -> None:
        releases = [_release("x"), _release("one", _mod("two")),
                    _release("two", _mod("one"))]
        self.assertEqual([("x", False), ("one", False), ("two", True)], _order(releases))


class Line(unittest.TestCase):
    def setUp(self) -> None:
        self.ui = self.enterContext(patch.object(release_card, "ui"))
        self.link = self.enterContext(patch.object(panel, "link"))
        self.out = self.enterContext(patch.object(panel, "out"))

    def _said(self) -> list[str]:
        return [one.args[0] for one in self.ui.label.call_args_list]

    def test_a_base_the_library_holds_opens_that_table_in_its_own_game(self) -> None:
        release_card._base(_mod("p", version="1.2", authors=["VPW"], game="Other Game",
                                game_id="g2", table_id="t9"))()

        self.assertEqual(("Other Game 1.2 by VPW",), self.link.call_args.args)
        self.assertEqual({"view": ["tables"], "game": ["g2"], "table": ["t9"]},
                         parse_qs(urlparse(self.link.call_args.kwargs["to"]).query))
        self.assertEqual(["Mod of "], self._said())
        self.out.assert_not_called()

    def test_a_base_it_does_not_hold_says_so_and_opens_the_release_it_is_in(self) -> None:
        release_card._base(_mod("p", version="1.2", authors=["VPW"],
                                url="https://vps.example/?game=m",
                                release_url="https://host.example/m"))()

        self.assertEqual(["Mod of ", "1.2 by VPW", "Not in your library"], self._said())
        self.assertEqual("https://host.example/m", self.out.call_args.kwargs["to"])
        self.assertEqual(t("manager.workbench.open_release"),
                         self.out.call_args.kwargs["hint"])
        self.link.assert_not_called()

    def test_a_base_with_no_page_of_its_own_opens_the_game_on_vps(self) -> None:
        release_card._base(_mod("p", version="1.2", url="https://vps.example/?game=m"))()

        self.assertEqual("https://vps.example/?game=m", self.out.call_args.kwargs["to"])
        self.assertEqual(t("manager.vps_match.open_in_vps"),
                         self.out.call_args.kwargs["hint"])

    def test_a_base_with_no_page_at_all_has_no_arrow(self) -> None:
        release_card._base(_mod("p", version="1.2"))()

        self.out.assert_not_called()


class ACard(unittest.TestCase):
    def setUp(self) -> None:
        self.card = self.enterContext(patch.object(release_card, "card"))

    def _drawn(self, release: dict[str, Any]) -> dict[str, Any]:
        release_card.release(release)
        return dict(self.card.call_args.kwargs)

    def test_a_mod_with_no_base_says_mod_in_the_gray_line(self) -> None:
        drawn = self._drawn({"format": "VPX", "mod_of": _mod(note="FSS MOD")})

        self.assertEqual(["Visual Pinball X", "Mod"], drawn["facts"])
        self.assertIsNone(drawn["below"])

    def test_a_mod_with_a_base_says_it_in_the_base_row_and_not_the_gray_line(self) -> None:
        drawn = self._drawn({"format": "VPX", "mod_of": _mod("p", version="1.2")})

        self.assertEqual(["Visual Pinball X"], drawn["facts"])
        self.assertIsNotNone(drawn["below"])

    def test_any_release_shows_its_note(self) -> None:
        self.assertEqual("Final release", self._drawn({"comment": " Final release "})["note"])

    def test_the_title_is_the_version_and_three_makers_with_the_rest_counted(self) -> None:
        drawn = self._drawn({"version": "1.3", "authors": ["A", "B", "C", "D", "E"]})

        self.assertEqual("1.3 by A, B, C\u00a0+2", drawn["title"])

    def test_a_release_with_neither_is_named_for_that(self) -> None:
        self.assertEqual("No version given", self._drawn({})["title"])


class MatchGroup(unittest.IsolatedAsyncioTestCase):
    async def test_a_table_matched_to_a_mod_says_what_it_is_a_mod_of(self) -> None:
        mod = _mod("p", version="1.2")
        library = Mock()
        library.vps_releases.return_value = [{"vps_file_id": "r-1", "version": "1.3"}]
        context = {"library": library, "game": {"vps_id": "e-1"}}
        with patch("manager.kit.offload.run.io_bound", new=_now):
            rows = await game_table._release_match(
                context, {"source": {"vps_file_id": "r-1", "mod_of": mod}})

        drawn = [one.args for _, one in rows
                 if isinstance(one, partial) and one.func is release_card.release]
        self.assertEqual([({"vps_file_id": "r-1", "version": "1.3", "mod_of": mod},)], drawn)


if __name__ == "__main__":
    unittest.main()
