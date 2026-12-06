"""Reads USB pads on a Mac, numbering their buttons and axes the way Chrome does.

WebKit's page sees only the pads Apple's GameController framework knows, so a generic joystick
or an encoder board is invisible to it. This reads them straight from IOHIDManager (ctypes, no
package) and names each press as Chrome does, so a pad is the same pad under either engine
(device/gamepad/gamepad_device_mac.mm). A pad Apple's framework or Chrome's standard layout
covers is left to them, and listed in `LEFT_TO_THE_SYSTEM`.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

DESKTOP_PAGE = 0x01
BUTTON_PAGE = 0x09
JOYSTICK, GAME, MULTI_AXIS = 0x04, 0x05, 0x08
AXIS_FIRST_USAGE = 0x30
AXES_CAP = 16
BUTTONS_CAP = 64

ELEMENT_MISC, ELEMENT_BUTTON = 1, 2
K_UTF8 = 0x08000100
K_INT32 = 3

# Vendors whose pads Apple's GameController already hands to the page under its own standard
# layout: Microsoft, Sony, Nintendo.
LEFT_TO_THE_SYSTEM = frozenset({0x045E, 0x054C, 0x057E})


@dataclass
class Pad:
    name: str
    vendor: int
    product: int
    button_count: int = 0
    buttons: dict[int, bool] = field(default_factory=dict)
    axes: dict[int, float] = field(default_factory=dict)
    ranges: dict[int, tuple[int, int]] = field(default_factory=dict)

    def snapshot(self) -> dict[str, Any]:
        length = max([0, *(i + 1 for i in self.axes), *(i + 1 for i in self.ranges)])
        return {
            "id": f"{self.name} (Vendor: {self.vendor:04x} Product: {self.product:04x})",
            "buttons": [bool(self.buttons.get(i)) for i in range(self.button_count)],
            "axes": [round(self.axes.get(i, 0.0), 4) for i in range(length)],
        }


def normalize(value: int, low: int, high: int) -> float:
    """-1 to 1 across the axis's logical range, as Chrome does it."""
    if low == -1 and high == 0:
        low, high = 0, -1
    if high == low:
        return 0.0
    return 2.0 * (value - low) / float(high - low) - 1.0


class HidPads:
    """Calls `changed` on the run loop of the thread that `start` ran on, with every pad."""

    def __init__(self, changed: Callable[[list[dict[str, Any]]], None]) -> None:
        self.changed = changed
        self.pads: dict[int, Pad] = {}
        self.order: list[int] = []
        self._manager = 0
        self._keep: list[Any] = []
        self._load()

    def _load(self) -> None:
        cf = ctypes.CDLL(ctypes.util.find_library("CoreFoundation"))
        io = ctypes.CDLL(ctypes.util.find_library("IOKit"))
        vp = ctypes.c_void_p
        cf.CFRunLoopGetCurrent.restype = vp
        cf.CFNumberCreate.restype = vp
        cf.CFNumberCreate.argtypes = [vp, ctypes.c_int, vp]
        cf.CFStringCreateWithCString.restype = vp
        cf.CFStringCreateWithCString.argtypes = [vp, ctypes.c_char_p, ctypes.c_uint32]
        cf.CFDictionaryCreateMutable.restype = vp
        cf.CFDictionaryCreateMutable.argtypes = [vp, ctypes.c_long, vp, vp]
        cf.CFDictionarySetValue.argtypes = [vp, vp, vp]
        cf.CFArrayCreate.restype = vp
        cf.CFArrayCreate.argtypes = [vp, ctypes.POINTER(vp), ctypes.c_long, vp]
        cf.CFArrayGetCount.restype = ctypes.c_long
        cf.CFArrayGetCount.argtypes = [vp]
        cf.CFArrayGetValueAtIndex.restype = vp
        cf.CFArrayGetValueAtIndex.argtypes = [vp, ctypes.c_long]
        cf.CFNumberGetValue.argtypes = [vp, ctypes.c_int, vp]
        cf.CFStringGetCString.argtypes = [vp, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
        cf.CFRelease.argtypes = [vp]
        cf.CFRunLoopRunInMode.restype = ctypes.c_int32
        cf.CFRunLoopRunInMode.argtypes = [vp, ctypes.c_double, ctypes.c_bool]
        for name in ("IOHIDManagerCreate", "IOHIDValueGetElement", "IOHIDElementGetParent",
                     "IOHIDElementGetDevice", "IOHIDDeviceGetProperty",
                     "IOHIDDeviceCopyMatchingElements"):
            getattr(io, name).restype = vp
        io.IOHIDManagerCreate.argtypes = [vp, ctypes.c_uint32]
        io.IOHIDManagerSetDeviceMatchingMultiple.argtypes = [vp, vp]
        io.IOHIDManagerRegisterInputValueCallback.argtypes = [vp, vp, vp]
        io.IOHIDManagerRegisterDeviceMatchingCallback.argtypes = [vp, vp, vp]
        io.IOHIDManagerRegisterDeviceRemovalCallback.argtypes = [vp, vp, vp]
        io.IOHIDManagerScheduleWithRunLoop.argtypes = [vp, vp, vp]
        io.IOHIDManagerOpen.argtypes = [vp, ctypes.c_uint32]
        io.IOHIDManagerClose.argtypes = [vp, ctypes.c_uint32]
        io.IOHIDManagerUnscheduleFromRunLoop.argtypes = [vp, vp, vp]
        io.IOHIDDeviceGetProperty.argtypes = [vp, vp]
        io.IOHIDDeviceCopyMatchingElements.argtypes = [vp, vp, ctypes.c_uint32]
        io.IOHIDValueGetElement.argtypes = [vp]
        io.IOHIDValueGetIntegerValue.restype = ctypes.c_long
        io.IOHIDValueGetIntegerValue.argtypes = [vp]
        for name in ("IOHIDElementGetUsagePage", "IOHIDElementGetUsage", "IOHIDElementGetType"):
            getattr(io, name).restype = ctypes.c_uint32
            getattr(io, name).argtypes = [vp]
        for name in ("IOHIDElementGetLogicalMin", "IOHIDElementGetLogicalMax"):
            getattr(io, name).restype = ctypes.c_long
            getattr(io, name).argtypes = [vp]
        io.IOHIDElementGetParent.argtypes = [vp]
        io.IOHIDElementGetDevice.argtypes = [vp]
        self.cf, self.io = cf, io

    def _string(self, text: str) -> int:
        return self.cf.CFStringCreateWithCString(None, text.encode(), K_UTF8)

    def _number(self, value: int) -> int:
        n = ctypes.c_int32(value)
        return self.cf.CFNumberCreate(None, K_INT32, ctypes.byref(n))

    def _int_property(self, device: int, key: str) -> int:
        ref = self.io.IOHIDDeviceGetProperty(device, self._string(key))
        if not ref:
            return 0
        out = ctypes.c_int32()
        self.cf.CFNumberGetValue(ref, K_INT32, ctypes.byref(out))
        return out.value

    def _text_property(self, device: int, key: str) -> str:
        ref = self.io.IOHIDDeviceGetProperty(device, self._string(key))
        if not ref:
            return ""
        buffer = ctypes.create_string_buffer(256)
        if not self.cf.CFStringGetCString(ref, buffer, 256, K_UTF8):
            return ""
        return buffer.value.decode("utf-8", "replace")

    def _in_pad_collection(self, element: int) -> bool:
        while element:
            element = self.io.IOHIDElementGetParent(element)
            if (element and self.io.IOHIDElementGetUsagePage(element) == DESKTOP_PAGE
                    and self.io.IOHIDElementGetUsage(element) in (JOYSTICK, GAME, MULTI_AXIS)):
                return True
        return False

    def _on_attach(self, _context: Any, _result: int, _sender: Any, device: int) -> None:
        vendor = self._int_property(device, "VendorID")
        product = self._int_property(device, "ProductID")
        if vendor in LEFT_TO_THE_SYSTEM or device in self.pads:
            return
        pad = Pad(self._text_property(device, "Product") or "Gamepad", vendor, product)
        elements = self.io.IOHIDDeviceCopyMatchingElements(device, None, 0)
        if elements:
            for i in range(self.cf.CFArrayGetCount(elements)):
                element = self.cf.CFArrayGetValueAtIndex(elements, i)
                if not self._in_pad_collection(element):
                    continue
                self._count(pad, element)
            self.cf.CFRelease(elements)
        self.pads[device] = pad
        self.order.append(device)
        logger.info("pad %d: %s", len(self.order) - 1, pad.snapshot()["id"])
        self._report()

    def _count(self, pad: Pad, element: int) -> None:
        page = self.io.IOHIDElementGetUsagePage(element)
        usage = self.io.IOHIDElementGetUsage(element)
        kind = self.io.IOHIDElementGetType(element)
        if kind == ELEMENT_BUTTON and page == BUTTON_PAGE and 0 < usage <= BUTTONS_CAP:
            pad.button_count = max(pad.button_count, usage)
        elif kind == ELEMENT_MISC and AXIS_FIRST_USAGE <= usage < AXIS_FIRST_USAGE + AXES_CAP:
            index = usage - AXIS_FIRST_USAGE
            pad.ranges.setdefault(index, (self.io.IOHIDElementGetLogicalMin(element),
                                          self.io.IOHIDElementGetLogicalMax(element)))

    def _on_detach(self, _context: Any, _result: int, _sender: Any, device: int) -> None:
        if self.pads.pop(device, None) is not None:
            self.order.remove(device)
            self._report()

    def _on_value(self, _context: Any, _result: int, _sender: Any, value: int) -> None:
        element = self.io.IOHIDValueGetElement(value)
        pad = self.pads.get(self.io.IOHIDElementGetDevice(element))
        if pad is None or not self._in_pad_collection(element):
            return
        page = self.io.IOHIDElementGetUsagePage(element)
        usage = self.io.IOHIDElementGetUsage(element)
        kind = self.io.IOHIDElementGetType(element)
        number = self.io.IOHIDValueGetIntegerValue(value)
        if kind == ELEMENT_BUTTON and page == BUTTON_PAGE and 0 < usage <= BUTTONS_CAP:
            pad.buttons[usage - 1] = bool(number)
        elif kind == ELEMENT_MISC and AXIS_FIRST_USAGE <= usage < AXIS_FIRST_USAGE + AXES_CAP:
            index = usage - AXIS_FIRST_USAGE
            low, high = pad.ranges.get(index, (0, 0))
            pad.axes[index] = normalize(number, low, high)
        else:
            return
        self._report()

    def _report(self) -> None:
        self.changed([self.pads[d].snapshot() for d in self.order])

    def start(self) -> bool:
        """Begin on the current thread's run loop; False when macOS refuses the manager."""
        cf, io = self.cf, self.io
        callback = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p,
                                    ctypes.c_void_p)
        self._keep = [callback(self._on_value), callback(self._on_attach),
                      callback(self._on_detach)]
        self._manager = io.IOHIDManagerCreate(None, 0)
        matches = []
        for usage in (JOYSTICK, GAME, MULTI_AXIS):
            match = cf.CFDictionaryCreateMutable(None, 0, None, None)
            cf.CFDictionarySetValue(match, self._string("DeviceUsagePage"),
                                    self._number(DESKTOP_PAGE))
            cf.CFDictionarySetValue(match, self._string("DeviceUsage"), self._number(usage))
            matches.append(match)
        array = (ctypes.c_void_p * len(matches))(*matches)
        io.IOHIDManagerSetDeviceMatchingMultiple(
            self._manager, cf.CFArrayCreate(None, array, len(matches), None))
        for register, hook in ((io.IOHIDManagerRegisterInputValueCallback, self._keep[0]),
                               (io.IOHIDManagerRegisterDeviceMatchingCallback, self._keep[1]),
                               (io.IOHIDManagerRegisterDeviceRemovalCallback, self._keep[2])):
            register(self._manager, ctypes.cast(hook, ctypes.c_void_p), None)
        mode = ctypes.c_void_p.in_dll(cf, "kCFRunLoopDefaultMode")
        io.IOHIDManagerScheduleWithRunLoop(self._manager, cf.CFRunLoopGetCurrent(), mode)
        status = io.IOHIDManagerOpen(self._manager, 0)
        if status:
            logger.warning("the pad reader could not open (status %#x)", status & 0xFFFFFFFF)
        return status == 0

    def run_loop(self, seconds: float) -> None:
        """Deliver what has arrived for up to `seconds`, on the thread `start` ran on."""
        mode = ctypes.c_void_p.in_dll(self.cf, "kCFRunLoopDefaultMode")
        self.cf.CFRunLoopRunInMode(mode, seconds, False)

    def stop(self) -> None:
        """Let the pads go. Run on the thread `start` ran on."""
        if not self._manager:
            return
        mode = ctypes.c_void_p.in_dll(self.cf, "kCFRunLoopDefaultMode")
        self.io.IOHIDManagerUnscheduleFromRunLoop(
            self._manager, self.cf.CFRunLoopGetCurrent(), mode)
        self.io.IOHIDManagerClose(self._manager, 0)
        self._manager = 0
