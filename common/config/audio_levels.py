"""The frontend's mute and the two levels under it, as the Presentation settings hold them."""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from common.i18n import t
from common.values import is_truthy

SECTION = "presentation"
MUTE = "mute_audio"
MEDIA = "media_volume"
THEME = "theme_volume"


def level(value: Any) -> float:
    """A stored percent as 0.0 to 1.0; 1.0 for a value that is not a number."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 1.0
    if not math.isfinite(number):
        return 1.0
    return min(max(number / 100, 0.0), 1.0)


def off_because(presentation: Mapping[str, Any], volume: str) -> str:
    """Why a sound under `volume` (`MEDIA` or `THEME`) cannot be heard, or "" where it can.
    The mute is named first."""
    if is_truthy(presentation.get(MUTE)):
        return t("manager.audio_off.muted")
    if level(presentation.get(volume)) > 0:
        return ""
    return t("manager.audio_off.media" if volume == MEDIA else "manager.audio_off.theme")
