"""Protects: (c) a table whose `user/VPReg.ini` holds only settings shows no high scores,
although its own score file has them."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import patch

from common.games import em_scores, game_play_service, high_score_reads, score_parser
from tests.support.library import TempTree, fake_game, write_game

FOLDER = "Jacks Open (Gottlieb 1977)"
SETTINGS_ONLY = "[jacksopen]\nLUTImage=1\n"
JACKS_OPEN = "2\n53600\n53600\n3\n13\n2\n"
SCORES = "7500\n7000\n6000\n5500\n5000\nAAA\nZZZ\nXXX\nABC\nBBB\n"


class SettingsOnlyVPRegTests(TempTree):
    def setUp(self) -> None:
        super().setUp()
        # The map is downloaded at startup. Without one, looking a ROM up raises, and the
        # script's file is reached through that error rather than through what is tested.
        self.enterContext(patch.object(score_parser, "roms", {}))

    def _game(self, user: dict[str, str], info: dict[str, Any] | None = None):
        folder = write_game(self.root, FOLDER, info=info, files={
            f"user/{name}": text.encode() for name, text in user.items()})
        return fake_game(folder, FOLDER, meta=info)

    def _entry(self, rom: str) -> dict[str, str]:
        return {"id": "t1", "filename": f"{FOLDER}.vpx", "rom": rom}

    def test_the_game_just_played_is_read_from_the_tables_own_file(self) -> None:
        game = self._game({"VPReg.ini": SETTINGS_ONLY, "JacksOpen.txt": JACKS_OPEN})

        reading, path = game_play_service.parse_score_from_nvram(
            game, "jacksopen", initials="", entry=self._entry("jacksopen"))

        assert reading is not None
        self.assertEqual(Path(path or "").name, "JacksOpen.txt")
        self.assertEqual([one["score"] for one in reading["entries"]], [53600])

    def test_the_panel_reads_the_new_score_over_the_one_kept(self) -> None:
        kept = {"read_at": "2026-01-01T00:00:00Z", "score_kind": "txt", "file": "JacksOpen.txt",
                "new": [], "entries": [{"section": "", "rank": None, "initials": "",
                                        "score": 22420}]}
        info = {"Info": {"Title": "Jacks Open"}, "User": {"HighScores": {"jacksopen": kept}},
                "vpinfe": {"schema": 2, "game_id": "JacksOpen01"}}
        game = self._game({"VPReg.ini": SETTINGS_ONLY, "JacksOpen.txt": JACKS_OPEN}, info)

        with patch.object(high_score_reads, "reread_game"):
            shown = high_score_reads._look(game, self._entry("jacksopen"))

        assert shown is not None
        scores = [entry["score"] for section in shown["sections"]
                  for entry in section["entries"]]
        self.assertEqual(scores, [53600])

    def test_a_rom_the_map_does_not_know_falls_to_the_file_its_script_names(self) -> None:
        game = self._game({"VPReg.ini": "[gtb_2001]\nLUTImage=1\n", "Scores.txt": SCORES})

        with patch.object(em_scores, "_strings_of", return_value="scores.txt"):
            entries, path = em_scores.read_with_source(game, self._entry("gtb_2001"))

        self.assertEqual((entries[0].score, Path(path).name), (7500, "Scores.txt"))

    def test_a_vpreg_holding_scores_is_still_read_first(self) -> None:
        game = self._game({"VPReg.ini": "[jacksopen]\nHighScore1=90000\nHighScore1Name=AAA\n",
                           "JacksOpen.txt": JACKS_OPEN})

        found = score_parser.resolve_score_input_path("jacksopen", str(game.full_path_game))

        self.assertEqual(Path(found).name, "VPReg.ini")
