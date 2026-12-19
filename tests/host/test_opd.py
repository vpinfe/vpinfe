"""Protects: (d, e) a cabinet whose board is an Open Pinball Device only is heard.

Knowing one by its report descriptor, reading its reports, the hidapi the DOF bundle carries,
and the reader that hands its buttons on and lets the board go for a table. Nothing here opens
a real device."""

from __future__ import annotations

import ctypes
import os
import queue
import struct
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest import mock

from common.config import input_registry
from common.host import hidapi, opd, opd_reader, peripherals

# A Pinscape Pico's Open Pinball Device interface, as its firmware builds it
# (Firmware/OpenPinballDevice.cpp): Game Controls / Pinball Device, report id 5, a string
# label (index 71), usage 0, bytes 0-255, 28 of them, Input(Array).
PINSCAPE = bytes.fromhex("05050902a1018505794709001500 25ff 7508 951c 8100 c0".replace(" ", ""))

# The same board's keyboard: Generic Desktop / Keyboard, report id 1.
KEYBOARD = bytes.fromhex(
    "05010906a101850105071900297f150025017501958081029501750881030507190029ff150026ff00"
    "7508950681 00c0".replace(" ", ""))

# A gamepad: Generic Desktop / Game Pad, 32 buttons and two axes, no report id.
GAMEPAD = bytes.fromhex(
    "05010905a1010509190129201500250175019520810205010930093116008026ff7f751095028102c0")

# A Pinball Device collection with no struct in it: plain buttons, as a board that is not an
# Open Pinball Device might lay one out.
PINBALL_BUTTONS = bytes.fromhex("05050902a101850205091901291015002501750195108102c0")


def report(*, generic: int = 0, pinball: int = 0, axes: tuple[int, ...] = (0,) * 6,
           report_id: int = 5) -> bytes:
    """A whole report, as a Pinscape Pico sends it: 29 bytes."""
    return bytes([report_id]) + struct.pack("<QII6h", 1234, generic, pinball, *axes)


def bit(name: str) -> int:
    return 1 << input_registry.OPD_BUTTONS.index(name)


class DescriptorTests(unittest.TestCase):
    def test_a_pinscape_pico_is_one(self) -> None:
        self.assertEqual(opd.layout(PINSCAPE), opd.Layout(5, 0, True))
        self.assertTrue(PINSCAPE.startswith(bytes.fromhex("05050902a101")))

    def test_one_beside_another_collection_on_the_same_interface_is_found(self) -> None:
        self.assertEqual(opd.layout(KEYBOARD + PINSCAPE), opd.Layout(5, 0, True))
        self.assertEqual(opd.layout(PINSCAPE + KEYBOARD), opd.Layout(5, 0, True))

    def test_a_keyboard_and_a_gamepad_are_not(self) -> None:
        self.assertIsNone(opd.layout(KEYBOARD))
        self.assertIsNone(opd.layout(GAMEPAD))
        self.assertFalse(opd.is_opd(GAMEPAD))

    def test_a_pinball_device_without_the_struct_is_not(self) -> None:
        self.assertIsNone(opd.layout(PINBALL_BUTTONS))

    def test_nothing_and_a_cut_short_descriptor_are_not(self) -> None:
        self.assertIsNone(opd.layout(b""))
        self.assertIsNone(opd.layout(PINSCAPE[:9]))

    def test_one_with_no_report_ids_has_the_struct_from_the_first_byte(self) -> None:
        unnumbered = PINSCAPE.replace(bytes.fromhex("8505"), b"")
        self.assertEqual(opd.layout(unnumbered), opd.Layout(0, 0, False))

    def test_a_field_ahead_of_the_struct_in_its_report_moves_it_along(self) -> None:
        # One byte of padding in report 5 before the struct.
        padded = PINSCAPE.replace(bytes.fromhex("7947"), bytes.fromhex("750895018101 7947"
                                                                         .replace(" ", "")))
        self.assertEqual(opd.layout(padded), opd.Layout(5, 1, True))


class ReportTests(unittest.TestCase):
    def test_a_whole_report_reads_every_field(self) -> None:
        read = opd.parse(report(generic=0b101, pinball=bit("left_flipper"),
                                axes=(1, -2, 3, -4, 5, -6)), opd.Layout(5))

        self.assertEqual(read, opd.Report(1234, 0b101, bit("left_flipper"), 1, -2, 3, -4, 5, -6))

    def test_a_short_report_reads_what_it_holds_and_the_rest_is_zero(self) -> None:
        whole = report(generic=7, pinball=bit("start"), axes=(9, 9, 9, 9, 9, 9))
        # The report id, the timestamp and the generic buttons: 13 bytes.
        read = opd.parse(whole[:13], opd.Layout(5))

        self.assertEqual(read, opd.Report(timestamp=1234, generic=7))
        # Half a field is no field.
        half = opd.parse(whole[:15], opd.Layout(5))
        assert half is not None
        self.assertEqual(half.pinball, 0)

    def test_a_longer_report_reads_the_fields_it_knows(self) -> None:
        read = opd.parse(report(pinball=bit("exit")) + b"\x01\x02\x03\x04", opd.Layout(5))

        assert read is not None
        self.assertEqual(read.pinball, bit("exit"))

    def test_another_report_on_the_interface_is_not_one(self) -> None:
        self.assertIsNone(opd.parse(report(report_id=1), opd.Layout(5)))
        self.assertIsNone(opd.parse(b"", opd.Layout(5)))

    def test_a_device_with_no_report_ids_is_read_from_the_first_byte(self) -> None:
        read = opd.parse(report(pinball=bit("fire"))[1:], opd.Layout(0, 0, False))

        assert read is not None
        self.assertEqual(read.pinball, bit("fire"))

    def test_the_buttons_seen_on_a_real_board_have_their_names(self) -> None:
        # A raw dump from a Pinscape Pico: Start, Launch, both flippers and the left
        # MagnaSave on bits 0, 7, 9, 10 and 13.
        named = {0: "opd:start", 7: "opd:launch", 9: "opd:left_flipper",
                 10: "opd:right_flipper", 13: "opd:left_magna"}
        for number, selector in named.items():
            self.assertEqual(opd.held(opd.Report(pinball=1 << number)), [selector])


class EdgeTests(unittest.TestCase):
    def test_a_button_going_down_and_coming_up_is_two_edges(self) -> None:
        up = opd.Report()
        down = opd.Report(pinball=bit("left_flipper"))

        self.assertEqual(opd.edges(up, down), [("opd:left_flipper", True)])
        self.assertEqual(opd.edges(down, down), [])
        self.assertEqual(opd.edges(down, up), [("opd:left_flipper", False)])

    def test_both_fields_in_one_report_pinball_first(self) -> None:
        before = opd.Report(generic=0b10, pinball=bit("start"))
        now = opd.Report(generic=0b01 | 1 << 31, pinball=bit("exit"))

        self.assertEqual(opd.edges(before, now), [
            ("opd:start", False), ("opd:exit", True),
            ("opd:button:1", True), ("opd:button:2", False), ("opd:button:32", True)])

    def test_a_pinball_bit_with_no_meaning_is_left_out(self) -> None:
        self.assertEqual(opd.edges(opd.Report(), opd.Report(pinball=1 << 30)), [])

    def test_nudge_and_plunger_are_not_buttons(self) -> None:
        self.assertEqual(opd.edges(opd.Report(), opd.Report(ax_nudge=500, plunger_pos=9)), [])


class FindingTests(unittest.TestCase):
    def test_the_bundle_names_hidapi_its_own_way_on_each_system(self) -> None:
        self.assertEqual(hidapi.library_names("linux")[0], "libhidapi-hidraw.so.0")
        self.assertEqual(hidapi.library_names("darwin")[0], "libhidapi.0.dylib")
        self.assertEqual(hidapi.library_names("win32")[0], "hidapi64.dll")

    def test_it_is_found_where_dof_is(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp) / "dof-python-x" / hidapi.library_names()[0]
            lib.parent.mkdir()
            lib.write_bytes(b"")
            with mock.patch.dict(os.environ, {"VPINFE_DOF_DIR": tmp}):
                self.assertEqual(hidapi.find_library(), lib)
                self.assertTrue(opd_reader.supported())

    def test_no_bundle_is_nothing_to_read_with(self) -> None:
        with mock.patch.object(hidapi, "find_library", return_value=None):
            self.assertFalse(opd_reader.supported())

    def test_a_pinball_device_is_known_by_its_collection(self) -> None:
        self.assertTrue(opd_reader.is_pinball_device(hidapi.Info(b"p", usage_page=5, usage=2)))
        self.assertFalse(opd_reader.is_pinball_device(hidapi.Info(b"p", usage_page=1, usage=5)))


class LibraryTests(unittest.TestCase):
    """The ctypes binding, against a stand-in for the library's functions."""

    def _dll(self, infos: list[hidapi._DeviceInfo]) -> SimpleNamespace:
        calls: list[tuple] = []
        chain = None
        for one in reversed(infos):
            one.next = chain
            chain = ctypes.pointer(one)

        def fn(name, result):
            def call(*args):
                calls.append((name, *args))
                return result(*args) if callable(result) else result
            return call

        dll = SimpleNamespace(
            calls=calls,
            hid_init=fn("init", 0),
            hid_enumerate=fn("enumerate", chain or ctypes.POINTER(hidapi._DeviceInfo)()),
            hid_free_enumeration=fn("free", None),
            hid_open_path=fn("open", None),
            hid_close=fn("close", None),
            hid_read_timeout=fn("read", 0),
            hid_get_report_descriptor=fn("descriptor", 0),
            hid_error=fn("error", "Permission denied"),
            hid_darwin_set_open_exclusive=fn("exclusive", None),
        )
        return dll

    def test_every_device_is_listed_and_the_list_is_freed(self) -> None:
        pico = hidapi._DeviceInfo(path=b"/dev/hidraw0", vendor_id=0x1209, product_id=0xEAEB,
                                  product_string="PinscapePico", usage_page=5, usage=2)
        keys = hidapi._DeviceInfo(path=b"/dev/hidraw1", usage_page=1, usage=6)
        dll = self._dll([pico, keys])

        found = hidapi.Library(cast(ctypes.CDLL, dll)).enumerate()

        self.assertEqual(found, [
            hidapi.Info(b"/dev/hidraw0", 0x1209, 0xEAEB, "PinscapePico", 5, 2),
            hidapi.Info(b"/dev/hidraw1", 0, 0, "", 1, 6)])
        self.assertIn("free", [call[0] for call in dll.calls])

    def test_a_mac_opens_devices_shared_so_visual_pinball_can_too(self) -> None:
        dll = self._dll([])
        hidapi.Library(cast(ctypes.CDLL, dll))
        self.assertIn(("exclusive", 0), dll.calls)

    def test_a_device_that_will_not_open_says_why(self) -> None:
        with self.assertRaisesRegex(OSError, "Permission denied"):
            hidapi.Library(cast(ctypes.CDLL, self._dll([]))).open(b"/dev/hidraw0")


PICO = hidapi.Info(b"/dev/hidraw7", 0x1209, 0xEAEB, "PinscapePico", 5, 2)


class _Device:
    """A board: hands over what was sent, one report per read, and is gone once unplugged."""

    def __init__(self, descriptor: bytes = PINSCAPE) -> None:
        self._descriptor = descriptor
        self.reports: queue.Queue[bytes | None] = queue.Queue()
        self.closed = False

    def descriptor(self) -> bytes:
        return self._descriptor

    def send(self, *data: bytes) -> None:
        for one in data:
            self.reports.put(one)

    def unplug(self) -> None:
        self.reports.put(None)

    def read(self, size: int, timeout_ms: int) -> bytes:
        try:
            data = self.reports.get(timeout=timeout_ms / 1000)
        except queue.Empty:
            return b""
        if data is None:
            raise OSError("gone")
        return data[:size]

    def close(self) -> None:
        self.closed = True


class _Lib:
    def __init__(self) -> None:
        self.infos: list[hidapi.Info] = []
        self.devices: dict[bytes, _Device] = {}
        self.opened: list[bytes] = []
        self.refuse = ""

    def enumerate(self) -> list[hidapi.Info]:
        return list(self.infos)

    def open(self, path: bytes) -> _Device:
        self.opened.append(path)
        if self.refuse:
            raise OSError(self.refuse)
        return self.devices.setdefault(path, _Device())


class ReaderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.heard: list[tuple[str, bool]] = []
        # Stands in for hidapi.Library.
        self.lib: Any = cast(Any, _Lib())
        self.lib.infos = [PICO]
        self.reader = opd_reader.Reader(lambda selector, down: self.heard.append((selector, down)),
                                        hid=lambda: self.lib)
        self.reader._lib = self.lib

    def _read(self, *data: bytes) -> _Device:
        """Open the board, read what it sends, then unplug it."""
        one = self.reader.open(self.lib, PICO)
        assert one is not None
        board = self.lib.devices[PICO.path]
        board.send(report(), *data)
        board.unplug()
        with self.assertLogs("vpinfe.common.host.opd_reader", "INFO"):
            self.reader.follow(one)
        return board

    def test_each_button_is_handed_on_as_it_goes_down_and_comes_up(self) -> None:
        self._read(report(pinball=bit("left_flipper")), report(pinball=bit("left_flipper")),
                   report(pinball=bit("left_flipper") | bit("right_flipper")), report())

        self.assertEqual(self.heard, [
            ("opd:left_flipper", True), ("opd:right_flipper", True),
            ("opd:left_flipper", False), ("opd:right_flipper", False)])

    def test_a_short_report_is_read_too(self) -> None:
        self._read(report(pinball=bit("start"))[:17], report())
        self.assertEqual(self.heard, [("opd:start", True), ("opd:start", False)])

    def test_a_button_down_when_the_board_is_opened_is_not_a_press(self) -> None:
        one = self.reader.open(self.lib, PICO)
        assert one is not None
        board = self.lib.devices[PICO.path]
        board.send(report(pinball=bit("exit")), report(pinball=bit("exit")), report(),
                   report(pinball=bit("exit")), report())
        board.unplug()
        with self.assertLogs("vpinfe.common.host.opd_reader", "INFO"):
            self.reader.follow(one)

        self.assertEqual(self.heard, [("opd:exit", True), ("opd:exit", False)])

    def test_a_board_that_goes_away_lets_go_of_what_it_held_and_is_closed(self) -> None:
        one = self.reader.open(self.lib, PICO)
        assert one is not None
        board = self.lib.devices[PICO.path]
        board.send(report(), report(pinball=bit("exit"), generic=1))
        board.unplug()
        with self.assertLogs("vpinfe.common.host.opd_reader", "INFO") as logs:
            self.reader.follow(one)

        self.assertEqual(self.heard, [("opd:exit", True), ("opd:button:1", True),
                                      ("opd:exit", False), ("opd:button:1", False)])
        self.assertIn("went away", "\n".join(logs.output))
        self.assertTrue(board.closed)

    def test_only_a_pinball_device_with_the_struct_is_kept(self) -> None:
        other = hidapi.Info(b"/dev/hidraw8", usage_page=5, usage=2)
        keys = hidapi.Info(b"/dev/hidraw9", usage_page=1, usage=6)
        self.lib.infos = [keys, other]
        self.lib.devices[other.path] = _Device(PINBALL_BUTTONS)

        self.reader.scan()
        self.reader.scan()

        self.assertEqual(self.lib.opened, [other.path])
        self.assertTrue(self.lib.devices[other.path].closed)

    def test_a_board_listed_once_per_collection_is_opened_once(self) -> None:
        self.lib.infos = [PICO, PICO]
        self.reader.scan()
        self.addCleanup(self.reader.stop)
        self.assertEqual(self.lib.opened, [PICO.path])

    def test_a_board_plugged_in_later_is_found_on_the_next_look(self) -> None:
        self.lib.infos = []
        self.reader.scan()
        self.assertEqual(self.lib.opened, [])

        self.lib.infos = [PICO]
        with self.assertLogs("vpinfe.common.host.opd_reader", "INFO") as logs:
            self.reader.scan()
        self.addCleanup(self.reader.stop)

        self.assertEqual(self.lib.opened, [PICO.path])
        self.assertIn("Reading the Open Pinball Device at /dev/hidraw7", logs.output[0])

    def test_a_board_this_user_cannot_read_is_said_once_with_the_fix(self) -> None:
        self.lib.refuse = "Failed to open a device with path '/dev/hidraw7': Permission denied"
        with mock.patch.object(opd_reader.sys, "platform", "linux"), \
                self.assertLogs("vpinfe.common.host.opd_reader", "WARNING") as logs:
            self.reader.scan()
            self.reader.scan()

        self.assertEqual(len(logs.output), 1)
        said = logs.output[0]
        self.assertIn("/dev/hidraw7", said)
        self.assertIn('ATTRS{idVendor}=="1209", ATTRS{idProduct}=="eaeb"', said)
        self.assertIn('TAG+="uaccess"', said)
        self.assertIn("/etc/udev/rules.d/70-opd.rules", said)
        self.assertIn("udevadm trigger", said)

    def test_elsewhere_it_says_what_hidapi_said(self) -> None:
        self.lib.refuse = "Access denied"
        with mock.patch.object(opd_reader.sys, "platform", "win32"), \
                self.assertLogs("vpinfe.common.host.opd_reader", "WARNING") as logs:
            self.reader.scan()

        self.assertIn("Access denied", logs.output[0])
        self.assertNotIn("udev", logs.output[0])

    def test_a_listener_that_fails_does_not_stop_the_reading(self) -> None:
        def failing(selector: str, down: bool) -> None:
            self.heard.append((selector, down))
            raise RuntimeError("no")

        self.reader = opd_reader.Reader(failing, hid=lambda: self.lib)
        self.reader._lib = self.lib
        with self.assertLogs("vpinfe.common.host.opd_reader", "INFO") as logs:
            one = self.reader.open(self.lib, PICO)
            assert one is not None
            self.lib.devices[PICO.path].send(report(), report(pinball=bit("start")), report())
            self.lib.devices[PICO.path].unplug()
            self.reader.follow(one)

        self.assertIn("ERROR", "\n".join(logs.output))
        self.assertEqual(self.heard, [("opd:start", True), ("opd:start", False)])

    def test_the_threads_start_and_stop_closing_the_board(self) -> None:
        board = self.lib.devices.setdefault(PICO.path, _Device())
        board.send(report(), report(pinball=bit("tilt")))
        with self.assertLogs("vpinfe.common.host.opd_reader", "INFO"):
            self.reader.start()
            deadline = time.monotonic() + 3
            while not self.heard and time.monotonic() < deadline:
                time.sleep(0.02)
            self.reader.stop()

        self.assertEqual(self.heard, [("opd:tilt", True), ("opd:tilt", False)])
        self.assertTrue(board.closed)

    def test_no_library_reads_nothing(self) -> None:
        reader = opd_reader.Reader(lambda *_: None, hid=lambda: None)
        reader.start()
        reader.stop()


class SharedTests(unittest.TestCase):
    def setUp(self) -> None:
        opd_reader.reset_for_tests()
        self.addCleanup(opd_reader.reset_for_tests)
        self.made: list[_FakeReader] = []

    def _make(self, heard: opd_reader.Heard) -> opd_reader.Reader:
        reader = _FakeReader(heard)
        self.made.append(reader)
        return cast(opd_reader.Reader, reader)

    def test_one_reader_serves_every_listener_and_stops_with_the_last(self) -> None:
        one: list[tuple[str, bool]] = []
        two: list[tuple[str, bool]] = []
        first = opd_reader.listen(lambda s, d: one.append((s, d)), make=self._make)
        second = opd_reader.listen(lambda s, d: two.append((s, d)), make=self._make)

        self.assertEqual(len(self.made), 1)
        self.made[0].heard("opd:start", True)
        self.assertEqual(one, [("opd:start", True)])
        self.assertEqual(two, [("opd:start", True)])

        opd_reader.unlisten(first)
        self.assertFalse(self.made[0].stopped)
        opd_reader.unlisten(second)
        self.assertTrue(self.made[0].stopped)

    def test_the_board_is_let_go_for_a_table_and_read_again_after(self) -> None:
        handle = opd_reader.listen(lambda *_: None, make=self._make)
        with self.assertLogs("vpinfe.common.host.opd_reader", "INFO"):
            opd_reader.release()
        self.assertTrue(self.made[0].stopped)

        # A page that starts listening while the table plays does not take it back.
        later = opd_reader.listen(lambda *_: None)
        self.assertEqual(len(self.made), 1)

        opd_reader.reacquire()
        self.assertEqual(len(self.made), 2)
        self.assertTrue(self.made[1].started)
        opd_reader.unlisten(handle)
        opd_reader.unlisten(later)

    def test_nobody_listening_is_nothing_to_take_back(self) -> None:
        opd_reader.release()
        opd_reader.reacquire()
        self.assertEqual(self.made, [])

    def test_a_launch_lets_the_board_go_with_dof_and_takes_it_back_after(self) -> None:
        with mock.patch.object(peripherals, "stop_dof_service"), \
                mock.patch.object(peripherals, "stop_libdmdutil_service"), \
                mock.patch.object(peripherals, "start_dof_service_if_enabled"), \
                mock.patch.object(peripherals.opd_reader, "release") as release, \
                mock.patch.object(peripherals.opd_reader, "reacquire") as reacquire:
            peripherals.release_for_launch()
            release.assert_called_once_with()
            reacquire.assert_not_called()
            peripherals.reacquire_after_exit()
            reacquire.assert_called_once_with()


class _FakeReader:
    def __init__(self, heard: opd_reader.Heard) -> None:
        self.heard = heard
        self.started = self.stopped = False

    def start(self) -> None:
        self.started = True

    def stop(self) -> None:
        self.stopped = True


if __name__ == "__main__":
    unittest.main()
