"""Which way up the playfield is drawn: tall or wide.

One answer for the frontend, the Manager and Support. The stored orientation says what a
person last told VPinFE; the screen and VPinFE's own turn say what is actually showing.
"""

from __future__ import annotations

from typing import Any

from common.config.config_access import ConfigSource, DisplayConfig, MediaConfig


def shape_after_turn(width: int, height: int, degrees: int) -> str:
    """What a screen of this size shows once VPinFE turns the picture `degrees`."""
    tall = height > width
    sideways = degrees in (90, 270)
    return "portrait" if tall != sideways else "landscape"


def playfield_shape(stored: str, rotation: int, width: int | None = None,
                    height: int | None = None) -> str:
    """The playfield's shape, `portrait` or `landscape`.

    A stored portrait always stands: a person said so, and nothing here can see their
    cabinet. A stored landscape gives way to the real screen plus VPinFE's turn, because
    landscape is also what every file holds that nobody ever set. With no screen to
    measure, or a square one, the stored value stands.
    """
    if stored == "portrait":
        return "portrait"
    if not width or not height or width == height:
        return stored
    return shape_after_turn(width, height, rotation)


def playfield_screen(displays: DisplayConfig, monitors: list[Any]) -> Any | None:
    """The monitor Playfield is on, matching how every window finds its own."""
    if not monitors:
        return None
    number = displays.playfield_screen_id
    return monitors[number] if 0 <= number < len(monitors) else monitors[0]


def playfield_shape_of(source: ConfigSource, monitors: list[Any]) -> str:
    """The playfield's shape for a config and the screens now attached."""
    displays = DisplayConfig.from_config(source)
    one = playfield_screen(displays, monitors)
    return playfield_shape(displays.playfield_orientation, displays.playfield_rotation,
                           getattr(one, "width", None), getattr(one, "height", None))


def asks_rotation(*, wide: bool, turn: int, orientation: str, checked: bool,
                  cabinet: bool, apart: bool) -> bool:
    """Whether VPinFE should ask how the playfield screen is turned.

    Cabinet Mode, or a part on another screen, is the only sign a cabinet is behind it.
    """
    return (wide and turn == 0 and orientation == "landscape" and not checked
            and (cabinet or apart))




def rotation_unchecked(source: ConfigSource, monitors: list[Any]) -> bool:
    """`asks_rotation` for a config and the screens now attached. False with no such screen."""
    displays = DisplayConfig.from_config(source)
    if not 0 <= displays.playfield_screen_id < len(monitors):
        return False
    one = monitors[displays.playfield_screen_id]
    width, height = getattr(one, "width", None), getattr(one, "height", None)
    if not width or not height:
        return False
    here = str(displays.playfield_screen_id)
    elsewhere = [value for value in (displays.bg_screen_id, displays.dmd_screen_id)
                 if value and value != here]
    return asks_rotation(wide=width > height, turn=displays.playfield_rotation,
                         orientation=displays.playfield_orientation,
                         checked=displays.rotation_checked, cabinet=displays.cab_mode,
                         apart=bool(elsewhere))


AUTO = "auto"


def playfield_view(variant: str, shape: str) -> str:
    """The playfield view a Playfield Media setting plays. Auto follows the layout the
    playfield screen draws: a tall one plays the cabinet's view, any other the desktop's."""
    if variant != AUTO:
        return variant
    return "table" if shape == "portrait" else "desktop"


def playfield_view_of(source: ConfigSource, monitors: list[Any]) -> str:
    """`playfield_view` for a config and the screens now attached."""
    return playfield_view(MediaConfig.from_config(source).playfield_variant,
                          playfield_shape_of(source, monitors))
