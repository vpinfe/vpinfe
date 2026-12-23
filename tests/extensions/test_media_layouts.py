"""Protects: (b) an importer is told which of our kinds each of another frontend's media
folders holds, and which game a file in one belongs to, and core answers the same way
however the folders were written.

Folder names are what a person's library already has on disk, so a wrong answer files art
under the wrong game or the wrong kind.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from common.extensions.contract import ContractError
from common.extensions.media_layouts import ExtensionMediaLayouts
from common.media import layouts
from common.media.media_specs import MEDIA_SPECS


def _touch(root: Path, *names: str) -> None:
    for name in names:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"")


class TheTablesNameKindsWeStore(unittest.TestCase):
    def test_every_kind_a_folder_maps_to_is_one_this_build_stores(self) -> None:
        stored = {spec.kind for spec in MEDIA_SPECS}
        for layout, table in layouts.KINDS.items():
            with self.subTest(layout=layout):
                self.assertEqual(set(), set(table.values()) - stored)


class PinballXLayoutTests(unittest.TestCase):
    def setUp(self) -> None:
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.root = Path(self._dir.name)

    def test_the_longest_name_takes_a_file_whichever_game_comes_first(self) -> None:
        _touch(self.root, "Table Images/Taxi 2.png", "Table Images/Taxi (alt).png")
        found = layouts.read_pinballx(self.root, {"Taxi": ["Taxi"], "Taxi 2": ["Taxi 2"]})
        self.assertEqual(["Taxi (alt).png"], [Path(p).name for _f, p, _s in found["Taxi"]])
        self.assertEqual(["Taxi 2.png"], [Path(p).name for _f, p, _s in found["Taxi 2"]])

    def test_either_of_a_games_two_names_finds_its_file_without_regard_to_case(self) -> None:
        _touch(self.root, "Wheel Images/TAXI.png", "Backglass Images/taxi (williams 1988).png")
        found = layouts.read_pinballx(self.root, {"k": ["Taxi", "Taxi (Williams 1988)"]})
        self.assertEqual({"Wheel Images", "Backglass Images"}, {f for f, _p, _s in found["k"]})

    def test_a_replaced_file_the_frontend_left_behind_is_not_a_picture(self) -> None:
        _touch(
            self.root,
            "Table Images/Taxi.png",
            "Table Images/Taxi.old[1].png",
            "Table Images/Taxi.OLD[2].jpg",
        )
        found = layouts.read_pinballx(self.root, {"Taxi": ["Taxi"]})
        self.assertEqual(["Taxi.png"], [Path(p).name for _f, p, _s in found["Taxi"]])

    def test_a_shared_folder_marks_its_files_and_a_folder_of_ours_does_not(self) -> None:
        _touch(
            self.root,
            "Instruction Cards/Taxi.png",
            "Flyer Images/Back/Taxi.png",
            "Table Images/Taxi.png",
            "Cards/Taxi.png",
        )
        found = layouts.read_pinballx(self.root, {"Taxi": ["Taxi"]})
        self.assertEqual(
            {
                ("Instruction Cards", True),
                ("Flyer Images/Back", True),
                ("Table Images", False),
                ("Cards", False),
            },
            {(folder, shared) for folder, _p, shared in found["Taxi"]},
        )

    def test_a_folder_a_filesystem_leaves_lying_about_is_not_unlisted_art(self) -> None:
        _touch(self.root, "Cards/Taxi.png", "@eaDir/x.png", ".hidden/x.png", "Table Images/a.png")
        self.assertEqual(["Cards"], layouts.pinballx_unlisted(self.root))

    def test_a_flyer_page_has_its_place_in_the_order_the_frontend_shows_it(self) -> None:
        self.assertEqual(
            [0, 1, 7, 0],
            [
                layouts.flyer_place(f)
                for f in (
                    "Flyer Images/Front",
                    "Flyer Images/Inside1",
                    "Flyer Images/Back",
                    "Wheel Images",
                )
            ],
        )


class PopperLayoutTests(unittest.TestCase):
    def setUp(self) -> None:
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.root = Path(self._dir.name)

    def test_a_folder_is_matched_to_poppers_own_without_regard_to_case(self) -> None:
        _touch(self.root, "playfield/Taxi.png", "Other9/Taxi.png", "pthumbs/Taxi.png")
        self.assertEqual(
            [("Other9", "Other9"), ("PlayField", "playfield")], layouts.popper_folders(self.root)
        )

    def test_the_longest_key_takes_a_file(self) -> None:
        _touch(self.root, "PlayField/Taxi 2.png", "PlayField/Taxi.mp4")
        found = layouts.read_popper(self.root, {"a": ["Taxi"], "b": ["Taxi 2"]})
        self.assertEqual(["Taxi.mp4"], [Path(p).name for _f, p, _s in found["a"]])
        self.assertEqual(["Taxi 2.png"], [Path(p).name for _f, p, _s in found["b"]])

    def test_a_folder_is_a_media_directory_when_it_holds_one_of_poppers(self) -> None:
        _touch(self.root, "Wheel/x.png")
        self.assertTrue(layouts.holds_popper_media(self.root))
        self.assertFalse(layouts.holds_popper_media(self.root / "Wheel"))


class TheContextDoorTests(unittest.TestCase):
    def test_reading_needs_the_capability_the_manifest_declares(self) -> None:
        refused = ExtensionMediaLayouts("tool", ["ui:mount"])
        with self.assertRaises(ContractError):
            refused.read("popper", ".", {})
        with self.assertRaises(ContractError):
            refused.shared(".")

    def test_a_layout_core_does_not_know_is_refused(self) -> None:
        door = ExtensionMediaLayouts("tool", ["fs:read"])
        with self.assertRaises(ContractError):
            door.read("elsewhere", ".", {})
        with self.assertRaises(ContractError):
            door.kinds("elsewhere")

    def test_the_door_answers_what_the_readers_do(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            _touch(Path(folder), "PlayField/Taxi.png")
            door = ExtensionMediaLayouts("tool", ["fs:read"])
            found = door.read("popper", folder, {"Taxi": ["Taxi"]})
            self.assertEqual(["PlayField"], [f for f, _p, _s in found["Taxi"]])
            self.assertEqual("playfield", door.kinds("popper")["PlayField"])
