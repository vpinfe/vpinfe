"""Protects: (d) a Mac with no table window open can still map a pad button, extras included.

The Input page hears the pads through VPinFE's own readers, so what it is told is the token a
binding is stored as: the standard layout by name, any other pad by number.
"""

from __future__ import annotations

import asyncio
import unittest
from typing import Any
from unittest.mock import patch

from common.devices import browser_engine
from common.host import pad_reader, system_pads
from manager.settings import pad_host


class _Sources:
    def __init__(self, changed: Any) -> None:
        self.changed = changed
        self.started = 0
        self.stopped = 0

    def start(self) -> None:
        self.started += 1

    def stop(self) -> None:
        self.stopped += 1


def _opened() -> tuple[pad_host.PadHost, list[_Sources]]:
    made: list[_Sources] = []

    def make(changed: Any) -> _Sources:
        made.append(_Sources(changed))
        return made[-1]

    host = pad_host.PadHost(make)
    asyncio.run(host.open())
    return host, made


def _held(*buttons: int, of: int = 40) -> dict[str, list[bool]]:
    return {"buttons": [i in buttons for i in range(of)]}


class PadHostTests(unittest.TestCase):
    def test_a_system_pad_is_heard_as_the_standard_layout(self) -> None:
        host, _ = _opened()
        host.changed([_held(1)], pad_reader.SYSTEM)
        self.assertEqual(host.poll(), ([("pad:standard/button:1", True)], False))
        host.changed([_held()], pad_reader.SYSTEM)
        self.assertEqual(host.poll(), ([("pad:standard/button:1", False)], False))

    def test_the_share_button_is_heard_after_the_standard_seventeen(self) -> None:
        host, _ = _opened()
        host.changed([_held(system_pads.SHARE)], pad_reader.SYSTEM)
        self.assertEqual(host.poll()[0], [(f"pad:standard/button:{system_pads.SHARE}", True)])

    def test_a_usb_pad_is_heard_by_its_number(self) -> None:
        host, _ = _opened()
        host.changed([_held(), _held(5)], pad_reader.USB)
        self.assertEqual(host.poll()[0], [("pad:1/button:5", True)])

    def test_a_held_button_is_one_press(self) -> None:
        host, _ = _opened()
        host.changed([_held(3)], pad_reader.SYSTEM)
        host.changed([_held(3)], pad_reader.SYSTEM)
        self.assertEqual(host.poll()[0], [("pad:standard/button:3", True)])
        self.assertEqual(host.poll()[0], [])

    def test_the_readers_run_while_a_page_uses_them_and_stop_with_the_last(self) -> None:
        host, made = _opened()
        asyncio.run(host.open())
        self.assertEqual(len(made), 1)
        self.assertTrue(host.is_open())
        host.close()
        self.assertEqual(made[0].stopped, 0)
        host.close()
        self.assertEqual(made[0].stopped, 1)
        self.assertFalse(host.is_open())

    def test_nothing_is_kept_once_the_readers_stop(self) -> None:
        host, made = _opened()
        host.changed([_held(2)], pad_reader.SYSTEM)
        host.close()
        made[0].changed([_held(4)], pad_reader.SYSTEM)
        self.assertEqual(host.poll()[0], [])

    def test_it_owns_pad_tokens_and_names_them(self) -> None:
        host, _ = _opened()
        self.assertTrue(host.owns("pad:standard/button:17"))
        self.assertFalse(host.owns("key:KeyP"))
        self.assertEqual(host.label("pad:standard/button:17")[0], "Share")

    def test_only_a_mac_drawn_with_webkit_has_one(self) -> None:
        with patch.object(browser_engine, "in_use", return_value=browser_engine.WEBKIT):
            self.assertIsNotNone(pad_host.here())
        with patch.object(browser_engine, "in_use", return_value=browser_engine.CHROMIUM):
            self.assertIsNone(pad_host.here())


if __name__ == "__main__":
    unittest.main()
