"""Protects: (b) the job panel keeps its promises: Needs You and Failed read first, a thing opens
where its type says, and the title names the job and what it ran on.
"""

from __future__ import annotations

import unittest

from common.runtime import jobs
from manager.system import job_panel


def _item(state: str, name: str = "x", section: str = "", **more: object) -> dict:
    return {"type": "game", "id": name, "name": name, "state": state, "section": section,
            **more}


class GroupsTests(unittest.TestCase):
    def test_items_read_needs_you_then_failed_then_done_then_skipped(self) -> None:
        items = [_item(jobs.ITEM_DONE, "d"), _item(jobs.ITEM_SKIPPED, "s"),
                 _item(jobs.ITEM_FAILED, "f"), _item(jobs.ITEM_NEEDS_YOU, "n")]
        order = [group[0]["name"] for _heading, group in job_panel._groups(items)]
        self.assertEqual(["n", "f", "d", "s"], order)

    def test_a_section_splits_its_state_and_names_the_group(self) -> None:
        items = [_item(jobs.ITEM_DONE, "a", "Sent"), _item(jobs.ITEM_DONE, "b", "Sent"),
                 _item(jobs.ITEM_DONE, "c")]
        groups = job_panel._groups(items)
        self.assertEqual(["Sent"], [heading for heading, _ in groups[:1]])
        self.assertEqual([2, 1], [len(group) for _heading, group in groups])

    def test_a_state_with_nothing_in_it_has_no_group(self) -> None:
        self.assertEqual([], job_panel._groups([]))
        self.assertEqual(1, len(job_panel._groups([_item(jobs.ITEM_FAILED)])))


class AddressTests(unittest.TestCase):
    def test_a_link_the_item_names_wins(self) -> None:
        self.assertEqual("?view=media&game=g",
                         job_panel._address_of(_item(jobs.ITEM_DONE, link="?view=media&game=g")))

    def test_a_game_opens_in_games_on_that_game(self) -> None:
        address = job_panel._address_of({"type": "game", "id": "g1"})
        self.assertIn("view=games", address)
        self.assertIn("game=g1", address)

    def test_a_table_and_a_collection_open_on_theirs(self) -> None:
        self.assertIn("table=t1", job_panel._address_of({"type": "table", "id": "t1"}))
        self.assertIn("collection=c1", job_panel._address_of({"type": "collection", "id": "c1"}))

    def test_a_file_has_nowhere_of_its_own_to_open(self) -> None:
        self.assertEqual("", job_panel._address_of({"type": "file", "id": "f"}))


class StartedTests(unittest.TestCase):
    def test_a_person_starting_it_adds_nothing_to_the_time(self) -> None:
        said = job_panel._started({"started_at": 1_700_000_000}, "")
        self.assertNotIn("automatically", said)

    def test_a_schedule_and_a_startup_say_so(self) -> None:
        schedule = job_panel._started({"started_at": 1_700_000_000,
                                       "started_by": {"by": jobs.BY_SCHEDULE}}, "")
        startup = job_panel._started({"started_at": 1_700_000_000,
                                      "started_by": {"by": jobs.BY_STARTUP}}, "")
        plain = job_panel._started({"started_at": 1_700_000_000}, "")
        self.assertTrue(schedule.startswith(plain) and schedule != plain)
        self.assertTrue(startup.startswith(plain) and startup != plain)
        self.assertNotEqual(schedule, startup)

    def test_a_setting_names_the_setting(self) -> None:
        said = job_panel._started(
            {"started_at": 1_700_000_000,
             "started_by": {"by": jobs.BY_SETTING,
                            "setting": "automatic.get_media_for_new_games"}}, "")
        self.assertIn("automatically", said)

    def test_a_job_started_by_another_names_it_when_it_is_known(self) -> None:
        job = {"started_at": 1_700_000_000, "started_by": {"by": jobs.BY_JOB, "job": "j"}}
        self.assertIn("Download", job_panel._started(job, "Download"))
        self.assertNotIn("Download", job_panel._started(job, ""))


class TitleTests(unittest.TestCase):
    def test_the_title_is_the_job_and_what_it_ran_on(self) -> None:
        job = {"kind": jobs.KIND_MARKS, "title": "",
               "target": [{"type": "game", "id": "a", "name": "Alpha"}]}
        self.assertTrue(job_panel.name_of(job).endswith("· Alpha"))

    def test_a_job_with_no_target_is_just_its_name(self) -> None:
        self.assertNotIn("·", job_panel.name_of({"kind": jobs.KIND_MARKS, "target": []}))


if __name__ == "__main__":
    unittest.main()
