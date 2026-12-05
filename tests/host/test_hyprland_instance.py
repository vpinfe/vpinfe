"""Protects: (e) a VPinFE started beside Hyprland, as VPinOS does, still finds it, so Record
Media and window placement work there."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from common.capture import adapters
from common.host import hyprland_instance, tools


class TheInstanceThatIsRunning(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.runtime = Path(tmp.name) / "run"
        self.proc = Path(tmp.name) / "proc"
        self.runtime.mkdir()
        self.proc.mkdir()
        self.env = {"WAYLAND_DISPLAY": "wayland-1", "XDG_RUNTIME_DIR": str(self.runtime)}
        for patcher in (mock.patch.object(sys, "platform", "linux"),
                        mock.patch.object(hyprland_instance, "_PROC", self.proc)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def instance(self, signature: str, pid: int, display: str = "wayland-1",
                 name: str | None = "Hyprland") -> None:
        folder = self.runtime / "hypr" / signature
        folder.mkdir(parents=True)
        (folder / "hyprland.lock").write_text(f"{pid}\n{display}\n", encoding="utf-8")
        if name is not None:
            (self.proc / str(pid)).mkdir(exist_ok=True)
            (self.proc / str(pid) / "comm").write_text(f"{name}\n", encoding="utf-8")

    def test_a_running_instance_is_named(self) -> None:
        self.instance("live_1", 100)
        self.assertEqual(hyprland_instance.adopt(self.env), "live_1")
        self.assertEqual(self.env[hyprland_instance.SIGNATURE], "live_1")

    def test_one_that_exited_is_not(self) -> None:
        self.instance("old_1", 100, name=None)
        self.assertEqual(hyprland_instance.adopt(self.env), "")
        self.assertNotIn(hyprland_instance.SIGNATURE, self.env)

    def test_a_number_that_another_program_now_has_is_not(self) -> None:
        self.instance("old_1", 100, name="firefox")
        self.assertEqual(hyprland_instance.adopt(self.env), "")

    def test_a_lock_that_is_not_a_process_number_is_not(self) -> None:
        for pid in (0, -1):
            self.instance(f"odd_{-pid}", pid)
        self.assertEqual(hyprland_instance.adopt(self.env), "")

    def test_the_one_serving_this_display_wins_over_a_newer_one(self) -> None:
        self.instance("mine_1", 100, display="wayland-1")
        self.instance("nested_1", 200, display="wayland-2")
        self.assertEqual(hyprland_instance.adopt(self.env), "mine_1")

    def test_the_newest_of_several_serving_it_wins(self) -> None:
        self.instance("first_1", 100)
        self.instance("second_1", 200)
        os.utime(self.runtime / "hypr" / "second_1" / "hyprland.lock", (1, 1))
        self.assertEqual(hyprland_instance.adopt(self.env), "first_1")

    def test_a_session_that_names_a_compositor_is_left_alone(self) -> None:
        self.instance("live_1", 100)
        for named in ({"SWAYSOCK": "/run/sway.sock"},
                      {hyprland_instance.SIGNATURE: "mine"},
                      {"XDG_CURRENT_DESKTOP": "KDE"}):
            env = {**self.env, **named}
            before = dict(env)
            self.assertEqual(hyprland_instance.adopt(env), "")
            self.assertEqual(env, before)

    def test_another_wayland_compositor_beside_it_is_not_taken_for_it(self) -> None:
        self.instance("live_1", 100, display="wayland-1")
        env = {**self.env, "WAYLAND_DISPLAY": "wayland-0"}
        self.assertEqual(hyprland_instance.adopt(env), "")

    def test_without_a_wayland_display_nothing_is_looked_for(self) -> None:
        self.instance("live_1", 100)
        self.assertEqual(hyprland_instance.adopt({"XDG_RUNTIME_DIR": str(self.runtime)}), "")

    def test_a_runtime_folder_that_cannot_be_read_is_no_instance(self) -> None:
        self.instance("live_1", 100)
        with mock.patch.object(Path, "iterdir", side_effect=PermissionError):
            self.assertEqual(hyprland_instance.adopt(self.env), "")
        self.assertEqual(hyprland_instance.adopt({"WAYLAND_DISPLAY": "wayland-1"}), "")

    def test_the_session_then_records_through_the_wlroots_adapter(self) -> None:
        self.assertEqual(adapters.resolve(self.env, tools.LINUX),
                         adapters.Unsupported("wayland", adapters.NO_WAY))
        self.instance("live_1", 100)
        self.assertEqual(type(adapters.resolve(self.env, tools.LINUX)).__name__, "WlrAdapter")

    def test_looking_leaves_the_caller_s_variables_as_they_were(self) -> None:
        self.instance("live_1", 100)
        before = dict(self.env)
        adapters.resolve(self.env, tools.LINUX)
        self.assertEqual(self.env, before)


if __name__ == "__main__":
    unittest.main()
