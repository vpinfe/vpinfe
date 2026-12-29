"""Protects: (a) a preset changes only the settings it names and Undo puts back the exact
values that were there, so a launcher's View Mode is never lost."""

from __future__ import annotations

import unittest
from unittest import mock

from apps.vpx import screens as vpx
from common import apps
from manager.settings import presets
from manager.settings.presets import Now

CHECKED = {"windows.playfield": {"rotation_checked": True}}
UNCHECKED = {"windows.playfield": {"rotation_checked": False}}


class MatchingTests(unittest.TestCase):
    def test_a_preset_matches_when_both_settings_are_its_own(self) -> None:
        self.assertIs(presets.matching(Now(True, "1", "l")), presets.CABINET)
        self.assertIs(presets.matching(Now(False, "0", "l")), presets.DESKTOP)

    def test_a_desktop_view_mode_that_never_uses_fss_is_still_desktop(self) -> None:
        self.assertIs(presets.matching(Now(False, "2", "l")), presets.DESKTOP)

    def test_a_split_answer_matches_neither(self) -> None:
        self.assertIsNone(presets.matching(Now(True, "0", "l")))
        self.assertIsNone(presets.matching(Now(False, "1", "l")))

    def test_with_no_launcher_only_cabinet_mode_decides(self) -> None:
        self.assertIs(presets.matching(Now(True)), presets.CABINET)
        self.assertIs(presets.matching(Now(False)), presets.DESKTOP)


class ViewNameTests(unittest.TestCase):
    def setUp(self) -> None:
        apps.all_apps()

    def test_each_view_mode_is_named_in_words_and_not_by_its_key(self) -> None:
        names = [presets.view_name(value) for value in ("0", "1", "2")]

        self.assertEqual(len(set(names)), 3)
        self.assertFalse([one for one in names if "field." in one or "choice" in one])


class RotationAnswerTests(unittest.TestCase):
    def test_desktop_answers_the_rotation_check_while_vpinfe_turns_nothing(self) -> None:
        self.assertIs(presets.checked_after(Now(True), presets.DESKTOP), True)

    def test_desktop_asks_again_while_vpinfe_turns_the_playfield(self) -> None:
        self.assertIs(presets.checked_after(Now(True, turn=90, checked=True), presets.DESKTOP),
                      False)

    def test_cabinet_is_not_an_answer(self) -> None:
        self.assertIsNone(presets.checked_after(Now(False, turn=90), presets.CABINET))


class MountingTests(unittest.TestCase):
    def _client(self) -> mock.Mock:
        client = mock.Mock()
        patch = mock.patch.object(presets, "ApiClient", return_value=client)
        patch.start()
        self.addCleanup(patch.stop)
        return client

    def test_desktop_replaces_a_stored_portrait_while_nothing_turns_the_playfield(self) -> None:
        now = Now(True, orientation="portrait")

        self.assertEqual(presets.orientation_after(now, presets.DESKTOP), "landscape")
        found = presets.changes(now, presets.DESKTOP)
        self.assertIn(presets.ORIENTATION, [one.key for one in found])

    def test_desktop_leaves_the_mounting_alone_where_vpinfe_turns_the_playfield(self) -> None:
        self.assertIsNone(presets.orientation_after(
            Now(True, turn=90, orientation="portrait"), presets.DESKTOP))

    def test_desktop_has_nothing_to_replace_when_the_mounting_is_landscape(self) -> None:
        self.assertIsNone(presets.orientation_after(Now(True), presets.DESKTOP))

    def test_cabinet_never_changes_the_mounting(self) -> None:
        self.assertIsNone(presets.orientation_after(
            Now(False, orientation="portrait"), presets.CABINET))

    def test_cabinet_takes_back_the_answer_desktop_gave(self) -> None:
        self.assertIs(presets.checked_after(Now(False, checked=True), presets.CABINET), False)

    def test_cabinet_leaves_an_unanswered_check_and_a_turned_playfield_alone(self) -> None:
        self.assertIsNone(presets.checked_after(Now(False), presets.CABINET))
        self.assertIsNone(presets.checked_after(Now(False, turn=90, checked=True),
                                                presets.CABINET))

    def test_apply_writes_the_mounting_with_the_answer(self) -> None:
        client = self._client()

        presets.apply(Now(True, playfield="fss", orientation="portrait"), presets.DESKTOP)

        client.put_config.assert_called_once_with({
            "presentation": {"cab_mode": False},
            "windows.playfield": {"rotation_checked": True, "orientation": "landscape"}})

    def test_undo_puts_the_mounting_back(self) -> None:
        client = self._client()

        presets.restore(Now(True, playfield="fss", orientation="portrait"), presets.DESKTOP)

        client.put_config.assert_called_once_with({
            "presentation": {"cab_mode": True},
            "windows.playfield": {"rotation_checked": False, "orientation": "portrait"}})

    def test_read_holds_the_stored_mounting(self) -> None:
        client = self._client()
        client.config_values.return_value = {"windows.playfield": {"orientation": "Portrait"}}
        client.config_schema.return_value = {}

        self.assertEqual(presets.read(None).orientation, "portrait")


class ChangesTests(unittest.TestCase):
    def test_only_the_settings_that_differ_are_listed(self) -> None:
        self.assertEqual([one.key for one in presets.changes(Now(False, "0", "l"),
                                                             presets.CABINET)],
                         [presets.CAB_MODE, presets.VIEW_MODE])
        self.assertEqual([one.key for one in presets.changes(Now(True, "0", "l"),
                                                             presets.CABINET)],
                         [presets.VIEW_MODE])

    def test_nothing_is_listed_for_the_preset_already_held(self) -> None:
        self.assertEqual(presets.changes(Now(True, "1", "l"), presets.CABINET), [])

    def test_a_launcher_on_desktop_never_fss_is_not_asked_to_change(self) -> None:
        self.assertEqual([one.key for one in presets.changes(Now(True, "2", "l", "desktop"),
                                                             presets.DESKTOP)],
                         [presets.CAB_MODE])

    def test_with_no_launcher_there_is_no_view_mode_row(self) -> None:
        self.assertEqual([one.key for one in presets.changes(Now(False), presets.CABINET)],
                         [presets.CAB_MODE])


class PlayfieldMediaTests(unittest.TestCase):
    def test_desktop_moves_standard_to_desktop_and_cabinet_moves_it_back(self) -> None:
        self.assertEqual(presets.playfield_after(Now(True, "1", "l", "table"), presets.DESKTOP),
                         "desktop")
        self.assertEqual(presets.playfield_after(Now(False, "0", "l", "desktop"),
                                                 presets.CABINET), "table")

    def test_a_choice_that_is_neither_end_is_left_alone(self) -> None:
        for preset in presets.PRESETS:
            self.assertIsNone(presets.playfield_after(Now(True, "1", "l", "fss"), preset))

    def test_nothing_changes_where_it_already_fits(self) -> None:
        self.assertIsNone(presets.playfield_after(Now(False, "0", "l", "desktop"),
                                                  presets.DESKTOP))
        self.assertIsNone(presets.playfield_after(Now(True, "1", "l", "table"),
                                                  presets.CABINET))

    def test_the_change_is_listed_with_the_other_two(self) -> None:
        found = presets.changes(Now(True, "1", "l", "table"), presets.DESKTOP)

        self.assertEqual([one.key for one in found],
                         [presets.CAB_MODE, presets.VIEW_MODE, presets.PLAYFIELD_MEDIA])
        self.assertEqual((found[-1].before, found[-1].after), ("Standard", "Desktop"))

    def test_it_never_decides_which_preset_matches(self) -> None:
        self.assertIs(presets.matching(Now(False, "0", "l", "table")), presets.DESKTOP)
        self.assertIs(presets.matching(Now(True, "1", "l", "desktop")), presets.CABINET)


class WritingTests(unittest.TestCase):
    def _client(self) -> mock.Mock:
        client = mock.Mock()
        patch = mock.patch.object(presets, "ApiClient", return_value=client)
        patch.start()
        self.addCleanup(patch.stop)
        return client

    def test_apply_writes_the_view_mode_only_where_it_differs(self) -> None:
        client = self._client()

        presets.apply(Now(True, "2", "vpx-1", "desktop"), presets.DESKTOP)

        client.put_config.assert_called_once_with({"presentation": {"cab_mode": False},
                                                   **CHECKED})
        client.write_launcher_config.assert_not_called()

    def test_apply_writes_both_when_both_differ(self) -> None:
        client = self._client()

        presets.apply(Now(False, "0", "vpx-1"), presets.CABINET)

        client.put_config.assert_called_once_with({"presentation": {"cab_mode": True}})
        client.write_launcher_config.assert_called_once_with(
            "vpx-1", {vpx.VIEW_MODE: "1"}, create=True)

    def test_apply_writes_playfield_media_with_cabinet_mode_in_one_patch(self) -> None:
        client = self._client()

        presets.apply(Now(True, "2", "vpx-1", "table"), presets.DESKTOP)

        client.put_config.assert_called_once_with({"presentation": {"cab_mode": False},
                                                   "media": {"playfield_variant": "desktop"},
                                                   **CHECKED})

    def test_apply_leaves_a_full_single_screen_choice_alone(self) -> None:
        client = self._client()

        presets.apply(Now(True, "2", "vpx-1", "fss"), presets.DESKTOP)

        client.put_config.assert_called_once_with({"presentation": {"cab_mode": False},
                                                   **CHECKED})

    def test_apply_for_cabinet_puts_a_desktop_playfield_back_to_standard(self) -> None:
        client = self._client()

        presets.apply(Now(False, "0", "vpx-1", "desktop"), presets.CABINET)

        client.put_config.assert_called_once_with({"presentation": {"cab_mode": True},
                                                   "media": {"playfield_variant": "table"}})

    def test_apply_leaves_auto_alone_both_ways(self) -> None:
        client = self._client()

        presets.apply(Now(False, "0", "vpx-1", "auto"), presets.CABINET)
        presets.apply(Now(True, "2", "vpx-1", "auto"), presets.DESKTOP)

        for call in client.put_config.call_args_list:
            self.assertNotIn("media", call.args[0])

    def test_undo_puts_back_the_playfield_media_that_was_there(self) -> None:
        client = self._client()

        presets.restore(Now(True, "2", "vpx-1", "table"), presets.DESKTOP)

        client.put_config.assert_called_once_with({"presentation": {"cab_mode": True},
                                                   "media": {"playfield_variant": "table"},
                                                   **UNCHECKED})

    def test_undo_does_not_write_a_playfield_media_apply_never_changed(self) -> None:
        client = self._client()

        presets.restore(Now(True, "2", "vpx-1", "fss"), presets.DESKTOP)

        client.put_config.assert_called_once_with({"presentation": {"cab_mode": True},
                                                   **UNCHECKED})

    def test_read_holds_the_playfield_media_stored_or_its_default(self) -> None:
        client = self._client()
        client.config_values.return_value = {"media": {"playfield_variant": "Desktop"}}
        client.config_schema.return_value = {}

        self.assertEqual(presets.read(None).playfield, "desktop")

        client.config_values.return_value = {}
        client.config_schema.return_value = [{"name": "media", "options": [
            {"key": "playfield_variant", "default": "table"}]}]

        self.assertEqual(presets.read(None).playfield, "table")

    def test_a_view_mode_that_cannot_be_written_says_cabinet_mode_already_changed(self) -> None:
        client = self._client()
        client.write_launcher_config.side_effect = RuntimeError("read only")

        with self.assertRaises(presets.ViewModeError):
            presets.apply(Now(False, "0", "vpx-1"), presets.CABINET)

        client.put_config.assert_called_once_with({"presentation": {"cab_mode": True}})

    def test_a_cabinet_mode_that_cannot_be_written_raises_as_it_is(self) -> None:
        client = self._client()
        client.put_config.side_effect = RuntimeError("refused")

        with self.assertRaises(RuntimeError) as caught:
            presets.apply(Now(False, "0", "vpx-1"), presets.CABINET)

        self.assertNotIsInstance(caught.exception, presets.ViewModeError)
        client.write_launcher_config.assert_not_called()

    def test_a_launcher_with_no_view_mode_stored_reads_as_desktop(self) -> None:
        client = self._client()
        client.config_values.return_value = {}
        client.config_schema.return_value = {}
        client.launcher_config.return_value = {"values": {}}

        self.assertEqual(presets.read("vpx-1").view, "0")

    def test_a_launcher_that_cannot_be_read_raises(self) -> None:
        client = self._client()
        client.config_values.return_value = {}
        client.config_schema.return_value = {}
        client.launcher_config.side_effect = RuntimeError("unreadable")

        with self.assertRaises(RuntimeError):
            presets.read("vpx-1")

    def test_undo_puts_back_the_view_mode_that_was_there(self) -> None:
        client = self._client()

        presets.restore(Now(True, "2", "vpx-1", "desktop"), presets.DESKTOP)
        client.put_config.assert_called_once_with({"presentation": {"cab_mode": True},
                                                   **UNCHECKED})
        client.write_launcher_config.assert_not_called()

        client.reset_mock()
        presets.restore(Now(False, "2", "vpx-1"), presets.CABINET)
        client.put_config.assert_called_once_with({"presentation": {"cab_mode": False}})
        client.write_launcher_config.assert_called_once_with(
            "vpx-1", {vpx.VIEW_MODE: "2"}, create=True)


if __name__ == "__main__":
    unittest.main()
