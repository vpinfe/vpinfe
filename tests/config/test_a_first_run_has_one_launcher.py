"""Protects: (c) a first run wrote the shipped launcher twice, so Setup could not finish; (a) the
clean-up of an install that has the pair keeps any copy somebody changed or uses.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from common.config import paths
from common.config.config_store import CONFIG_SCHEMA, ConfigStore
from common.games import launchers  # noqa: F401  (registers the launcher list's rules)


def _launcher(launcher_id: str, **changes: object) -> dict:
    return {"id": launcher_id, "app": "vpx", "name": "Visual Pinball X", "enabled": True,
            "owns_ini": False, "tables": [], "settings": {}, **changes}


class FirstRunTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ini = Path(self.tmp.name) / "vpinfe.ini"
        self.json = Path(self.tmp.name) / "vpinfe.json"
        self.enterContext(patch.object(paths, "VPINFE_INI_PATH", self.ini))
        launchers.forget_types()
        self.addCleanup(launchers.forget_types)

    def _launchers(self) -> list[dict]:
        return json.loads(self.json.read_text(encoding="utf-8"))["launchers"]

    def _stored_with(self, items: list[dict], schema: int) -> None:
        self.json.write_text(json.dumps({"schema": schema, "settings": {},
                                         "launchers": items}), encoding="utf-8")

    def test_a_fresh_install_writes_one_launcher(self) -> None:
        ConfigStore(str(self.ini))

        self.assertEqual([one["name"] for one in self._launchers()], ["Visual Pinball X"])

    def test_a_fresh_install_still_has_one_after_it_is_read_again(self) -> None:
        ConfigStore(str(self.ini))
        ConfigStore(str(self.ini))

        self.assertEqual(len(self._launchers()), 1)

    def test_an_unchanged_pair_is_cut_to_one(self) -> None:
        self._stored_with([_launcher("a"), _launcher("b")], CONFIG_SCHEMA - 1)

        ConfigStore(str(self.ini))

        self.assertEqual([one["id"] for one in self._launchers()], ["a"])

    def test_the_copy_that_holds_the_visual_pinball_path_stays(self) -> None:
        self._stored_with(
            [_launcher("a"), _launcher("b", settings={"bin_path": "the program"})],
            CONFIG_SCHEMA - 1)

        ConfigStore(str(self.ini))

        [kept] = self._launchers()
        self.assertEqual((kept["id"], kept["settings"]["bin_path"]), ("b", "the program"))

    def test_a_copy_with_a_table_on_it_stays(self) -> None:
        self._stored_with([_launcher("a"), _launcher("b", tables=["Taxi"])], CONFIG_SCHEMA - 1)

        ConfigStore(str(self.ini))

        self.assertEqual([one["id"] for one in self._launchers()], ["b"])

    def test_two_copies_somebody_changed_both_stay(self) -> None:
        self._stored_with([_launcher("a", settings={"bin_path": "/one"}),
                           _launcher("b", settings={"bin_path": "/two"})], CONFIG_SCHEMA - 1)

        ConfigStore(str(self.ini))

        self.assertEqual([one["id"] for one in self._launchers()], ["a", "b"])

    def test_launchers_with_different_names_are_left_alone(self) -> None:
        self._stored_with([_launcher("a"), _launcher("b", name="Visual Pinball X (older)")],
                          CONFIG_SCHEMA - 1)

        ConfigStore(str(self.ini))

        self.assertEqual([one["id"] for one in self._launchers()], ["a", "b"])

    def test_a_file_already_at_this_generation_is_not_cleaned_again(self) -> None:
        self._stored_with([_launcher("a"), _launcher("b")], CONFIG_SCHEMA)

        ConfigStore(str(self.ini))

        self.assertEqual([one["id"] for one in self._launchers()], ["a", "b"])


if __name__ == "__main__":
    unittest.main()
