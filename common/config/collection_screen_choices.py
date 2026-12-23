"""What the other screens show while the collections wheel is up, and what a theme can supply.

The first setting is what every screen VPinFE draws shows: the theme's own backgrounds, the
selected game dimmed, the selected game as it is, or black. The second is what a screen shows
when the first says the theme's and the theme has none for it. The playfield is the theme's
page and follows neither.
"""

from __future__ import annotations

SECTION = "presentation"

SHOW_KEY = "collection_screens"
REST_KEY = "collection_screens_fallback"

THEME = "theme"
DIM = "dim"
KEEP = "keep"
BLACK = "black"

SHOW_CHOICES = (THEME, DIM, KEEP, BLACK)
REST_CHOICES = (DIM, KEEP, BLACK)

DEFAULT_SHOW = THEME
DEFAULT_REST = DIM

# The screens VPinFE draws, in the order they stack on a cabinet.
SCREENS = ("topper", "backglass", "scoreview")
PLAYFIELD = "playfield"


def show_or_default(value: str) -> str:
    one = str(value).strip().lower()
    return one if one in SHOW_CHOICES else DEFAULT_SHOW


def rest_or_default(value: str) -> str:
    one = str(value).strip().lower()
    return one if one in REST_CHOICES else DEFAULT_REST
