"""Protects: (c) a new game's first media fill ending for good when VPinFE is closed or
the connection drops partway, which left the game with the media it had by then.

The fill a game gets when it is new is its only automatic one, because it stops looking new
once it has an id. `media_owed` is what carries the unfinished part across a quit.
"""

from __future__ import annotations

import time
from datetime import date
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import requests

from common.games import library_refresh, media_fill, media_owed
from common.online import sources
from common.runtime import jobs
from extensions.vpinmediadb import catalog as vpinmediadb
from tests.games.test_media_fill import FOLDER, OTHER, _Library, _url


class _Owed(_Library):
    def setUp(self) -> None:
        super().setUp()
        self.quit = False
        media_fill.reset_for_tests()
        jobs.reset_for_tests()
        self.addCleanup(media_fill.reset_for_tests)
        self.addCleanup(jobs.reset_for_tests)
        for patcher in (
                patch.object(media_owed.paths, "STATE_DIR", self.root / "state"),
                patch.object(media_fill, "_proceed",
                             lambda: media_fill.enabled() and not self.quit),
                patch("common.games.library_folders.configured", return_value=[]),
                patch("common.games.library_folders.answering", return_value=[]),
                patch("common.games.library_folders.blocked_games", return_value=[])):
            patcher.start()
            self.addCleanup(patcher.stop)

    def wait(self) -> None:
        deadline = time.monotonic() + 10
        while media_fill._running or jobs.active(jobs.KIND_MEDIA_FILL):
            self.assertLess(time.monotonic(), deadline, "the fill never finished")
            time.sleep(0.02)

    def owed(self) -> dict[str, Any]:
        return {Path(one.folder).name: one for one in media_owed.entries()}

    def down(self) -> Any:
        """The only source cannot be reached."""
        return Together(patch.object(vpinmediadb, "_MANIFEST", None),
                     patch.object(vpinmediadb, "load", return_value=None))

    def quit_after_one_file(self) -> None:
        """VPinFE is closed once the first file has downloaded."""
        placed = self.downloads.side_effect

        def download(got: str, path: Path) -> None:
            placed(got, path)
            self.quit = True
            self.downloads.side_effect = placed

        self.downloads.side_effect = download


class Together:
    def __init__(self, *patchers: Any) -> None:
        self.patchers = patchers

    def __enter__(self) -> None:
        for one in self.patchers:
            one.start()

    def __exit__(self, *_: object) -> None:
        for one in reversed(self.patchers):
            one.stop()


class QuitTests(_Owed):
    def test_a_quit_partway_through_a_game_leaves_what_it_still_owes_for_the_next_start(
            self) -> None:
        self.quit_after_one_file()

        media_fill.request([self.folder])
        self.wait()

        self.assertEqual(len(self.placed()), 1)
        self.assertIn(FOLDER, self.owed())

        self.quit = False
        media_fill.request_owed()
        self.wait()

        self.assertEqual(len(self.placed()), 4)
        self.assertEqual(self.owed(), {})

    def test_a_quit_after_the_game_is_noted_and_before_its_fill_starts_loses_nothing(
            self) -> None:
        media_fill.owe([self.folder])
        self.assertEqual(self.placed(), {})

        media_fill.request_owed()
        self.wait()

        self.assertIn(f"(Wheel) {FOLDER}.png", self.placed())
        self.assertEqual(self.owed(), {})

    def test_a_game_is_noted_by_its_folder_and_named_by_its_id_once_it_has_one(self) -> None:
        media_fill.owe([self.folder])

        media_owed.link(self.games.values())

        (entry,) = media_owed.entries()
        self.assertEqual(entry.id, next(iter(self.games)))

    def test_a_fill_that_gets_everything_leaves_nothing_owed(self) -> None:
        media_fill.request([self.folder])
        self.wait()

        self.assertEqual(self.owed(), {})

    def test_a_slot_no_source_has_is_asked_once(self) -> None:
        other = self.game(OTHER, "eightball")
        media_fill.request([other])
        self.wait()
        asked = self.downloads.call_count

        self.assertEqual(self.owed(), {})
        media_fill.request_owed()
        self.wait()
        self.assertEqual(self.downloads.call_count, asked)

    def test_a_file_the_person_deleted_is_not_fetched_again(self) -> None:
        media_fill.request([self.folder])
        self.wait()
        (self.folder / "medias" / f"(Wheel) {FOLDER}.png").unlink()
        fetched = self.downloads.call_count

        media_fill.request_owed()
        self.wait()

        self.assertEqual(self.downloads.call_count, fetched)
        self.assertNotIn(f"(Wheel) {FOLDER}.png", self.placed())

    def test_switched_off_nothing_is_noted_and_what_was_noted_waits(self) -> None:
        media_fill.owe([self.folder])
        self.config.read_dict({"automatic": {"get_media_for_new_games": "false"}})

        self.assertEqual(media_fill.owe([self.root / "another"]), [])
        self.assertEqual(media_fill.request_owed(), 0)
        self.assertEqual(self.placed(), {})
        self.assertEqual(list(self.owed()), [FOLDER])

        self.config.read_dict({"automatic": {"get_media_for_new_games": "true"}})
        media_fill.request_owed()
        self.wait()
        self.assertIn(f"(Wheel) {FOLDER}.png", self.placed())

    def test_a_run_for_games_already_started_says_nothing_when_it_finds_none(self) -> None:
        media_fill.owe([self.folder])
        job = MagicMock()
        with patch.object(media_fill, "_start"):
            media_fill.request_owed()
            media_fill._work(job)
        self.assertTrue(job.quiet_if_empty)

        job = MagicMock()
        with patch.object(media_fill, "_start"):
            media_fill.request([self.folder])
            media_fill._work(job)
        self.assertFalse(job.quiet_if_empty)


class ConnectionTests(_Owed):
    def test_a_source_that_cannot_be_reached_leaves_every_kind_owed_until_it_answers(
            self) -> None:
        with self.down():
            media_fill.request([self.folder])
            self.wait()
        self.assertEqual(self.downloads.call_count, 0)
        self.assertIn(FOLDER, self.owed())

        media_fill.request_owed()
        self.wait()

        self.assertIn(f"(Wheel) {FOLDER}.png", self.placed())
        self.assertEqual(self.owed(), {})

    def test_a_connection_lost_between_two_files_leaves_the_rest_owed(self) -> None:
        placed = self.downloads.side_effect

        def drops(url: str, path: Path) -> None:
            if url != _url("wheel.png"):
                raise requests.ConnectionError("dropped")
            placed(url, path)

        self.downloads.side_effect = drops
        media_fill.request([self.folder])
        self.wait()
        self.assertIn(f"(Wheel) {FOLDER}.png", self.placed())
        self.assertIn(FOLDER, self.owed())

        self.downloads.side_effect = placed
        media_fill.request_owed()
        self.wait()

        self.assertIn(f"(Backglass) {FOLDER}.png", self.placed())
        self.assertEqual(self.owed(), {})

    def test_a_run_stops_after_three_games_in_a_row_nothing_answered_for(self) -> None:
        games = [self.folder] + [self.game(f"Table {at}", "fathom") for at in range(4)]
        asked: list[str] = []

        def silent(game_id: str, *_: Any, **__: Any) -> None:
            asked.append(game_id)
            raise requests.ConnectionError("dropped")

        with patch.object(media_fill, "_fetch", silent):
            media_fill.request(games)
            self.wait()

        self.assertEqual(len(set(asked)), 3)
        self.assertEqual(len(self.owed()), 5)
        reached = [one for one in media_owed.entries() if one.kinds is not None]
        self.assertEqual(len(reached), 3)

    def test_a_game_is_not_asked_for_what_a_run_before_it_finished(self) -> None:
        placed = self.downloads.side_effect

        def drops(url: str, path: Path) -> None:
            if url != _url("wheel.png"):
                raise requests.ConnectionError("dropped")
            placed(url, path)

        self.downloads.side_effect = drops
        media_fill.request([self.folder])
        self.wait()
        self.downloads.reset_mock()

        media_fill.request_owed()
        self.wait()

        self.assertNotIn(_url("wheel.png"),
                         [call.args[0] for call in self.downloads.call_args_list])


class GivingUpTests(_Owed):
    def setUp(self) -> None:
        super().setUp()
        self.today = date(2027, 1, 1)
        clock = MagicMock(wraps=date)
        clock.today = lambda: self.today
        patcher = patch.object(media_owed, "date", clock)
        patcher.start()
        self.addCleanup(patcher.stop)

        def refused(url: str, path: Path) -> None:
            reply = requests.Response()
            reply.status_code = 500
            raise requests.HTTPError("server error", response=reply)

        self.downloads.side_effect = refused

    def test_a_file_that_fails_though_its_site_answered_is_given_up_after_five_days(
            self) -> None:
        media_fill.request([self.folder])
        self.wait()
        for day in range(2, 6):
            self.assertIn(FOLDER, self.owed(), f"gone before day {day}")
            self.today = date(2027, 1, day)
            media_fill.request_owed()
            self.wait()

        self.assertEqual(self.owed(), {})

    def test_a_second_try_on_the_same_day_is_not_another_day(self) -> None:
        media_fill.request([self.folder])
        self.wait()
        for _ in range(6):
            media_fill.request_owed()
            self.wait()

        (entry,) = media_owed.entries()
        self.assertEqual(entry.failed_days, 1)

    def test_the_hourly_wake_leaves_a_game_that_failed_today_to_the_next_start(self) -> None:
        media_fill.request([self.folder])
        self.wait()
        self.downloads.reset_mock()

        self.assertEqual(media_fill.request_owed(wake=True), 0)
        self.wait()
        self.downloads.assert_not_called()

        media_fill.request_owed()
        self.wait()
        self.assertTrue(self.downloads.called)

    def test_nothing_that_answered_no_is_counted_as_a_day(self) -> None:
        self.downloads.side_effect = requests.ConnectionError("dropped")
        media_fill.request([self.folder])
        self.wait()

        (entry,) = media_owed.entries()
        self.assertEqual(entry.failed_days, 0)


class StuckLookupTests(_Owed):
    def stuck(self, names: set[str]) -> Any:
        """A lookup that keeps failing for these games, while the source stays up."""
        real = media_fill._fetch

        def fetch(game_id: str, kind: str, vps_id: str, size: str, game: Any = None) -> Any:
            if Path(str(game.full_path_game)).name in names:
                return media_fill.Waiting("VPinMediaDB", vpinmediadb.ID)
            return real(game_id, kind, vps_id, size, game)

        return patch.object(media_fill, "_fetch", fetch)

    def test_a_failing_lookup_is_a_failing_day_only_when_other_games_were_answered(
            self) -> None:
        other = self.game("Second", "fathom")
        with self.stuck({FOLDER}):
            media_fill.request([self.folder])
            self.wait()
            self.assertEqual(self.owed()[FOLDER].failed_days, 0)

            media_fill.request([self.folder, other])
            self.wait()

        self.assertEqual(self.owed()[FOLDER].failed_days, 1)
        self.assertNotIn("Second", self.owed())

    def test_games_that_keep_failing_do_not_hold_up_the_ones_behind_them(self) -> None:
        stuck = [self.game(f"Stuck {at}", "fathom") for at in range(3)]
        with self.stuck({one.name for one in stuck}):
            media_fill.request([*stuck, self.folder])
            self.wait()
            self.assertNotIn(f"(Wheel) {FOLDER}.png", self.placed())

            media_fill.request_owed()
            self.wait()

        self.assertIn(f"(Wheel) {FOLDER}.png", self.placed())
        self.assertNotIn(FOLDER, self.owed())


class GoneTests(_Owed):
    def test_a_game_the_library_no_longer_holds_is_forgotten_when_every_location_answers(
            self) -> None:
        media_owed.put([str(self.root / "removed")])

        media_fill.request_owed()
        self.wait()

        self.assertNotIn("removed", self.owed())

    def test_a_folder_that_is_there_but_was_not_read_is_kept(self) -> None:
        unread = self.root / "unread"
        unread.mkdir()
        media_owed.put([str(unread)])

        media_fill.request_owed()
        self.wait()

        self.assertIn("unread", self.owed())

    def test_a_folder_reached_through_a_link_is_the_same_game(self) -> None:
        linked = self.root / "linked"
        try:
            linked.symlink_to(self.folder, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("this device cannot make a link")
        media_owed.put([str(linked)])

        self.assertEqual(media_owed.put([str(self.folder)]), [])

    def test_a_game_on_a_location_that_is_away_is_kept(self) -> None:
        media_owed.put([str(self.root / "away")])

        with patch("common.games.library_folders.configured", return_value=["a"]):
            media_fill.request_owed()
            self.wait()

        self.assertIn("away", self.owed())


class WakeTests(_Owed):
    def setUp(self) -> None:
        super().setUp()
        library_refresh._startup_ended.clear()
        self.addCleanup(library_refresh._startup_ended.clear)
        media_owed.put([str(self.folder)])

    def test_it_waits_for_the_startup_read(self) -> None:
        self.assertEqual(media_fill.finish_owed(), 0)
        self.assertEqual(self.placed(), {})

    def test_it_runs_once_the_startup_read_has_ended(self) -> None:
        library_refresh.mark_startup_read_ended()

        self.assertEqual(media_fill.finish_owed(), 1)
        self.wait()

        self.assertIn(f"(Wheel) {FOLDER}.png", self.placed())

    def test_it_waits_while_a_library_read_runs(self) -> None:
        library_refresh.mark_startup_read_ended()
        with patch.object(jobs, "active", side_effect=lambda kind: kind == jobs.KIND_LIBRARY_SCAN):
            self.assertEqual(media_fill.finish_owed(), 0)

    def test_it_waits_while_a_source_cannot_be_reached(self) -> None:
        library_refresh.mark_startup_read_ended()
        with self.down():
            self.assertEqual(media_fill.finish_owed(), 0)
        self.assertEqual(self.downloads.call_count, 0)

    def test_it_waits_while_a_source_has_no_asks_left(self) -> None:
        library_refresh.mark_startup_read_ended()
        with patch("common.online.source_limits.seconds_to_wait", return_value=600):
            self.assertEqual(media_fill.finish_owed(), 0)

    def test_it_posts_no_notice_for_a_source_that_is_down(self) -> None:
        library_refresh.mark_startup_read_ended()
        with self.down(), patch.object(sources, "passed_over") as passed:
            media_fill.finish_owed()
        passed.assert_not_called()
