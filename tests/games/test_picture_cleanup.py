"""Protects: (a) a picture marked Keep is never deleted by the automatic cleanup, and the
cleanup deletes nothing a rule did not name.

The two rules under Settings > Library > Automatic, the kept pictures they leave alone, and
the job that is submitted only where something is to be deleted.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import patch

from PIL import Image

from common.config.config_store import ConfigStore
from common.games import picture_cleanup, pictures
from common.media import sized_media
from common.runtime import jobs
from tests.support.library import TempTree, fake_game, write_game

GAME_ID = "Cleanup0001"
FOLDER = "Example (Maker 1990)"


def _png() -> Image.Image:
    return Image.new("RGB", (40, 80), (200, 40, 40))


class CleanupTests(TempTree):
    def setUp(self) -> None:
        super().setUp()
        info = {"Info": {"Title": "Example"},
                "vpinfe": {"schema": 2, "id": GAME_ID, "default_table": "t1"},
                "tables": {"t1": {"id": "t1", "filename": "t1.vpx"}}}
        self.folder = write_game(self.root, FOLDER, info=info, vpx=False,
                                 files={"t1.vpx": b"vpx"})
        catalog = {GAME_ID: fake_game(self.folder, FOLDER, meta=info)}
        for patcher in (patch("common.games.game_repository.catalog", return_value=catalog),
                        patch.object(sized_media, "ROOT", self.root / "sized")):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.now = datetime.now()
        self.ini = TemporaryDirectory()
        self.addCleanup(self.ini.cleanup)

    def _config(self, *, older: str = "0", per_game: str = "0") -> ConfigStore:
        path = Path(self.ini.name) / "vpinfe.ini"
        path.write_text(f"[automatic]\ndelete_pictures_older_than = {older}\n"
                        f"pictures_kept_per_game = {per_game}\n", encoding="utf-8")
        return ConfigStore(str(path))

    def _take(self, days_ago: int, *, kept: bool = False) -> str:
        name = pictures.keep(_png(), self.folder, table_id="t1",
                             taken=self.now - timedelta(days=days_ago, minutes=1)).name
        if kept:
            pictures.set_kept(self.folder, name, True)
        return name

    def _doomed(self, config: ConfigStore) -> set[str]:
        return {one["name"] for one in picture_cleanup.pending(config)}

    def test_both_rules_off_delete_nothing(self) -> None:
        self._take(400)
        self._take(1)

        self.assertEqual(set(), self._doomed(self._config()))

    def test_the_age_rule_deletes_what_is_older_and_no_more(self) -> None:
        old = self._take(100)
        self._take(10)

        self.assertEqual({old}, self._doomed(self._config(older="90")))

    def test_the_count_rule_keeps_the_newest_of_a_game(self) -> None:
        oldest = self._take(30)
        middle = self._take(20)
        self._take(10)

        self.assertEqual({oldest, middle}, self._doomed(self._config(per_game="1")))

    def test_a_picture_goes_when_either_rule_says_so(self) -> None:
        ancient = self._take(200)
        second = self._take(5)
        self._take(2)

        self.assertEqual({ancient, second},
                         self._doomed(self._config(older="90", per_game="1")))

    def test_a_kept_picture_survives_the_age_rule(self) -> None:
        self._take(400, kept=True)

        self.assertEqual(set(), self._doomed(self._config(older="30")))

    def test_a_kept_picture_survives_the_count_rule_and_does_not_count_toward_it(self) -> None:
        self._take(40, kept=True)
        self._take(30, kept=True)
        oldest_unkept = self._take(20)
        self._take(10)

        self.assertEqual({oldest_unkept}, self._doomed(self._config(per_game="1")))

    def test_the_job_deletes_the_named_pictures_and_leaves_the_kept_one(self) -> None:
        kept = self._take(400, kept=True)
        gone = self._take(300)
        stays = self._take(1)
        submitted: list[Any] = []

        def run_now(kind: str, work: Any, **_: Any) -> None:
            submitted.append((kind, work(None)))

        with patch.object(jobs, "submit", side_effect=run_now):
            started = picture_cleanup.start(self._config(older="90"))

        self.assertTrue(started)
        [(kind, result)] = submitted
        self.assertEqual(jobs.KIND_PICTURES_CLEAN, kind)
        self.assertEqual(1, result["removed"])
        self.assertEqual({kept, stays}, {one["name"] for one in pictures.listed(self.folder)})
        self.assertNotIn(gone, {one["name"] for one in pictures.listed(self.folder)})

    def test_nothing_to_delete_submits_no_job(self) -> None:
        self._take(400, kept=True)
        self._take(1)

        with patch.object(jobs, "submit") as submit:
            started = picture_cleanup.start(self._config(older="90", per_game="5"))

        self.assertFalse(started)
        submit.assert_not_called()

    def test_a_picture_marked_kept_after_the_list_was_made_is_left_when_its_turn_comes(
            self) -> None:
        late = self._take(300)

        def run_after_marking(kind: str, work: Any, **_: Any) -> None:
            pictures.set_kept(self.folder, late, True)
            work(None)

        with patch.object(jobs, "submit", side_effect=run_after_marking):
            self.assertTrue(picture_cleanup.start(self._config(older="90")))

        self.assertEqual({late}, {one["name"] for one in pictures.listed(self.folder)})

    def test_a_game_whose_kept_marks_cannot_be_read_is_left_alone(self) -> None:
        self._take(300)
        (pictures.folder_of(self.folder) / pictures.KEPT_FILE).write_text("{", encoding="utf-8")

        self.assertEqual(set(), self._doomed(self._config(older="90")))

    def test_a_cleanup_refused_for_a_busy_job_is_still_owed(self) -> None:
        self._take(300)
        config = self._config(older="90")

        with patch.object(picture_cleanup, "_last", None), \
                patch.object(jobs, "submit", side_effect=jobs.JobBusyError("busy")):
            picture_cleanup.run_if_due(config)
            self.assertTrue(picture_cleanup.due())
