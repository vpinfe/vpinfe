"""Protects: (d) a table that is up is shown as up, and only one is played at a time.

What the Manager makes of the play host's answer: which row says Playing, and whether Play
is on or off for a game.
"""

from __future__ import annotations

import unittest
from unittest import mock

from manager.kit import playing
from manager.library import game_acts
from manager.overview import front

GAMES = [{"id": "g1", "name": "Taxi"}, {"id": "g2", "name": "Eight Ball"}]


def _up(game_id: str = "g1", table_id: str = "t1") -> dict[str, dict[str, str]]:
    return {"playing": {"game_id": game_id, "table_id": table_id, "name": "Taxi"}}


class ReadingTests(unittest.TestCase):
    def test_nothing_launching_is_nothing_playing(self) -> None:
        self.assertEqual(playing.reading({"launching": False, "game_id": "g1"}, GAMES), {})

    def test_a_table_being_recorded_is_not_playing(self) -> None:
        play = {"launching": True, "game_id": "g1", "source": "capture"}
        self.assertEqual(playing.reading(play, GAMES), {})

    def test_overview_does_not_call_a_recording_playing_either(self) -> None:
        recording = {"play": {"launching": True, "game_id": "g1", "source": "capture"}}
        self.assertFalse(front._playing(recording))
        self.assertTrue(front._playing({"play": {"launching": True, "game_id": "g1"}}))

    def test_the_name_is_the_librarys_not_the_folders(self) -> None:
        play = {"launching": True, "game_id": "g1", "table_id": None, "game_name": "taxi_dir"}
        self.assertEqual(playing.reading(play, GAMES),
                         {"game_id": "g1", "table_id": "", "name": "Taxi"})

    def test_a_game_the_library_lacks_keeps_the_hosts_name(self) -> None:
        play = {"launching": True, "game_id": "gone", "game_name": "Orphan"}
        self.assertEqual(playing.reading(play, GAMES)["name"], "Orphan")


class StampTests(unittest.TestCase):
    def test_only_the_playing_game_is_marked(self) -> None:
        rows = playing.stamp([{"id": "g1"}, {"id": "g2"}], _up())
        self.assertIn(playing.FIELD, rows[0])
        self.assertNotIn(playing.FIELD, rows[1])

    def test_only_the_playing_table_is_marked(self) -> None:
        rows = playing.stamp([{"id": "t1"}, {"id": "t2"}], _up(), of_table=True)
        self.assertIn(playing.FIELD, rows[0])
        self.assertNotIn(playing.FIELD, rows[1])

    def test_a_table_with_no_id_of_its_own_marks_no_table_row(self) -> None:
        rows = playing.stamp([{"id": ""}, {"id": "t2"}], _up(table_id=""), of_table=True)
        self.assertFalse(any(playing.FIELD in row for row in rows))

    def test_nothing_playing_marks_nothing(self) -> None:
        rows = [{"id": "g1"}]
        self.assertEqual(playing.stamp(rows, {"playing": {}}), rows)


class PlayVerbTests(unittest.TestCase):
    def _verbs(self, state: dict, game_id: str):
        launch = mock.AsyncMock()
        game = next(one for one in GAMES if one["id"] == game_id)
        return game_acts.play_verbs(mock.Mock(), state, launch, game), launch

    def test_play_is_on_while_nothing_plays(self) -> None:
        found, launch = self._verbs({"playing": {}}, "g1")
        self.assertEqual(len(found), 1)
        self.assertIs(found[0].run, launch)

    def test_the_game_that_plays_offers_quit_in_place_of_play(self) -> None:
        found, _ = self._verbs(_up(), "g1")
        self.assertEqual([one.status for one in found], [True, False])
        self.assertTrue(found[1].danger)
        self.assertIsNotNone(found[1].run)

    def test_every_other_games_play_is_off_and_names_what_is_up(self) -> None:
        found, _ = self._verbs(_up(), "g2")
        self.assertEqual(len(found), 1)
        self.assertIsNone(found[0].run)
        self.assertIn("Taxi", found[0].hint)


if __name__ == "__main__":
    unittest.main()
