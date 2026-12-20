"""Protects: (e) a Wayland-only machine, where the OS list puts every screen at 0,0, still
gets Visual Pinball's screens answered by the place each one has on the desktop."""

from __future__ import annotations

import unittest
from unittest import mock

from screeninfo import Monitor

from apps.vpx import screens as vpx
from common.capture.adapters import Output
from common.capture.geometry import Turn
from common.host import display_service, hyprland_instance, screen_layout
from manager.settings import screens

HYPRLAND = {"WAYLAND_DISPLAY": "wayland-1", "HYPRLAND_INSTANCE_SIGNATURE": "abc123"}
PLACES = {"DP-1": (0, 0), "HDMI-A-1": (1920, 0), "DVI-D-1": (3840, 0)}
NAMES = ["Samsung Electric Company SAMSUNG 0x00000001", "Samsung Electric Company SAMSUNG ",
         "CVT DVI 0x00000001"]


def _monitors(places: dict[str, tuple[int, int]] | None = None) -> list[Monitor]:
    return [Monitor(x=(places or {}).get(name, (0, 0))[0], y=(places or {}).get(name, (0, 0))[1],
                    width=1920, height=1080, name=name)
            for name in PLACES]


def _outputs() -> list[Output]:
    return [Output(name=name, x=x, y=y, width=1920, height=1080, mode=(1920, 1080),
                   refresh=60.0, transform=Turn())
            for name, (x, y) in PLACES.items()]


def _asked(outputs: list[Output]):  # noqa: ANN202 - a patch
    return mock.patch("common.capture.adapters.wlr.WlrAdapter.outputs", return_value=outputs)


class LaidOutTests(unittest.TestCase):
    def test_the_shared_screen_list_is_laid_out_before_anyone_reads_it(self) -> None:
        stacked = _monitors()
        with mock.patch.object(display_service.sys, "platform", "linux"), \
                mock.patch("screeninfo.get_monitors", return_value=stacked), \
                mock.patch.object(screen_layout, "laid_out", return_value=["placed"]) as laid:
            self.assertEqual(display_service._query_monitors(), ["placed"])
        laid.assert_called_once_with(stacked)

    def test_screens_stacked_at_the_origin_take_the_desktops_places(self) -> None:
        with _asked(_outputs()):
            found = screen_layout.laid_out(_monitors(), HYPRLAND)
        self.assertEqual([(one.x, one.y) for one in found], list(PLACES.values()))

    def test_screens_already_apart_are_left_alone(self) -> None:
        apart = _monitors(PLACES)
        with _asked([]) as asked:
            self.assertIs(screen_layout.laid_out(apart, HYPRLAND), apart)
        asked.assert_not_called()

    def test_no_compositor_leaves_the_list_as_it_is(self) -> None:
        stacked = _monitors()
        self.assertIs(screen_layout.laid_out(stacked, {"WAYLAND_DISPLAY": "wayland-1"}), stacked)

    def test_a_compositor_that_started_late_is_named_when_the_screens_are_read(self) -> None:
        env = {"WAYLAND_DISPLAY": "wayland-1"}
        with mock.patch.object(hyprland_instance.sys, "platform", "linux"), \
                mock.patch.object(hyprland_instance, "running", return_value="abc123"), \
                _asked(_outputs()):
            found = screen_layout.laid_out(_monitors(), env)
        self.assertEqual([(one.x, one.y) for one in found], list(PLACES.values()))

    def test_a_compositor_that_does_not_answer_leaves_the_list_as_it_is(self) -> None:
        stacked = _monitors()
        with mock.patch("common.capture.adapters.wlr.WlrAdapter.outputs", side_effect=OSError):
            self.assertIs(screen_layout.laid_out(stacked, HYPRLAND), stacked)

    def test_a_screen_the_compositor_does_not_know_keeps_its_place(self) -> None:
        with _asked(_outputs()[:2]):
            found = screen_layout.laid_out(_monitors(), HYPRLAND)
        self.assertEqual([(one.x, one.y) for one in found], [(0, 0), (1920, 0), (0, 0)])

    def test_visual_pinballs_ids_resolve_and_match_writes_the_right_ones(self) -> None:
        with _asked(_outputs()):
            here = screens.numbered(screen_layout.laid_out(_monitors(), HYPRLAND), NAMES)
        stored = {
            "Player.PlayfieldDisplay": "Samsung Electric Company SAMSUNG 0x00000001 "
                                       "(DP-1) [0, 0]",
            "Backglass.BackglassOutput": "1",
            "Backglass.BackglassDisplay": "Samsung Electric Company SAMSUNG  (HDMI-A-1) "
                                          "[1920, 0]",
            "ScoreView.ScoreViewOutput": "1",
            "ScoreView.ScoreViewDisplay": "CVT DVI 0x00000001 (DVI-D-1) [3840, 0]"}
        self.assertEqual(vpx.placed(stored, here),
                         {"playfield": 1, "backglass": 2, "scoreview": 3, "topper": None})
        written = vpx.windows({vpx.BACKGLASS: 2}, here)
        self.assertTrue(written.keys["Backglass.BackglassDisplay"].endswith("[1920, 0]"))
        self.assertEqual(vpx.placed({**stored, **written.keys}, here)["backglass"], 2)


if __name__ == "__main__":
    unittest.main()
