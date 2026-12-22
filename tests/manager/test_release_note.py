"""The card carries VPS's note on any release, and a mod's note is no different."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from manager.library import release_card


class TheNoteOnACard(unittest.TestCase):
    def _note(self, release: dict) -> str:
        with patch.object(release_card, "card") as card:
            release_card.release(release)
        return card.call_args.kwargs["note"]

    def test_every_release_with_a_note_shows_it_trimmed(self) -> None:
        for release in ({"comment": " Brighter inserts ", "mod_of": {"vps_file_id": "x"}},
                        {"comment": " Brighter inserts ", "features": ["MOD"]},
                        {"comment": " Brighter inserts "}):
            with self.subTest(release=release):
                self.assertEqual("Brighter inserts", self._note(release))

    def test_a_release_with_no_note_shows_none(self) -> None:
        self.assertEqual("", self._note({"comment": " "}))
        self.assertEqual("", self._note({}))


if __name__ == "__main__":
    unittest.main()
