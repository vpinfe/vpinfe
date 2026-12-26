"""Visual Pinball's settings, at the scope somebody is editing them.

Two layers, not three. VPX gives a table's settings one parent - the application's - and
the *table layer* is one file whose name is resolved by existence: `<table>.ini` beside
the game file if there is one, otherwise `<folder>.ini`. They do not stack. Setting a
value for a table where a folder file exists moves that table onto a file that does not
carry the folder's other keys, and they fall through to the application rather than to
the folder. That is the trap this reports as `in_effect` being false, because it is
invisible otherwise and is the bug report we would get.
"""

from __future__ import annotations

import functools
import glob
import math
import os
import re
import shutil
import struct
import sys
import threading
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from common.apps.contract import (
    SCOPE_ENTRY,
    SCOPE_FOLDER,
    SCOPE_LAUNCHER,
    ConfigGroup,
    ConfigValue,
    Field,
    Heading,
    Leftover,
    Program,
    Standing,
    TableOrder,
)

from . import areas, bindings, build, displays, leftovers, plugins, program, screens
from . import ini as vini
from .pinmame import PATH_KEYS
from .pinmame import read_by as pinmame_read_by
from .setting_declarations import DECLARED, Declaration
from .setting_types import CONTEXTUAL, LABELS, REGISTERED, TYPES

REST = areas.REST

# Read but never offered. `[Version]` is what the program wrote about itself rather than
# something to set; the rest is state the program keeps in the same file - key bindings
# written per device as somebody binds them, and the order plugins render in, worked out
# when they load. None of it is a setting, and a page of raw input bindings in a
# settings editor is noise somebody has to read past. The mappings of the actions the
# Input page names are the exception, and are offered there only.
HIDDEN_SECTIONS = frozenset({"Version", "RecentDir"})
BUILD_KEY = "Version.VPinball"
PROFILE_KEY = "Global.ProfileName"
# `Plugin.vpx` is the program itself, and turning it off stops the program.
HIDDEN_PREFIXES = ("Input.Mapping", "Input.Device", "Plugin.vpx.")
# A trailing part rather than a whole section: `[Backglass.Priority.PUP]` is one of
# several, one per plugin, and they arrive as plugins do. Kept hidden even though a table's
# own file may carry them: the key names a renderer, known only at runtime.
HIDDEN_PARTS = ("Priority",)
# The table editor's: default properties for new parts, its script editor's colors, and
# the physics sets its physics dialog keeps. Nothing a table plays with.
EDITOR_SECTIONS = ("DefaultProps\\", "CVEdit")
EDITOR_PHYSICS = re.compile(r"Player\.(FlipperPhysics|TablePhysics|PhysicsSetName).*\d")
POINT_OF_VIEW = areas.POINT_OF_VIEW_KEYS

# VPX sizes a window left blank from its screen, never by the 16384 it declares, and
# centers it there rather than at the 0 it declares for its position.
_WINDOWS = (("Player", "Playfield"), ("Backglass", "Backglass"), ("ScoreView", "ScoreView"),
            ("Topper", "Topper"), ("PlayerVR", "Preview"))
FROM_THE_SCREEN = frozenset(
    {f"{section}.{window}{mode}{side}" for section, window in _WINDOWS
     for mode in ("", "FS") for side in ("Width", "Height")}
    | {f"{section}.{window}Wnd{axis}" for section, window in _WINDOWS[:4] for axis in "XY"})
# And a view's mode, and these four, from the table, never by what they declare.
FROM_THE_TABLE = areas.VIEW_MODES | {"TableOverride.Difficulty", "TableOverride.Exposure",
                                     "TableOverride.ToneMapper", "Player.EmissionScale"}
# Settings this app's catalog names, over the label the program's own file gives them.
NAMED_HERE = frozenset({"Player.ScreenInclination", "Player.BGSet"})
NAMED_VALUES = {"Player.MaxFramerate": (("-1", "match_the_display"), ("0", "no_limit"))}
DISPLAYS = frozenset(f"{section}.{window}Display" for section, window in _WINDOWS)
# Left empty, the program plays on the system's default output.
SOUND_DEVICES = frozenset({"Player.SoundDevice", "Player.SoundDeviceBG"})

# The sets whose members the program labels alike, each member's name by its number, and
# the word a member's label may open with that its set's name already says.
NUMBERED_SETS = (
    (re.compile(r"DMD\.Profile(\d+)"), "DMD",
     ("dmd_profile.legacy_vpx", "dmd_profile.neon_plasma", "dmd_profile.red_led",
      "dmd_profile.green_led", "dmd_profile.yellow_led", "dmd_profile.generic_plasma",
      "dmd_profile.generic_led")),
    (re.compile(r"Alpha\.Profile(\d+)"), "Alpha",
     ("alpha_profile.neon_plasma", "alpha_profile.blue_vfd", "alpha_profile.green_vfd",
      "alpha_profile.red_led", "alpha_profile.green_led", "alpha_profile.yellow_led",
      "alpha_profile.generic_plasma", "alpha_profile.generic_led")),
    (re.compile(r"Player\.Anaglyph(\d+)"), "Anaglyph",
     ("anaglyph_glasses.red_cyan", "anaglyph_glasses.green_magenta",
      "anaglyph_glasses.blue_amber", "anaglyph_glasses.cyan_red",
      "anaglyph_glasses.magenta_green", "anaglyph_glasses.amber_blue",
      "anaglyph_glasses.custom_1", "anaglyph_glasses.custom_2", "anaglyph_glasses.custom_3",
      "anaglyph_glasses.custom_4")),
)
DEFAULT_CAMERA = {"DefaultCamera.Desktop": "default_camera.desktop",
                  "DefaultCamera.FSS": "default_camera.fss"}

# The views a table starts in, by its View Mode. At 0 a flag inside the table picks
# Full Single Screen or Desktop.
_VIEWS_AT = {"0": ("DT", "FSS"), "1": ("Cab",), "2": ("DT",)}
BGSET = "Player.BGSet"

# What the program keeps for all tables only: the pages of its own menu that save
# globally (input, plunger, nudge and tilt, cabinet), the table editor's, and the items any
# page writes straight to the global file. The playfield window is read from the global
# file alone, whatever its page saves.
ALL_TABLES_ONLY_SECTIONS = frozenset({"Input", "Editor"})
ALL_TABLES_ONLY_PREFIXES = ("Controller.DOF", "Plugin.DMDUtil.")
_SAVED_DIRECTLY = ("FullScreen", "FSWidth", "FSHeight", "RefreshRate", "ColorDepth")
ALL_TABLES_ONLY = frozenset({
    "Player.PlayfieldDisplay", "Player.PlayfieldWndX", "Player.PlayfieldWndY",
    "Player.PlayfieldWidth", "Player.PlayfieldHeight",
    *(f"{section}.{window}{part}" for section, window in
      (("Player", "Playfield"), ("Backglass", "Backglass"), ("ScoreView", "ScoreView"),
       ("Topper", "Topper")) for part in _SAVED_DIRECTLY),
    "Player.PlungerRetract", "Player.PlungerLinearSensor",
    "Player.KeyboardNudgeMode", "Player.KeyboardNudgeStrength", "Player.NudgeStrength",
    "Player.EnableLegacyNudge", "Player.LegacyNudgeStrength", "Player.NudgeFilter0",
    "Player.NudgeFilter1", "Player.NudgeOrientation0", "Player.NudgeOrientation1",
    "Player.PlumbInertia", "Player.PlumbThresholdAngle", "Player.SimulatedPlumb",
    "Player.RumbleMode",
    "Player.ScreenWidth", "Player.ScreenHeight", "Player.ScreenInclination",
    "Player.LockbarWidth", "Player.LockbarHeight",
    "Player.ScreenPlayerX", "Player.ScreenPlayerY", "Player.ScreenPlayerZ",
    "Player.GfxBackend", "Player.MaxPrerenderedFrames", "Player.AAFactor",
    "Player.MSAASamples", "Player.DisableAO", "Player.DynamicAO", "Player.MaxTexDimension",
    "Player.PFReflection", "Player.AlphaRampAccuracy", "Player.HDRGlobalExposure",
    "Player.CompressTextures", "Player.UseNVidiaAPI", "Player.SoftwareVertexProcessing",
    "Player.ShowFPS", "Player.TouchOverlay", "Player.SecurityLevel",
    "Player.NumberOfTimesToShowTouchMessage",
    "Controller.ForceDisableB2S",
    "Plugin.ScoreView.LayoutFolder", "Plugin.Nixie.LayoutFolder", "Plugin.PinMAME.PinMAMEPath",
    "Plugin.AltSound.Folder", "Plugin.Serum.SerumPath", "Plugin.VNI.VniPath",
    "Plugin.PUP.PUPFolder", "Plugin.UpscaleDMD.UpscaleMode",
    "Standalone.Haptics",
    PROFILE_KEY,
})
# The editor's settings the player reads through the table's.
BALL_CONTROL = frozenset({"Editor.ThrowBallSize", "Editor.ThrowBallMass",
                          "Editor.ThrowBallsAlwaysOn", "Editor.BallControlAlwaysOn"})

# Of those, what a table starting still reads through the table's settings, so a value
# already in its file is the one in force there. Only the playfield window is built from
# the application's alone.
READ_AT_TABLE_START = frozenset({
    *(f"{window}.{window}{part}" for window in ("Backglass", "ScoreView", "Topper")
      for part in _SAVED_DIRECTLY),
    "Player.AAFactor", "Player.PFReflection", "Player.MSAASamples", "Player.DisableAO",
    "Player.DynamicAO", "Player.MaxTexDimension", "Player.CompressTextures",
})

# What it keeps for one table only. The comment above `[TableOverride]` in the file says
# its keys are not meant for the application's; `[TableOption]` is whatever a table's
# script offers.
TABLE_ONLY_SECTIONS = frozenset({"TableOverride", "TableOption"})
TABLE_ONLY = frozenset({"Player.OverrideTableEmissionScale", "Player.EmissionScale"})
# Of those sections' keys, the one the application's file takes too: one turn serves every table.
ALSO_AT_THE_LAUNCHER = frozenset({screens.VIEW_CAB_ROTATION})


def _all_tables_only(qualified: str) -> bool:
    # A plugin's switch is read from the table's settings when a table starts.
    if qualified.startswith("Plugin.") and qualified.endswith(".Enable"):
        return False
    if qualified in BALL_CONTROL:
        return False
    return (qualified in ALL_TABLES_ONLY
            or qualified.split(".", 1)[0] in ALL_TABLES_ONLY_SECTIONS
            or qualified.startswith(ALL_TABLES_ONLY_PREFIXES))


def read_at_table(qualified: str) -> bool:
    return not _all_tables_only(qualified) or qualified in READ_AT_TABLE_START


def _table_only(qualified: str) -> bool:
    return qualified not in ALSO_AT_THE_LAUNCHER and (
        qualified in TABLE_ONLY or qualified.split(".", 1)[0] in TABLE_ONLY_SECTIONS)


def _present(qualified: str, installed: Mapping[str, plugins.Plugin] | None) -> bool:
    """Whether the program has the plugin this setting belongs to."""
    return installed is not None and areas.plugin_of(qualified) in installed


def _offered(qualified: str) -> bool:
    """Judged on the whole name rather than the section, because the file does not put
    these in sections of their own: `[Input]` holds `Mapping.LeftFlipper`, so the thing
    that says it is a binding is the key and not the heading above it."""
    parts = qualified.split(".")
    if parts[0] in HIDDEN_SECTIONS or qualified.startswith(HIDDEN_PREFIXES):
        return bindings.is_action(qualified)
    if qualified.startswith(EDITOR_SECTIONS) or EDITOR_PHYSICS.fullmatch(qualified):
        return False
    return not any(part in parts for part in HIDDEN_PARTS)


SETTINGS_FILE = "VPinballX.ini"
# The preferences folder a program that has never run is assumed to use: the newest release's.
NEWEST_VERSION = "10.8"
ASIDE_MARKER = ".vpinfe-"
_VERSION_FOLDER = re.compile(r"(\d+)\.(\d+)")


def version_folder_of(said: str) -> str:
    """The `major.minor` that a program's version text begins with, as `v10.9.0 Beta (Rev. 1)`
    gives `10.9`, or "" where it does not begin with one."""
    found = re.match(r"\s*v?(\d+)\.(\d+)", str(said or ""), re.IGNORECASE)
    return f"{found[1]}.{found[2]}" if found else ""


def has_profiles(said: str) -> bool:
    """Whether the program that gave this version text reads `Global.ProfileName`.

    Needs 10.9 or later, and a Rev that declares the key where the text gives one. A text
    that gives no version is a program not known to have profiles.
    """
    folder = version_folder_of(said)
    if not folder or tuple(int(part) for part in folder.split(".")) < (10, 9):
        return False
    rev = re.search(r"\bRev\.?\s*(\d+)", str(said or ""), re.IGNORECASE)
    return build.declares(PROFILE_KEY, int(rev[1])) if rev else True


def is_version_folder(name: str) -> bool:
    """Whether `name` is a preferences folder's name, such as `10.9`."""
    return bool(_VERSION_FOLDER.fullmatch(str(name or "")))


def _aside_of(path: Path) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return path.with_name(f"{path.name}{ASIDE_MARKER}{stamp}")


def _has_aside(path: Path) -> bool:
    return any(path.parent.glob(f"{glob.escape(path.name)}{ASIDE_MARKER}*"))


def _keep_the_first(path: Path) -> None:
    """Leave `<file>.vpinfe-<UTC stamp>` beside the file before VPinFE's first write: a copy
    of the program's own, or an empty one where it has none yet."""
    if _has_aside(path):
        return
    if path.is_file():
        shutil.copy2(path, _aside_of(path))
    else:
        _aside_of(path).touch()


def _machine_folders() -> tuple[Path | None, Path | None]:
    """Visual Pinball's preferences folder as SDL names it per platform, and the folder
    the standalone build used before that."""
    if sys.platform == "win32":
        roaming = os.environ.get("APPDATA", "")
        return (Path(roaming) / "VPinballX" if roaming else None), None
    try:
        home = Path.home()
    except (RuntimeError, KeyError, OSError):
        home = None
    if sys.platform == "darwin":
        if home is None:
            return None, None
        return home / "Library" / "Application Support" / "VPinballX", home / ".vpinball"
    shared = os.environ.get("XDG_DATA_HOME") or (str(home / ".local" / "share") if home else "")
    old = home / ".vpinball" if home else None
    return (Path(shared) / "VPinballX" if shared else None), old


def preferences_file(version: str) -> Path | None:
    """Where a program of this `major.minor` version looks for its settings file, or None
    where the platform names no preferences folder or `version` is not one."""
    base, _ = _machine_folders()
    named = str(version or "").strip()
    return base / named / SETTINGS_FILE if base and _VERSION_FOLDER.fullmatch(named) else None


def launcher_folder(bin_path: str = "") -> Path | None:
    """The version folder of the Visual Pinball at `bin_path`, whether or not it exists
    yet. None where the platform names no preferences folder or the program's version
    cannot be read."""
    base, _ = _machine_folders()
    named = program.folder_version(bin_path)
    return base / named if base is not None and named else None


def _installed_plugins(bin_path: str) -> dict[str, plugins.Plugin] | None:
    return plugins.installed(bin_path, launcher_folder(bin_path))


def _shipped_with(bin_path: str) -> frozenset[str] | None:
    """The plugins in the program's own folder alone: what its build proves, which an add-on
    in the settings folder does not."""
    found = plugins.installed(bin_path)
    return None if found is None else frozenset(found)


def preferences_folder(bin_path: str = "") -> Path | None:
    """The version folder Visual Pinball reads and writes: the one of the program at
    `bin_path`, else the newest one there is, else the newest release's. None where the
    platform names no preferences folder."""
    base, _ = _machine_folders()
    if base is None:
        return None
    return launcher_folder(bin_path) or next(iter(_version_folders(base)),
                                             base / NEWEST_VERSION)


def own_file(bin_path: str = "") -> Path | None:
    """The settings file Visual Pinball uses when it is not given one, or None where
    there is none yet.

    Visual Pinball looks in the folder of its own version, which the program at `bin_path`
    says. Where that cannot be read, the newest folder holding a file stands in for it.
    """
    return next(iter(own_files(bin_path)), None)


def own_files(bin_path: str = "") -> list[Path]:
    """Every settings file there is in the places `own_file` looks, in the order it looks."""
    base, old = _machine_folders()
    own = launcher_folder(bin_path)
    found = [folder / SETTINGS_FILE for folder in ([own] if own else _version_folders(base))]
    exe = Path(str(bin_path or "").strip())
    if exe.name and not any(part.lower().endswith(".app") for part in exe.parts):
        found.append(exe.parent / SETTINGS_FILE)
    found += [folder / SETTINGS_FILE for folder in (base, old) if folder is not None]
    return list(dict.fromkeys(one for one in found if one.is_file()))


def own_log() -> Path | None:
    """The log Visual Pinball writes, or None where there is none yet. It is in the
    preferences folder whichever settings file VPX is given."""
    base, old = _machine_folders()
    found = [*_version_folders(base), *(one for one in (base, old) if one is not None)]
    return next((one / displays.LOG_FILE for one in found
                 if (one / displays.LOG_FILE).is_file()), None)


def possible_logs(settings: Mapping[str, Any]) -> list[Path]:
    """Every place a launcher's Visual Pinball may write its log: the folder of its own
    version, and beside the settings file it is given. Where the version cannot be read,
    each preferences folder it could be using is listed; a log that is never written costs
    nothing to watch."""
    base, old = _machine_folders()
    own = launcher_folder(str(settings.get("bin_path") or ""))
    folders = [own] if own else [*_version_folders(base)]
    if base is not None and not folders:
        folders.append(base / NEWEST_VERSION)
    folders += [one for one in (base, old) if one is not None]
    if (settings_at := settings_file(settings)) is not None:
        folders.append(settings_at.parent)
    return [one / displays.LOG_FILE for one in folders]


def _version_folders(base: Path | None) -> list[Path]:
    """Visual Pinball's per-version preferences folders, the newest first."""
    if base is None:
        return []
    try:
        folders = [one for one in base.iterdir()
                   if one.is_dir() and _VERSION_FOLDER.fullmatch(one.name)]
    except OSError:
        return []
    return sorted(folders, key=lambda one: tuple(int(part) for part in one.name.split(".")),
                  reverse=True)


def settings_file(settings: Mapping[str, Any]) -> Path | None:
    """The application layer: the launcher's Settings File, or Visual Pinball's own."""
    named = str(settings.get("ini_path") or "").strip()
    if named:
        return Path(named).expanduser()
    return own_file(str(settings.get("bin_path") or ""))


def profile_name_in(text: str) -> str:
    """The `Global.ProfileName` that a settings file's text names, as written, or ""."""
    return (vini.parse(text).value(PROFILE_KEY) or "").strip()


def profile_of(settings: Mapping[str, Any]) -> str:
    """The profile VPX adds to a table's file name under this launcher: its Settings
    File's `Global.ProfileName` as written, or "" where the program has no profiles, the
    file names none, or the name holds a path separator and so is no file name."""
    app = read_file(settings_file(settings))
    name = app.value(PROFILE_KEY)
    if name is None or "/" in name or "\\" in name:
        return ""
    version = app.value(BUILD_KEY)
    if build.predates_plugins(version):
        return ""
    return name if build.declares(PROFILE_KEY, build.rev_of(version)) else ""


def _names_in(folder: Path) -> dict[str, Path]:
    """The files of a folder by lower-cased name, the first where two differ by case."""
    found: dict[str, Path] = {}
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                if entry.is_file():
                    found.setdefault(entry.name.lower(), Path(entry.path))
    except OSError:
        pass
    return found


def _table_files(game_file: Path, profile: str) -> Iterator[Path]:
    """The table's own files that exist, in the order VPX reads them: the profile's, matched
    without regard to case, then `<table>.ini`."""
    if profile:
        found = _names_in(game_file.parent).get(f"{game_file.stem}{profile}.ini".lower())
        if found is not None:
            yield found
    beside = game_file.with_suffix(".ini")
    if beside.is_file():
        yield beside


def _folder_files(game_file: Path, profile: str) -> Iterator[Path]:
    """The game folder's files that exist, in the order VPX reads them, matched without
    regard to case."""
    folder = game_file.parent.name
    names = _names_in(game_file.parent)
    for wanted in ((f"{folder}{profile}.ini",) if profile else ()) + (f"{folder}.ini",):
        found = names.get(wanted.lower())
        if found is not None:
            yield found


def profile_files(game_file: Path, beside: Iterable[Path], words: Iterable[str] = ()) -> list[Path]:
    """The profile files of a table among `beside`: `<table>.<word>.ini`, whatever the word, and
    `<table><word>.ini` for each of `words`.

    A file named for another table of the folder is that table's, so `Taxi.cab.vpx` keeps
    its `Taxi.cab.ini` when `Taxi.vpx` is renamed. The file named for the folder is the
    game's, never a profile's.
    """
    stem = game_file.stem.lower()
    others = {one.stem.lower() for one in beside
              if one != game_file and one.suffix.lower() == game_file.suffix.lower()}
    others.add(game_file.parent.name.lower())
    extra = tuple(word.lower() for word in words if word)
    found = []
    for one in beside:
        name = one.stem.lower()
        if one.suffix.lower() != ".ini" or name in others or not name.startswith(stem):
            continue
        rest = name[len(stem):]
        if rest.startswith(".") and len(rest) > 1 or rest in extra:
            found.append(one)
    return found


def profile_split(ini_stem: str, tables: Iterable[str],
                  words: Iterable[str] = ()) -> tuple[str, str]:
    """The table a settings file is a profile's of, and the profile's part of its name, or
    ("", "") where it is not one. The part is what follows the table's name after a dot, or
    one of `words`; the longest table name that fits is the one the file belongs to."""
    extra = tuple(word.lower() for word in words if word)
    for stem in sorted((one for one in tables if one), key=len, reverse=True):
        rest = ini_stem[len(stem):]
        if not ini_stem.lower().startswith(stem.lower()):
            continue
        if rest.startswith(".") and len(rest) > 1 or rest.lower() in extra:
            return stem, rest
    return "", ""


def _read_order(game_file: Path, profile: str) -> Iterator[Path]:
    yield from _table_files(game_file, profile)
    yield from _folder_files(game_file, profile)


def table_layer(table: str, profile: str = "") -> Path | None:
    """The one file VPX reads for a table, resolved the way VPX resolves it, or nothing
    yet. `profile` is `profile_of` the table's launcher: pass it, or a profile's files are
    not looked for."""
    game_file = Path(str(table or "").strip())
    if not game_file.name:
        return None
    return next(_read_order(game_file, profile), None)


def _game_layer(game_file: Path, profile: str = "") -> Path | None:
    """The game folder's file VPX reads for a table beside it."""
    return next(_folder_files(game_file, profile), None)


def path_for(scope: str, target: str, settings: Mapping[str, Any]) -> Path | None:
    """The file a scope writes to, whether or not it exists yet.

    A table's own scope is the file VPX reads of its own where there is one, else the one a
    write makes: `<table>.ini`, or `<table><profile>.ini` under a profile. The folder's is
    the file VPX reads of the folder's, else `<folder>.ini`: a game's file is never made
    under a profile's name.
    """
    if scope == SCOPE_LAUNCHER:
        return settings_file(settings)
    game_file = Path(str(target or "").strip())
    if not game_file.name:
        return None
    profile = profile_of(settings)
    if scope == SCOPE_ENTRY:
        return (next(_table_files(game_file, profile), None)
                or game_file.parent / f"{game_file.stem}{profile}.ini")
    if scope == SCOPE_FOLDER:
        return (next(_folder_files(game_file, profile), None)
                or game_file.parent / f"{game_file.parent.name}.ini")
    return None


# A file is rewritten in place, so a read in the middle of a write finds it empty.
_FILES = threading.RLock()


def read_file(path: Path | None) -> vini.Ini:
    return _read_file(path) or vini.Ini()


def _read_file(path: Path | None) -> vini.Ini | None:
    """The file's settings: empty where the file is not there, None where it is and cannot
    be read."""
    if path is None or not path.is_file():
        return vini.Ini()
    try:
        with _FILES:
            text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    return _parsed(text)


@functools.lru_cache(maxsize=16)
def _parsed(text: str) -> vini.Ini:
    """Keyed by the file's text, so an edit is a new entry. The Ini is shared between
    callers: read it, never change it (a write copies `lines`)."""
    return vini.parse(text)


_STORED_COLOR = re.compile(r"-?\d+")
_WEB_COLOR = re.compile(r"#([0-9A-Fa-f]{2})([0-9A-Fa-f]{2})([0-9A-Fa-f]{2})")


def _as_web(color: int) -> str:
    return f"#{color & 0xFF:02X}{color >> 8 & 0xFF:02X}{color >> 16 & 0xFF:02X}"


def web_color(stored: str) -> str:
    """`#RRGGBB` for a color as the file holds it, read as the program reads it; "" for
    one the program cannot read, which leaves it the default."""
    found = _STORED_COLOR.match(stored.strip())
    return _as_web(int(found.group())) if found else ""


def stored_color(written: str) -> str:
    """The number the program stores for `#RRGGBB`; anything else as it came."""
    found = _WEB_COLOR.fullmatch(written.strip())
    if found is None:
        return written
    red, green, blue = (int(part, 16) for part in found.groups())
    return str(red | green << 8 | blue << 16)


def _default_color(said: str) -> str:
    try:
        return _as_web(int(said, 16))
    except ValueError:
        return ""


def _single(said: str) -> float | None:
    """A number as the float32 the program holds it in; None where it is not one."""
    try:
        held: float = struct.unpack("f", struct.pack("f", float(said)))[0]
    except (ValueError, OverflowError):
        return None
    return held if math.isfinite(held) else None


def _shortest(said: str) -> str:
    """The fewest digits that read back as the same float32; anything else as it came."""
    held = _single(said)
    if held is None:
        return said
    for digits in range(1, 10):
        shown = f"{held:.{digits}g}"
        if _single(shown) == held:
            return "0" if held == 0 else format(Decimal(shown), "f")
    return said


# Visual Pinball registers one per audio endpoint when it starts, so the source declares no
# single key for it: a gain from 0 to 2, at 1.
_ENDPOINT_GAIN = re.compile(r"Player\.AudioSource\..+\.Gain")
ENDPOINT_GAIN = Declaration("", "", "1", minimum=0.0, maximum=2.0)


def _declared(one: vini.Setting) -> vini.Setting:
    """What Visual Pinball's source says of a setting, for what the file's own comment
    leaves out. The comment wins wherever it speaks: it matches the build in use."""
    said = DECLARED.get(one.qualified) or (
        ENDPOINT_GAIN if _ENDPOINT_GAIN.fullmatch(one.qualified) else None)
    if said is None:
        return one
    named = replace(
        one,
        label=said.label if one.label == one.key and said.label else one.label,
        description=one.description or said.description)
    plugin = REGISTERED.get(one.qualified)
    if one.default or one.choices or (plugin is not None and plugin.default):
        return named
    return replace(
        named,
        default=said.default or "",
        choices=said.choices,
        minimum=named.minimum if named.minimum is not None else said.minimum,
        maximum=named.maximum if named.maximum is not None else said.maximum,
        kind=vini.KIND_CHOICE if said.choices
        else vini.KIND_NUMBER if said is ENDPOINT_GAIN else named.kind)


def _registered(one: vini.Setting) -> vini.Setting:
    """A setting as the file describes it, or as the source declares it, or as its plugin
    registers it where the file writes it bare."""
    one = _declared(one)
    said = REGISTERED.get(one.qualified)
    if said is None or one.default or one.choices:
        return one
    return replace(one, default=said.default, choices=said.choices, minimum=said.minimum,
                   maximum=said.maximum,
                   kind=vini.KIND_CHOICE if said.choices else one.kind)


def _rev(app: vini.Ini, bin_path: str) -> int | None:
    """The Rev of the build the settings are for: the one the ini records, as far as the
    plugins the program ships with agree with it."""
    return build.settled_rev(build.rev_of(app.value(BUILD_KEY)), _shipped_with(bin_path))


def _defaults(rev: int | None, bin_path: str) -> dict[str, str]:
    """What each Enable the build decides holds while the ini leaves it out, by key. A
    Windows build is the program's `.exe`, whatever host runs it."""
    windows = bin_path.strip().lower().endswith(".exe")
    return {f"Plugin.{plugin}.Enable": said for plugin in build.DEFAULTED
            if (said := build.enable_default(plugin, rev, windows)) is not None}


def _by_build(one: vini.Setting, defaults: Mapping[str, str]) -> vini.Setting:
    """A setting with the default its build gives it, unless the file states another."""
    said = defaults.get(one.qualified)
    # What this module filled in is not the file stating anything.
    unstated = {"", *(own.default for own in (REGISTERED.get(one.qualified),
                                              DECLARED.get(one.qualified))
                      if own is not None and own.default is not None)}
    if said is None or one.default not in unstated:
        return one
    return replace(one, default=said)


def _unwritten(app: vini.Ini, installed: Mapping[str, plugins.Plugin] | None,
               defaults: Mapping[str, str]) -> list[vini.Setting]:
    """What each plugin the program has registers that the file does not hold yet, and
    each key action the file has no mapping for. Where what is installed cannot be read, a
    plugin the file has a section for."""
    held = {areas.plugin_of(key) for key in app.settings}
    found = [_by_build(_registered(vini.Setting(section, key, "", label=key)), defaults)
             for qualified in dict.fromkeys([*REGISTERED, *defaults])
             if qualified not in app.settings
             for section, key in (vini.section_and_key(qualified),)
             if areas.plugin_of(qualified) in (held if installed is None else installed)]
    return [*found, *(vini.Setting(bindings.SECTION, f"{bindings.PREFIX}{one.name}", "",
                                   label=f"{bindings.PREFIX}{one.name}")
                      for one in bindings.ACTIONS if one.qualified not in app.settings)]


def _colors(app: vini.Ini) -> frozenset[str]:
    return frozenset(key for key, one in app.settings.items()
                     if _type_of(one) == vini.KIND_COLOR)


def _numbers(app: vini.Ini) -> frozenset[str]:
    return frozenset(key for key, one in app.settings.items()
                     if _type_of(one) == vini.KIND_NUMBER) | frozenset(
        key for key, kind in TYPES.items()
        if kind == vini.KIND_NUMBER and key not in app.settings)


def _type_of(one: vini.Setting) -> str:
    """What the program says it is, and what the file implies only where it has not said.

    The ini cannot tell a switch from a number: `Enable Log` and `ImageMngPosX` both
    default to a bare 0 or 1. A setting the map does not carry - a plugin registers its
    own at runtime, and they are never in it - keeps what the file implied.
    """
    said = TYPES.get(one.qualified, "")
    if not said:
        return one.kind
    # An enumerated setting keeps what the file said, because the file is where the
    # answers and their labels are. The map only agrees that it is a choice.
    if said == "choice" and one.kind != vini.KIND_CHOICE:
        return one.kind
    # A color is a number to the program and a color here; the file is the only place
    # that says so, and it says so in the shape of the default.
    if one.kind == vini.KIND_COLOR:
        return one.kind
    return said


class VPXConfig:
    """The settings surface for one launcher, and for one table under it."""

    newest_version = NEWEST_VERSION

    def scopes(self) -> tuple[str, ...]:
        return (SCOPE_LAUNCHER, SCOPE_FOLDER, SCOPE_ENTRY)

    def scopes_for(self, qualified: str) -> tuple[str, ...]:
        """The scopes one setting can be set at."""
        if _all_tables_only(qualified):
            return (SCOPE_LAUNCHER,)
        if _table_only(qualified):
            return (SCOPE_FOLDER, SCOPE_ENTRY)
        return self.scopes()

    def groups(self, settings: Mapping[str, Any]) -> tuple[ConfigGroup, ...]:
        """What the file itself says every setting is, by area.

        Read from the application ini rather than declared here: VPX writes each
        setting's label, description, default and - where the answers are a closed set -
        what each value means, into a comment above it. A setting a later build adds
        appears without this file changing, in the rest if no area names it.
        """
        schema = read_file(settings_file(settings))
        installed = _installed_plugins(str(settings.get("bin_path") or ""))
        rev = _rev(schema, str(settings.get("bin_path") or ""))
        defaults = _defaults(rev, str(settings.get("bin_path") or ""))
        by_area: dict[str, list[Field]] = {}
        for one in (*(_by_build(_registered(one), defaults)
                      for one in schema.settings.values()),
                    *_unwritten(schema, installed, defaults)):
            if _offered(one.qualified) and build.declares(
                    one.qualified, rev, _present(one.qualified, installed)):
                area = areas.area_of(one.qualified)
                if (area == areas.PLUGINS and installed is not None
                        and areas.plugin_of(one.qualified) not in installed):
                    area = REST
                by_area.setdefault(area, []).append(_field(one, settings))
        offered = {f.key for held in by_area.values() for f in held}
        by_area.get(areas.PLUGINS, []).sort(
            key=lambda f: areas.plugin_order(areas.plugin_of(f.key), installed))
        return tuple(
            ConfigGroup(key=key, settings=tuple(by_area[key]),
                        curated=_curated(key, offered, installed, rev),
                        summarized=key == areas.POINT_OF_VIEW)
            for key in (*areas.AREAS, areas.POINT_OF_VIEW, REST) if by_area.get(key))

    def program(self, settings: Mapping[str, Any]) -> Program:
        """The plugins the installed program loads, the Enable each of the two renderers
        holds while the ini leaves it out, the Rev of its build, and where it keeps its
        log switch."""
        bin_path = str(settings.get("bin_path") or "")
        said = read_file(settings_file(settings)).value(BUILD_KEY)
        present = plugins.present(bin_path, launcher_folder(bin_path),
                                  predates_plugins=build.predates_plugins(said))
        rev = build.settled_rev(build.rev_of(said), _shipped_with(bin_path))
        return Program(present, _defaults(rev, bin_path), rev,
                       dmd_in_file=rev is not None
                       and not build.declares("Plugin.B2S.BackglassDMDX", rev),
                       log_switch=build.log_switch(said),
                       log_default_on=build.logs_unless_told_not_to(said))

    def left_behind(self, settings: Mapping[str, Any]) -> tuple[Leftover, ...]:
        """What the launcher's settings file holds that the program installed now no
        longer reads, each with what moving it would do."""
        one = self.program(settings)
        return leftovers.find(read_file(settings_file(settings)), one.plugins, one.build,
                              one.dmd_in_file)

    def order_keys(self) -> frozenset[str]:
        """The settings that decide `backglass_order`, at the launcher or at a table."""
        return frozenset({screens.B2S_RANK, screens.NIXIE_RANK, *self._enables()})

    @staticmethod
    def _enables() -> tuple[str, str]:
        return f"Plugin.{screens.B2S_ID}.Enable", f"Plugin.{screens.LEGACY}.Enable"

    def backglass_order(self, target: str, settings: Mapping[str, Any], in_file: bool,
                        written: Mapping[str, str] | None = None) -> TableOrder:
        """What one table's own settings should hold for the order its backglass and Score
        View draw in, given whether its backglass file places a Score View DMD, and the pair
        an earlier call recorded as set here. Nothing for a table that follows a folder
        file, which a file of its own would stop following, and for one whose settings or the
        launcher's cannot be read, where what is recorded stands. A plugin's switch is read
        from the table's settings, so the table's own answers over the launcher's; the game's
        file is not read for a table that has one of its own, as the program does not."""
        if self.follows_game(target, settings):
            return TableOrder()
        one = self.program(settings)
        keys = (screens.B2S_RANK, screens.NIXIE_RANK)
        launcher, own = _read_file(settings_file(settings)), _read_file(
            path_for(SCOPE_ENTRY, target, settings))
        if launcher is None or own is None:
            return TableOrder()
        held = {key: launcher.value(key) or "" for key in launcher.settings}
        held.update({key: said for key in self._enables() if (said := own.value(key) or "")})
        return screens.table_order(
            {"plugins": None if one.plugins is None else set(one.plugins),
             "defaults": one.defaults, "build": one.build, "dmd_in_file": one.dmd_in_file},
            held, {key: own.value(key) or "" for key in keys}, in_file, written)

    def read(self, scope: str, target: str,
             settings: Mapping[str, Any]) -> dict[str, ConfigValue]:
        """Every setting as it stands, seen from one scope.

        `value` is what VPX will use, never what this scope happens to hold - you should
        not be shown a number that is not the one in force.
        """
        app = read_file(settings_file(settings))
        profile = profile_of(settings)
        # The table layer is one file. Which of the two spellings it is decides whether
        # a folder file is reaching this table at all - and where a game folder is named
        # after the table it holds, which is the ordinary case, both spellings are the
        # same file and the two scopes coincide.
        winning = table_layer(target, profile) if target else None
        table = read_file(winning)
        mine_path = path_for(scope, target, settings)
        mine = read_file(mine_path)
        table_scope = _scope_of(winning, target, settings)
        beneath, beneath_scope = _beneath(target, winning, profile)
        colors = _colors(app)
        numbers = _numbers(app)

        found: dict[str, ConfigValue] = {}
        for qualified in sorted(set(app.settings) | set(table.settings) | set(mine.settings)):
            if not _offered(qualified) and qualified not in screens.ALL_PRIORITIES:
                continue
            read_by_vpx = table if read_at_table(qualified) else vini.Ini()
            from_table = read_by_vpx.value(qualified)
            from_app = app.value(qualified)
            if from_table is not None:
                effective, source = from_table, table_scope
            elif from_app is not None:
                effective, source = from_app, SCOPE_LAUNCHER
            else:
                effective, source = "", ""
            set_here = mine.value(qualified) is not None
            last = read_by_vpx is table and set(table.settings) == {qualified}
            fallback, fallback_scope = _without(scope, qualified, app, read_by_vpx,
                                                table_scope, beneath if last else vini.Ini(),
                                                beneath_scope)
            if qualified in colors:
                effective, fallback = web_color(effective), web_color(fallback)
            elif qualified in numbers:
                effective, fallback = _shortest(effective), _shortest(fallback)
            found[qualified] = ConfigValue(
                value=effective, scope=source, set_here=set_here,
                # Three ways it is the one in force: nothing is set here to be
                # shadowed; this scope is the layer that answered; or this scope and
                # the one that answered are the same file, which is what a game folder
                # named after its table makes of the two table-layer spellings.
                in_effect=(not set_here or source == scope
                           or (read_by_vpx is table and _same(mine_path, winning))),
                fallback=fallback, fallback_scope=fallback_scope)
        return found

    def write(self, scope: str, target: str, values: Mapping[str, str],
              settings: Mapping[str, Any]) -> frozenset[str]:
        """Set values at one scope, in place. Written the way the program writes it.

        The file keeps its own shape - a value is replaced on the line it is on. The
        comments are the only documentation these settings have, and rewriting the file
        from a parse would throw all of them away.

        **A table layer is not the same as the application layer, and the program does
        not write them the same way.** Saving a table's settings removes a key it has no
        value for and one whose value equals the application's, and the file once no key
        is left; saving the application's
        writes every key, blank where it has no value. Doing it our own way would leave a
        file the program rewrites differently the first time it saves - and the parts it
        rewrote would be the parts somebody had set here.

        Returns the keys it cleared instead of writing, for holding the application's
        own value.
        """
        path = path_for(scope, target, settings)
        if path is None:
            raise ValueError(f"There is no {scope} file to write.")
        with _FILES:
            colors = _colors(read_file(settings_file(settings)))
            values = {key: stored_color(str(value)) if key in colors else value
                      for key, value in values.items()}
            cleared = _inherited(scope, values, settings)
            drop = ([key for key, value in values.items()
                     if str(value) == "" or key in cleared]
                    if scope != SCOPE_LAUNCHER else [])
            keep = {key: value for key, value in values.items() if key not in drop}
            held = read_file(path)
            text = vini.written(held, keep, remove=drop)
            if scope != SCOPE_LAUNCHER and held.settings and not vini.parse(text).settings:
                path.unlink(missing_ok=True)
            elif keep or path.is_file():
                path.parent.mkdir(parents=True, exist_ok=True)
                if scope == SCOPE_LAUNCHER:
                    _keep_the_first(path)
                path.write_text(text, encoding="utf-8")
        return cleared

    def create(self, version: str, values: Mapping[str, str],
               settings: Mapping[str, Any]) -> Path:
        """Set `values` in the launcher's file, making the one its program looks for when it
        has none yet: in the folder of the program's own version, else of `version`.
        Returns the file.

        What the launcher stores is untouched. Nothing is made for a `version` that names no
        preferences folder.
        """
        held = settings_file(settings)
        if held is None:
            own = launcher_folder(str(settings.get("bin_path") or ""))
            held = own / SETTINGS_FILE if own else preferences_file(version)
            if held is None:
                raise ValueError(f"There is no preferences folder for version {version!r}.")
            settings = {**settings, "ini_path": str(held)}
        self.write(SCOPE_LAUNCHER, "", values, settings)
        return held

    def file_in(self, folder: Path) -> Path:
        """The settings file Visual Pinball looks for in a folder it is pointed at."""
        return folder / SETTINGS_FILE

    def settings_file_command(self, settings: Mapping[str, Any]) -> list[str]:
        """The command that has the program write its settings file and exit: it loads
        and saves them before it acts on `-v`. Empty where no program is set. Not a
        documented use of the flag, so the caller checks the file is there afterwards."""
        program = str(settings.get("bin_path") or "").strip()
        if not program:
            return []
        command = [program]
        if named := str(settings.get("ini_path") or "").strip():
            command += ["-ini", str(Path(named).expanduser())]
        return [*command, "-v"]

    def pinmame_folder(self, settings: Mapping[str, Any]) -> str:
        """The folder this launcher's program reads PinMAME's files from, or "" where VPinFE
        cannot see one."""
        bin_path = str(settings.get("bin_path") or "")
        return pinmame_read_by(read_file(settings_file(settings)), bin_path,
                               launcher_folder(bin_path))

    def files(self, settings: Mapping[str, Any]) -> dict[str, str]:
        """The files this launcher's settings live in.

        The application layer only. A table's own file sits beside its game file and
        travels with it; this is the one that belongs to the launcher and would be lost
        with it.
        """
        found = settings_file(settings)
        return {"application": str(found)} if found else {}

    def left_empty(self, settings: Mapping[str, Any]) -> dict[str, Standing]:
        """By launcher field, what an empty one stands for on this machine: the file
        Visual Pinball uses, else where its version makes it, else nothing."""
        found = own_file(str(settings.get("bin_path") or ""))
        if found:
            return {"ini_path": Standing(str(found), True)}
        own = launcher_folder(str(settings.get("bin_path") or ""))
        made = own / SETTINGS_FILE if own else preferences_file(self.newest_version)
        return {"ini_path": Standing(str(made) if made else "", False)}

    def blank_words(self) -> dict[str, str]:
        """By key, the word in this app's catalog for what a blank value does, where that
        is not the declared default."""
        return {**dict.fromkeys(FROM_THE_SCREEN, "from_the_screen"),
                **dict.fromkeys(FROM_THE_TABLE, "from_the_table"),
                **dict.fromkeys(DISPLAYS, "main_display"),
                **dict.fromkeys(SOUND_DEVICES, "system_default")}

    def label_word(self, key: str) -> str:
        """The word in this app's catalog that names a setting with no words of its own,
        or "" for one that has them."""
        return "enable" if areas.is_plugin_switch(key) else ""

    def set_word(self, key: str) -> str:
        """The word in this app's catalog naming the set a setting is one of, where the
        program labels every member alike, or "" for one it tells apart itself."""
        for pattern, _lead, names in NUMBERED_SETS:
            if (found := pattern.match(key)) and 0 < int(found[1]) <= len(names):
                return names[int(found[1]) - 1]
        return next((word for prefix, word in DEFAULT_CAMERA.items()
                     if key.startswith(prefix)), "")

    def named_values(self) -> dict[str, tuple[tuple[str, str], ...]]:
        """By key, the values the program gives a meaning of their own, each with the word
        for it in this app's catalog."""
        return dict(NAMED_VALUES)

    def reported(self) -> dict[str, tuple[str, ...]]:
        """By key, the values the program last reported it could use, the most recent
        first. A key it has reported nothing for is left out."""
        names = displays.reported_in(own_log())
        return dict.fromkeys(DISPLAYS, names) if names else {}

    def summary_rows(self, group: str, values: Mapping[str, ConfigValue]) -> tuple[str, ...]:
        """Of a summarized group, the settings drawn as rows of their own: the mode of
        each view the table starts in, then any other its settings name."""
        if group != areas.POINT_OF_VIEW:
            return ()
        held = values.get(BGSET)
        views = _VIEWS_AT.get((held.value if held else "") or "0",
                              tuple(code for _view, code in areas.VIEWS))
        used = [areas.view_mode(code) for code in views]
        named = [areas.view_mode(code) for _view, code in areas.VIEWS
                 if (one := values.get(areas.view_mode(code))) is not None
                 and one.set_here and areas.view_mode(code) not in used]
        return tuple(used + named)

    def held_groups(self, target: str,
                    settings: Mapping[str, Any]) -> tuple[ConfigGroup, ...]:
        """The table options a table's settings hold. The table's script declares them
        while it runs, so this ini says nothing of their range or meaning."""
        held = read_file(table_layer(target, profile_of(settings)))
        options = tuple(
            Field(key=qualified, label=qualified[len(areas.TABLE_OPTION_KEYS):]
                  .replace("_", " ").strip(), type="text")
            for qualified in sorted(held.settings)
            if qualified.startswith(areas.TABLE_OPTION_KEYS)
            and held.value(qualified) is not None)
        return ((ConfigGroup(key=areas.TABLE_OPTIONS, settings=options, read_only=True),)
                if options else ())

    def shared_with_game(self, target: str, settings: Mapping[str, Any]) -> bool:
        """Whether this table's own settings file is also its game's."""
        return _same(path_for(SCOPE_ENTRY, target, settings),
                     path_for(SCOPE_FOLDER, target, settings))

    def settings_companions(self, table: Path, beside: Iterable[Path],
                            launchers: Iterable[Mapping[str, Any]] = (),
                            words: Iterable[str] = ()) -> list[Path]:
        """The files among `beside` that hold this table's settings under a profile.
        `launchers` is each launcher's settings, whose profile names count as well, and
        `words` are profile names given as they are."""
        return profile_files(table, beside, [*(profile_of(one) for one in launchers), *words])

    def profile_split(self, ini_stem: str, tables: Iterable[str],
                      launchers: Iterable[Mapping[str, Any]] = ()) -> tuple[str, str]:
        """See `profile_split`; `launchers` is each launcher's settings, whose profile names
        count as well."""
        return profile_split(ini_stem, tables, [profile_of(one) for one in launchers])

    def table_profile(self, target: str, settings: Mapping[str, Any],
                      launchers: Iterable[Mapping[str, Any]] = ()) -> dict[str, Any]:
        """What a table's Settings says about profiles under this launcher, or nothing
        where neither it nor any of `launchers` (every launcher of the program) has one.

        `file` is the one a change goes to, by name, and `kind` says what it is: the
        table's shared `<table>.ini`, its profile file, or not there yet. `changes` are
        the settings whose value differs between the profile file and the shared one, which
        is what deleting the profile file changes.
        """
        profile = profile_of(settings)
        game_file = Path(str(target or "").strip())
        if not game_file.name or not (profile or any(profile_of(one) for one in launchers)):
            return {}
        file = path_for(SCOPE_ENTRY, target, settings)
        shared = game_file.with_suffix(".ini")
        held = (_names_in(game_file.parent).get(f"{game_file.stem}{profile}.ini".lower())
                if profile else None)
        kind = ("none" if file is None or not file.is_file()
                else "profile" if held is not None else "shared")
        return {
            "profile": profile,
            "file": file.name if file is not None else "",
            "kind": kind,
            "profile_file": f"{game_file.stem}{profile}.ini" if profile else "",
            "shared_file": shared.name if shared.is_file() else "",
            "changes": (self._changes_between(held, shared, settings)
                        if kind == "profile" and held is not None and shared.is_file() else []),
        }

    def create_profile_file(self, target: str, settings: Mapping[str, Any]) -> str:
        """Copies `<table>.ini` to `<table><profile>.ini` and returns the new name. Raises
        ValueError where there is no profile or no shared file to copy, and FileExistsError
        where the profile file is already there, however its capitals are written."""
        profile = profile_of(settings)
        game_file = Path(str(target or "").strip())
        shared = game_file.with_suffix(".ini")
        if not profile or not game_file.name or not shared.is_file():
            raise ValueError("There is no shared settings file to copy.")
        made = game_file.parent / f"{game_file.stem}{profile}.ini"
        held = shared.read_bytes()
        with _FILES:
            if made.name.lower() in _names_in(game_file.parent):
                raise FileExistsError(made.name)
            try:
                with made.open("xb") as out:
                    out.write(held)
            except OSError:
                made.unlink(missing_ok=True)
                raise
        return made.name

    def delete_profile_file(self, target: str, settings: Mapping[str, Any]) -> str:
        """Deletes the table's profile file and returns its name, leaving the shared file
        the program then reads. Raises ValueError where there is no profile file, or no
        shared file to fall back to."""
        facts = self.table_profile(target, settings)
        file = path_for(SCOPE_ENTRY, target, settings)
        if file is None or facts.get("kind") != "profile" or not facts.get("shared_file"):
            raise ValueError("There is no profile file to delete.")
        with _FILES:
            file.unlink()
        return file.name

    def _changes_between(self, leaving: Path, staying: Path,
                         settings: Mapping[str, Any]) -> list[str]:
        """The keys a table can set whose value differs between two files, each read as the
        program does: the file's own value, else the application's."""
        mine, theirs = read_file(leaving), read_file(staying)
        app = read_file(settings_file(settings))
        installed = _installed_plugins(str(settings.get("bin_path") or ""))
        rev = _rev(app, str(settings.get("bin_path") or ""))
        defaults = _defaults(rev, str(settings.get("bin_path") or ""))

        def said(held: vini.Ini, key: str) -> str | None:
            own = held.value(key)
            return own if own is not None else _given(app, key, defaults)

        return [key for key in sorted({*mine.settings, *theirs.settings})
                if _offered(key) and build.declares(key, rev, _present(key, installed))
                and SCOPE_ENTRY in self.scopes_for(key)
                and said(mine, key) != said(theirs, key)
                and not _alike(key, said(mine, key), said(theirs, key))]

    def from_game(self, target: str, settings: Mapping[str, Any]) -> dict[str, str]:
        """By key, what the game's own file sets that does not reach this table because
        the table has a file of its own: each value the table's file does not hold, that
        can be set for one table and would change what it uses."""
        own = path_for(SCOPE_ENTRY, target, settings)
        if own is None or not own.is_file():
            return {}
        return self._game_sets(own, settings)

    def follows_game(self, target: str, settings: Mapping[str, Any]) -> dict[str, str]:
        """By key, what the game's own file sets for a table that has no file of its own,
        so the program reads the game's: each value that can be set for one table and
        would change what it uses. Empty once the table has a file."""
        own = path_for(SCOPE_ENTRY, target, settings)
        if own is None or own.is_file():
            return {}
        return self._game_sets(own, settings)

    def _game_sets(self, own: Path, settings: Mapping[str, Any]) -> dict[str, str]:
        game = _game_layer(own, profile_of(settings))
        if game is None or _same(own, game):
            return {}
        mine, theirs = read_file(own), read_file(game)
        app = read_file(settings_file(settings))
        installed = _installed_plugins(str(settings.get("bin_path") or ""))
        rev = _rev(app, str(settings.get("bin_path") or ""))
        defaults = _defaults(rev, str(settings.get("bin_path") or ""))
        return {key: value for key in sorted(theirs.settings)
                if (value := theirs.value(key)) is not None and mine.value(key) is None
                and _offered(key) and build.declares(key, rev, _present(key, installed))
                and SCOPE_ENTRY in self.scopes_for(key)
                and not _alike(key, _given(app, key, defaults), value)}

    def held_for_table(self, target: str, settings: Mapping[str, Any]) -> dict[str, Any]:
        """What the one file VPX reads for this table sets: which scope that file is,
        which settings it changes for the table other than the camera, and whether it
        holds a camera."""
        winning = table_layer(target, profile_of(settings))
        held = read_file(winning)
        setting = [q for q in held.settings if held.value(q) is not None]
        keys = sorted(q for q in setting if _offered(q) and read_at_table(q)
                      and not q.startswith(POINT_OF_VIEW))
        return {
            "scope": _scope_of(winning, target, settings),
            "keys": keys,
            "point_of_view": any(q.startswith(POINT_OF_VIEW) for q in setting),
        }


def _curated(area: str, offered: set[str], installed: Mapping[str, plugins.Plugin] | None,
             rev: int | None) -> tuple[Heading, ...]:
    """An area's curated rows that this file has, under their headings."""
    if area == areas.PLUGINS:
        return areas.plugin_headings(offered, installed, rev)
    if area == areas.POINT_OF_VIEW:
        return areas.view_headings(offered)
    kept = (Heading(one.key, tuple(key for key in one.keys if key in offered),
                    one.enabled_by,
                    pairs=tuple(pair for pair in one.pairs if set(pair.keys) <= offered),
                    switched=areas.kept_switched(one.switched, offered))
            for one in areas.CURATED.get(area, ()))
    return tuple(one for one in kept if one.keys)


def _inherited(scope: str, values: Mapping[str, str],
               settings: Mapping[str, Any]) -> frozenset[str]:
    """The keys given the application's own value at a table's scope, contextual ones
    excepted."""
    if scope == SCOPE_LAUNCHER:
        return frozenset()
    app = read_file(settings_file(settings))
    return frozenset(key for key, value in values.items()
                     if str(value) != "" and not _contextual(key)
                     and _alike(key, _given(app, key, {}), str(value)))


def _contextual(key: str) -> bool:
    return key in CONTEXTUAL or areas.is_plugin_switch(key)


def _given(app: vini.Ini, key: str, defaults: Mapping[str, str]) -> str | None:
    """What the application gives a key: its own value, or the default its file states,
    its plugin registers or its build gives where it leaves the key blank. None where
    none is known."""
    held = app.value(key)
    if held is not None:
        return held
    one = app.settings.get(key) or vini.Setting(*vini.section_and_key(key), "")
    return _by_build(_registered(one), defaults).default or None


def _alike(key: str, one: str | None, two: str | None) -> bool:
    """Equal the way the program compares them: as numbers, except a text setting."""
    if one is None or two is None:
        return False
    if one == two or TYPES.get(key) == "string":
        return one == two
    if TYPES.get(key) == vini.KIND_NUMBER:
        return _single(one) is not None and _single(one) == _single(two)
    try:
        return float(one) == float(two)
    except ValueError:
        return False


def _without(scope: str, qualified: str, app: vini.Ini, table: vini.Ini,
             table_scope: str, after: vini.Ini, after_scope: str) -> tuple[str, str]:
    """What would answer if this scope stopped naming it.

    Clearing a value has to be able to say what it will follow, or somebody has to
    change it to find out what it was following. `after` is the file VPX reads for the
    table once clearing this removes the one it reads now, and `after_scope` its scope.
    """
    if scope != SCOPE_LAUNCHER and table_scope == scope:
        from_game = after.value(qualified)
        if from_game is not None:
            return from_game, after_scope
        from_app = app.value(qualified)
        return (from_app, SCOPE_LAUNCHER) if from_app is not None else ("", "")
    if scope == SCOPE_LAUNCHER:
        # Nothing is under the application layer but the program's own default, which
        # the field carries rather than the file.
        return "", ""
    # A scope that is not the one in force changes nothing by clearing.
    from_table = table.value(qualified)
    if from_table is not None:
        return from_table, table_scope
    from_app = app.value(qualified)
    return (from_app, SCOPE_LAUNCHER) if from_app is not None else ("", "")


def _beneath(target: str, winning: Path | None, profile: str) -> tuple[vini.Ini, str]:
    """The next file in VPX's order after the one it reads, with its scope: what VPX falls
    back to once the winning file stops naming a setting."""
    if not target or winning is None:
        return vini.Ini(), ""
    game_file = Path(str(target).strip())
    for path in _read_order(game_file, profile):
        if not _same(path, winning):
            mine = any(_same(path, own) for own in _table_files(game_file, profile))
            return read_file(path), SCOPE_ENTRY if mine else SCOPE_FOLDER
    return vini.Ini(), ""


def _same(one: Path | None, two: Path | None) -> bool:
    """Two paths naming one file. Compared resolved, because a game folder named after
    the table it holds makes `<table>.ini` and `<folder>.ini` the same file."""
    if one is None or two is None:
        return False
    try:
        return one.resolve() == two.resolve()
    except OSError:
        return str(one) == str(two)


def _scope_of(winning: Path | None, target: str,
              settings: Mapping[str, Any]) -> str:
    """Which scope the winning table-layer file belongs to. Entry where both spellings
    name it, because that is the one a write would create."""
    if winning is None:
        return ""
    if _same(winning, path_for(SCOPE_ENTRY, target, settings)):
        return SCOPE_ENTRY
    return SCOPE_FOLDER


# One word run together, which is a key spelled the way the program wrote it.
_KEY_AS_LABEL = re.compile(r"[A-Za-z0-9]*[a-z][A-Z][A-Za-z0-9]*")


def _without_set_word(key: str, label: str) -> str:
    """`label` less the word its set's name opens with, which the row says again beside it:
    "Filter" in "Filter (Anaglyph Red/Cyan)", not "Anaglyph Filter (Anaglyph Red/Cyan)"."""
    for pattern, lead, names in NUMBERED_SETS:
        found = pattern.match(key)
        if found and 0 < int(found[1]) <= len(names) and label.startswith(f"{lead} "):
            return label[len(lead) + 1:]
    return label


def _field(one: vini.Setting, settings: Mapping[str, Any] | None = None) -> Field:
    """One setting as the control grammar wants it. The key is qualified, because a key
    is only unique inside its section - `Width` is in eight of them."""
    followed = bool((settings or {}).get("pinmame_folder")) and one.qualified in PATH_KEYS
    return Field(
        key=one.qualified,
        # The file gives the key where it has no label. A plugin's declaration may have
        # one, and the catalog has the words for the rest.
        label="" if bindings.is_mapping(one.qualified) or one.qualified in NAMED_HERE
        else _without_set_word(one.qualified, one.label)
        if one.label != one.key and not _KEY_AS_LABEL.fullmatch(one.label)
        else LABELS.get(one.qualified, ""),
        type=vini.KIND_CHOICE if one.qualified in areas.CHOICES else _type_of(one),
        default=(bindings.default_of(one.qualified) if bindings.is_action(one.qualified)
                 else "" if one.qualified in FROM_THE_SCREEN | FROM_THE_TABLE
                 else _default_color(one.default) if _type_of(one) == vini.KIND_COLOR
                 else _shortest(one.default) if _type_of(one) == vini.KIND_NUMBER
                 else one.default),
        description="" if followed or areas.is_plugin_switch(one.qualified)
        else one.description,
        description_word="pinmame_follows" if followed else "",
        choices=tuple((value, value) for value in areas.CHOICES[one.qualified])
        if one.qualified in areas.CHOICES else one.choices,
        minimum=one.minimum,
        maximum=one.maximum,
        path="dir" if one.qualified in areas.FOLDERS
        else "file" if one.qualified in areas.IMAGES else "",
        suffixes=areas.IMAGE_SUFFIXES if one.qualified in areas.IMAGES else (),
        per_table=one.qualified in areas.PER_TABLE or (
            areas.is_curated(one.qualified) and not _all_tables_only(one.qualified)),
    )
