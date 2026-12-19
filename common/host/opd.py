"""Open Pinball Device: knowing one by its report descriptor, and reading its reports.

An Open Pinball Device is a plain HID interface a cabinet board such as a Pinscape Pico
offers in place of, or beside, a keyboard and a gamepad. Its top-level Application
Collection is Game Controls (usage page 0x05), Pinball Device (usage 0x02), and inside it
one opaque byte array, usage 0x05:0x00, whose usage string starts `OpenPinballDeviceStruct/`.
That string names the version; hidapi cannot read it on Linux or a Mac, so, as in Visual
Pinball, a descriptor of that shape is taken as one, version 1.0.

The array holds, little-endian and packed: a uint64 timestamp in microseconds, uint32
generic buttons (bit 0 is button 1), uint32 pinball buttons (`input_registry.OPD_BUTTONS`,
by bit), then six int16s - nudge acceleration x and y, nudge velocity x and y, plunger
position and plunger speed. A report holding fewer bytes holds fewer fields, and the rest
read as zero; one holding more has fields a later version added, which are not read.

Nothing here opens a device: that is `opd_reader`.
"""

from __future__ import annotations

import struct
from collections.abc import Iterator
from dataclasses import dataclass

from common.config import input_registry

GAME_CONTROLS = 0x05
PINBALL_DEVICE = 0x02
OPD_USAGE = 0x00
SIGNATURE = "OpenPinballDeviceStruct/"
ASSUMED_VERSION = "1.0"

_APPLICATION = 0x01

# The fields in the order they are laid out, each with its struct format.
_FIELDS = (("timestamp", "Q"), ("generic", "I"), ("pinball", "I"),
           ("ax_nudge", "h"), ("ay_nudge", "h"), ("vx_nudge", "h"), ("vy_nudge", "h"),
           ("plunger_pos", "h"), ("plunger_speed", "h"))


@dataclass(frozen=True)
class Layout:
    """Where an Open Pinball Device's struct is in its input reports: the report id that
    carries it (0 where the device numbers no reports), and its byte offset after that id."""

    report_id: int = 0
    offset: int = 0
    numbered: bool = True


@dataclass(frozen=True)
class Report:
    """One input report, the fields it did not hold as zero."""

    timestamp: int = 0
    generic: int = 0
    pinball: int = 0
    ax_nudge: int = 0
    ay_nudge: int = 0
    vx_nudge: int = 0
    vy_nudge: int = 0
    plunger_pos: int = 0
    plunger_speed: int = 0


def _items(descriptor: bytes) -> Iterator[tuple[int, int, int, int]]:
    """Each short item as (type, tag, value, size); a long item is stepped over."""
    at = 0
    while at < len(descriptor):
        prefix = descriptor[at]
        if prefix == 0xFE:
            if at + 1 >= len(descriptor):
                return
            at += 3 + descriptor[at + 1]
            continue
        size = (0, 1, 2, 4)[prefix & 0x03]
        data = descriptor[at + 1:at + 1 + size]
        if len(data) < size:
            return
        yield (prefix >> 2) & 0x03, prefix >> 4, int.from_bytes(data, "little"), size
        at += 1 + size


def layout(descriptor: bytes) -> Layout | None:
    """Where the struct is, for a report descriptor that is an Open Pinball Device's, or
    None for any other.

    The usage string is not looked at: a descriptor rarely comes with its strings. One
    with the struct's shape inside a top-level Pinball Device collection is taken.
    """
    page = 0
    report_id = 0
    report_size = 0
    report_count = 0
    numbered = False
    globals_stack: list[tuple[int, int, int, int]] = []
    usages: list[tuple[int, int]] = []
    collections: list[tuple[int, int, int]] = []
    bits_in: dict[int, int] = {}
    found: tuple[int, int] | None = None

    for kind, tag, value, size in _items(bytes(descriptor)):
        if kind == 1:  # global
            if tag == 0x0:
                page = value
            elif tag == 0x7:
                report_size = value
            elif tag == 0x8:
                report_id = value
                numbered = True
            elif tag == 0x9:
                report_count = value
            elif tag == 0xA:
                globals_stack.append((page, report_id, report_size, report_count))
            elif tag == 0xB and globals_stack:
                page, report_id, report_size, report_count = globals_stack.pop()
        elif kind == 2:  # local
            if tag == 0x0:
                usages.append((value >> 16, value & 0xFFFF) if size == 4 else (page, value))
        elif kind == 0:  # main
            if tag == 0xA:
                usage = usages[0] if usages else (page, 0)
                collections.append((usage[0], usage[1], value))
            elif tag == 0xC:
                if collections:
                    collections.pop()
            elif tag == 0x8:  # input
                bits = report_size * report_count
                start = bits_in.get(report_id, 0)
                bits_in[report_id] = start + bits
                top = collections[0] if collections else None
                if (found is None and top == (GAME_CONTROLS, PINBALL_DEVICE, _APPLICATION)
                        and usages[:1] == [(GAME_CONTROLS, OPD_USAGE)]
                        and report_size == 8 and start % 8 == 0):
                    found = (report_id, start // 8)
            usages = []
    if found is None:
        return None
    return Layout(found[0], found[1], numbered)


_FIRST_REPORT = Layout(1, 0)


def is_opd(descriptor: bytes) -> bool:
    return layout(descriptor) is not None


def parse(data: bytes, where: Layout | None = None) -> Report | None:
    """The report in `data` as a device hands it over, its report id first where it numbers
    them. None for a report that is not the struct's. With no layout, report id 1."""
    where = where or _FIRST_REPORT
    data = bytes(data)
    if where.numbered:
        if not data or data[0] != where.report_id:
            return None
        data = data[1:]
    body = data[where.offset:]
    values: dict[str, int] = {}
    at = 0
    for name, code in _FIELDS:
        size = struct.calcsize("<" + code)
        if at + size > len(body):
            break
        values[name] = struct.unpack_from("<" + code, body, at)[0]
        at += size
    return Report(**values)


def edges(before: Report, now: Report) -> list[tuple[str, bool]]:
    """Each button that went down or came up between two reports, as its selector and
    whether it is down now. Pinball buttons first, then generic, each by bit."""
    out: list[tuple[str, bool]] = []
    for field, was, held in ((input_registry.OPD_PINBALL, before.pinball, now.pinball),
                             (input_registry.OPD_GENERIC_FIELD, before.generic, now.generic)):
        changed = was ^ held
        bit = 0
        while changed >> bit:
            if changed >> bit & 1:
                selector = input_registry.opd_selector(field, bit)
                if selector:
                    out.append((selector, bool(held >> bit & 1)))
            bit += 1
    return out


def held(report: Report) -> list[str]:
    """Every button down in a report, as selectors."""
    return [selector for selector, _down in edges(Report(), report)]
