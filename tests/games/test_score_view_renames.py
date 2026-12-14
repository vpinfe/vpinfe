"""Protects: (a) a person's media files, renamed only when asked, copied first and put back by Undo.

A score view file named `(DMD)` plays as it is. Renaming it to `(ScoreView)` is the only thing
here that touches a file, so what is pinned is what is on disk afterwards.
"""

from __future__ import annotations

from unittest.mock import patch

from common.games import game_repository, score_view_names
from tests.games.test_file_move import FOLDER, GAME_ID, MoveCase


class ScoreViewRenameTests(MoveCase):
    def setUp(self) -> None:
        super().setUp()
        game = game_repository.catalog()[GAME_ID]
        patcher = patch.object(game_repository, "all_games", return_value=[game])
        patcher.start()
        self.addCleanup(patcher.stop)

    def names(self) -> list[str]:
        return sorted(path.name for path in (self.folder / "medias").glob("*"))

    def test_nothing_is_renamed_until_it_is_asked(self) -> None:
        self.put("medias/(DMD) Cactus.png")
        self.assertEqual([FOLDER], score_view_names.older_game_names())
        self.assertEqual(["(DMD) Cactus.png"], self.names())

    def test_a_file_named_dmd_takes_the_score_view_name_and_a_copy_is_kept(self) -> None:
        self.put("medias/(DMD) Cactus.png", b"picture")
        self.put("medias/(dmd) Cactus.mp4", b"video")
        done = score_view_names.rename_all()
        self.assertEqual(1, done["renamed"])
        self.assertEqual(2, done["files"])
        self.assertEqual(["(ScoreView) Cactus.mp4", "(ScoreView) Cactus.png"], self.names())
        self.assertEqual(["(DMD) Cactus.png", "(dmd) Cactus.mp4"], self.kept())
        self.assertEqual([], score_view_names.older_game_names())

    def test_a_name_already_taken_is_left_alone(self) -> None:
        self.put("medias/(DMD) Cactus.png", b"old")
        self.put("medias/(ScoreView) Cactus.png", b"new")
        self.assertEqual([], score_view_names.older_game_names())
        self.assertEqual(0, score_view_names.rename_all()["renamed"])
        self.assertEqual(b"old", (self.folder / "medias" / "(DMD) Cactus.png").read_bytes())
        self.assertEqual(b"new",
                         (self.folder / "medias" / "(ScoreView) Cactus.png").read_bytes())

    def test_fixed_names_and_other_kinds_are_not_touched(self) -> None:
        self.put("medias/dmd.png")
        self.put("medias/(FullDMD) Cactus.png")
        self.put("medias/(Real DMD) Cactus.png")
        self.assertEqual([], score_view_names.older_game_names())

    def test_undo_puts_every_name_back(self) -> None:
        self.put("medias/(DMD) Cactus.png", b"picture")
        done = score_view_names.rename_all()
        put_back = score_view_names.undo(done["undo"])
        self.assertEqual(1, put_back["undone"])
        self.assertEqual(["(DMD) Cactus.png"], self.names())
        self.assertEqual(b"picture", (self.folder / "medias" / "(DMD) Cactus.png").read_bytes())
