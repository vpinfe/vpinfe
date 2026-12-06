"""Which engine draws the frontend's windows.

A Mac draws them with the WebKit that comes with macOS unless `[browser] engine` says
`chromium`. Every other system draws them with Chrome, and the setting is not read there.
"""

from __future__ import annotations

import sys

from common.config.config_access import ConfigSource, cfg_get

WEBKIT = "webkit"
CHROMIUM = "chromium"
ENGINES = (WEBKIT, CHROMIUM)

# What a report names as the browser in use under WebKit. It is the system's own copy, so
# there is no program of VPinFE's or the user's to point at.
WEBKIT_FRAMEWORK = "/System/Library/Frameworks/WebKit.framework"


def chosen(store: ConfigSource) -> str:
    """The engine the setting names, whatever the system."""
    said = cfg_get(store, "browser", "engine", WEBKIT).strip().lower()
    return said if said in ENGINES else WEBKIT


def in_use(store: ConfigSource | None = None, *, platform: str | None = None) -> str:
    """The engine the windows are drawn with on this system."""
    if (platform or sys.platform) != "darwin":
        return CHROMIUM
    if store is None:
        from common.config.paths import get_ini_config

        store = get_ini_config()
    return chosen(store)
