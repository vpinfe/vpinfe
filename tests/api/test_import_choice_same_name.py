"""Protects: (b) the plan route tells a sender a table of a held file name can only replace.

A sender that starts on Keep Both reads `same_name` from the plan's choice, and the import
then does what the window showed.
"""

from __future__ import annotations

from manager.library.import_swap import Swapping
from tests.api.test_uploads_arrival import _Api


class SameNameChoiceTests(_Api):
    def _choice(self, name: str) -> dict:
        upload_id = self._drop({name: b"changed"})
        plan = self._plan(upload_id, add_table=True)
        self.assertEqual(plan.status_code, 200, plan.text)
        return plan.json()["choice"]

    def test_a_table_of_a_held_file_name_says_so_and_starts_on_replace(self) -> None:
        choice = self._choice("Alpha.vpx")

        self.assertTrue(choice["same_name"])
        swapping = Swapping.of(choice, keep_first=True)
        assert swapping is not None
        self.assertTrue(swapping.replace)

    def test_a_table_of_another_name_starts_on_keep_both_and_is_added(self) -> None:
        choice = self._choice("Delta.vpx")
        swapping = Swapping.of(choice, keep_first=True)
        assert swapping is not None
        self.assertFalse(choice["same_name"])
        self.assertFalse(swapping.replace)

        upload_id = self._drop({"Delta.vpx": b"new"})
        asked = swapping.asked()
        done = self.client.post(f"/uploads/{upload_id}/import",
                                json={"game_dir": str(self.folder), **asked})

        self.assertEqual(done.status_code, 200, done.text)
        self.assertTrue((self.folder / "Delta.vpx").exists())
        self.assertEqual((self.folder / "Alpha.vpx").read_bytes(), b"x")

    def test_what_the_window_shows_for_a_held_name_is_what_add_carries_out(self) -> None:
        choice = self._choice("Alpha.vpx")
        swapping = Swapping.of(choice, keep_first=True)
        assert swapping is not None
        self.assertTrue(swapping.replace)
        self.assertEqual(choice["table"], "t1")

        upload_id = self._drop({"Alpha.vpx": b"changed"})
        done = self.client.post(f"/uploads/{upload_id}/import",
                                json={"game_dir": str(self.folder), **swapping.asked()})

        self.assertEqual(done.status_code, 200, done.text)
        self.assertEqual((self.folder / "Alpha.vpx").read_bytes(), b"changed")
        self.assertEqual({one for one in self._files() if one.endswith(".vpx")},
                         {"Alpha.vpx", "Bravo.vpx", "Charlie.vpx"})


if __name__ == "__main__":
    import unittest

    unittest.main()
