"""Files It Plays: the file types a Generic launcher plays as tables."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from nicegui import ui

from common.apps import file_types
from common.failures import why
from common.i18n import t
from manager.kit import confirm, offload, panel, tag_chips, undo, verbs
from manager.kit.data import Library
from manager.kit.on_page import on_page

logger = logging.getLogger("vpinfe.manager.workbench.launcher_types")


def held_types(launcher: dict[str, Any]) -> list[str]:
    return list((launcher.get("settings") or {}).get(file_types.KEY) or [])


def notes(kind: str, launcher: dict[str, Any], found: dict[str, Any]) -> list[tuple[str, str]]:
    """What is worth knowing about one listed type, as (line, hint) pairs."""
    said: list[tuple[str, str]] = []
    for app in found.get("apps") or []:
        if app.get("id") != "generic" and kind in (app.get("suffixes") or []):
            said.append((t("manager.launcher_types.already_played", kind=kind,
                           app=app.get("name") or ""),
                         t("manager.launcher_types.already_played_hint")))
    if kind in (found.get("not_usually_a_table") or []):
        said.append((t("manager.launcher_types.also_read", kind=kind), ""))
    sharing = [launcher if one.get("launcher_id") == launcher["launcher_id"] else one
               for one in found.get("launchers") or [] if one.get("app") == launcher["app"]]
    sharing = [one for one in sharing if kind in held_types(one)]
    first = next((one for one in sharing if one.get("enabled", True)), None)
    for other in sharing:
        if other.get("launcher_id") == launcher["launcher_id"]:
            continue
        mine = first is not None and first.get("launcher_id") == launcher["launcher_id"]
        said.append((t("manager.launcher_types.shared_first" if mine
                       else "manager.launcher_types.shared_later", kind=kind,
                       name=(first if not mine and first else other).get("display_name") or ""),
                     ""))
    return said


def entries(library: Library, launcher: dict[str, Any], found: dict[str, Any],
            save: Callable[[Any], Awaitable[bool]], field: dict[str, Any]) -> list[Any]:
    """The rows: the chips, then a line for each listed type that has something to say."""
    listed = held_types(launcher)
    notes_here = panel.region(lambda: draw_notes(launcher, found))
    chips: dict[str, tag_chips.Picker] = {}
    held = {"types": list(listed)}

    def show(types: list[str]) -> None:
        chips["picker"].set_options(list(types), value=list(types))

    def draw_chips() -> None:
        with ui.column().classes("w-full min-w-0 gap-1"):
            picker = tag_chips.Picker(list(listed), value=list(listed), looks={}, adds=True) \
                .classes("w-full min-w-0")
            chips["picker"] = picker
            problem = ui.label(t("manager.launcher_types.bad_type")) \
                .classes("manager-help text-negative")
            problem.set_visibility(False)

            @on_page
            async def changed(event: Any) -> None:
                before = held["types"]
                wanted = [str(one) for one in event.value or []]
                if wanted == before:
                    return
                cleaned = file_types.clean(wanted)
                refused = len(cleaned) < len({one.strip().lower() for one in wanted})
                problem.set_visibility(refused)
                if cleaned == before:
                    show(before)
                    return
                for kind in (one for one in cleaned if one not in before):
                    if kind in (found.get("not_usually_a_table") or []) \
                            and not await confirm.ask(
                                t("manager.launcher_types.read_every", kind=kind),
                                detail=t("manager.launcher_types.read_every_detail",
                                         kind=kind),
                                confirm=t("manager.launcher_types.add_anyway"),
                                icon=verbs.ADD, danger=False):
                        show(before)
                        return
                await apply(before, cleaned)

            picker.on_value_change(changed)

    @on_page
    async def apply(before: list[str], types: list[str]) -> None:
        gone = [one for one in before if one not in types]
        count = sum(int((found.get("type_tables") or {}).get(one) or 0) for one in gone)
        if not await save(types):
            show(before)
            return
        held["types"] = list(types)
        show(types)
        notes_here.refill()
        added = [one for one in types if one not in before]
        if not added and not gone:
            return
        try:
            await offload.io(library.refresh_library)
        except Exception as exc:  # noqa: BLE001 - the types are saved; a reload can be asked for
            ui.notify(t("manager.launcher_types.reload_failed"), caption=why(exc),
                      type="warning")
            return
        if added:
            ui.notify(t("manager.launcher_types.looking", kinds=", ".join(added)),
                      type="positive")
            return

        @on_page
        async def reverse() -> None:
            await save(before)
            held["types"] = list(before)
            await offload.io(library.refresh_library)
            show(before)
            notes_here.refill()

        undo.offer(t("manager.launcher_types.left", count=count, kinds=", ".join(gone)),
                   reverse)

    rows: list[Any] = [(field["label"], draw_chips)]
    if field.get("description"):
        rows.append(panel.note(field["description"]))
    rows.append((panel.ASIDE, notes_here))
    return rows


def draw_notes(launcher: dict[str, Any], found: dict[str, Any]) -> None:
    with ui.column().classes("w-full min-w-0 gap-0"):
        for kind in held_types(launcher):
            for line, hint in notes(kind, launcher, found):
                panel.line(line, hint=hint)
