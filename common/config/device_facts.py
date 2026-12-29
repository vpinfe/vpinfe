"""What this device is, as a theme's settings can name it: the layout and the screens.

A theme setting marked for a layout or a screen is drawn only where it applies, so these
are the two things it can be marked for. Both are read from the config and the screens now
attached, the way the frontend reads them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from common.config.config_access import ConfigSource, DisplayConfig
from common.config.playfield_shape import playfield_shape_of

CABINET = "cabinet"
DESKTOP = "desktop"
LAYOUTS = (CABINET, DESKTOP)
SCREENS = ("backglass", "scoreview")


@dataclass(frozen=True)
class DeviceFacts:
    """`layout` is `cabinet` while the playfield stands tall and `desktop` while it lies
    wide, or None where no screen can be seen to say. `screens` are the parts with a screen
    of their own."""

    layout: str | None = None
    screens: frozenset[str] = frozenset()


def device_facts(source: ConfigSource, monitors: list[Any]) -> DeviceFacts:
    displays = DisplayConfig.from_config(source)
    layout = None
    if monitors:
        layout = CABINET if playfield_shape_of(source, monitors) == "portrait" else DESKTOP
    own = {"backglass": displays.bg_screen_id, "scoreview": displays.dmd_screen_id}
    return DeviceFacts(layout, frozenset(part for part, said in own.items() if said.isdigit()))
