"""Protects: (c) a setting changed by hand redraws the presets above it, and that redraw
must run through the scroll keeper or the page jumps to the top under the person's hand."""

from __future__ import annotations

import asyncio
import unittest
from unittest import mock

from manager.frontend import theme_presets


def _presets(keep: mock.AsyncMock) -> theme_presets.Presets:
    return theme_presets.Presets({"options": []}, {}, library=mock.Mock(), key="t", keep=keep,
                                 again=mock.AsyncMock())


class KeepPlaceTests(unittest.TestCase):
    def _run(self, saved: bool = True) -> tuple[mock.Mock, mock.Mock]:
        keep = mock.AsyncMock(return_value=saved)
        presets = _presets(keep)
        held = mock.AsyncMock()
        with mock.patch.object(theme_presets.scroll, "held", held), \
                mock.patch.object(theme_presets.Presets, "_draw") as draw:
            asyncio.run(presets.watching(keep)())
        return held, draw

    def test_the_presets_redraw_after_a_saved_change_keeps_the_scroll(self) -> None:
        held, _draw = self._run()
        held.assert_awaited_once()

    def test_a_save_that_failed_redraws_nothing(self) -> None:
        held, _draw = self._run(saved=False)
        held.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
