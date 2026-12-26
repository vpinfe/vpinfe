"""One Visual Pinball install as a person reads it: which program, which version, which
settings, which plugins and whether each is on. Nothing here runs the program except the
`-v` ask `program.version` already makes on Linux."""

from __future__ import annotations

import plistlib
import struct
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from . import plugins, program
from .config import BUILD_KEY, VPXConfig, launcher_folder, own_files, read_file, settings_file

_HEADER_BYTES = 4096
_ON = frozenset({"1", "true", "on", "yes"})
_OFF = frozenset({"0", "false", "off", "no"})

_PE_MACHINES = {0x014C: "x86", 0x8664: "x64", 0xAA64: "arm64", 0x01C4: "arm"}
_ELF_MACHINES = {3: "x86", 62: "x64", 183: "arm64", 40: "arm"}
_MACHO_CPUS = {0x01000007: "x64", 0x0100000C: "arm64", 7: "x86", 12: "arm"}
_MACHO_THIN = {b"\xcf\xfa\xed\xfe": "<", b"\xce\xfa\xed\xfe": "<",
               b"\xfe\xed\xfa\xcf": ">", b"\xfe\xed\xfa\xce": ">"}
_MACHO_FAT = (b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf")


def describe(settings: Mapping[str, Any]) -> dict[str, Any]:
    """The install a Visual Pinball launcher's settings name.

    `plugins` is None where the program's plugins cannot be read, a list of `id`, `name` and
    `on` otherwise. `on` is None for a plugin whose Enable the settings leave out and the
    build does not decide.
    """
    bin_path = str(settings.get("bin_path") or "").strip()
    folder = launcher_folder(bin_path)
    found = settings_file(settings)
    app = read_file(found)
    held = VPXConfig().program(settings)
    return {
        "program": bin_path,
        "file_name": Path(bin_path).name if bin_path else "",
        "found": bool(bin_path) and Path(bin_path).expanduser().exists(),
        "version": program.version(bin_path),
        "build": (app.value(BUILD_KEY) or "").strip(),
        "architecture": architecture(bin_path),
        "settings_folder": str(folder) if folder else "",
        "settings_file": str(found) if found and found.is_file() else "",
        "settings_files": [str(one) for one in own_files(bin_path)],
        "plugins_folder": _plugins_folder(bin_path),
        "plugins": None if held.plugins is None
        else _plugin_rows(bin_path, folder, held.plugins, app.value, held.defaults),
    }


def _plugins_folder(bin_path: str) -> str:
    where = plugins.folder(bin_path)
    return str(where) if where is not None else ""


def _plugin_rows(bin_path: str, folder: Any, ids: frozenset[str],
                 value: Any, defaults: Mapping[str, str]) -> list[dict[str, Any]]:
    named = plugins.installed(bin_path, folder) or {}
    rows = []
    for one in sorted(ids):
        key = f"Plugin.{one}.Enable"
        said = str(value(key) or "").strip().lower() or defaults.get(key, "")
        rows.append({"id": one, "name": named[one].name if one in named else "",
                     "on": True if said in _ON else False if said in _OFF else None})
    return rows


def enable_key(plugin_id: str) -> str:
    return f"Plugin.{plugin_id}.Enable"


def has_plugin(settings: Mapping[str, Any], plugin_id: str) -> bool:
    """Whether the program the settings name loads a plugin with this id."""
    held = VPXConfig().program(settings).plugins
    return held is not None and plugin_id in held


def architecture(bin_path: str) -> str:
    """What the program's file is built for - `x64`, `x86`, `arm64`, `arm` or `universal` -
    read from its header, or "" where the file is not one of those."""
    found = _executable(bin_path)
    if found is None:
        return ""
    try:
        with found.open("rb") as handle:
            head = handle.read(_HEADER_BYTES)
    except OSError:
        return ""
    return _machine_of(head)


def _executable(bin_path: str) -> Path | None:
    """The file whose header names the build: the program itself, or the one a macOS bundle
    names as its executable."""
    named = str(bin_path or "").strip()
    if not named:
        return None
    path = Path(named).expanduser()
    bundle = next((one for one in (path, *path.parents) if one.suffix.lower() == ".app"), None)
    if bundle is not None:
        try:
            with (bundle / "Contents" / "Info.plist").open("rb") as handle:
                info = plistlib.load(handle)
        except (OSError, ValueError, plistlib.InvalidFileException):
            return None
        said = str(info.get("CFBundleExecutable") or "") if isinstance(info, dict) else ""
        path = bundle / "Contents" / "MacOS" / said if said else path
    return path if path.is_file() else None


def _machine_of(head: bytes) -> str:
    if head[:2] == b"MZ" and len(head) >= 0x40:
        (at,) = struct.unpack_from("<I", head, 0x3C)
        if head[at:at + 4] == b"PE\0\0" and len(head) >= at + 6:
            return _PE_MACHINES.get(struct.unpack_from("<H", head, at + 4)[0], "")
        return ""
    if head[:4] == b"\x7fELF" and len(head) >= 20:
        order = "<" if head[5] == 1 else ">"
        return _ELF_MACHINES.get(struct.unpack_from(f"{order}H", head, 18)[0], "")
    if head[:4] in _MACHO_THIN and len(head) >= 8:
        return _MACHO_CPUS.get(struct.unpack_from(f"{_MACHO_THIN[head[:4]]}I", head, 4)[0], "")
    if head[:4] in _MACHO_FAT and len(head) >= 12:
        slices, first = struct.unpack_from(">II", head, 4)
        return "universal" if slices > 1 else _MACHO_CPUS.get(first, "")
    return ""
