"""Protects: (a, b, e) a person's settings file is changed in place and never while a table
runs, an extension reaches only the launcher calls it declared, and the program's header
says its architecture the same way on every system.

`ctx.launchers` over a Visual Pinball launcher whose program, plugins and settings file are
in a folder of the test's own.
"""

from __future__ import annotations

import struct
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from apps.vpx import installs
from apps.vpx.config import read_file
from common import service_errors
from common.extensions.contract import ContractError
from common.extensions.games import withdraw_all
from common.extensions.launchers import ExtensionLaunchers
from common.games import launchers
from common.host import launch_state
from httpapi import extension_ops
from tests.support.job_threads import wait_for_job_threads
from tests.support.library import own_launchers

SETTINGS = """[Version]
VPinball = 10909999

; keep this comment
[Player]
BGSet = 0
"""

PLUGIN = '[configuration]\nid = "B2S"\nname = "B2S Backglass Server"\n'


def pe(machine: int) -> bytes:
    head = bytearray(b"MZ" + bytes(0x3A) + struct.pack("<I", 0x80))
    head += bytes(0x80 - len(head)) + b"PE\0\0" + struct.pack("<H", machine)
    return bytes(head)


def elf(machine: int) -> bytes:
    return b"\x7fELF" + bytes([2, 1, 1]) + bytes(11) + struct.pack("<H", machine)


def macho(cpu: int) -> bytes:
    return b"\xcf\xfa\xed\xfe" + struct.pack("<I", cpu)


class ArchitectureTests(unittest.TestCase):
    def test_each_format_names_what_the_program_is_built_for(self) -> None:
        for head, said in ((pe(0x8664), "x64"), (pe(0x014C), "x86"), (pe(0xAA64), "arm64"),
                           (elf(62), "x64"), (elf(183), "arm64"),
                           (macho(0x0100000C), "arm64"), (macho(0x01000007), "x64"),
                           (b"\xca\xfe\xba\xbe" + struct.pack(">III", 2, 7, 0), "universal"),
                           (b"\xca\xfe\xba\xbe" + struct.pack(">III", 1, 0x0100000C, 0), "arm64"),
                           (b"#!/bin/sh\n", ""), (b"", "")):
            with self.subTest(said=said, head=head[:4]), TemporaryDirectory() as tmp:
                program = Path(tmp) / "VPinballX"
                program.write_bytes(head)

                self.assertEqual(installs.architecture(str(program)), said)

    def test_a_path_with_nothing_there_says_nothing(self) -> None:
        self.assertEqual(installs.architecture("/no/such/program"), "")


class LauncherCallsTests(unittest.TestCase):
    def setUp(self) -> None:
        withdraw_all()
        self.addCleanup(withdraw_all)
        extension_ops.offer_all()
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.program = root / "vpx" / "VPinballX_BGFX64.exe"
        (self.program.parent / "plugins" / "B2S").mkdir(parents=True)
        self.program.write_bytes(pe(0x8664))
        (self.program.parent / "plugins" / "B2S" / "plugin.cfg").write_text(
            PLUGIN, encoding="utf-8")
        self.renamed = self.program.with_name("VPinballX64.exe")
        self.renamed.write_bytes(pe(0x8664))
        self.ini = root / "vpx" / "VPinballX.ini"
        self.ini.write_text(SETTINGS, encoding="utf-8")
        store = own_launchers(self, root / "config")
        store.put(launchers.Launcher(
            launcher_id="main", app="vpx", display_name="Main", settings={
                "bin_path": str(self.program), "ini_path": str(self.ini), "args": "-minimized"}))
        for patcher in (
                patch("apps.vpx.config._machine_folders",
                      return_value=(root / "data" / "VPinballX", None)),
                patch("apps.vpx.program.version", return_value="10.9.0")):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.ctx = ExtensionLaunchers("tester", ("launchers:read", "launchers:write"))
        wait_for_job_threads(self)

    def main_launcher(self) -> launchers.Launcher:
        found = launchers.get_launcher_store().get("main")
        assert found is not None
        return found

    @staticmethod
    def wait_for_the_pass() -> None:
        """A write starts a pass over the library, and another write is refused until it ends."""
        for worker in threading.enumerate():
            if worker.name.startswith("job-"):
                worker.join(5.0)

    def test_a_launcher_is_listed_with_its_program_and_files(self) -> None:
        (one,) = self.ctx.visual_pinball()

        self.assertEqual(
            (one["launcher_id"], one["file_name"], one["found"], one["version"], one["build"],
             one["architecture"], one["settings_file"], one["running"]),
            ("main", "VPinballX_BGFX64.exe", True, "10.9.0", "10909999", "x64",
             str(self.ini), False))
        self.assertEqual(one["settings_folder"].replace("\\", "/").rsplit("/", 1)[-1], "10.9")
        self.assertIn(str(self.ini), one["settings_files"])
        self.assertEqual(one["plugins"], [{"id": "B2S", "name": "B2S Backglass Server",
                                           "on": True}])

    def test_a_plugin_is_turned_off_in_place_and_back_on(self) -> None:
        self.ctx.set_plugin("main", "B2S", False)

        text = self.ini.read_text(encoding="utf-8")
        self.assertEqual(read_file(self.ini).value("Plugin.B2S.Enable"), "0")
        self.assertIn("; keep this comment", text)
        self.assertEqual(self.ctx.visual_pinball()[0]["plugins"][0]["on"], False)

        self.wait_for_the_pass()
        self.ctx.set_plugin("main", "B2S", True)

        self.assertEqual(read_file(self.ini).value("Plugin.B2S.Enable"), "1")

    def test_a_plugin_the_program_does_not_have_is_refused_and_writes_nothing(self) -> None:
        before = self.ini.read_text(encoding="utf-8")

        with self.assertRaises(service_errors.RefusedError):
            self.ctx.set_plugin("main", "Nixie", True)

        self.assertEqual(self.ini.read_text(encoding="utf-8"), before)

    def test_nothing_is_written_while_a_table_runs(self) -> None:
        before = self.ini.read_text(encoding="utf-8")
        running = launch_state.LaunchState(launching=True, game_name="Taxi")

        with patch.object(launch_state, "current", return_value=running):
            self.assertTrue(self.ctx.visual_pinball()[0]["running"])
            with self.assertRaises(service_errors.RefusedError):
                self.ctx.set_plugin("main", "B2S", False)
            with self.assertRaises(service_errors.RefusedError):
                self.ctx.set_program("main", str(self.renamed))

        self.assertEqual(self.ini.read_text(encoding="utf-8"), before)

    def test_the_program_is_changed_and_the_rest_of_the_launcher_is_kept(self) -> None:
        one = self.ctx.set_program("main", str(self.renamed))

        self.assertEqual(one["file_name"], "VPinballX64.exe")
        kept = self.main_launcher()
        self.assertEqual((kept.settings["bin_path"], kept.settings["args"],
                          kept.settings["ini_path"], kept.display_name),
                         (str(self.renamed), "-minimized", str(self.ini), "Main"))

    def test_a_program_that_is_not_there_is_refused(self) -> None:
        with self.assertRaises(service_errors.RefusedError):
            self.ctx.set_program("main", str(self.renamed.with_name("gone.exe")))

        self.assertEqual(self.main_launcher().settings["bin_path"],
                         str(self.program))

    def test_a_folder_is_not_a_program(self) -> None:
        with self.assertRaises(service_errors.RefusedError):
            self.ctx.set_program("main", str(self.program.parent))

        self.assertEqual(self.main_launcher().settings["bin_path"],
                         str(self.program))

    def test_a_launcher_of_another_app_is_not_one_of_these(self) -> None:
        launchers.get_launcher_store().put(launchers.Launcher(launcher_id="other",
                                                              app="generic"))

        self.assertEqual([one["launcher_id"] for one in self.ctx.visual_pinball()], ["main"])
        with self.assertRaises(service_errors.RefusedError):
            self.ctx.set_program("other", str(self.renamed))


class ScopeTests(unittest.TestCase):
    def setUp(self) -> None:
        withdraw_all()
        self.addCleanup(withdraw_all)
        extension_ops.offer_all()

    def test_reading_is_not_writing(self) -> None:
        reader = ExtensionLaunchers("reader", ("launchers:read",))

        self.assertEqual(reader.reaches(), ("visual_pinball",))
        with self.assertRaises(ContractError):
            reader.set_plugin("main", "B2S", True)
        with self.assertRaises(ContractError):
            reader.set_program("main", "/x")

    def test_writing_is_not_reading(self) -> None:
        writer = ExtensionLaunchers("writer", ("launchers:write",))

        self.assertEqual(writer.reaches(), ("set_plugin", "set_program"))
        with self.assertRaises(ContractError):
            writer.visual_pinball()

    def test_an_extension_with_neither_reaches_nothing(self) -> None:
        self.assertEqual(ExtensionLaunchers("bare", ("hardware:read",)).reaches(), ())


if __name__ == "__main__":
    unittest.main()
