"""Protects: (b) the promise to an extension that a run's message is said as a notice.

An extension's run that worked and answers only a message closes its dialog, as a run that
answers at once does. A run with rows, or any other result, still keeps the report open.
"""

from __future__ import annotations

import unittest

from manager.kit import wizard


class OnlyAMessage(unittest.TestCase):
    def test_a_finished_run_with_only_a_message_is_said_as_a_notice(self) -> None:
        job = {"state": "done", "result": {"rows": [], "message": "Updated"}}
        self.assertEqual(wizard._only_a_message(job), "Updated")

    def test_a_run_with_anything_to_report_keeps_the_report(self) -> None:
        results: list[dict[str, object]] = [
            {"rows": [{"name": "x"}], "message": "Updated"},
            {"message": "Updated", "counted": 3}, {"rows": []}]
        for result in results:
            with self.subTest(result=result):
                self.assertEqual(wizard._only_a_message({"state": "done", "result": result}), "")

    def test_a_failed_run_keeps_its_dialog(self) -> None:
        self.assertEqual(wizard._only_a_message(
            {"state": "failed", "result": {"message": "No"}}), "")


if __name__ == "__main__":
    unittest.main()
