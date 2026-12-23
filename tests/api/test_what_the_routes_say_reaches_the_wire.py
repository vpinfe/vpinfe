"""Protects: (b) every key the upload operations answer with is one the wire model carries.

A key the model does not name is dropped on the way out without a word, so a sender that
reads it sees a default and decides the wrong thing.
"""

from __future__ import annotations

import unittest

from common.uploads import upload_ops
from httpapi import models
from tests.api.test_uploads_arrival import _Api


def _unnamed(answer: dict, model: type[models.ApiModel], where: str) -> list[str]:
    return [f"{where}.{key}" for key in answer if key not in model.model_fields]


class WhatTheOperationsSayTests(_Api):
    def test_the_analysis_keys_are_all_on_the_wire(self) -> None:
        upload_id = self._session("Multi v2.vpx", b"x")

        said = upload_ops.analysis_of(upload_id)

        self.assertEqual(_unnamed(said, models.Analysis, "analysis"), [])

    def test_the_plan_keys_are_all_on_the_wire(self) -> None:
        upload_id = self._drop({"Alpha.vpx": b"changed", "Bravo.vpx": b"x", "Delta.vpx": b"new"})

        said = upload_ops.plan_for(upload_id, {"game_dir": str(self.folder)})

        missing = _unnamed(said, models.ImportPlanResource, "plan")
        for one in said["blocked"]:
            missing += _unnamed(one, models.BlockedAsset, "blocked")
        for item in said["items"]:
            missing += _unnamed(item, models.PlanItem, "item")
            if item["swap"]:
                missing += _unnamed(item["swap"], models.SwapPlan, "swap")
        for choice in [said["choice"], *said["choices"]]:
            if choice:
                missing += _unnamed(choice, models.ImportChoice, "choice")
                for table in choice["tables"]:
                    missing += _unnamed(table, models.ChoiceTable, "choice table")
        self.assertEqual(missing, [])

    def test_the_import_report_keys_are_all_on_the_wire(self) -> None:
        upload_id = self._drop({"Delta.vpx": b"new"})

        said = upload_ops.execute(upload_id, {"game_dir": str(self.folder), "add_table": True})

        self.assertEqual(_unnamed(said, models.ImportReport, "report"), [])


class TheRefusalOverTheWireTests(_Api):
    def test_a_table_the_game_already_holds_is_refused_by_its_file_name(self) -> None:
        upload_id = self._drop({"Alpha.vpx": b"x", "Delta.vpx": b"new"})

        plan = self._plan(upload_id).json()

        self.assertEqual([(one["kind"], one["file"]) for one in plan["blocked"]],
                         [("table", "Alpha.vpx")])


class TheAnalysisOverTheWireTests(_Api):
    def test_a_table_named_for_a_held_game_by_its_title_says_so(self) -> None:
        upload_id = self._session("Multi v2.vpx", b"x")

        said = self.client.get(f"/uploads/{upload_id}/analysis").json()

        self.assertEqual(said["names_game"], "Multi00000001")
        self.assertTrue(said["names_game_guess"])
        self.assertEqual(said["new_game_name"], "Multi")


if __name__ == "__main__":
    unittest.main()
