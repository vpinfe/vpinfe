"""Protects: (c), (d) a window keeps being heard while its table runs, so the connection is not
dropped and the page can still come back from the game.

`launch_table` does not return until the table exits, so a window's calls are read and answered
while it is still waiting.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
import unittest
from typing import Any, cast

from common.devices import serving as bound_servers
from frontend.device_channel import DeviceChannel
from tests.support.browser_session import free_port
from tests.support.channel_answer import ANSWER_S, registered, released, serving

LOCAL = {"Origin": "http://127.0.0.1:8001"}

# Well past the queue's limit of 16.
PRESSES = 60


class _Api:
    def __init__(self) -> None:
        self.exit = threading.Event()
        self.heard: list[Any] = []

    def launch_table(self, index: Any) -> dict:
        self.heard.append("launch")
        self.exit.wait(ANSWER_S)
        return {"success": True}

    def report_input_action(self, action: Any) -> dict:
        if action == 0:
            time.sleep(0.2)
        self.heard.append(action)
        return {"announced": True}


class DuringPlayTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        bound_servers.bound("http_port", 8001)
        self.addCleanup(bound_servers.forget)
        self.api = _Api()
        self.addCleanup(self.api.exit.set)
        self.channel = DeviceChannel(port=free_port())
        self.channel.register_api("playfield", cast(Any, self.api))
        self.channel.start()
        self.addCleanup(self.channel.stop)
        await serving(self.channel)
        self.socket = await registered(
            self.channel, "playfield",
            f"ws://127.0.0.1:{self.channel.port}/?window=playfield",
            additional_headers=LOCAL)
        self.addAsyncCleanup(self.socket.close)

    async def _call(self, call_id: str, method: str, *args: Any) -> None:
        await self.socket.send(json.dumps({"type": "api_call", "id": call_id,
                                           "method": method, "args": list(args)}))

    async def _answers(self, count: int) -> list[dict]:
        return [json.loads(await asyncio.wait_for(self.socket.recv(), ANSWER_S))
                for _ in range(count)]

    async def _heard_by_the_api(self, what: Any) -> None:
        async def present() -> None:
            while what not in self.api.heard:
                await asyncio.sleep(0.01)
        await asyncio.wait_for(present(), ANSWER_S)

    async def test_calls_made_while_the_table_runs_are_answered_then(self) -> None:
        await self._call("launch", "launch_table", 0)
        for number in range(PRESSES):
            await self._call(str(number), "report_input_action", number)

        answers = await self._answers(PRESSES)

        self.assertEqual([one["id"] for one in answers],
                         [str(number) for number in range(PRESSES)])
        self.assertEqual(self.api.heard[1:], list(range(PRESSES)),
                         "calls the window makes run in the order it made them")

    async def test_a_launch_waits_for_the_calls_made_before_it(self) -> None:
        await self._call("first", "report_input_action", 0)
        await self._call("launch", "launch_table", 0)
        await self._call("after", "report_input_action", 1)

        await self._answers(2)
        await self._heard_by_the_api("launch")

        self.assertLess(self.api.heard.index(0), self.api.heard.index("launch"))

    async def test_a_call_with_a_method_that_is_not_a_name_does_not_stop_the_others(self) -> None:
        await self.socket.send(json.dumps({"type": "api_call", "id": "odd",
                                           "method": ["launch_table"], "args": []}))
        await self._call("next", "report_input_action", 5)

        [answer] = await self._answers(1)

        self.assertEqual(answer["id"], "next")

    async def test_the_launch_is_answered_when_the_table_exits(self) -> None:
        await self._call("launch", "launch_table", 0)
        await self._call("press", "report_input_action", 1)
        [pressed] = await self._answers(1)
        self.assertEqual(pressed["id"], "press")

        self.api.exit.set()

        [launched] = await self._answers(1)
        self.assertEqual((launched["id"], launched["result"]), ("launch", {"success": True}))

    async def test_a_window_that_dropped_in_the_game_can_come_back(self) -> None:
        await self._call("launch", "launch_table", 0)
        await asyncio.sleep(0.1)

        await released(self.channel, "playfield", self.socket.close)

        again = await registered(
            self.channel, "playfield",
            f"ws://127.0.0.1:{self.channel.port}/?window=playfield",
            additional_headers=LOCAL)
        self.addAsyncCleanup(again.close)
        self.assertTrue(self.channel.is_window_connected("playfield"))


if __name__ == "__main__":
    unittest.main()
