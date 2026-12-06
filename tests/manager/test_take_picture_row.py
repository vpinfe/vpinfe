"""The Input page says, under Take Picture, what stops it on this device."""

from __future__ import annotations

import unittest

from manager.settings import settings
from tests.support.catalogs import served

ABLE = {"available": True, "via": "wtype", "reason": None}
DEAF = {"available": False, "via": "",
        "reason": {"key": "keys.hear.no_input_group", "params": {}, "fix": "user",
                   "remedy": {"key": "keys.hear.join_input_group", "params": {}}}}
MUTE = {"available": False, "via": "",
        "reason": {"key": "keys.send.no_session", "params": {}, "fix": "none",
                   "remedy": None}}
BOUND = {"input": {"take_picture": "key:KeyP,pad:0/button:7"}}
PADS_ONLY = {"input": {"take_picture": "pad:0/button:7"}}


class FindingTests(unittest.TestCase):
    def test_a_device_that_hears_and_presses_says_nothing(self) -> None:
        self.assertEqual(settings.play_findings({"press": ABLE, "hear": ABLE}, BOUND), [])

    def test_keys_not_heard_matter_only_where_a_key_is_bound(self) -> None:
        found = {"press": ABLE, "hear": DEAF}

        self.assertEqual(settings.play_findings(found, {}), [])
        self.assertEqual(settings.play_findings(found, PADS_ONLY), [])
        said = settings.play_findings(found, BOUND)
        self.assertEqual([text for text, _ in said],
                         [served()["keys.hear.not_heard"]])
        self.assertIn(served()["keys.hear.join_input_group"], said[0][1])

    def test_a_device_that_cannot_pause_a_table_says_so_bound_or_not(self) -> None:
        said = settings.play_findings({"press": MUTE, "hear": ABLE}, {})

        self.assertEqual(said, [(served()["keys.send.not_sent"],
                                 served()["keys.send.no_session"])])

    def test_a_key_the_table_pauses_on_is_flagged_where_it_is_bound(self) -> None:
        found = {"press": ABLE, "hear": ABLE, "pause_keys": ["KeyP"]}

        said = settings.play_findings(found, BOUND)

        self.assertEqual([text for text, _ in said],
                         [served()["keys.pause.shared"].format(key="P")])
        self.assertEqual(said[0][1], served()["keys.pause.shared_fix"])
        self.assertEqual(settings.play_findings(found, PADS_ONLY), [])
        self.assertEqual(settings.play_findings(found, {}), [])
        self.assertEqual(settings.play_findings(
            found, {"input": {"take_picture": "key:KeyO"}}), [])

    def test_the_findings_go_on_take_picture_and_nowhere_else(self) -> None:
        drawn = settings.input_findings_for({"press": MUTE, "hear": ABLE})({})

        self.assertEqual(list(drawn), ["take_picture"])
        self.assertEqual(len(drawn["take_picture"]), 1)

    def test_a_finding_follows_what_is_mapped_now(self) -> None:
        for_play = settings.input_findings_for(
            {"press": ABLE, "hear": ABLE, "pause_keys": ["KeyP"]})

        self.assertEqual(len(for_play({"take_picture": ["key:KeyP"]})["take_picture"]), 1)
        self.assertEqual(for_play({"take_picture": ["pad:0/button:7"]})["take_picture"], ())
        self.assertEqual(for_play({"take_picture": []})["take_picture"], ())


if __name__ == "__main__":
    unittest.main()
