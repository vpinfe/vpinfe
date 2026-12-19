"""Protects: (d) setup's Controls step can map an Open Pinball Device by pressing it.

An Input page hears the board through the host, and beside the pads rather than in their
place. Nothing here reads a board."""

from __future__ import annotations

import asyncio
import unittest
import unittest.mock

from manager.settings import opd_host


class _Pads:
    """A host that hears pads, as `pad_host` and the program's joysticks do."""

    def __init__(self) -> None:
        self.opened = self.closed = 0
        self.presses: list[tuple[str, bool]] = []

    def is_open(self) -> bool:
        return self.opened > self.closed

    async def open(self) -> bool:
        self.opened += 1
        return True

    def close(self) -> None:
        self.closed += 1

    def owns(self, member: str) -> bool:
        return member.startswith("pad:")

    def label(self, member: str) -> tuple[str, str]:
        return "a pad's button", "on the pad"

    def poll(self) -> tuple[list[tuple[str, bool]], bool]:
        presses, self.presses = self.presses, []
        return presses, True


class OpdHostTests(unittest.TestCase):
    def setUp(self) -> None:
        self.listening: dict[int, object] = {}
        self.relayed = False
        self.host = opd_host.OpdHost(listen=self._listen, unlisten=self._unlisten,
                                     relayed=lambda: self.relayed)

    def _unlisten(self, handle: int) -> None:
        self.listening.pop(handle)

    def _listen(self, heard) -> int:
        self.listening[7] = heard
        return 7

    def test_it_reads_while_a_page_wants_it_and_lets_go_with_the_last(self) -> None:
        asyncio.run(self.host.open())
        asyncio.run(self.host.open())
        self.assertTrue(self.host.is_open())
        self.host.close()
        self.assertEqual(list(self.listening), [7])
        self.host.close()
        self.assertEqual(self.listening, {})
        self.assertFalse(self.host.is_open())

    def test_each_button_reaches_the_page_as_its_selector(self) -> None:
        asyncio.run(self.host.open())
        self.host.heard("opd:left_flipper", True)
        self.host.heard("opd:left_flipper", False)

        self.assertEqual(self.host.poll(), ([("opd:left_flipper", True),
                                             ("opd:left_flipper", False)], False))
        self.assertEqual(self.host.poll(), ([], False))

    def test_while_the_frontend_relays_them_it_says_nothing(self) -> None:
        asyncio.run(self.host.open())
        self.relayed = True
        self.host.heard("opd:start", True)

        self.assertEqual(self.host.poll(), ([], False))

    def test_it_names_its_own_and_leaves_the_pads_on(self) -> None:
        self.assertTrue(self.host.owns("opd:button:3"))
        self.assertFalse(self.host.owns("pad:0/button:3"))
        self.assertEqual(self.host.label("opd:start"), ("Start", ""))
        self.assertFalse(self.host.reads_pads)


class JoinedTests(unittest.TestCase):
    def setUp(self) -> None:
        self.pads = _Pads()
        self.board = opd_host.OpdHost(listen=lambda _heard: 1, unlisten=lambda _h: None,
                                      relayed=lambda: False)
        self.joined = opd_host.Joined((self.pads, self.board))

    def test_both_listen_and_both_are_heard(self) -> None:
        self.assertTrue(asyncio.run(self.joined.open()))
        self.pads.presses = [("pad:0/button:1", True)]
        self.board.heard("opd:fire", True)

        self.assertEqual(self.joined.poll(), ([("pad:0/button:1", True), ("opd:fire", True)],
                                              True))
        self.joined.close()
        self.assertEqual(self.pads.closed, 1)
        self.assertFalse(self.board.is_open())

    def test_each_member_is_named_by_the_host_that_owns_it(self) -> None:
        self.assertEqual(self.joined.label("pad:0/button:1"), ("a pad's button", "on the pad"))
        self.assertEqual(self.joined.label("opd:fire"), ("Fire", ""))
        self.assertTrue(self.joined.owns("opd:fire"))
        self.assertFalse(self.joined.owns("key:KeyA"))

    def test_it_hears_pads_when_one_of_them_does(self) -> None:
        self.assertTrue(self.joined.reads_pads)
        self.assertFalse(opd_host.Joined((self.board,)).reads_pads)

    def test_joined_puts_the_board_beside_what_the_page_has(self) -> None:
        with unittest.mock.patch.object(opd_host, "here", return_value=self.board):
            self.assertIs(opd_host.joined(None), self.board)
            both = opd_host.joined(self.pads)
        assert both is not None
        self.assertEqual(both.hosts, (self.pads, self.board))
        with unittest.mock.patch.object(opd_host, "here", return_value=None):
            self.assertIs(opd_host.joined(self.pads), self.pads)
            self.assertIsNone(opd_host.joined(None))


if __name__ == "__main__":
    unittest.main()
