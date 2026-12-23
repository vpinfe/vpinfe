"""The Library pages of Settings that list switches: Checks, Discovery and Media."""

from __future__ import annotations

import unittest
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from common.settings import config_service
from manager.kit import panel
from manager.settings import media_sources, sections, settings, shelves
from tests.support.regions import Immediate

MARKERS = {panel.HEADING: "heading", panel.LEDE: "lede", panel.ASIDE: "note",
           panel.SUB: "sub", panel.RULE: "rule", panel.FULL: "full"}

VPINMEDIADB = {"id": "vpinmediadb", "name": "VPinMediaDB"}
EXTENSION = {"id": "ext.files", "name": "Example Files"}


def _outline(entries: list[tuple[Any, ...]]) -> list[str]:
    """What a page draws, top to bottom: a heading by its words, a switch or setting by
    its label, and any other kind of row by what kind it is."""
    outline = []
    for entry in entries:
        label, value = entry[0], entry[1]
        if label is panel.HEADING:
            outline.append(str(value))
        elif label is panel.SUB:
            outline.append(f"sub {value[0]}")
        elif label in MARKERS:
            outline.append(MARKERS[label])
        else:
            outline.append(str(label))
    return outline


def _library(policy: dict[str, list[str]] | None = None, *known: dict) -> MagicMock:
    library = MagicMock()
    library.library_policy.return_value = policy or {}
    library.media_sources.return_value = list(known)
    library.vps_sync_state.return_value = {"checked": ""}
    schema = config_service.schema()["sections"]
    library.config_schema.return_value = [{**block, "writable": True} for block in schema]
    library.config_values.return_value = {}
    library.config_path_checks.return_value = {}
    return library


class _Offloaded(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.enterContext(patch.object(
            settings.offload, "io",
            new=AsyncMock(side_effect=lambda call, *args, **kwargs: call(*args, **kwargs))))
        self.enterContext(patch.object(
            settings.run, "io_bound",
            new=AsyncMock(side_effect=lambda call, *args, **kwargs: call(*args, **kwargs))))
        self.enterContext(patch("manager.kit.on_page.ui"))
        self.enterContext(patch.object(settings, "ui"))
        self.facts = self.enterContext(patch.object(panel, "facts"))

    @property
    def drawn(self) -> list[tuple[Any, ...]]:
        return list(self.facts.call_args.args[1])


class TheChecksPage(_Offloaded):
    HEADINGS = ["Game Folders", "Matching", "Media", "Tables"]
    UNDER_EACH = [
        ["Unreadable Folders", "Games With No Tables", "Games on an Older Format",
         "Games With Older Score View Names"],
        ["Unmatched Games", "Tables With No VPS Release Matched", "Games With No Year"],
        ["Games With No Playfield", "Games With No Backglass", "Games With No Media"],
        ["Missing ROMs"],
    ]

    async def test_the_rows_are_drawn_under_four_headings_in_that_order(self) -> None:
        entries = await settings._kind_rows(_library(), None, "library_checks")

        expected: list[str] = []
        for heading, rows in zip(self.HEADINGS, self.UNDER_EACH, strict=True):
            expected += [heading, *rows]
        self.assertEqual(expected, _outline(entries))

    async def test_the_note_is_the_page_s_and_not_a_line_above_the_first_heading(self) -> None:
        self.assertEqual("manager.settings.checks_note", settings.PAGE_NOTES["library.checks"])
        self.assertEqual("", settings.KIND_PAGES["library_checks"][0])

    async def test_a_switch_off_is_drawn_off_and_the_rest_on(self) -> None:
        library = _library({"hidden_checks": ["no_year"]})
        with patch.object(panel, "switch") as switch:
            await settings._kind_rows(library, None, "library_checks")

        shown = {call.args[0] for call in switch.call_args_list}
        self.assertEqual({True, False}, shown)
        self.assertEqual(1, [call.args[0] for call in switch.call_args_list].count(False))

    async def test_every_check_a_row_on_overview_can_come_from_has_a_switch(self) -> None:
        listed = {key for key, _name, _why, _predicate in sections.CHECKS}

        self.assertLessEqual(listed, set(settings._check_labels()))
        self.assertEqual({"unreadable", "no_tables", "older_format", "score_names", "unmatched",
                          "untied", "no_year", "no_playfield", "no_backglass", "no_media",
                          "rom_missing"},
                         set(settings._check_labels()))

    async def test_the_page_is_drawn_from_the_one_table_that_names_the_checks(self) -> None:
        declared = [key for _heading, checks in settings.CHECK_GROUPS for key, _label in checks]

        self.assertEqual(declared, list(settings._check_labels()))

    async def test_the_page_is_named_checks(self) -> None:
        self.assertEqual("Checks", settings._page_label("library.checks"))

    async def test_no_row_has_a_help_line(self) -> None:
        entries = await settings._kind_rows(_library(), None, "library_checks")

        self.assertNotIn("note", _outline(entries))

    async def test_the_switches_write_hidden_checks(self) -> None:
        library = _library()
        with patch.object(panel, "switch") as switch:
            await settings._kind_rows(library, None, "library_checks")
        [(_, on_change), *_] = [call.args for call in switch.call_args_list]

        await on_change(MagicMock(value=False))

        library.put_library_policy.assert_called_once_with({"hidden_checks": ["unreadable"]})


class TheDiscoveryPage(_Offloaded):
    def setUp(self) -> None:
        super().setUp()
        self.refilled = MagicMock()
        self.enterContext(patch.object(
            panel, "region",
            new=lambda build, swapped=None: Immediate(build, swapped, on_refill=self.refilled)))
        self.enterContext(patch.object(panel, "Region", new=Immediate))

    async def _page(self, library: MagicMock, redraw: Any = None) -> panel.Region:
        """The page as the Manager draws it: handed back as a region, then drawn."""
        region = await settings._discovery_page(library, redraw or MagicMock(), {})
        await region.refilled()
        return region

    async def _draw(self, *known: dict, library: MagicMock | None = None) -> list[str]:
        await self._page(library or _library({}, *known))
        return _outline(self.drawn)

    async def test_the_updates_come_first_then_the_shelves_and_nothing_else(self) -> None:
        shown = await self._draw(EXTENSION, VPINMEDIADB)

        self.assertEqual(["Updates", "Show Updates", "note", "Home Shelves", "full"], shown)

    async def test_the_spreadsheet_is_not_on_this_page(self) -> None:
        shown = await self._draw(EXTENSION, VPINMEDIADB)

        self.assertNotIn("Virtual Pinball Spreadsheet", shown)
        self.assertNotIn("sub Last Checked", shown)

    async def test_the_shelves_are_drawn_from_the_values_the_page_read(self) -> None:
        library = _library()
        library.config_values.return_value = {"manager": {
            "hidden_discovery_shelves": ["new"]}}
        state: dict[str, Any] = {}

        region = await settings._discovery_page(library, MagicMock(), state)
        await region.refilled()

        block = state[shelves.KEY]
        self.assertEqual(["new"], block.off)
        library.manager_policy.assert_not_called()

    async def test_the_update_count_switch_is_on_and_counts_again_once_it_is_written(
            self) -> None:
        library = _library({}, VPINMEDIADB)
        recount = AsyncMock()
        with patch.object(panel, "switch") as switch:
            region = await settings._discovery_page(
                library, MagicMock(), {"recount_updates": recount})
            await region.refilled()
        [(value, on_change), *_] = [call.args for call in switch.call_args_list]

        self.assertTrue(value)
        recount.assert_not_awaited()
        await on_change(MagicMock(value=False))

        library.put_config.assert_called_once_with({"automatic": {"show_updates": False}})
        recount.assert_awaited_once()

    async def test_a_count_setting_that_was_refused_does_not_count_again(self) -> None:
        library = _library({}, VPINMEDIADB)
        library.put_config.side_effect = OSError("refused")
        recount = AsyncMock()
        with patch.object(panel, "switch") as switch, patch.object(settings.ui, "notify"):
            region = await settings._discovery_page(
                library, MagicMock(), {"recount_updates": recount})
            await region.refilled()
        [(_, on_change), *_] = [call.args for call in switch.call_args_list]

        await on_change(MagicMock(value=False))

        recount.assert_not_awaited()

    async def test_the_settings_page_draws_the_region_a_built_page_hands_back(self) -> None:
        library = _library({}, VPINMEDIADB)
        body = MagicMock()
        page = (settings.DISCOVERY_PAGE, "manager.settings.page_discovery",
                settings.BUILT_PAGE, (), "library")

        with patch.object(settings, "page_head") as head:
            await settings._draw_system_page(library, MagicMock(), body, page, {}, [])

        head.assert_called_once_with(settings.DISCOVERY_PAGE)
        self.assertIn("Show Updates", _outline(self.drawn))

    async def test_a_built_page_that_hands_back_a_plain_draw_is_drawn_as_it_was(self) -> None:
        drawn = MagicMock()

        async def plain(*_: Any) -> Any:
            return drawn

        page = ("test.plain", "manager.settings.page_discovery", settings.BUILT_PAGE, (),
                "library")
        with patch.dict(settings.PAGES, {"test.plain": plain}), \
                patch.object(settings, "page_head"):
            await settings._draw_system_page(_library(), MagicMock(), MagicMock(), page, {}, [])

        drawn.assert_called_once_with()


class TheMediaPage(_Offloaded):
    async def _draw(self, library: MagicMock | None = None) -> None:
        library = library or _library()
        with patch.object(settings, "_tools_found", new=AsyncMock(return_value=[])), \
                patch.object(settings, "_browser_found", new=AsyncMock(return_value=None)), \
                patch.object(settings, "_play_input", new=AsyncMock(return_value=None)), \
                patch.object(settings, "_suggestions", new=AsyncMock(return_value={})), \
                patch.object(settings, "_waiting", new=AsyncMock(return_value={})), \
                patch.object(settings.binding_table, "opened_elsewhere", return_value=False), \
                patch.object(settings, "page_head"), \
                patch.object(media_sources, "ui"):
            await settings._draw_schema_page(
                library, "library.media", ("media",), [], None, lambda: None, AsyncMock())

    async def _headings(self) -> list[str]:
        await self._draw()
        return [str(entry[1]) for entry in self.drawn if entry[0] is panel.HEADING]

    async def test_the_groups_are_sources_playfield_media_preferred_formats_wheels_logos_then_kinds(
            self) -> None:
        self.assertEqual(["Sources", "Playfield Media", "Preferred Formats", "Wheels", "Logos",
                          "Kinds"],
                         await self._headings())

    async def test_the_logos_folder_is_the_only_setting_under_logos(self) -> None:
        await self._draw()
        outline = _outline(self.drawn)

        self.assertEqual(["Manufacturer Logos Folder"],
                         [one for one in outline[outline.index("Logos") + 1:outline.index("Kinds")]
                          if not one.startswith("note")])

    async def test_the_preferred_formats_are_in_the_order_the_ask_draws_them(self) -> None:
        await self._draw()
        outline = _outline(self.drawn)
        start = outline.index("Preferred Formats")
        end = outline.index("Wheels")

        self.assertEqual(["Images", "Sounds", "Videos", "Quality", "Keep Originals"],
                         [one for one in outline[start + 1:end]
                          if not one.startswith("note")])

    async def test_videos_is_recordings_video_format_under_the_name_the_ask_uses(self) -> None:
        await self._draw()

        labels = [entry[0] for entry in self.drawn if isinstance(entry[0], str)]
        self.assertIn("Videos", labels)
        self.assertNotIn("Video Format", labels)

    async def test_the_sources_are_first_and_the_kinds_last(self) -> None:
        self.assertEqual(((media_sources.KEY, "", settings.TOP),
                          ("media_kinds", "manager.settings.heading_kinds", "")),
                         settings.PAGE_KINDS["library.media"])


class TheAutomaticPage(_Offloaded):
    def test_the_options_are_drawn_in_the_order_the_schema_declares_them(self) -> None:
        schema = settings.settings_here(config_service.schema()["sections"])
        [updates] = [block for block in schema if block["name"] == "automatic"]

        self.assertEqual(["refresh_minutes", "download_spreadsheet", "match_new_games",
                          "update_game_details", "get_media_for_new_games",
                          "delete_pictures_older_than", "pictures_kept_per_game",
                          "keep_jobs_for"],
                         [one["key"] for one in updates["options"]])

    def test_the_spreadsheet_schedule_is_above_match_new_games(self) -> None:
        schema = settings.settings_here(config_service.schema()["sections"])
        [updates] = [block for block in schema if block["name"] == "automatic"]
        keys = [one["key"] for one in updates["options"]]

        self.assertLess(keys.index("download_spreadsheet"), keys.index("match_new_games"))

    async def test_when_it_was_last_downloaded_is_drawn_under_the_schedule(self) -> None:
        library = _library()
        under = await settings._spreadsheet_under({}, library=library, refill=lambda: None)

        self.assertEqual(["sub Last Checked"], _outline(under["download_spreadsheet"]))


class TheThumbnailCache(unittest.TestCase):
    def test_it_is_with_the_other_thumbnail_settings_on_the_manager_page(self) -> None:
        schema = settings.settings_here(config_service.schema()["sections"])
        [manager] = [block for block in schema if block["name"] == "manager"]
        [media] = [block for block in schema if block["name"] == "media"]

        self.assertIn("thumb_cache_max_mb", [one["key"] for one in manager["options"]])
        self.assertNotIn("thumb_cache_max_mb", [one["key"] for one in media["options"]])


if __name__ == "__main__":
    unittest.main()
