"""Where each screen sits on the desktop, when the OS list cannot say."""

from __future__ import annotations

import logging
import os
from collections.abc import MutableMapping
from dataclasses import replace
from typing import Any

from common.host import hyprland_instance

logger = logging.getLogger("vpinfe.common.host.screen_layout")


def laid_out(monitors: list[Any], env: MutableMapping[str, str] = os.environ) -> list[Any]:
    """`monitors` with the positions Sway or Hyprland gives each output, matched by its
    connector, where the OS list stacks screens on one spot. A process with no X server
    gets that list from the DRM fallback, and Visual Pinball names a screen by where the
    desktop puts it. Left as it is where the screens already differ or the compositor
    does not answer."""
    if len({(one.x, one.y) for one in monitors}) == len(monitors):
        return monitors
    from common.capture.adapters.wlr import WlrAdapter

    # Startup can look before Hyprland has written its lock file, and never looks again.
    hyprland_instance.adopt(env)
    if not WlrAdapter.applies(env):
        return monitors
    try:
        outputs = {one.name: one for one in WlrAdapter(env).outputs()}
    except Exception:
        logger.debug("Could not read the compositor's outputs", exc_info=True)
        return monitors
    return [replace(one, x=outputs[one.name].x, y=outputs[one.name].y)
            if one.name in outputs else one
            for one in monitors]
