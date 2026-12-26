"""Where Visual Pinball reads PinMAME's folder from.

The host tells an app the library's PinMAME Folder as `settings["pinmame_folder"]`: this
device's own path to it, empty where the library has none. Visual Pinball reads a game's
own `pinmame/roms` first and its PinMAME Path next, so writing the folder there before
each launch makes it read the one the library judged by.
"""

from __future__ import annotations

import sys
from pathlib import Path

from . import ini as vini
from . import plugins

SETTING = "pinmame_folder"
PLUGIN_KEY = "Plugin.PinMAME.PinMAMEPath"
# 10.8.0 has no PinMAME plugin; its Linux and macOS builds read this one.
STANDALONE_KEY = "Standalone.PinMAMEPath"
PATH_KEYS = (PLUGIN_KEY, STANDALONE_KEY)


def keys_for(bin_path: str, settings_folder: Path | None = None) -> tuple[str, ...]:
    """The settings this program reads PinMAME's folder from: the plugin's where it has
    the plugin, Standalone's off Windows where it does not, both where the plugins cannot
    be listed. Windows without the plugin has none a file can set: VPinMAME keeps its
    folders in the registry and VPinFE leaves them be."""
    found = plugins.installed(bin_path, settings_folder)
    if found is not None and "PinMAME" in found:
        return (PLUGIN_KEY,)
    if sys.platform == "win32":
        return (PLUGIN_KEY,) if found is None else ()
    if found is not None:
        return (STANDALONE_KEY,)
    return (PLUGIN_KEY, STANDALONE_KEY)


def read_by(held: vini.Ini, bin_path: str, settings_folder: Path | None = None) -> str:
    """The folder this program reads PinMAME's files from when a game has none of its own:
    its PinMAME Path, else the `~/.pinmame` it falls back to off Windows. "" where there
    is none VPinFE can see."""
    for key in keys_for(bin_path, settings_folder):
        if named := (held.value(key) or "").strip():
            return named
    fallback = Path.home() / ".pinmame"
    return str(fallback) if sys.platform != "win32" and fallback.is_dir() else ""
