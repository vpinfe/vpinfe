"""Protects: (c) drawing a theme's settings afresh after a Reset or a preset must leave the
page where the person was, not at the top."""

from __future__ import annotations

import asyncio
import unittest
from unittest import mock

from manager.frontend import themes


class KeepPlaceTests(unittest.TestCase):
    def test_the_settings_are_drawn_again_through_the_scroll_keeper(self) -> None:
        seen: list[str] = []
        holder = mock.MagicMock()
        holder.clear.side_effect = lambda: seen.append("clear")

        async def held(redraw):
            seen.append("held")
            await redraw()

        with mock.patch.object(themes.scroll, "held", held):
            asyncio.run(themes._redrawn(holder, lambda: seen.append("draw")))

        self.assertEqual(seen, ["held", "clear", "draw"])


if __name__ == "__main__":
    unittest.main()
