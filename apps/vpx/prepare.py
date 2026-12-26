"""Writing the library's PinMAME Folder into Visual Pinball's settings before a launch."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from common.apps.contract import SCOPE_LAUNCHER

from .config import VPXConfig, launcher_folder, read_file, settings_file
from .pinmame import SETTING, keys_for


class VPXPrepare:
    def before_launch(self, settings: Mapping[str, Any]) -> None:
        folder = str(settings.get(SETTING) or "").strip()
        bin_path = str(settings.get("bin_path") or "")
        keys = keys_for(bin_path, launcher_folder(bin_path))
        path = settings_file(settings)
        if not keys or path is None or not path.is_file():
            return
        held = read_file(path)
        if folder:
            folder = str(Path(folder).expanduser())
            changes = {key: folder for key in keys if held.value(key) != folder}
        else:
            ours = str(settings.get("pinmame_written") or "").strip()
            changes = {key: "" for key in keys if ours and held.value(key) == ours}
        if changes:
            VPXConfig().write(SCOPE_LAUNCHER, "", changes, settings)
