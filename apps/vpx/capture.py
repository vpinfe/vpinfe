"""Visual Pinball launched to have its screens recorded.

What a recording changes goes into copies in the folder core hands over, never into a file
Visual Pinball keeps: it writes its settings back when it exits.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from common.apps.contract import (
    DRAW_DONE,
    DRAW_FAILED,
    DRAW_PROGRESS,
    VIEW_CABINET,
    VIEW_DESKTOP,
    VIEW_FSS,
    DrawEvent,
    Drawing,
    Entry,
)

from . import build
from . import ini as vini
from .config import VPXConfig, profile_of, read_at_table, read_file, settings_file, table_layer
from .launch import VPXLaunch
from .tablefile import fss_enabled

# In the program's own values: SyncMode 0 is No Sync, MaxFramerate -1 follows the display.
PACING = {"Player.SyncMode": "0", "Player.MaxFramerate": "-1"}
MUTED = {"Player.PlaySound": "0", "Player.PlayMusic": "0",
         "Player.SoundVolume": "0", "Player.MusicVolume": "0"}

# The score view drawn by Nixie, the live DMD, and ranked above everything else on it.
DOTS = {"Plugin.Nixie.Enable": "1", "ScoreView.Priority.Nixie": "100"}

SETTINGS_COPY = "VPinballX.ini"
TABLE_COPY = "table.ini"
SPEC_FILE = "capture.json"

# The first build whose own capture leaves a display nothing draws on out of its files;
# older builds write those as black.
DRAWS_FROM = 7215
DRAWS_NEEDS = "capture.needs"
EVENT_LINE = "VPXCAPTURE"
# `default` is the view the person has set up; a desktop view is how a table plays in
# desktop mode, which is what a Full Single Screen picture is drawn from.
DRAW_VIEWS = {"": "default", VIEW_CABINET: "cabinet", VIEW_DESKTOP: "desktop",
              VIEW_FSS: "desktop"}
PRESET = "medium"
VIDEO_SUFFIX = ".f4v"
STILL_SUFFIX = ".webp"

# Each window's display, and its Output Mode where it has one: the playfield always shows.
DISPLAYS = {"playfield": ("Player.PlayfieldDisplay", ""),
            "backglass": ("Backglass.BackglassDisplay", "Backglass.BackglassOutput"),
            "scoreview": ("ScoreView.ScoreViewDisplay", "ScoreView.ScoreViewOutput"),
            "topper": ("Topper.TopperDisplay", "Topper.TopperOutput")}
# Output Mode 1, a window of its own. Unset and 0 are Disabled; 2 is inside the playfield.
FLOATING = "1"
DISABLED = ("", "0")
# Player.BGSet: 1 plays the cabinet view and 2 the desktop view; 0, and a file that does not
# say, the view the table is built for.
BGSET = "Player.BGSet"
CABINET_VIEW, DESKTOP_VIEW = "1", "2"
# What a recording started in a view sets: 0 is the view the table is built for, Full Single
# Screen where it enables that, else Desktop.
STARTS_IN = {VIEW_FSS: "0", VIEW_CABINET: CABINET_VIEW, VIEW_DESKTOP: DESKTOP_VIEW}
TITLES = {"Visual Pinball Player": "playfield", "Visual Pinball Backglass": "backglass",
          "Visual Pinball Score View": "scoreview", "Visual Pinball Topper": "topper"}
# 10.9 titles the playfield with the table's file name in front, so it is known by its end.
PLAYFIELD_SUFFIX = " - Visual Pinball"


def window_role(title: str) -> str:
    """The window a title is, or "" for one that is not Visual Pinball's own."""
    title = str(title or "").strip()
    return TITLES.get(title) or ("playfield" if title.endswith(PLAYFIELD_SUFFIX) else "")


# `Samsung Electric Company SAMSUNG 0x00000001 (DP-1 via HDMI)`.
_CONNECTOR = re.compile(r"\(\s*([^\s()]+)[^()]*\)\s*$")

# Beside a table, by its name or its folder's: VPX's settings for it, B2S's backglass
# (`B2SServer.cpp`), ScoreView's layouts (`ScoreViewPlugin.cpp`) and Nixie's.
BESIDE = (".ini", ".directb2s", ".scv", ".nix")

_LAUNCH = VPXLaunch()

# The Settings File's digest by path, with the size and time it was read at.
_DIGESTS: dict[str, tuple[int, int, str]] = {}
_DIGESTS_LOCK = threading.Lock()


def recording_values(sound: bool, view: str = "", dots: bool = False) -> dict[str, str]:
    values = dict(PACING) if sound else {**PACING, **MUTED}
    if view in STARTS_IN:
        values[BGSET] = STARTS_IN[view]
    if dots:
        values.update(DOTS)
    return values


def _whole(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _spec(entry: Entry, drawing: Drawing) -> dict[str, Any]:
    """The `-CaptureAttract` file. The program draws each display at exactly the size
    asked, and fails the run for a size its output does not come out at."""
    suffix = STILL_SUFFIX if drawing.picture else VIDEO_SUFFIX
    spec: dict[str, Any] = {
        "version": 1, "table": entry.table, "progressEvents": True,
        "skipEmptyAncillaryDisplays": True,
        "startupWaitSeconds": drawing.wait,
        "mode": "still" if drawing.picture else "video",
        "playfieldViewMode": DRAW_VIEWS.get(drawing.view, "default"),
        "displays": [{"id": window, "width": width, "height": height,
                      "file": str(Path(drawing.folder) / f"{window}{suffix}")}
                     for window, (width, height) in drawing.sizes.items()]}
    if not drawing.picture:
        spec["video"] = {"fps": drawing.fps, "maxFrames": drawing.length * drawing.fps,
                         "trimToLoop": True, "output": VIDEO_SUFFIX.lstrip("."),
                         "crf": drawing.crf, "preset": PRESET}
    return spec


def _stamp(path: Path) -> str:
    try:
        found = path.stat()
    except OSError:
        return f"{path}:-"
    return f"{path}:{found.st_size}:{found.st_mtime_ns}"


def _content(path: Path | None) -> str:
    if path is None:
        return "-"
    try:
        found = path.stat()
        with _DIGESTS_LOCK:
            held = _DIGESTS.get(str(path))
            if held is None or held[:2] != (found.st_size, found.st_mtime_ns):
                held = (found.st_size, found.st_mtime_ns,
                        hashlib.sha256(path.read_bytes()).hexdigest())
                _DIGESTS[str(path)] = held
    except OSError:
        return f"{path}:-"
    return f"{path}:{held[2]}"


def _beside(table: Path, profile: str = "") -> list[str]:
    wanted = {f"{stem}{suffix}".lower() for stem in (table.stem, table.parent.name)
              for suffix in BESIDE}
    if profile:
        wanted |= {f"{stem}{profile}.ini".lower() for stem in (table.stem, table.parent.name)}
    try:
        names = os.listdir(table.parent)
    except OSError:
        return []
    return sorted(_stamp(table.parent / name) for name in names if name.lower() in wanted)


def connector(display: str) -> str:
    """The output a display name names in the parentheses it ends with, or ""."""
    found = _CONNECTOR.search(str(display or ""))
    return found.group(1) if found else ""


class VPXCapture:
    def command(self, entry: Entry, settings: Mapping[str, Any], *, sound: bool,
                view: str, folder: str, dots: bool = False) -> list[str]:
        """The launch command with `-ini` naming a copy of the Settings File, and
        `-tableini` a copy of the table's own file where that sets one of the recording's
        values, since the table's would win over the Settings File's."""
        values = recording_values(sound, view, dots and self.dots(settings))
        copy = Path(folder) / SETTINGS_COPY
        copy.write_text(vini.written(read_file(settings_file(settings)), values),
                        encoding="utf-8")
        cmd = _LAUNCH.command(entry, {**settings, "ini_path": str(copy)})

        table = read_file(table_layer(entry.table, profile_of(settings)))
        if any(table.value(key) is not None for key in values):
            table_copy = Path(folder) / TABLE_COPY
            table_copy.write_text(vini.written(table, values), encoding="utf-8")
            cmd[-2:-2] = ["-tableini", str(table_copy)]
        return cmd

    def draw_needs(self, settings: Mapping[str, Any]) -> str:
        """"" where the installed build is of the line that draws a table's screens
        itself, from the Rev above; a build of no known Rev is taken not to be."""
        rev = VPXConfig().program(settings).build
        return "" if rev is not None and rev >= DRAWS_FROM else DRAWS_NEEDS

    def draw_command(self, entry: Entry, settings: Mapping[str, Any], drawing: Drawing, *,
                     folder: str, dots: bool = False) -> list[str]:
        """The launch command with `-CaptureAttract` in place of `-play`, and `-ini` a copy
        of the Settings File that changes nothing about how the table looks: the program
        stamps the file it is given, and a recording leaves the person's alone."""
        where = Path(folder)
        copy = where / SETTINGS_COPY
        copy.write_text(vini.written(read_file(settings_file(settings)),
                                     dict(DOTS) if dots and self.dots(settings) else {}),
                        encoding="utf-8")
        spec = where / SPEC_FILE
        spec.write_text(json.dumps(_spec(entry, drawing)), encoding="utf-8")
        cmd = _LAUNCH.command(entry, {**settings, "ini_path": str(copy)})
        cmd[-2:] = ["-CaptureAttract", str(spec)]
        return cmd

    def draw_heard(self, line: str) -> DrawEvent | None:
        text = str(line or "").strip()
        if not text.startswith(EVENT_LINE):
            return None
        try:
            said = json.loads(text[len(EVENT_LINE):])
        except ValueError:
            return None
        if not isinstance(said, dict):
            return None
        kind = said.get("event")
        if kind == "progress":
            return DrawEvent(DRAW_PROGRESS, phase=str(said.get("phase") or ""),
                             frame=_whole(said.get("frame")), total=_whole(said.get("total")))
        if kind == "done":
            return DrawEvent(DRAW_DONE, files={
                str(one.get("display") or ""): str(one.get("path") or "")
                for one in said.get("outputs") or [] if isinstance(one, dict)})
        if kind == "error":
            return DrawEvent(DRAW_FAILED, message=str(said.get("message") or ""))
        return None

    def dots(self, settings: Mapping[str, Any]) -> bool:
        """Whether the installed build can show the DMD by itself on the score view: one with the
        Nixie plugin. Where the plugins cannot be read, a build whose Rev is known to
        have it; a build of unknown Rev is taken not to."""
        program = VPXConfig().program(settings)
        if program.plugins is not None:
            return "Nixie" in program.plugins
        return program.build is not None and build.declares("Plugin.Nixie.Enable", program.build)

    def views(self, entry: Entry, settings: Mapping[str, Any]) -> frozenset[str]:
        if not entry.table:
            return frozenset()
        found = {VIEW_CABINET, VIEW_DESKTOP}
        if fss_enabled(entry.table):
            found.add(VIEW_FSS)
        return frozenset(found)

    def _layered(self, entry: Entry, settings: Mapping[str, Any]) -> Callable[[str], str]:
        """The value of a setting for this table: its own file's where it may set it, else
        the Settings File's."""
        app = read_file(settings_file(settings))
        table = read_file(table_layer(entry.table, profile_of(settings)))

        def value(key: str) -> str:
            said = table.value(key) if read_at_table(key) else None
            return (app.value(key) or "" if said is None else said).strip()

        return value

    def outputs(self, entry: Entry, settings: Mapping[str, Any]) -> dict[str, str]:
        value = self._layered(entry, settings)
        found: dict[str, str] = {}
        for window, (display, mode) in DISPLAYS.items():
            if mode and value(mode) != FLOATING:
                found[window] = ""
            elif name := connector(value(display)):
                found[window] = name
        return found

    def off(self, entry: Entry, settings: Mapping[str, Any]) -> frozenset[str]:
        value = self._layered(entry, settings)
        return frozenset(window for window, (_, mode) in DISPLAYS.items()
                         if mode and value(mode) in DISABLED)

    def plays_in(self, entry: Entry, settings: Mapping[str, Any]) -> str:
        said = self._layered(entry, settings)(BGSET)
        if said == CABINET_VIEW:
            return VIEW_CABINET
        if said == DESKTOP_VIEW:
            return VIEW_DESKTOP
        return VIEW_FSS if entry.table and fss_enabled(entry.table) else VIEW_DESKTOP

    def window(self, app_id: str, title: str) -> str:
        return window_role(title)

    def titles(self) -> Mapping[str, str]:
        return dict(TITLES)

    def placed_by(self, entry: Entry, settings: Mapping[str, Any]) -> str:
        program = str(settings.get("bin_path") or "").strip()
        said = [_content(settings_file(settings)), _stamp(Path(program)) if program else "-"]
        if entry.table:
            table = Path(entry.table)
            said += [_stamp(table), *_beside(table, profile_of(settings))]
        return hashlib.sha256("\n".join(said).encode("utf-8")).hexdigest()
