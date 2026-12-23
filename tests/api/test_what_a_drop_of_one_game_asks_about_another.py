"""Protects: (a) a picture was filed under a game it was not for, and a drop of two versions of
one game stopped the whole add.

A picture named for a game the library holds is asked about and never pre-placed on the new
game; two versions of one game are one game; a folder name taken is refused before anything is
written.
"""

from __future__ import annotations

from tests.api.test_a_game_in_a_drop_is_found_by_its_key import GORGAR, HELD, _Drop
from tests.support.drops import png_bytes

SKATEBALL = "Skateball (Bally 1980)"


def _suggested(plan: dict) -> list[str]:
    return [one["member"] for one in plan["unclaimed"]
            if any(choice["suggested"] for choice in one["choices"])]


class APictureNamedForAnotherGameIsAskedAboutTests(_Drop):
    def test_a_new_table_with_a_picture_named_for_a_held_game_does_not_take_it(self) -> None:
        up = self._session({f"{SKATEBALL}.vpx": b"s",
                            f"{HELD}.png": png_bytes(300, 300, alpha=True)})
        plan = self._planned(up)

        self.assertEqual([one["member"] for one in plan["unclaimed"]], [f"{HELD}.png"])
        self.assertEqual(_suggested(plan), [])
        self.assertFalse([one for one in plan["items"] if one["kind"] == "media"])

    def test_a_picture_with_no_game_name_is_still_placed_by_its_shape(self) -> None:
        up = self._session({f"{SKATEBALL}.vpx": b"s",
                            "picture.png": png_bytes(300, 300, alpha=True)})

        self.assertEqual(_suggested(self._planned(up)), ["picture.png"])

    def test_a_picture_named_for_the_new_table_is_still_placed_by_its_shape(self) -> None:
        up = self._session({f"{SKATEBALL}.vpx": b"s",
                            f"{SKATEBALL}.png": png_bytes(300, 300, alpha=True)})

        self.assertEqual(_suggested(self._planned(up)), [f"{SKATEBALL}.png"])


class TwoVersionsOfOneGameAreOneGameTests(_Drop):
    def test_two_versions_the_library_does_not_know_make_one_game_with_two_tables(self) -> None:
        up = self._session({"Zonk v1.vpx": b"1", "Zonk v2.vpx": b"2", f"{GORGAR}.vpx": b"g"})
        plan = self._planned(up)

        self.assertEqual(sorted(self._keys(plan)), sorted(["Zonk", GORGAR]))
        self._run(up, plan, game_names={key: name for name, key in self._keys(plan).items()})
        self.assertEqual([name for name in self._files("Zonk") if name.endswith(".vpx")],
                         ["Zonk v1.vpx", "Zonk v2.vpx"])


class ATakenFolderNameIsRefusedBeforeAnythingIsWrittenTests(_Drop):
    def _refused(self, up: str, names: dict[str, str]) -> None:
        plan = self._planned(up)
        keys = list(self._keys(plan).values())
        answer = self._import(up, selected=[one["index"] for one in plan["items"]],
                              game_names=dict(zip(keys, names.values(), strict=False)))

        self.assertEqual(answer.status_code, 400, answer.text)
        self.assertIn("already there", answer.json()["error"]["message"])
        self.assertEqual(sorted(one.name for one in self.games.iterdir()),
                         sorted([HELD, "Eight Ball (Bally 1977)"]))

    def test_one_name_typed_on_two_games(self) -> None:
        up = self._session({f"{GORGAR}.vpx": b"g", f"{SKATEBALL}.vpx": b"s"})

        self._refused(up, {"a": "Same", "b": "Same"})

    def test_a_name_a_folder_already_has(self) -> None:
        up = self._session({f"{GORGAR}.vpx": b"g", f"{SKATEBALL}.vpx": b"s"})

        self._refused(up, {"a": HELD, "b": "Other"})
