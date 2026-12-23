"""Protects: (a) a picture or video refiled under another kind is never lost: the file a
Replace puts aside is kept in Backups, a Swap loses neither, and Undo puts every name and
ledger entry back.
"""

from __future__ import annotations

import json

from common import service_errors
from common.games import file_move, info_codec
from common.host import launch_state
from tests.games.test_file_move import FOLDER, GAME_ID, MoveCase

WHEEL = "medias/(Wheel) Cactus.png"
BACKGLASS = "medias/(Backglass) Cactus.png"
SCOREVIEW = "medias/(ScoreView) Cactus.png"


class KindCase(MoveCase):
    def setUp(self) -> None:
        super().setUp()
        self.put(BACKGLASS, b"glass")
        self.info["assets"] = {BACKGLASS: {"source": {"host": "vpinmediadb", "hash": "g1"}}}
        (self.folder / f"{FOLDER}.info").write_text(
            json.dumps(info_codec.encode(self.info)), encoding="utf-8")

    def change(self, to: str = "wheel", *, way: str = file_move.KIND_MOVE,
               clash: str = file_move.CLASH_SKIP, path: str = BACKGLASS,
               kind: str = "backglass") -> dict:
        return file_move.change_kind(GAME_ID, [(kind, path)], to, way=way, on_clash=clash)

    def names(self) -> list[str]:
        return sorted(p.relative_to(self.folder).as_posix()
                      for p in (self.folder / "medias").glob("*"))


class IntoAnEmptyKindTests(KindCase):
    def test_a_move_renames_the_file_for_the_new_kind_and_the_ledger_follows(self) -> None:
        done = self.change()

        self.assertEqual(self.names(), [WHEEL])
        self.assertEqual(self.ledger()[WHEEL]["source"]["hash"], "g1")
        self.assertNotIn(BACKGLASS, self.ledger())
        self.assertEqual(done["changed"], [{"file": "(Backglass) Cactus.png",
                                            "to": "(Wheel) Cactus.png"}])

    def test_a_copy_keeps_the_original_and_both_are_in_the_ledger(self) -> None:
        self.change(way=file_move.KIND_COPY)

        self.assertEqual(self.names(), [BACKGLASS, WHEEL])
        self.assertEqual(sorted(self.ledger()), sorted([BACKGLASS, WHEEL]))

    def test_undo_puts_the_name_and_the_ledger_back(self) -> None:
        done = self.change()

        file_move.undo(GAME_ID, done["undo"])

        self.assertEqual(self.names(), [BACKGLASS])
        self.assertEqual(list(self.ledger()), [BACKGLASS])

    def test_the_check_counts_nothing_filled(self) -> None:
        checked = file_move.kind_check(GAME_ID, [("backglass", BACKGLASS)], "wheel")

        self.assertEqual((checked["movable"], checked["filled"]), (1, 0))


class IntoAFilledKindTests(KindCase):
    def setUp(self) -> None:
        super().setUp()
        self.put(WHEEL, b"wheel")

    def test_the_check_says_the_kind_is_filled_and_nothing_changes(self) -> None:
        checked = file_move.kind_check(GAME_ID, [("backglass", BACKGLASS)], "wheel")

        self.assertEqual((checked["movable"], checked["filled"]), (1, 1))
        self.assertEqual(self.names(), [BACKGLASS, WHEEL])

    def test_skip_leaves_both_files_and_makes_no_undo(self) -> None:
        done = self.change()

        self.assertEqual(self.names(), [BACKGLASS, WHEEL])
        self.assertEqual(done["undo"], "")
        self.assertEqual(len(done["skipped"]), 1)

    def test_replace_keeps_the_file_that_was_there_in_backups_and_undo_brings_it_back(
            self) -> None:
        done = self.change(clash=file_move.CLASH_REPLACE)

        self.assertEqual(self.names(), [WHEEL])
        self.assertEqual((self.folder / WHEEL).read_bytes(), b"glass")
        self.assertEqual(self.kept(), ["(Wheel) Cactus.png"])

        file_move.undo(GAME_ID, done["undo"])

        self.assertEqual(self.names(), [BACKGLASS, WHEEL])
        self.assertEqual((self.folder / WHEEL).read_bytes(), b"wheel")
        self.assertEqual((self.folder / BACKGLASS).read_bytes(), b"glass")

    def test_swap_exchanges_the_kinds_and_loses_neither_file(self) -> None:
        done = self.change(clash=file_move.CLASH_SWAP)

        self.assertEqual(self.names(), [BACKGLASS, WHEEL])
        self.assertEqual((self.folder / WHEEL).read_bytes(), b"glass")
        self.assertEqual((self.folder / BACKGLASS).read_bytes(), b"wheel")
        self.assertEqual(self.kept(), [])
        self.assertEqual(done["swapped"], [{"file": "(Wheel) Cactus.png",
                                            "to": "(Backglass) Cactus.png"}])

        file_move.undo(GAME_ID, done["undo"])

        self.assertEqual((self.folder / WHEEL).read_bytes(), b"wheel")
        self.assertEqual((self.folder / BACKGLASS).read_bytes(), b"glass")

    def test_a_copy_cannot_swap(self) -> None:
        with self.assertRaises(service_errors.RefusedError):
            self.change(way=file_move.KIND_COPY, clash=file_move.CLASH_SWAP)

        self.assertEqual(self.names(), [BACKGLASS, WHEEL])


class WhatCannotChangeTests(KindCase):
    def test_a_file_that_is_not_there_is_skipped_with_a_reason(self) -> None:
        done = self.change(path="medias/(Backglass) Nowhere.png")

        self.assertEqual(done["changed"], [])
        self.assertTrue(done["skipped"][0]["reason"])

    def test_a_kind_that_holds_another_sort_of_file_is_skipped(self) -> None:
        done = self.change(to="backglass_video")

        self.assertEqual(done["changed"], [])
        self.assertEqual(self.names(), [BACKGLASS])

    def test_a_table_that_is_playing_refuses_the_change(self) -> None:
        self.running = launch_state.LaunchState(launching=True, game_id=GAME_ID)

        with self.assertRaises(service_errors.BlockedError):
            self.change()

        self.assertEqual(self.names(), [BACKGLASS])

    def test_the_first_page_does_not_leave_the_later_pages_behind(self) -> None:
        self.put("medias/(Flyer) Cactus.png", b"one")
        self.put("medias/(Flyer 2) Cactus.png", b"two")

        done = self.change(to="wheel", kind="flyer", path="medias/(Flyer) Cactus.png")

        self.assertEqual(done["changed"], [])
        self.assertIn("medias/(Flyer 2) Cactus.png", self.names())

    def test_a_later_page_does_not_go_where_there_is_no_first_page(self) -> None:
        self.put("medias/(Flyer 2) Cactus.png", b"two")
        self.put("medias/(Flyer) Cactus.png", b"one")

        done = self.change(to="instruction_card", kind="flyer",
                           path="medias/(Flyer 2) Cactus.png")

        self.assertEqual(done["changed"], [])

    def test_a_swap_with_a_second_spelling_in_the_way_skips_instead_of_failing(self) -> None:
        self.put(WHEEL, b"wheel")
        self.put("medias/(Wheel) Cactus.jpg", b"wheel-jpg")
        self.put("medias/(Backglass) Cactus.jpg", b"glass-jpg")

        done = self.change(clash=file_move.CLASH_SWAP)

        self.assertEqual(done["changed"], [])
        self.assertEqual(len(self.names()), 4)


class SharedDefaultNameTests(KindCase):
    def setUp(self) -> None:
        super().setUp()
        (self.folder / BACKGLASS).unlink()
        self.put("medias/wheel.png", b"shared-wheel")

    def test_a_file_at_the_shared_default_name_takes_the_games_own_name(self) -> None:
        done = self.change(path="medias/wheel.png", kind="wheel", to="backglass")

        self.assertEqual(done["changed"], [{"file": "wheel.png", "to": "(Backglass) Cactus.png"}])
        self.assertEqual(self.names(), [BACKGLASS])
        self.assertEqual((self.folder / BACKGLASS).read_bytes(), b"shared-wheel")

        file_move.undo(GAME_ID, done["undo"])

        self.assertEqual(self.names(), ["medias/wheel.png"])

    def test_a_kind_that_shows_a_shared_default_counts_as_shown_not_filled(self) -> None:
        self.put("medias/bg.png", b"shared-glass")

        checked = file_move.kind_check(GAME_ID, [("wheel", "medias/wheel.png")], "backglass")

        self.assertEqual((checked["movable"], checked["filled"], checked["shown"]), (1, 0, 1))
