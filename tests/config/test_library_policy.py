"""What an install collects is the `library` section of its settings.

Four lists of what is switched off. Nothing else holds them: no file of their own, no
route of their own.
"""

from __future__ import annotations

import json
import unittest

from common.config.config_store import CONFIG_SCHEMA, SETTINGS_KEY, ConfigStore
from common.games.library_policy import LibraryPolicy
from tests.config.test_config_store import ConfigStoreTests


class LibraryPolicyTests(ConfigStoreTests):
    def setUp(self) -> None:
        super().setUp()
        self.store = ConfigStore(str(self.ini))
        self.policy = LibraryPolicy(self.store)

    def _saved(self) -> dict:
        return self._payload()[SETTINGS_KEY]["library"]

    def test_a_library_nobody_has_narrowed_collects_everything(self) -> None:
        """Empty in all of them, so a kind added in a later version arrives switched on."""
        self.assertEqual(self.policy.values(),
                         {"hidden_media_kinds": [], "shown_media_kinds": [],
                          "hidden_asset_kinds": [], "hidden_sources": [],
                          "hidden_checks": [], "source_order": []})

    def test_the_less_common_media_kinds_start_off_and_a_choice_either_way_wins(self) -> None:
        """Protects: (a) a new library starts on the short list and a choice is kept."""
        from common.games import library_policy

        values = self.policy.values()
        self.assertNotIn("topper", library_policy.media_kinds_on(values))
        self.assertIn("wheel", library_policy.media_kinds_on(values))

        values["shown_media_kinds"] = ["topper"]
        values["hidden_media_kinds"] = ["wheel"]
        on = library_policy.media_kinds_on(values)
        self.assertIn("topper", on)
        self.assertNotIn("wheel", on)

    def test_what_is_set_is_what_is_read_back(self) -> None:
        self.policy.set("hidden_media_kinds", ["loading", "audio"])

        self.assertEqual(self.policy.get("hidden_media_kinds"), ["loading", "audio"])

    def test_it_is_written_to_the_library_section_of_the_settings(self) -> None:
        self.policy.set("hidden_sources", ["vpuniverse"])

        self.assertEqual(self._saved()["hidden_sources"], ["vpuniverse"])

    def test_setting_one_leaves_the_others(self) -> None:
        self.policy.set("hidden_media_kinds", ["loading"])
        self.policy.set("hidden_sources", ["vpuniverse"])

        self.assertEqual(self.policy.get("hidden_media_kinds"), ["loading"])
        self.assertEqual(self.policy.get("hidden_sources"), ["vpuniverse"])

    def test_clearing_one_is_an_answer_rather_than_a_missing_one(self) -> None:
        """Empty means everything, so storing empty is how "collect it all" is said."""
        self.policy.set("hidden_asset_kinds", ["rom"])
        self.policy.set("hidden_asset_kinds", [])

        self.assertEqual(self.policy.get("hidden_asset_kinds"), [])
        self.assertEqual(self._saved()["hidden_asset_kinds"], [])

    def test_a_comma_string_reads_as_a_list(self) -> None:
        self.policy.set("hidden_media_kinds", "loading, audio")

        self.assertEqual(self.policy.get("hidden_media_kinds"), ["loading", "audio"])

    def test_it_refuses_a_key_that_is_not_a_library_policy(self) -> None:
        with self.assertRaises(ValueError):
            self.policy.set("game_root_dir", "/tables")

    def test_it_survives_being_reopened(self) -> None:
        self.policy.set("hidden_sources", ["vpsdb"])

        self.assertEqual(LibraryPolicy(ConfigStore(str(self.ini))).get("hidden_sources"),
                         ["vpsdb"])

    def test_no_file_of_its_own_is_written(self) -> None:
        self.policy.set("hidden_sources", ["vpsdb"])

        self.assertEqual(sorted(path.name for path in self.root.iterdir()),
                         ["vpinfe.json"])


class MovedFromGeneralTests(ConfigStoreTests):
    """The two lists a file written before this section still holds under `general`."""

    def _file_with(self, **held: list[str]) -> LibraryPolicy:
        ConfigStore(str(self.ini)).save()
        payload = self._payload()
        payload[SETTINGS_KEY]["general"].update(held)
        self.json.write_text(json.dumps(payload), encoding="utf-8")
        return LibraryPolicy(ConfigStore(str(self.ini)))

    def test_what_general_held_is_still_what_is_collected(self) -> None:
        policy = self._file_with(hidden_media_kinds=["loading", "audio"],
                                 hidden_asset_kinds=["rom"])

        self.assertEqual(policy.get("hidden_media_kinds"), ["loading", "audio"])
        self.assertEqual(policy.get("hidden_asset_kinds"), ["rom"])

    def test_the_next_save_writes_them_to_the_library_section(self) -> None:
        policy = self._file_with(hidden_media_kinds=["loading"])

        policy.set("hidden_sources", ["vpsdb"])

        saved = self._payload()[SETTINGS_KEY]
        self.assertEqual(saved["library"]["hidden_media_kinds"], ["loading"])
        self.assertNotIn("hidden_media_kinds", saved["general"])



class AnExistingLibraryKeepsEveryKindItShowsTests(ConfigStoreTests):
    """Protects: (a) an upgrade switches off no media kind a library showed.

    Only a library set up from new starts without the less common kinds.
    """

    def _kinds_on(self) -> set[str]:
        from common.games import library_policy
        from common.media.media_specs import media_label_map

        policy = LibraryPolicy(ConfigStore(str(self.ini)))
        self.assertTrue(set(media_label_map()) >= library_policy.DEFAULT_OFF)
        return library_policy.media_kinds_on(policy.values())

    def _everything(self) -> set[str]:
        from common.media.media_specs import media_label_map

        return set(media_label_map())

    def _written(self, schema: int | None, library: dict | None) -> None:
        payload: dict = {"settings": {"library": library} if library is not None else {}}
        if schema is not None:
            payload["schema"] = schema
        self.json.write_text(json.dumps(payload), encoding="utf-8")

    def test_a_3_1_file_with_no_saved_choice_shows_every_kind(self) -> None:
        self._written(4, None)
        self.assertEqual(self._kinds_on(), self._everything())

    def test_a_kind_that_is_on_with_no_file_for_it_stays_on(self) -> None:
        """Nothing here knows which files exist, which is the point: no library is read."""
        self._written(4, {"hidden_media_kinds": ""})
        self.assertIn("audio_launch", self._kinds_on())
        self.assertIn("rule_sheet", self._kinds_on())

    def test_a_saved_choice_is_kept_and_nothing_else_is_switched_off(self) -> None:
        self._written(4, {"hidden_media_kinds": ["logo", "topper"]})
        self.assertEqual(self._kinds_on(), self._everything() - {"logo", "topper"})

    def test_a_3_0_beta_file_is_an_existing_library_too(self) -> None:
        for schema in (2, 3):
            with self.subTest(schema=schema):
                self._written(schema, {"hidden_media_kinds": ["wheel"]})
                self.assertEqual(self._kinds_on(), self._everything() - {"wheel"})
                self.json.unlink()

    def test_a_2_x_ini_is_an_existing_library(self) -> None:
        self.ini.write_text("[Settings]\ntablerootdir = /tmp/t\n", encoding="utf-8")
        self.assertEqual(self._kinds_on(), self._everything())

    def test_a_kind_switched_off_after_the_upgrade_stays_off(self) -> None:
        self._written(4, None)
        store = ConfigStore(str(self.ini))
        LibraryPolicy(store).set("hidden_media_kinds", ["topper"])
        self.assertEqual(self._kinds_on(), self._everything() - {"topper"})
        self.assertEqual(self._payload()["schema"], CONFIG_SCHEMA)

    def test_a_new_library_starts_on_the_short_list_and_keeps_it(self) -> None:
        from common.games import library_policy

        short = self._everything() - library_policy.DEFAULT_OFF
        self.assertEqual(self._kinds_on(), short)
        self.assertEqual(self._kinds_on(), short, "a second start is not an upgrade")
        self.assertEqual(self._saved_library().get("shown_media_kinds", []), [])

    def _saved_library(self) -> dict:
        return self._payload()[SETTINGS_KEY]["library"]


if __name__ == "__main__":
    unittest.main()
