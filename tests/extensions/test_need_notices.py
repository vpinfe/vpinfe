"""Protects: (b) the promise to an extension that what it counts, shows on a launcher and
is told to skip or stop is only what it asked for.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from common import i18n
from common.extensions import contract, host, serving, store
from common.extensions.context import ExtensionUI
from common.service_errors import NotFoundError
from manager import extension_count
from manager.extensions import ext_notices
from tests.support.accepted import owner_accepts
from tests.support.identity import IDENTITY

MODULE = "tests.extensions.test_need_notices"
NAME = "noticing"
STATE: dict[str, Any] = {}


def noticing(ctx: Any) -> None:
    def skipped(covered: list[str], on: bool) -> None:
        STATE["calls"].append(("skip", covered, on))

    def stopped(on: bool) -> None:
        STATE["calls"].append(("stop", on))

    ctx.ui.section("updates", lambda: {}, title="Updates")
    ctx.ui.needs({
        "program": {"section": "updates", "counts": True, "launcher": True,
                    "skip": skipped, "stop": stopped},
        "plugins": {"section": "updates", "counts": True, "skip": skipped, "stop": stopped},
        "quiet": {"section": "updates"}},
        lambda: STATE["answer"])


def _installed(root: Path) -> Path:
    directory = root / NAME
    (directory / "i18n").mkdir(parents=True)
    (directory / "extension.json").write_text(json.dumps({
        "name": NAME, "display_name": "Noticing", "version": "1.0.0",
        "description": "Counts what it has waiting, for the tests that need it.",
        "requires_platform": contract.PLATFORM_ABI, **IDENTITY,
        "capabilities": ["ui:mount"], "scopes": []}), encoding="utf-8")
    (directory / "i18n" / "en.json").write_text(json.dumps({
        "need.program.label": "Program {count}",
        "need.program.chip": "Program {count} is out",
        "need.program.says": "Newer: {names}",
        "need.program.names": "Program, newer",
        "need.program.skip": "Skip This Version",
        "need.program.launcher.label": "Version",
        "need.program.launcher.line": "Update Available",
        "need.program.launcher.button": "See Update",
        "need.plugins.label": "{count} Plugin Updates",
        "need.plugins.chip": "{count} plugin updates",
        "need.quiet.label": "Something"}), encoding="utf-8")
    (directory / "__init__.py").write_text(
        f"from {MODULE} import noticing as register\n", encoding="utf-8")
    return directory


class Declaring(unittest.TestCase):
    def test_counting_or_showing_a_need_asks_for_the_skip_and_stop_it_is_called_with(self) -> None:
        for how in ({"counts": True}, {"launcher": True},
                    {"counts": True, "skip": lambda covered, on: None}):
            with self.subTest(how=how), \
                    self.assertRaisesRegex(contract.ContractError, "skip and stop"):
                ExtensionUI(NAME, True).needs({"a": {"section": "x", **how}}, lambda: [])

    def test_a_skip_or_stop_that_is_not_a_function_is_refused(self) -> None:
        with self.assertRaisesRegex(contract.ContractError, "not a function"):
            ExtensionUI(NAME, True).needs({"a": {"section": "x", "skip": "no"}}, lambda: [])


class Reading(unittest.TestCase):
    def setUp(self) -> None:
        owner_accepts(self)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.registry = host.Registry(store.ExtensionStore(Path(tmp.name)))
        self.addCleanup(self.registry.clear)
        self.addCleanup(i18n.disown, f"ext.{NAME}")
        STATE.clear()
        STATE.update(answer=[], calls=[])
        self.record = self.registry.load(_installed(Path(tmp.name) / "installed"))
        self.assertEqual(self.record.state, host.LOADED, self.record.error)

    def raised(self) -> list[dict]:
        return serving.needs_read(self.record)

    def test_a_kind_that_counts_carries_its_words_and_the_launchers_it_names(self) -> None:
        STATE["answer"] = [{"kind": "program", "count": 1, "token": "RC4",
                            "launchers": ["vpx-1"], "names": ["Program RC4"]}]

        (one,) = self.raised()

        self.assertEqual(
            (one["counts"], one["chip"], one["names_line"], one["launchers"],
             one["launcher_label"], one["launcher_line"], one["launcher_button"],
             one["handled"], one["skip"]),
            (True, "Program 1 is out", "Program, newer", ["vpx-1"], "Version",
             "Update Available", "See Update", True, "Skip This Version"))

    def test_the_names_and_a_value_for_each_launcher_reach_the_words_and_the_row(self) -> None:
        STATE["answer"] = [{"kind": "program", "count": 1, "token": "RC4",
                            "launchers": ["vpx-1"], "names": ["RC4"],
                            "values": {"vpx-1": "RC3"}}]

        (one,) = self.raised()

        self.assertEqual((one["says"], one["launcher_values"]),
                         ("Newer: RC4", {"vpx-1": "RC3"}))

    def test_a_kind_that_did_not_ask_is_not_counted_or_put_on_a_panel(self) -> None:
        STATE["answer"] = [{"kind": "quiet", "count": 2, "token": "x"}]

        (one,) = self.raised()

        self.assertEqual([key for key in ("counts", "launchers", "handled") if key in one], [])

    def test_the_menu_count_adds_only_what_extensions_counted(self) -> None:
        STATE["answer"] = [{"kind": "program", "count": 1, "token": "RC4"},
                           {"kind": "plugins", "count": 2, "token": "a"},
                           {"kind": "quiet", "count": 5, "token": "x"}]
        counted = ext_notices.counted(self.raised())

        mark = extension_count.mark_of({"notices": counted})

        self.assertEqual(mark.count if mark else 0, 3)
        self.assertEqual(ext_notices.chips(counted, NAME), "Program 1 is out and 2 plugin updates")

    def test_a_panel_gets_only_the_needs_that_name_its_launcher(self) -> None:
        STATE["answer"] = [{"kind": "program", "count": 1, "token": "RC4",
                            "launchers": ["vpx-1"]}]

        raised = self.raised()

        self.assertEqual(len(ext_notices.for_launcher(raised, "vpx-1")), 1)
        self.assertEqual(ext_notices.for_launcher(raised, "vpx-2"), [])

    def test_skip_and_stop_reach_the_extension_and_can_be_taken_back(self) -> None:
        serving.need_handled(self.record, "program", "skip", ["RC4"], True)
        serving.need_handled(self.record, "program", "skip", ["RC4"], False)
        serving.need_handled(self.record, "plugins", "stop", [], False)

        self.assertEqual(STATE["calls"], [("skip", ["RC4"], True), ("skip", ["RC4"], False),
                                          ("stop", False)])

    def test_a_kind_with_nothing_to_skip_is_refused(self) -> None:
        with self.assertRaises(NotFoundError):
            serving.need_handled(self.record, "quiet", "skip", [], True)


if __name__ == "__main__":
    unittest.main()
