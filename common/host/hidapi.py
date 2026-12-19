"""The hidapi library the DOF bundle carries, through ctypes.

libdof talks to its boards through hidapi, so every build already ships a copy of it:
`libhidapi-hidraw.so` on Linux, `libhidapi.dylib` on a Mac and `hidapi64.dll` on Windows.
VPinFE loads that copy for the HID devices it reads itself, so the same few calls work on
all three systems with no package of its own. It is looked for where DOF is
(`third_party/dof`, or the folder `VPINFE_DOF_DIR` names).

`hid_exit` is never called: the library is the process's for as long as it runs. On a Mac
hidapi opens a device exclusively unless told otherwise, which would keep Visual Pinball off
a board VPinFE has open, so it is told otherwise.
"""

from __future__ import annotations

import ctypes
import errno
import logging
import os
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

from common.host.third_party import find_named_path, third_party_base_candidates

logger = logging.getLogger("vpinfe.common.host.hidapi")

# The most a HID report descriptor can hold (HID_API_MAX_REPORT_DESCRIPTOR_SIZE).
DESCRIPTOR_BYTES = 4096


def library_names(platform: str | None = None) -> tuple[str, ...]:
    """The names the bundle gives hidapi on this system, the one to prefer first."""
    platform = platform or sys.platform
    if platform.startswith("win"):
        return ("hidapi64.dll", "hidapi.dll")
    if platform == "darwin":
        return ("libhidapi.0.dylib", "libhidapi.dylib")
    return ("libhidapi-hidraw.so.0", "libhidapi-hidraw.so")


def find_library() -> Path | None:
    """Where the bundle's hidapi is, or None when there is no bundle."""
    names = library_names()
    for base in third_party_base_candidates("VPINFE_DOF_DIR", "dof"):
        found = find_named_path(base, names)
        if found is not None:
            return found
    return None


@dataclass(frozen=True)
class Info:
    """One entry of hidapi's list: a device, or on Windows one top-level collection of it."""

    path: bytes
    vendor: int = 0
    product: int = 0
    name: str = ""
    usage_page: int = 0
    usage: int = 0


class _DeviceInfo(ctypes.Structure):
    pass


_DeviceInfo._fields_ = [
    ("path", ctypes.c_char_p),
    ("vendor_id", ctypes.c_ushort),
    ("product_id", ctypes.c_ushort),
    ("serial_number", ctypes.c_wchar_p),
    ("release_number", ctypes.c_ushort),
    ("manufacturer_string", ctypes.c_wchar_p),
    ("product_string", ctypes.c_wchar_p),
    ("usage_page", ctypes.c_ushort),
    ("usage", ctypes.c_ushort),
    ("interface_number", ctypes.c_int),
    ("next", ctypes.POINTER(_DeviceInfo)),
]


class Device:
    """One open device. Not shared between threads: the thread that reads it closes it."""

    def __init__(self, lib: Library, handle: int) -> None:
        self._lib = lib
        self._handle: int | None = handle

    def descriptor(self) -> bytes:
        """The device's report descriptor; empty when hidapi cannot give it."""
        if self._handle is None:
            return b""
        buf = (ctypes.c_ubyte * DESCRIPTOR_BYTES)()
        got = self._lib.dll.hid_get_report_descriptor(self._handle, buf, DESCRIPTOR_BYTES)
        return bytes(buf[:got]) if got > 0 else b""

    def read(self, size: int, timeout_ms: int) -> bytes:
        """The next report, or empty when none came in `timeout_ms`. Raises OSError when
        the device is gone or broken."""
        if self._handle is None:
            raise OSError(errno.EBADF, os.strerror(errno.EBADF))
        buf = (ctypes.c_ubyte * size)()
        got = self._lib.dll.hid_read_timeout(self._handle, buf, size, timeout_ms)
        if got < 0:
            raise OSError(self._lib.error(self._handle))
        return bytes(buf[:got])

    def close(self) -> None:
        handle, self._handle = self._handle, None
        if handle is not None:
            self._lib.dll.hid_close(handle)


class Library:
    """hidapi, loaded and initialized."""

    def __init__(self, dll: ctypes.CDLL) -> None:
        self.dll = dll
        vp = ctypes.c_void_p
        dll.hid_init.restype = ctypes.c_int
        dll.hid_enumerate.argtypes = [ctypes.c_ushort, ctypes.c_ushort]
        dll.hid_enumerate.restype = ctypes.POINTER(_DeviceInfo)
        dll.hid_free_enumeration.argtypes = [ctypes.POINTER(_DeviceInfo)]
        dll.hid_free_enumeration.restype = None
        dll.hid_open_path.argtypes = [ctypes.c_char_p]
        dll.hid_open_path.restype = vp
        dll.hid_close.argtypes = [vp]
        dll.hid_close.restype = None
        dll.hid_read_timeout.argtypes = [vp, ctypes.POINTER(ctypes.c_ubyte), ctypes.c_size_t,
                                         ctypes.c_int]
        dll.hid_read_timeout.restype = ctypes.c_int
        dll.hid_get_report_descriptor.argtypes = [vp, ctypes.POINTER(ctypes.c_ubyte),
                                                  ctypes.c_size_t]
        dll.hid_get_report_descriptor.restype = ctypes.c_int
        dll.hid_error.argtypes = [vp]
        dll.hid_error.restype = ctypes.c_wchar_p
        status = dll.hid_init()
        if status != 0:
            raise OSError(status)
        exclusive = getattr(dll, "hid_darwin_set_open_exclusive", None)
        if exclusive is not None:
            exclusive.argtypes = [ctypes.c_int]
            exclusive.restype = None
            exclusive(0)

    def enumerate(self) -> list[Info]:
        """Every HID device here, not only game controllers."""
        first = self.dll.hid_enumerate(0, 0)
        found = []
        try:
            cur = first
            while cur:
                one = cur.contents
                if one.path:
                    found.append(Info(one.path, one.vendor_id, one.product_id,
                                      one.product_string or "", one.usage_page, one.usage))
                cur = one.next
        finally:
            if first:
                self.dll.hid_free_enumeration(first)
        return found

    def open(self, path: bytes) -> Device:
        handle = self.dll.hid_open_path(path)
        if not handle:
            raise OSError(self.error(None))
        return Device(self, handle)

    def error(self, handle: int | None) -> str:
        try:
            return self.dll.hid_error(handle) or ""
        except Exception:  # noqa: BLE001 - an older hidapi may not say
            return ""


_lock = threading.Lock()
_loaded: Library | None = None
_tried = False


def load() -> Library | None:
    """The bundle's hidapi, loaded once for the process. None when there is none, or it
    will not load; said once in the log."""
    global _loaded, _tried
    with _lock:
        if _tried:
            return _loaded
        _tried = True
        path = find_library()
        if path is None:
            logger.info("No hidapi in the DOF bundle (looked for %s), so HID devices VPinFE "
                        "reads itself are not read", ", ".join(library_names()))
            return None
        try:
            _loaded = Library(ctypes.CDLL(str(path)))
        except (OSError, AttributeError) as exc:
            logger.warning("Could not load hidapi from %s: %s", path, exc)
            return None
        logger.debug("hidapi loaded from %s", path)
        return _loaded


def reset_for_tests() -> None:
    global _loaded, _tried
    with _lock:
        _loaded, _tried = None, False
