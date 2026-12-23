"""Protects: (b) the order and the switches write the `source_order` and `hidden_sources`
options that the fetch order and every extension's source list are read from."""

from __future__ import annotations

import unittest
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from manager.settings import media_sources


def _source(source_id: str, **more: Any) -> dict[str, Any]:
    return {"id": source_id, "name": source_id.title(), "kinds": ["wheel"], "catalog": True,
            "status": "ready", "notice": "", **more}


def _block(*found: dict[str, Any], hidden: list[str] | None = None) -> Any:
    library = MagicMock()
    block = media_sources.Sources(library, list(found), {"hidden_sources": hidden or []})
    block.redraw = MagicMock()
    return block


class _Offloaded(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        async def inline(function: Any, *args: Any, **kwargs: Any) -> Any:
            return function(*args, **kwargs)

        self.enterContext(patch.object(media_sources.offload, "io", new=inline))
        self.enterContext(patch.object(media_sources.ui, "notify"))
        self.enterContext(patch("manager.kit.on_page.ui"))


class TheOrder(_Offloaded):
    async def test_a_drop_writes_the_whole_order_and_draws_the_list_again(self) -> None:
        block = _block(_source("one"), _source("two"), _source("three"))

        await block.moved({"from": 2, "to": 0})

        block.library.put_library_policy.assert_called_once_with(
            {"source_order": ["three", "one", "two"]})
        self.assertEqual(["three", "one", "two"], [one["id"] for one in block.ordered])
        block.redraw.assert_called_once()

    async def test_a_saved_source_that_is_not_loaded_keeps_its_place_after_the_shown_ones(
            self) -> None:
        library = MagicMock()
        block = media_sources.Sources(
            library, [_source("one"), _source("two")],
            {"source_order": ["one", "away", "two"]})
        block.redraw = MagicMock()

        await block.moved({"from": 1, "to": 0})

        library.put_library_policy.assert_called_once_with(
            {"source_order": ["two", "one", "away"]})

    async def test_a_refused_write_keeps_the_order_it_had_and_still_draws_the_list_again(
            self) -> None:
        block = _block(_source("one"), _source("two"))
        block.library.put_library_policy.side_effect = OSError("refused")

        await block.moved({"from": 1, "to": 0})

        self.assertEqual(["one", "two"], [one["id"] for one in block.ordered])
        block.redraw.assert_called_once()

    async def test_a_drop_that_names_no_row_writes_nothing(self) -> None:
        block = _block(_source("one"), _source("two"))

        for event in ({"from": 0, "to": 0}, {"from": 5, "to": 0}, {"from": "x"}, {}):
            await block.moved(event)

        block.library.put_library_policy.assert_not_called()

    async def test_move_down_on_the_last_row_writes_nothing(self) -> None:
        block = _block(_source("one"), _source("two"))

        await block.step("two", 1)

        block.library.put_library_policy.assert_not_called()

    async def test_only_the_sources_core_fetches_from_have_a_place_in_the_order(self) -> None:
        block = _block(_source("one"), _source("ext.files", catalog=False), _source("two"))

        self.assertEqual(["one", "two"], [one["id"] for one in block.ordered])
        self.assertEqual(["ext.files"], [one["id"] for one in block.others])


class TheSwitches(_Offloaded):
    async def test_turning_one_off_writes_it_into_hidden_sources(self) -> None:
        block = _block(_source("one"), _source("two"))

        await block.flip("two", False)

        block.library.put_library_policy.assert_called_once_with({"hidden_sources": ["two"]})
        self.assertFalse(block.is_on("two"))

    async def test_turning_one_on_leaves_the_others_in_the_list(self) -> None:
        block = _block(_source("one"), _source("two"), hidden=["one", "two"])

        await block.flip("one", True)

        block.library.put_library_policy.assert_called_once_with({"hidden_sources": ["two"]})

    async def test_a_refused_write_leaves_the_switch_as_it_was_and_draws_it_again(self) -> None:
        block = _block(_source("one"))
        block.library.put_library_policy.side_effect = OSError("refused")

        await block.flip("one", False)

        self.assertTrue(block.is_on("one"))
        block.redraw.assert_called_once()

    async def test_the_spreadsheet_has_no_row(self) -> None:
        block = _block(_source("one"), _source("vps", always_on=True))

        self.assertEqual(["one"], [one["id"] for one in block.found])


class TheSwitchThatIsTheExtensions(_Offloaded):
    """One switch for a source and the extension it comes from."""

    def setUp(self) -> None:
        super().setUp()
        self.switch = self.enterContext(patch.object(
            media_sources.ext_page, "switch", new=AsyncMock(return_value=True)))

    def _with(self, *found: dict[str, Any], hidden: list[str] | None = None) -> Any:
        block = _block(*found, hidden=hidden)
        block.library.extensions.return_value = [{"name": "pack"}]
        block.library.media_sources.return_value = list(found)
        block.library.library_policy.return_value = {}
        return block

    async def test_turning_it_off_turns_the_extension_off_and_hides_nothing(self) -> None:
        block = self._with(_source("one", contributor="pack"))

        await block.flip("one", False)

        self.switch.assert_awaited_once_with({"name": "pack"}, False)
        block.library.put_library_policy.assert_not_called()

    async def test_turning_on_one_whose_extension_is_off_turns_the_extension_on(self) -> None:
        block = self._with(_source("one", contributor="pack", enabled=False))

        self.assertFalse(block.is_on("one"))
        await block.flip("one", True)

        self.switch.assert_awaited_once_with({"name": "pack"}, True)
        block.library.put_library_policy.assert_not_called()

    async def test_one_that_was_hidden_as_well_turns_the_extension_on_too(self) -> None:
        block = self._with(_source("one", contributor="pack", enabled=False), hidden=["one"])
        block.library.extensions.return_value = [{"name": "pack", "enabled": False}]

        await block.flip("one", True)

        block.library.put_library_policy.assert_called_once_with({"hidden_sources": []})
        self.switch.assert_awaited_once_with({"name": "pack", "enabled": False}, True)

    async def test_one_of_two_from_an_extension_is_hidden_on_its_own(self) -> None:
        block = self._with(_source("one", contributor="pack"),
                           _source("two", contributor="pack"))

        await block.flip("one", False)

        self.switch.assert_not_awaited()
        block.library.put_library_policy.assert_called_once_with({"hidden_sources": ["one"]})


if __name__ == "__main__":
    unittest.main()
