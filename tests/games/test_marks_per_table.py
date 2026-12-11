"""Protects: (a) a table's own rating and tags are never lost or moved into the game's."""

from __future__ import annotations

import json
from pathlib import Path

from common.games.info_file import MetaConfig
from common.games.library_discovery import discover
from tests.support.library import TempTree, fake_game, game_info, write_game

FOLDER = "Lone"
TABLE = "Lone Deluxe.vpx"
INFO = f"{FOLDER}.info"


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _marks(entry: dict) -> tuple[int, list[str]]:
    user = entry.get("user") or {}
    return user.get("rating", 0), user.get("tags", [])


class OneTable(TempTree):
    def setUp(self) -> None:
        super().setUp()
        record = game_info(
            "Lone", game_id="Lone000001",
            User={"Rating": 3, "Favorite": True, "Tags": ["Game", "Both"]},
            tables={"a": {"id": "a", "filename": TABLE,
                          "user": {"rating": 5, "tags": ["Mine", "Both"], "start_count": 4}}})
        self.folder = write_game(self.root, FOLDER, info=record, vpx=False, files={TABLE: b"x"})

    def _data(self) -> dict:
        return MetaConfig(str(self.folder / INFO)).data

    def _save(self) -> None:
        MetaConfig(str(self.folder / INFO)).write_config()

    def _edit_file(self, **user) -> None:
        stored = _json(self.folder / INFO)
        stored["User"].update(user)
        (self.folder / INFO).write_text(json.dumps(stored), encoding="utf-8")

    def test_the_tables_marks_and_the_games_marks_both_survive_a_save(self) -> None:
        self._save()
        self._save()

        data = self._data()

        self.assertEqual((3, ["Game", "Both"]), (data["User"]["Rating"], data["User"]["Tags"]))
        self.assertEqual((5, ["Mine", "Both"]), _marks(data["tables"]["a"]))
        self.assertEqual(4, data["tables"]["a"]["user"]["start_count"])

    def test_the_file_shows_the_tables_rating_and_all_the_tags_to_other_programs(self) -> None:
        self._save()

        shown = _json(self.folder / INFO)["User"]

        self.assertEqual(5, shown["Rating"])
        self.assertEqual({"Game", "Both", "Mine"}, set(shown["Tags"]))

    def test_a_table_with_no_marks_of_its_own_shows_the_games(self) -> None:
        record = game_info("Lone", game_id="Lone000001", User={"Rating": 3, "Tags": ["Game"]},
                           tables={"a": {"id": "a", "filename": TABLE}})
        folder = write_game(self.root, "Plain", info=record, vpx=False, files={TABLE: b"x"})
        MetaConfig(str(folder / "Plain.info")).write_config()

        stored = _json(folder / "Plain.info")

        self.assertEqual((3, ["Game"]), (stored["User"]["Rating"], stored["User"]["Tags"]))
        reread = MetaConfig(str(folder / "Plain.info")).data
        self.assertEqual((0, []), _marks(reread["tables"]["a"]))

    def test_a_file_a_beta_build_wrote_reads_the_same_and_is_not_changed_by_reading(self) -> None:
        before = (self.folder / INFO).read_bytes()

        data = self._data()

        self.assertEqual(before, (self.folder / INFO).read_bytes())
        self.assertEqual((3, ["Game", "Both"]), (data["User"]["Rating"], data["User"]["Tags"]))
        self.assertEqual((5, ["Mine", "Both"]), _marks(data["tables"]["a"]))

    def test_a_tag_another_program_adds_is_the_games(self) -> None:
        self._save()
        self._edit_file(Tags=["Game", "Both", "Mine", "New"])

        data = self._data()

        self.assertEqual(["Game", "Both", "New"], data["User"]["Tags"])
        self.assertEqual(["Mine", "Both"], data["tables"]["a"]["user"]["tags"])

    def test_a_tag_another_program_removes_stays_removed(self) -> None:
        self._save()
        self._edit_file(Tags=["Game", "Both"])

        data = self._data()

        self.assertEqual(["Game", "Both"], data["User"]["Tags"])
        self.assertEqual(["Both"], data["tables"]["a"]["user"]["tags"])

    def test_a_new_rating_from_another_program_is_the_tables(self) -> None:
        self._save()
        self._edit_file(Rating=8)

        data = self._data()

        self.assertEqual(8, data["tables"]["a"]["user"]["rating"])
        self.assertEqual(3, data["User"]["Rating"])

    def test_a_second_table_moves_nothing(self) -> None:
        self._save()
        data = MetaConfig(str(self.folder / INFO))
        data.data["tables"]["b"] = {"id": "b", "filename": "Lone VR.vpx"}
        (self.folder / "Lone VR.vpx").write_bytes(b"y")
        data.write_config()

        after = self._data()

        self.assertEqual((3, ["Game", "Both"]), (after["User"]["Rating"], after["User"]["Tags"]))
        self.assertEqual((5, ["Mine", "Both"]), _marks(after["tables"]["a"]))
        self.assertEqual((0, []), _marks(after["tables"]["b"]))

    def test_going_back_to_one_table_moves_nothing(self) -> None:
        self._save()
        meta = MetaConfig(str(self.folder / INFO))
        meta.data["tables"]["b"] = {"id": "b", "filename": "Lone VR.vpx",
                                    "user": {"rating": 7, "tags": ["VR"]}}
        (self.folder / "Lone VR.vpx").write_bytes(b"y")
        meta.write_config()

        meta = MetaConfig(str(self.folder / INFO))
        meta.drop_table("b")
        (self.folder / "Lone VR.vpx").unlink()
        meta.write_config()
        after = self._data()

        self.assertEqual((3, ["Game", "Both"]), (after["User"]["Rating"], after["User"]["Tags"]))
        self.assertEqual((5, ["Mine", "Both"]), _marks(after["tables"]["a"]))


class RefreshAdoptsAFile(TempTree):
    def test_a_file_a_program_wrote_beside_the_table_is_taken_in_without_a_save(self) -> None:
        record = game_info("Lone", game_id="Lone000001", User={"Rating": 3},
                           tables={"a": {"id": "a", "filename": TABLE}})
        folder = write_game(self.root, FOLDER, info=record, vpx=False, files={TABLE: b"x"})
        (folder / "Lone Deluxe.info").write_text(
            json.dumps({"User": {"Rating": 9, "Tags": ["Seen"]}}), encoding="utf-8")
        game = fake_game(folder, FOLDER, meta=record, table_files=[TABLE])

        discover([game])

        data = MetaConfig(str(folder / INFO)).data
        self.assertEqual(3, data["User"]["Rating"])
        self.assertEqual((9, ["Seen"]), _marks(data["tables"]["a"]))
        self.assertTrue(_json(folder / "Lone Deluxe.info")["vpinfe"]["table"])

    def test_a_settled_game_is_not_written_again(self) -> None:
        record = game_info("Lone", game_id="Lone000001", User={"Rating": 3},
                           tables={"a": {"id": "a", "filename": TABLE}})
        folder = write_game(self.root, FOLDER, info=record, vpx=False, files={TABLE: b"x"})
        (folder / "Lone Deluxe.info").write_text(
            json.dumps({"User": {"Rating": 9}}), encoding="utf-8")
        game = fake_game(folder, FOLDER, meta=record, table_files=[TABLE])
        discover([game])
        settled = (folder / "Lone Deluxe.info").read_bytes()

        totals = discover([game])

        self.assertEqual(0, totals["games"])
        self.assertEqual(settled, (folder / "Lone Deluxe.info").read_bytes())
