"""Protects: (d), (e) Visual Pinball reads the library's PinMAME Folder because VPinFE
writes it into the setting that program version reads, and only into that one."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from apps.vpx import pinmame
from apps.vpx.prepare import VPXPrepare

PLUGIN_KEY = "Plugin.PinMAME.PinMAMEPath"
STANDALONE_KEY = "Standalone.PinMAMEPath"


def _program(root: Path, *plugins: str) -> str:
    """A program with a plugins folder holding these plugins, as its path."""
    program = root / "vpx" / "VPinballX_GL"
    for one in plugins:
        manifest = program.parent / "plugins" / one.lower() / "plugin.cfg"
        manifest.parent.mkdir(parents=True)
        manifest.write_text(f'[configuration]\nid = "{one}"\n', encoding="utf-8")
    if not plugins:
        (program.parent / "plugins").mkdir(parents=True)
    return str(program)


class KeysTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_a_program_with_the_plugin_reads_the_plugins_setting(self) -> None:
        for system in ("linux", "darwin", "win32"):
            with self.subTest(system=system), \
                    mock.patch.object(pinmame.sys, "platform", system):
                bin_path = _program(self.root / system, "PinMAME")
                self.assertEqual(pinmame.keys_for(bin_path), (PLUGIN_KEY,))

    def test_the_plugin_added_to_the_settings_folder_counts(self) -> None:
        bin_path = _program(self.root)
        added = self.root / "settings"
        (added / "plugins" / "pinmame").mkdir(parents=True)
        (added / "plugins" / "pinmame" / "plugin.cfg").write_text(
            '[configuration]\nid = "PinMAME"\n', encoding="utf-8")
        with mock.patch.object(pinmame.sys, "platform", "linux"):
            self.assertEqual(pinmame.keys_for(bin_path), (STANDALONE_KEY,))
            self.assertEqual(pinmame.keys_for(bin_path, added), (PLUGIN_KEY,))

    def test_one_without_it_reads_standalone_off_windows_and_nothing_on_it(self) -> None:
        bin_path = _program(self.root)
        with mock.patch.object(pinmame.sys, "platform", "linux"):
            self.assertEqual(pinmame.keys_for(bin_path), (STANDALONE_KEY,))
        with mock.patch.object(pinmame.sys, "platform", "win32"):
            self.assertEqual(pinmame.keys_for(bin_path), ())

    def test_one_whose_plugins_cannot_be_listed_is_given_both_off_windows(self) -> None:
        with mock.patch.object(pinmame.sys, "platform", "linux"):
            self.assertEqual(pinmame.keys_for(str(self.root / "missing" / "VPinballX")),
                             (PLUGIN_KEY, STANDALONE_KEY))


class BeforeLaunchTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.ini = self.root / "VPinballX.ini"
        self.settings = {"bin_path": _program(self.root, "PinMAME"),
                         "ini_path": str(self.ini), "pinmame_folder": str(self.root / "pm")}

    def _written(self) -> str:
        return self.ini.read_text(encoding="utf-8")

    def test_the_folder_is_written_where_the_program_reads_it(self) -> None:
        self.ini.write_text("[Player]\nSyncMode = 1\n", encoding="utf-8")

        VPXPrepare().before_launch(self.settings)

        self.assertIn(str(self.root / "pm"), self._written())
        self.assertIn("SyncMode", self._written())

    def test_a_second_launch_changes_nothing(self) -> None:
        self.ini.write_text("[Player]\nSyncMode = 1\n", encoding="utf-8")
        VPXPrepare().before_launch(self.settings)
        first = self.ini.stat().st_mtime_ns, self._written()

        VPXPrepare().before_launch(self.settings)

        self.assertEqual((self.ini.stat().st_mtime_ns, self._written()), first)

    def test_a_library_with_no_folder_leaves_the_settings_alone(self) -> None:
        text = f"[Plugin.PinMAME]\nPinMAMEPath = {self.root / 'mine'}\n"
        self.ini.write_text(text, encoding="utf-8")

        VPXPrepare().before_launch({**self.settings, "pinmame_folder": ""})

        self.assertEqual(self._written(), text)

    def test_clearing_the_folder_empties_the_path_vpinfe_wrote(self) -> None:
        self.ini.write_text(f"[Plugin.PinMAME]\nPinMAMEPath = {self.root / 'pm'}\n",
                            encoding="utf-8")

        VPXPrepare().before_launch({**self.settings, "pinmame_folder": "",
                                    "pinmame_written": str(self.root / "pm")})

        self.assertNotIn(str(self.root / "pm"), self._written())

    def test_clearing_the_folder_leaves_a_path_somebody_typed(self) -> None:
        text = f"[Plugin.PinMAME]\nPinMAMEPath = {self.root / 'mine'}\n"
        self.ini.write_text(text, encoding="utf-8")

        VPXPrepare().before_launch({**self.settings, "pinmame_folder": "",
                                    "pinmame_written": str(self.root / "pm")})

        self.assertEqual(self._written(), text)

    def test_a_program_with_no_settings_file_yet_is_not_given_one(self) -> None:
        VPXPrepare().before_launch(self.settings)

        self.assertFalse(self.ini.exists())


if __name__ == "__main__":
    unittest.main()
