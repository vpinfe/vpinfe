"""Protects: (a) a program or plugin copy an extension keeps is put back or deleted only by an
id its latest listing holds, and never while a table plays; (b) the `ctx.backups` promise
an extension relies on.

Core words and asks; the extension holds the files, so the calls it is handed are the only
way anything of its changes.
"""

from __future__ import annotations

from typing import Any, cast

from common.backups import copies as backup_copies
from common.backups import places as backup_places
from common.extensions import copies
from common.extensions.context import (
    ContractError,
    ExtensionBackups,
    ExtensionFiles,
    ExtensionUI,
    check_backups,
)
from manager.backups import backup_cleanup
from tests.api.test_backups import BackupsCase


class _Dialog:
    def ask(self, step: str = "") -> dict[str, Any]:
        return {}


COPY = {"id": "a", "kind": "program", "name": "Example 1.0", "taken": "2026-12-23T10:00:00Z",
        "size": 395, "subject": "main", "kept": "Until the next update"}


class Keeping(BackupsCase):
    def setUp(self) -> None:
        super().setUp()
        copies.clear()
        self.addCleanup(copies.clear)
        self.held: list[dict[str, Any]] = [dict(COPY)]
        self.calls: list[tuple[str, str]] = []
        self.refusal: Exception | None = None
        self.replaced: Any = None
        ExtensionBackups("ext").contribute(self.listed, self.restored, self.deleted)

    def listed(self) -> list[dict[str, Any]]:
        return list(self.held)

    def restored(self, own: str) -> Any:
        self.calls.append(("restore", own))
        if self.refusal:
            raise self.refusal
        return self.replaced

    def deleted(self, own: str) -> None:
        self.calls.append(("delete", own))
        if self.refusal:
            raise self.refusal
        self.held = [one for one in self.held if one["id"] != own]

    def ids(self) -> list[str]:
        return [one["id"] for one in self.listing() if one["subject_kind"] == "extension"]


class Listing(Keeping):
    def test_its_copies_are_listed_in_its_words_with_no_file(self) -> None:
        one = next(one for one in self.listing() if one["subject_kind"] == "extension")

        self.assertEqual(
            ("program", "Example 1.0", "ext:main", "Until the next update", "", 395, ""),
            (one["kind"], one["subject_name"], one["subject_id"], one["kept"], one["path"],
             one["size"], one["reason"]))

    def test_a_copy_that_gives_no_reason_shows_none(self) -> None:
        one = next(one for one in self.listing() if one["subject_kind"] == "extension")

        self.assertEqual("", one["reason"])

    def test_the_listing_narrows_to_what_it_is_a_copy_of(self) -> None:
        self.held.append({**COPY, "id": "b", "name": "Example 2.0", "subject": "other"})

        said = self.client.get("/backups", params={"subject_kind": "extension",
                                                   "subject_id": "ext:other"}).json()

        self.assertEqual(["Example 2.0"], [one["subject_name"] for one in said["copies"]])
        self.assertEqual(1, len(said["copies"]))

    def test_a_copy_that_breaks_the_contract_is_left_out_not_the_listing(self) -> None:
        self.held += [{**COPY, "id": "bad", "kind": "driver"},
                      {**COPY, "id": "worse", "size": -1},
                      {**COPY, "id": "a"}, {**COPY, "id": "x", "color": "red"}]

        with self.assertLogs("vpinfe.common.extensions.copies", "WARNING"):
            self.assertEqual(["a"], [one.id for one in copies.listing("ext")])

    def test_whatever_a_copy_holds_it_costs_only_itself(self) -> None:
        self.held += [cast("dict[str, Any]", {**COPY, "id": "key", 1: "x"}),
                      {**COPY, "id": "year", "taken": "0001-01-01T00:00:00+01:00"},
                      {**COPY, "id": "bytes", "name": "bad\udcff"},
                      {**COPY, "id": "a"}]

        with self.assertLogs("vpinfe.common.extensions.copies", "WARNING"):
            self.assertEqual(["a"], [one.id for one in copies.listing("ext")])

    def test_an_id_reaches_the_extension_as_it_gave_it(self) -> None:
        self.held = [{**COPY, "id": "build 3 "}]

        self.assertEqual(["build 3 "], [one.id for one in copies.listing("ext")])

    def test_a_listing_that_raises_lists_nothing_and_the_page_still_reads(self) -> None:
        ExtensionBackups("ext").contribute(self.broken, self.restored, self.deleted)

        with self.assertLogs("vpinfe.common.extensions.copies", "ERROR"):
            self.assertEqual([], self.ids())

    def broken(self) -> list[dict[str, Any]]:
        raise RuntimeError("down")

    def test_an_extension_that_stops_takes_its_copies_with_it(self) -> None:
        copies.forget("ext")

        self.assertEqual([], self.ids())

    def test_clean_up_leaves_them_alone(self) -> None:
        rows = [{"within": False, "subject_kind": "extension", "written_by": "",
                 "gone": False, "reason": "update", "taken": "2020-01-01T00:00:00Z",
                 "kind": "program"}]

        found = backup_cleanup.members(rows, {"yours": 1, "automatic": 1})

        self.assertEqual([], [one for group in found.values() for one in group])


class Handing(Keeping):
    def id_of_ext(self) -> str:
        return self.ids()[0]

    def test_restore_is_handed_to_the_extension_with_its_own_id(self) -> None:
        response = self.client.post(f"/backups/{self.id_of_ext()}/restore")

        self.assertEqual((200, [("restore", "a")]), (response.status_code, self.calls))

    def test_what_it_replaced_comes_back_as_the_way_to_undo(self) -> None:
        self.held.append({**COPY, "id": "before", "reason": "restore"})
        self.replaced = ["before"]

        said = self.client.post(f"/backups/{self.id_of_ext()}/restore").json()

        self.assertEqual(["Example 1.0"], [one["subject_name"] for one in said["kept"]])

    def test_an_answer_that_is_not_ids_is_no_undo_and_the_restore_stands(self) -> None:
        self.replaced = True

        response = self.client.post(f"/backups/{self.id_of_ext()}/restore")

        self.assertEqual((200, []), (response.status_code, response.json()["kept"]))

    def test_restore_waits_while_a_table_plays(self) -> None:
        self.playing = True

        response = self.client.post(f"/backups/{self.id_of_ext()}/restore")

        self.assertEqual((409, []), (response.status_code, self.calls))

    def test_an_id_the_extension_never_listed_reaches_nothing(self) -> None:
        made = backup_places.make_extension_id("ext", "forged")

        for call in (lambda: self.client.post(f"/backups/{made}/restore"),
                     lambda: self.client.delete(f"/backups/{made}")):
            self.assertEqual(404, call().status_code)
        self.assertEqual([], self.calls)

    def test_an_id_that_is_no_longer_listed_reaches_nothing(self) -> None:
        one = self.id_of_ext()
        self.held.clear()

        self.assertEqual(404, self.client.post(f"/backups/{one}/restore").status_code)
        self.assertEqual([], self.calls)

    def test_a_refusal_is_the_reason_the_person_reads(self) -> None:
        self.refusal = RuntimeError("the file is in use")

        response = self.client.post(f"/backups/{self.id_of_ext()}/restore")

        self.assertIn("the file is in use", response.text)
        self.assertGreaterEqual(response.status_code, 400)

    def test_delete_is_handed_to_the_extension(self) -> None:
        response = self.client.delete(f"/backups/{self.id_of_ext()}")

        self.assertEqual((200, [("delete", "a")], []),
                         (response.status_code, self.calls, self.ids()))

    def test_a_note_cannot_be_written_on_one(self) -> None:
        response = self.client.patch(f"/backups/{self.id_of_ext()}", json={"note": "x"})

        self.assertGreaterEqual(response.status_code, 400)


class Contract(Keeping):
    def test_the_dialog_an_extension_names_rides_on_each_of_its_copies(self) -> None:
        ExtensionBackups("ext").contribute(self.listed, self.restored, self.deleted,
                                           dialog="restore")

        one = next(one for one in self.listing() if one["subject_kind"] == "extension")

        self.assertEqual("restore", one["dialog"])

    def test_a_dialog_the_extension_never_offers_is_refused(self) -> None:
        ui = ExtensionUI("ext", allowed=True)
        backups = ExtensionBackups("ext")
        backups.contribute(self.listed, self.restored, self.deleted, dialog="restore")
        with self.assertRaises(ContractError):
            check_backups(ui, backups)

        ui.action("restore", _Dialog(), hidden=True)

        check_backups(ui, backups)

    def test_the_folder_is_inside_backups_and_needs_fs_write(self) -> None:
        with self.assertRaises(ContractError):
            ExtensionBackups("ext", ExtensionFiles("ext", True, False)).folder()

        held = ExtensionBackups("ext", ExtensionFiles("ext", True, True)).folder()

        self.assertEqual(self.config / "backups" / "extension-copies" / "ext", held)
        self.assertTrue(held.is_dir())

    def test_it_wants_three_calls(self) -> None:
        with self.assertRaises(ContractError):
            ExtensionBackups("ext").contribute(self.listed, None, self.deleted)  # type: ignore[arg-type]

    def test_the_kinds_are_the_ones_backups_names(self) -> None:
        self.assertEqual(copies.KINDS, (backup_copies.KIND_PROGRAM, backup_copies.KIND_PLUGIN))
