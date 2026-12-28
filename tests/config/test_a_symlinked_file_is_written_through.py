"""Protects: (a) vpinfe.json kept as a symlink, in a dotfiles folder say, stays a symlink when
VPinFE saves its settings, and the file it points to holds the new settings.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from common.atomic_write import write_atomic
from common.config.config_store import ConfigStore


def _can_link(folder: Path) -> bool:
    probe = folder / "probe"
    try:
        probe.symlink_to(folder / "missing")
    except (OSError, NotImplementedError):
        return False
    probe.unlink()
    return True


class SymlinkedFileTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        if not _can_link(self.root):
            self.skipTest("this system will not make a symlink")
        self.real = self.root / "dotfiles" / "vpinfe.json"
        self.real.parent.mkdir()
        self.real.write_text("{}", encoding="utf-8")
        self.link = self.root / "config" / "vpinfe.json"
        self.link.parent.mkdir()
        self.link.symlink_to(self.real)

    def test_saving_the_settings_keeps_the_link_and_writes_the_file_it_points_to(self) -> None:
        store = ConfigStore(str(self.link))
        store.config.set("device", "update_channel", "beta")

        store.save()

        self.assertTrue(self.link.is_symlink())
        held = json.loads(self.real.read_text(encoding="utf-8"))
        self.assertEqual(held["settings"]["device"]["update_channel"], "beta")
        self.assertEqual([item.name for item in self.real.parent.iterdir()], ["vpinfe.json"])
        self.assertEqual([item.name for item in self.link.parent.iterdir()], ["vpinfe.json"])

    def test_a_file_in_a_game_folder_that_is_a_link_is_replaced_not_followed(self) -> None:
        """A link there can point at a file another table shares."""
        write_atomic(self.link, lambda handle: handle.write("new"))

        self.assertFalse(self.link.is_symlink())
        self.assertEqual(self.link.read_text(encoding="utf-8"), "new")
        self.assertEqual(self.real.read_text(encoding="utf-8"), "{}")


if __name__ == "__main__":
    unittest.main()
