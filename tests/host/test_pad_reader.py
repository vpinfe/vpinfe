"""Protects: (d) a pad button bound to Take Picture or Back still answers while a table runs on
a Mac drawn with WebKit, once, and no pad is read for a recording or an engine that does not
need it. Nothing here reads a real pad.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

from common import events
from common.config import input_registry
from common.devices import browser_engine
from common.host import launch_state, pad_reader, system_pads


def pad(*down: int, size: int = 8) -> dict:
    return {"id": "pad", "axes": [], "buttons": [i in down for i in range(size)]}


class WantedTests(unittest.TestCase):
    def test_a_button_bound_to_take_picture_is_heard_with_the_actions_that_answer_it(self) -> None:
        self.assertEqual(
            pad_reader.wanted({"take_picture": ["pad:0/button:3"], "back": ["pad:0/button:4"]}),
            {3: ["take_picture"], 4: ["back"]})

    def test_a_button_bound_to_both_presses_both(self) -> None:
        self.assertEqual(
            pad_reader.wanted({"take_picture": ["pad:0/button:3"], "back": ["pad:1/button:3"]}),
            {3: ["take_picture", "back"]})

    def test_nothing_is_heard_unless_take_picture_has_a_pad_button(self) -> None:
        self.assertEqual(pad_reader.wanted({"back": ["pad:0/button:4"]}), {})
        self.assertEqual(pad_reader.wanted({"take_picture": ["key:KeyP"]}), {})
        self.assertEqual(pad_reader.wanted({}), {})

    def test_a_hold_a_chord_and_an_axis_are_not_a_press(self) -> None:
        self.assertEqual(pad_reader.wanted({
            "take_picture": ["pad:0/button:3@hold:500", "chord(pad:0/button:1+pad:0/button:2)",
                             "pad:0/axis:1"]}), {})

    def test_a_standard_layout_button_is_listened_for_apart_from_the_numbered_ones(self) -> None:
        bound = {"take_picture": ["pad:standard/button:6"], "back": ["pad:standard/button:1",
                                                                      "pad:0/button:2"]}

        self.assertEqual(pad_reader.wanted(bound), {2: ["back"]})
        self.assertEqual(pad_reader.wanted_standard(bound), {6: ["take_picture"], 1: ["back"]})

    def test_a_standard_button_alone_is_enough_to_listen(self) -> None:
        self.assertEqual(
            pad_reader.wanted_standard({"take_picture": ["pad:standard/button:6@hold:500",
                                                         "pad:standard/button:7"]}),
            {7: ["take_picture"]})
        self.assertEqual(pad_reader.wanted_standard({"back": ["pad:standard/button:1"]}), {})


class ReaderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.pressed: list[tuple[str, str]] = []
        self.reader = pad_reader.Reader(
            {3: ["take_picture"], 4: ["back"]},
            press=lambda action, *, source: self.pressed.append((action, source)))

    def test_a_button_going_down_presses_what_it_is_bound_to(self) -> None:
        self.reader.changed([pad()])
        self.reader.changed([pad(3)])

        self.assertEqual(self.pressed, [("take_picture", pad_reader.SOURCE)])

    def test_a_button_held_down_presses_once(self) -> None:
        self.reader.changed([pad(3)])
        self.reader.changed([pad(3)])
        self.reader.changed([pad(3, 5)])

        self.assertEqual(len(self.pressed), 1)

    def test_letting_go_and_pressing_again_is_another_press(self) -> None:
        for held in ((3,), (), (3,)):
            self.reader.changed([pad(*held)])

        self.assertEqual(len(self.pressed), 2)

    def test_a_button_nobody_bound_presses_nothing(self) -> None:
        self.reader.changed([pad(5)])

        self.assertEqual(self.pressed, [])

    def test_either_pad_presses_the_button(self) -> None:
        self.reader.changed([pad(), pad()])
        self.reader.changed([pad(), pad(4)])

        self.assertEqual(self.pressed, [("back", pad_reader.SOURCE)])

    def test_a_pad_that_goes_away_forgets_what_it_held(self) -> None:
        self.reader.changed([pad(3)])
        self.reader.changed([])
        self.reader.changed([pad(3)])

        self.assertEqual(len(self.pressed), 2)

    def test_it_starts_and_stops_the_pads_it_is_given(self) -> None:
        source = mock.Mock()
        reader = pad_reader.Reader({3: ["take_picture"]}, source=lambda changed: source)

        reader.start()
        source.start.assert_called_once_with()
        reader.stop()
        source.stop.assert_called_once_with()
        reader.stop()
        source.stop.assert_called_once_with()


class _Element:
    def __init__(self, down: bool) -> None:
        self.down = down

    def isPressed(self) -> bool:  # noqa: N802 - the framework's own name
        return self.down


class _SystemPad:
    """A GameController pad with the named elements held down. An extra button is named in
    `held` as `extra:<its GameController name>`; one the pad has but is not held is in `has`."""

    NAMES = ("buttonA", "buttonB", "buttonX", "buttonY", "leftShoulder", "rightShoulder",
             "leftTrigger", "rightTrigger", "buttonMenu", "leftThumbstickButton",
             "rightThumbstickButton")

    def __init__(self, *down: str, extended: bool = True, has: tuple[str, ...] = ()) -> None:
        self.held = set(down)
        self.extended = extended
        self.has = set(has) | {one[len("extra:"):] for one in down if one.startswith("extra:")}

    def extendedGamepad(self):  # noqa: N802
        return self if self.extended else None

    def dpad(self):
        return mock.Mock(**{name: mock.Mock(return_value=_Element(f"dpad {name}" in self.held))
                            for name in ("up", "down", "left", "right")})

    def physicalInputProfile(self):  # noqa: N802
        if not self.has:
            raise AttributeError("physicalInputProfile")
        return mock.Mock(**{"buttons.return_value": {
            name: _Element(f"extra:{name}" in self.held) for name in self.has}})

    def __getattr__(self, name: str):
        if name in self.NAMES:
            return lambda: _Element(name in self.held)
        if name in ("buttonOptions", "buttonHome"):
            return lambda: None
        raise AttributeError(name)


class SystemPadTests(unittest.TestCase):
    def test_a_pads_buttons_are_numbered_as_the_standard_layout_numbers_them(self) -> None:
        state = system_pads.buttons([_SystemPad("buttonA", "buttonMenu", "dpad left")])

        self.assertEqual([i for i, held in enumerate(state[0]["buttons"]) if held], [0, 9, 14])

    def test_a_pad_reports_the_standard_layout_and_every_extra_whatever_it_lacks(self) -> None:
        state = system_pads.buttons([_SystemPad()])

        self.assertEqual(len(state[0]["buttons"]), 17 + len(system_pads.EXTRAS))

    def test_the_share_button_is_the_one_after_the_standard_layout(self) -> None:
        state = system_pads.buttons([_SystemPad("extra:" + system_pads.SHARE_NAME)])

        self.assertEqual([i for i, held in enumerate(state[0]["buttons"]) if held], [17])
        self.assertEqual(system_pads.SHARE, 17)

    def test_an_extra_button_has_the_same_number_on_every_pad(self) -> None:
        for number, name in enumerate(system_pads.EXTRAS, start=17):
            state = system_pads.buttons([_SystemPad(f"extra:{name}"), _SystemPad(f"extra:{name}")])

            for pad in state:
                self.assertEqual([i for i, held in enumerate(pad["buttons"]) if held], [number],
                                 name)

    def test_a_pad_reports_only_up_to_the_extra_it_has(self) -> None:
        held = system_pads.extras_of(_SystemPad(has=("Paddle 2",)))

        self.assertEqual(system_pads.pressed_extras(held),
                         [False] * (system_pads.EXTRAS.index("Paddle 2") + 1))
        self.assertEqual(system_pads.pressed_extras(system_pads.extras_of(_SystemPad())), [])

    def test_every_extra_has_a_word_to_read_it_by(self) -> None:
        for number in range(17, 17 + len(system_pads.EXTRAS)):
            self.assertNotIn("Button", input_registry.pad_name(number).split()[:1], number)
        self.assertEqual(input_registry.pad_name(17 + len(system_pads.EXTRAS)),
                         f"Button {17 + len(system_pads.EXTRAS)}")

    def test_a_pad_with_no_standard_layout_is_left_out(self) -> None:
        self.assertEqual(system_pads.buttons([_SystemPad(extended=False)]), [])


class SystemSourceTests(unittest.TestCase):
    def test_each_line_the_process_writes_is_the_pads_as_they_are_now(self) -> None:
        heard: list = []
        source = pad_reader.SystemSource(heard.append)
        process = mock.Mock(stdout=iter([
            '{"pads": [{"buttons": [true]}]}\n', "not json\n", '{"other": 1}\n',
            '{"pads": []}\n']))

        source._read(process)

        self.assertEqual(heard, [[{"buttons": [True]}], []])

    def test_a_process_that_cannot_start_is_not_a_launch_failure(self) -> None:
        source = pad_reader.SystemSource(lambda _pads: None)

        with mock.patch.object(pad_reader.subprocess, "Popen", side_effect=OSError("no")), \
                self.assertLogs(pad_reader.logger, "ERROR"):
            source.start()
            source.stop()

    def test_stopping_closes_its_input_so_the_process_ends(self) -> None:
        source = pad_reader.SystemSource(lambda _pads: None)
        process = mock.Mock(stdout=iter(()))

        with mock.patch.object(pad_reader.subprocess, "Popen", return_value=process):
            source.start()
            source.stop()

        process.stdin.close.assert_called_once_with()
        process.kill.assert_not_called()

    def test_a_frozen_build_starts_itself_with_the_flag(self) -> None:
        with mock.patch.object(system_pads.sys, "frozen", True, create=True):
            self.assertEqual(system_pads.command()[1:], [system_pads.FLAG])
        self.assertEqual(system_pads.command()[1:], ["-m", "common.host.system_pads"])

    def test_it_runs_from_the_source_root_so_the_module_is_found_from_anywhere(self) -> None:
        root = Path(system_pads.working_directory() or "")

        self.assertTrue((root / "common" / "host" / "system_pads.py").is_file())
        with mock.patch.object(system_pads.sys, "frozen", True, create=True):
            self.assertIsNone(system_pads.working_directory())


class TwoSourcesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.pressed: list[str] = []
        self.now = 0.0
        self.reader = pad_reader.Reader(
            {3: ["take_picture"]}, clock=lambda: self.now,
            press=lambda action, *, source: self.pressed.append(action))

    def test_a_usb_pad_and_a_system_pad_are_not_each_others_pad(self) -> None:
        self.reader.changed([pad(3)], pad_reader.USB)
        self.reader.changed([pad()], pad_reader.SYSTEM)

        self.assertEqual(self.pressed, ["take_picture"])
        self.reader.changed([pad()], pad_reader.USB)
        self.now = 5.0
        self.reader.changed([pad(3)], pad_reader.USB)

        self.assertEqual(len(self.pressed), 2)

    def test_one_pad_heard_by_both_sources_presses_once(self) -> None:
        self.reader.changed([pad(3)], pad_reader.USB)
        self.now = 0.01
        self.reader.changed([pad(3)], pad_reader.SYSTEM)

        self.assertEqual(self.pressed, ["take_picture"])

    def test_the_same_pad_pressed_again_later_is_another_press(self) -> None:
        self.reader.changed([pad(3)], pad_reader.SYSTEM)
        self.reader.changed([pad()], pad_reader.SYSTEM)
        self.now = 1.0
        self.reader.changed([pad(3)], pad_reader.SYSTEM)

        self.assertEqual(len(self.pressed), 2)

    def test_a_standard_binding_is_answered_by_a_system_pad_and_not_by_a_usb_one(self) -> None:
        reader = pad_reader.Reader(
            {}, standard={6: ["take_picture"]},
            press=lambda action, *, source: self.pressed.append(action))

        reader.changed([pad(6)], pad_reader.USB)
        self.assertEqual(self.pressed, [])
        reader.changed([pad(6)], pad_reader.SYSTEM)
        self.assertEqual(self.pressed, ["take_picture"])

    def test_both_sources_are_started_and_stopped_together(self) -> None:
        with mock.patch.object(pad_reader, "UsbSource") as usb, \
                mock.patch.object(pad_reader, "SystemSource") as system:
            sources = pad_reader.Sources(lambda *_a, **_k: None)
            sources.start()
            sources.stop()

        for one in (usb.return_value, system.return_value):
            one.start.assert_called_once_with()
            one.stop.assert_called_once_with()


class WhileATableRunsTests(unittest.TestCase):
    def setUp(self) -> None:
        pad_reader.reset_for_tests()
        self.addCleanup(pad_reader.reset_for_tests)
        self.made: list = []
        test = self

        class Reader:
            def __init__(self, listening, **_kwargs):
                self.listening = listening
                self.state = "made"
                test.made.append(self)

            def start(self):
                self.state = "started"

            def stop(self):
                self.state = "stopped"

        self.engine = mock.patch.object(pad_reader.browser_engine, "in_use",
                                        return_value=browser_engine.WEBKIT)
        for patch in (mock.patch.object(pad_reader, "Reader", Reader), self.engine,
                      mock.patch.object(pad_reader, "_bound", return_value={
                          "take_picture": ["pad:0/button:3"], "back": ["pad:0/button:4"]})):
            patch.start()
            self.addCleanup(patch.stop)
        pad_reader.register()

    def test_it_listens_from_launch_to_exit(self) -> None:
        events.emit(events.TABLE_LAUNCHED, source=launch_state.SOURCE_FRONTEND)

        self.assertEqual([one.state for one in self.made], ["started"])
        self.assertEqual(self.made[0].listening, {3: ["take_picture"], 4: ["back"]})

        events.emit(events.TABLE_EXITED, source=launch_state.SOURCE_FRONTEND)

        self.assertEqual(self.made[0].state, "stopped")

    def test_a_recording_is_not_listened_to(self) -> None:
        events.emit(events.TABLE_LAUNCHED, source=launch_state.SOURCE_CAPTURE)

        self.assertEqual(self.made, [])

    def test_chrome_keeps_the_page_answering_so_nothing_is_read(self) -> None:
        with mock.patch.object(pad_reader.browser_engine, "in_use",
                               return_value=browser_engine.CHROMIUM):
            events.emit(events.TABLE_LAUNCHED, source=launch_state.SOURCE_FRONTEND)

        self.assertEqual(self.made, [])

    def test_a_launch_that_follows_another_stops_the_first(self) -> None:
        events.emit(events.TABLE_LAUNCHED, source=launch_state.SOURCE_FRONTEND)
        events.emit(events.TABLE_LAUNCHED, source=launch_state.SOURCE_FRONTEND)

        self.assertEqual([one.state for one in self.made], ["stopped", "started"])


if __name__ == "__main__":
    unittest.main()
