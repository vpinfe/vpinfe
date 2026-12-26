"""The extensions this install has and the ones the VPinFE Extension List offers, in one grid.

An entry is the pair of what is installed (`record`, from the registry) and what the list
says (`listed`); either may be missing. Nothing here decides what an extension may do - that
is `common.extensions` - this page shows it and runs the acts the list allows.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from nicegui import background_tasks, run, ui

from common.extensions import host
from common.failures import why
from common.i18n import t
from common.security import accepted
from manager.extensions import ext_mark, ext_notices, ext_page, ext_sections
from manager.kit import (
    busy,
    confirm,
    deeplink,
    grid,
    offload,
    panel,
    states,
    verbs,
    views,
    when,
)
from manager.kit.data import Library
from manager.kit.failed_together import Failures
from manager.kit.on_page import on_page
from manager.overview import needs
from manager.security import accept
from manager.settings import settings

logger = logging.getLogger("vpinfe.manager.extensions.extensions")

SCOPE = ext_page.LIST_SCOPE

RELEASE_NEWER, RELEASE_CURRENT, RELEASE_NONE, RELEASE_UNSUPPORTED = (
    "newer", "current", "none", "unsupported")
RELEASE_UNREACHABLE, RELEASE_GIT, RELEASE_UNCHECKED = "unreachable", "git", "unchecked"

ON, UPDATE, OFF, FAILED, CHANGED, NOT_TRUSTED, NOT_INSTALLED = (
    "on", "update", "off", "failed", "changed", "not_trusted", "not_installed")

STATUS = states.Table(
    covers=t("manager.extensions.status.help"),
    states=(
        states.State(ON, t("word.on"), t("manager.extensions.status.on"), tone=states.ACCENT),
        states.State(UPDATE, t("manager.extensions.update_available"),
                     t("manager.extensions.status.update"), tone=states.WARN),
        states.State(OFF, t("word.off"), t("manager.extensions.status.off")),
        states.State(FAILED, t("manager.ext_page.failed"),
                     t("manager.extensions.status.failed"), tone=states.BAD),
        states.State(CHANGED, t("manager.extensions.changed"),
                     t("manager.extensions.status.changed"), tone=states.BAD),
        states.State(NOT_TRUSTED, t("manager.ext_page.not_trusted_chip"),
                     t("manager.extensions.status.not_trusted"), tone=states.BAD),
        states.State(NOT_INSTALLED, t("manager.extensions.not_installed"),
                     t("manager.extensions.status.not_installed"), tone=states.QUIET)))

# An extension that does not come with VPinFE or from its list. A copy is one that stands in
# for a name VPinFE ships or lists, which is the case that needs the plainer word.
UNOFFICIAL, COPY = "unofficial", "copy"
TRUST = states.Table(
    covers=t("manager.extensions.trust.help"),
    states=(
        states.State(UNOFFICIAL, t("manager.ext_page.unofficial_chip"),
                     t("manager.extensions.trust.unofficial"), tone=states.WARN),
        states.State(COPY, t("manager.extensions.unofficial_copy"),
                     t("manager.extensions.trust.copy"), tone=states.WARN)),
    blank=states.State("", t("manager.extensions.official"),
                       t("manager.extensions.trust.official")))

_PANEL_TIER = {ON: "on", UPDATE: "warn", OFF: "off", FAILED: "bad", CHANGED: "bad",
               NOT_TRUSTED: "bad", NOT_INSTALLED: "off", UNOFFICIAL: "warn", COPY: "warn"}

COLUMNS: list[dict[str, Any]] = [
    grid.identifier("name", t("word.name"), 320, subtitle="said", help=grid.NO_HELP,
                    picture="picture", glyph=ext_mark.PICTURE_GLYPH),
    STATUS.column("status", t("word.status"), 170),
    TRUST.column("trust", t("manager.extensions.trust"), 150),
    grid.column("version", t("word.version"), 110, help=grid.NO_HELP),
    grid.column("updated", t("manager.extensions.updated"), 150,
                help=t("manager.extensions.updated.help"), **when.cell("updated")),
    grid.column("repository", t("manager.extensions.repository"), 280, help=grid.NO_HELP),
]
_ALL = [one["field"] for one in COLUMNS]
_SHOWN = tuple(one for one in _ALL if one != "repository")

VIEWS: dict[str, list[str] | views.Preset] = {
    "manager.view.everything": views.Preset(
        columns=_SHOWN),
    "manager.view.extensions_installed": views.Preset(
        columns=_SHOWN,
        filters={"status": {"values": [ON, UPDATE, OFF, FAILED, CHANGED, NOT_TRUSTED]}}),
    "manager.view.updates": views.Preset(
        columns=_SHOWN, filters={"status": {"values": [UPDATE]}}),
    ext_page.AVAILABLE_VIEW: views.Preset(
        columns=_SHOWN, filters={"status": {"values": [NOT_INSTALLED]}}),
}


# -- what an entry is -----------------------------------------------------------


def entries_of(records: list[dict[str, Any]], listing: dict[str, Any]) -> list[dict[str, Any]]:
    """Every installed extension and every listed one, once, with what each says."""
    listed = {str(one["name"]): one for one in listing.get("entries") or []}
    releases = listing.get("releases") or {}
    where, checked = str(listing.get("list") or ""), bool(listing.get("checked"))
    found = [{"name": str(one["name"]), "record": one, "listed": listed.get(str(one["name"])),
              "release": releases.get(str(one["name"])), "list": where, "checked": checked}
             for one in records]
    held = {one["name"] for one in found}
    found += [{"name": name, "record": None, "listed": one, "release": None, "list": where,
               "checked": checked}
              for name, one in listed.items() if name not in held]
    return sorted(found, key=lambda one: shown(one).lower())


@on_page
async def load(library: Library, *, check: bool = False
               ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The entries and the list as it stands. With `check` the list is fetched again; when
    that fails the one already kept is read instead and the failure is said."""
    records = await offload.io(library.extensions)
    try:
        listing = await offload.io(library.extension_list, check)
    except Exception as exc:  # noqa: BLE001 - the page shows what it has, never 500s
        if check:
            ui.notify(t("manager.extensions.check_failed"), caption=why(exc), type="negative")
        else:
            logger.warning("manager: the extension list could not be read: %s", why(exc))
        listing = {}
        if check:
            try:
                listing = await offload.io(library.extension_list, False)
            except Exception:  # noqa: BLE001
                logger.warning("manager: the kept extension list could not be read",
                               exc_info=True)
    return await _noticed(library, entries_of(records, listing)), listing


async def _noticed(library: Library, found: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each entry with what its extension says it has waiting, which is nothing where that
    cannot be read: the rest of the page stands without it."""
    try:
        raised = await offload.io(library.extension_needs)
    except Exception:  # noqa: BLE001 - the notice is an extra
        logger.debug("manager: could not read what extensions count", exc_info=True)
        return found
    return [{**one, "notice": ext_notices.chips(raised, one["name"]),
             "notice_need": ext_notices.opening(raised, one["name"])} for one in found]


def shown(entry: dict[str, Any]) -> str:
    record, listed = entry["record"] or {}, entry["listed"] or {}
    return str(record.get("display_name") or listed.get("display_name") or entry["name"])


def _official(record: dict[str, Any]) -> bool:
    """VPinFE stands behind it: it ships with VPinFE or came from the list and is still on
    it."""
    return accepted.is_official(str(record.get("origin"))) and not record.get("left_list")


def status(entry: dict[str, Any]) -> str:
    record, listed = entry["record"], entry["listed"] or {}
    if record is None:
        return NOT_INSTALLED
    if not _official(record) and not (record.get("trust") or {}).get("accepted"):
        return CHANGED if record.get("origin") == accepted.CHANGED else NOT_TRUSTED
    if listed.get("update") or (_release(entry).get("state") == RELEASE_NEWER
                                and not _official(record)):
        return UPDATE
    state = record.get("state")
    if state == host.LOADED:
        return ON
    if state in (host.FAILED, host.DISABLED):
        return FAILED
    return OFF


def trust_state(entry: dict[str, Any]) -> str:
    record = entry["record"]
    if record is None or _official(record):
        return ""
    return COPY if record.get("origin") == accepted.REPLACES else UNOFFICIAL


def stopped(entry: dict[str, Any]) -> bool:
    return status(entry) in (CHANGED, NOT_TRUSTED)


def _release(entry: dict[str, Any]) -> dict[str, Any]:
    """What the author's repository said about an extension added by hand, or nothing."""
    return entry.get("release") or {}


def version_of(entry: dict[str, Any]) -> str:
    """The version on disk where an update has been taken, which runs from the next start."""
    record, listed = entry["record"] or {}, entry["listed"] or {}
    return str(_release(entry).get("installed") or record.get("version")
               or listed.get("version") or "")


def repository_of(entry: dict[str, Any]) -> str:
    """The repository address: the list's for a listed extension, the manifest's otherwise."""
    record, listed = entry["record"] or {}, entry["listed"] or {}
    return str(listed.get("url") or record.get("source") or "")


def help_of(entry: dict[str, Any]) -> str:
    """Where its help is: the manifest's `home`, else the README in its repository."""
    return str((entry["record"] or {}).get("home") or "") or panel.readme_page(
        repository_of(entry))


def _picture(entry: dict[str, Any]) -> str:
    record = entry["record"] or {}
    if not record.get("picture_shown"):
        return ""
    return f"/api/v1/extensions/{entry['name']}/picture?v={version_of(entry)}"


def rows(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [when.said(_row(one), "updated") for one in entries]


def description_of(entry: dict[str, Any]) -> str:
    """The line under the name, in the grid and over the panel alike."""
    record, listed = entry["record"] or {}, entry["listed"] or {}
    return str(record.get("description") or listed.get("description") or "")


def author_of(entry: dict[str, Any]) -> str:
    record, listed = entry["record"] or {}, entry["listed"] or {}
    return str(record.get("author") or listed.get("author") or "")


def _row(entry: dict[str, Any]) -> dict[str, Any]:
    listed = entry["listed"] or {}
    return {"id": entry["name"], "name": shown(entry), "picture": _picture(entry),
            "said": entry.get("notice") or description_of(entry),
            "status": status(entry), "trust": trust_state(entry),
            "version": version_of(entry), "updated": str(listed.get("updated") or ""),
            "repository": (ext_mark.source_shown(repository_of(entry))
                           if repository_of(entry) else "")}


# -- the page ---------------------------------------------------------------------


def build(library: Library, state: dict[str, Any],
          on_select: Callable[[dict | None], Any], redraw: Callable[[], None]) -> None:
    body = ui.column().classes("w-full grow min-h-0 gap-0")
    busy.fill(body, lambda: _fill(library, state, on_select, redraw, body, check=False))


def _checked_said(listing: dict[str, Any]) -> str:
    stamp = str(listing.get("checked") or "")
    return t("manager.extensions.checked", when=when.ago(stamp)) if stamp else ""


def _extensions_said(shown_count: int, total: int) -> str:
    if shown_count == total:
        return t("manager.extensions.extensions", count=total)
    return t("manager.extensions.extensions_of", shown=shown_count, count=total)


async def _fill(library: Library, state: dict[str, Any],
                on_select: Callable[[dict | None], Any], redraw: Callable[[], None],
                body: Any, check: bool) -> None:
    # Deferred: `games` imports `workbench.all_settings`, and `workbench.rail` imports this
    # module for its sections.
    from manager.library.games import view_control

    try:
        found, listing = await load(library, check=check)
    except Exception as exc:  # noqa: BLE001 - this page says why, never 500s
        body.clear()
        with body:
            panel.facts(ui, [panel.intro(t("manager.extensions.read_failed"), hint=why(exc))])
        return
    recount = state.get("recount_extensions")
    if check and callable(recount):
        await recount()

    built = rows(found)
    by_id = {row["id"]: row for row in built}
    by_name = {one["name"]: one for one in found}
    body.clear()
    with body:
        with ui.row().classes("w-full items-center gap-2 px-3 py-2 mb-2 shrink-0 "
                              "manager-panel manager-grid-bar"):
            bar = panel.grid_bar()
            wire_views, _picker, showing, describe = view_control(
                library, SCOPE, VIEWS, _ALL, COLUMNS, bar=bar)
            describe()
            with bar.top, panel.bar_end():
                search = panel.search(t("manager.extensions.search"))
            with bar.tally():
                count = ui.label(_extensions_said(len(built), len(built))) \
                    .classes("text-xs manager-label")
                checked = ui.label(_checked_said(listing)).classes("text-xs manager-label")
                show_selection = panel.selection_menu(
                    t("manager.extensions.menu"), lambda: grid.selection(table),
                    lambda chosen: acts_on(chosen),
                    lambda: table.run_grid_method("deselectAll"))
                panel.refresh(lambda: _fill(library, state, on_select, redraw, body, check=True),
                              t("manager.extensions.check_updates"))

        async def on_header_context(col_id: str | None) -> None:
            await grid.header_menu(menu, table, COLUMNS, col_id)

        async def redrawn() -> None:
            redraw()

        def acts_on(rows_on: list[dict[str, Any]]) -> list[panel.Verb]:
            chosen = [by_name[str(one["id"])] for one in rows_on if str(one["id"]) in by_name]
            return acts(library, chosen, redrawn) if chosen else []

        picked: list[dict[str, Any]] = []
        showing_rows = {"rows": len(built)}

        def said() -> str:
            if picked:
                return grid.selection_said(table, len(picked), t(
                    "manager.extensions.selected", picked=len(picked),
                    shown=showing_rows["rows"]))
            return _extensions_said(showing_rows["rows"], len(by_id))

        def on_selected(rows_selected: list[dict[str, Any]]) -> None:
            picked[:] = rows_selected
            show_selection(bool(rows_selected))
            count.text = said()

        def fill(row: dict | None) -> None:
            if row is None or str(row.get("id") or "") not in by_name:
                menu.clear()
                return
            on = grid.menu_rows(table, row)
            panel.verb_menu(
                menu, shown(by_name[str(row["id"])]) if len(on) == 1
                else t("manager.extensions.extensions", count=len(on)),
                panel.for_selection(acts_on(on), len(on)))

        with ui.element("div").classes("w-full grow min-h-0 flex flex-col"):
            table = grid.build(COLUMNS, built, SCOPE, on_selected, fill, on_header_context,
                               view_of=showing)
            menu = ui.context_menu()
        grid.on_row_focus(SCOPE, lambda event: on_select(by_id.get(grid.focused_row(event))))

        async def counted() -> None:
            seen = await table.run_grid_method("getDisplayedRowCount")
            showing_rows["rows"] = seen if isinstance(seen, int) else len(by_id)
            count.text = said()

        table.on("modelUpdated", counted)

        async def refresh_rows() -> None:
            now, again = await load(library)
            by_name.clear()
            by_name.update({one["name"]: one for one in now})
            grid.replace_rows(table, built, by_id, rows(now), lambda _row: True)
            count.text = said()
            checked.text = _checked_said(again)

        state["refresh_extensions"] = refresh_rows
        wire_views(table)
        search.on_value_change(
            lambda: table.run_grid_method("setGridOption", "quickFilterText",
                                          search.value or ""))


@on_page
async def changed(context: dict[str, Any]) -> None:
    """The grid's row, this panel and the rail, after an act changed the extension. The rail
    is read again because what is running decides which pages an extension adds to it."""
    state = context["state"]
    try:
        refresh = state.get("refresh_extensions")
        if callable(refresh):
            await refresh()
        for step in ("read_extensions", "refresh_shell"):
            again = state.get(step)
            if callable(again):
                await again()
        await context["rebuild"]()
    except Exception as exc:  # noqa: BLE001 - VPinFE may be restarting; the page says so
        ui.notify(t("manager.extensions.read_failed"), caption=why(exc), type="negative")


def refiller(context: dict[str, Any]) -> Callable[[], Any]:
    """What the pieces in `ext_page` call to draw the panel again, from code that is not
    async."""
    return lambda: background_tasks.create(on_page(changed)(context),
                                           name="manager-extension-refill")


# -- the panel ----------------------------------------------------------------------


def _open_device() -> None:
    ui.navigate.to("/manager?" + deeplink.query(
        {"view": "settings", "settings_page": settings.IDENTITY}))


def _findings(entry: dict[str, Any], library: Library, again: Callable[[], Any],
              refill: Callable[[], None]) -> list[Callable[[], None]]:
    record = entry["record"]
    if record is None:
        return []
    if status(entry) == CHANGED and entry["listed"]:
        count = len((record.get("trust") or {}).get("changed_files") or [])
        fix = panel.action(t("manager.extensions.reinstall"),
                           lambda: _each(entry_run(library, "install_extension"), [entry],
                                         "manager.extensions.reinstalled",
                                         "manager.extensions.reinstall_failed", again),
                           icon=verbs.FETCH, hint=t("manager.extensions.reinstall.help"))
        return [ext_page.finding(t("manager.extensions.changed_line", count=count),
                                 t("manager.extensions.changed_detail"), fix)]
    found = ext_page.findings(record, _open_device, refill)
    if record.get("left_list"):
        found.append(ext_page.finding(t("manager.extensions.left_line"),
                                      t("manager.extensions.left_detail")))
    return found


def entry_run(library: Library, method: str) -> Callable[[str], Any]:
    return getattr(library, method)


async def _asked(library: Library, record: dict[str, Any] | None) -> list[dict[str, Any]]:
    """What this running extension asks for that a setting answers and that it worded for its
    own page, one row for each."""
    if record is None:
        return []
    try:
        raised = await offload.io(library.extension_needs)
    except Exception:  # noqa: BLE001 - the notice is an extra, the page stands without it
        logger.debug("manager: could not read what %s asks for", record.get("name"),
                     exc_info=True)
        return []
    return [one for one in raised if one.get("extension") == record.get("name")
            and one.get("opens") == "setting" and one.get("line") and one.get("button")]


def _asks(asked: list[dict[str, Any]], record: dict[str, Any] | None,
          state: dict[str, Any]) -> list[Callable[[], None]]:
    """A strip under the header for each, whose button opens the setting that answers it."""
    out = []
    for one in asked:
        async def go(setting: str = str(one["to"])) -> None:
            await state["open_on"](needs.Opens("extensions", keys={
                "extension": str((record or {}).get("name") or ""),
                "section": ext_page.SETTINGS_RAIL, ext_page.FOCUS_FIELD: setting}))

        out.append(ext_page.finding(str(one["line"]), "", panel.action(
            str(one["button"]), go, icon=verbs.LOCK, hint=str(one.get("says") or ""))))
    return out


def _notice_value(entry: dict[str, Any], state: dict[str, Any]) -> Callable[[], None]:
    """What the extension has waiting, as a chip, with a button to where it deals with it."""
    one = entry.get("notice_need") or {}

    async def go() -> None:
        await state["open_on"](needs.Opens("extensions", keys={
            "extension": str(entry["name"]),
            "section": ext_sections.SECTION_PREFIX + str(one.get("to") or "")}))

    def draw() -> None:
        with ui.row().classes("items-center gap-2"):
            panel.state(str(entry["notice"]), "warn")()
            if one.get("button"):
                panel.action(str(one["button"]), go, icon=verbs.GO, inline=True,
                             hint=panel.NO_HINT)()

    return draw


async def details(context: dict[str, Any]) -> None:
    entry = context["extension"]
    library = context["library"]
    record = entry["record"]
    listed = entry["listed"] or {}
    refill = refiller(context)

    async def again() -> None:
        await changed(context)

    @on_page
    async def check() -> None:
        try:
            await offload.io(library.extension_list, True)
        except Exception as exc:  # noqa: BLE001 - the kept list stays what the panel reads
            ui.notify(t("manager.extensions.check_failed"), caption=why(exc), type="negative")
            return
        recount = context["state"].get("recount_extensions")
        if callable(recount):
            await recount()
        await again()

    asked = await _asked(library, record)

    with ui.column().classes("gap-0 manager-form w-full min-w-0"):
        entries: list[tuple[Any, ...]] = []
        entries += [(panel.FULL, one) for one in _findings(entry, library, again, refill)]
        entries += [(panel.FULL, one) for one in _asks(asked, record, context["state"])]
        if entry.get("notice"):
            entries.append((t("manager.extensions.notice"),
                            _notice_value(entry, context["state"])))
        if record is not None:
            entries.append(ext_page.enabled_row(record, refill))
        entries.append((t("manager.extensions.updates"),
                        _updates_value(library, entry, again, check)))
        if record is not None and _runs_later(entry):
            entries.append(panel.note(t("manager.extensions.runs_later",
                                        version=version_of(entry))))
        entries.append((t("manager.extensions.trust"), _trust_value(entry)))
        if version_of(entry):
            entries.append((t("word.version"), version_of(entry)))
        author = str((record or {}).get("author") or listed.get("author") or "")
        if author:
            entries.append((t("word.author"), author))
        if repository_of(entry):
            entries.append((t("word.links"), panel.links(
                (t("word.help"), help_of(entry)),
                (t("word.source_code"), repository_of(entry)))))
        if listed.get("updated"):
            entries.append((t("manager.extensions.updated"), when.ago(listed["updated"])))
        if listed.get("needs"):
            entries.append((t("manager.extensions.made_for"),
                            t("manager.extensions.made_for_value", version=listed["needs"])))
        if trust_state(entry) and (record or {}).get("path"):
            entries.append((t("manager.ext_page.folder_path"),
                            panel.path_value(str(record["path"]))))
        entries += _about_entries(record or {})
        pins = [str(one) for one in (record or {}).get("dependencies") or []]
        if pins:
            entries.append((panel.HEADING, t("manager.ext_page.dependencies")))
            entries += ext_page.dependency_rows(pins)
        if record is not None:
            reached = ext_page.reported_rows(
                record, t("manager.ext_page.reach_help") if trust_state(entry)
                else t("manager.extensions.reach_listed")
                if not record.get("comes_with_vpinfe") else "")
            if reached:
                entries.append((panel.HEADING, t("manager.extensions.reach")))
                entries += reached
        foot = _foot(entry)
        if foot:
            entries.append(panel.note(foot))
        panel.facts(ui, entries)


def _about_entries(record: dict[str, Any]) -> list[tuple[Any, ...]]:
    """What the thing the extension connects to is, under its own heading: the line its
    manifest gives and where it is on the web. Nothing where it gives neither."""
    said, site = str(record.get("about") or ""), str(record.get("about_site") or "")
    if not said and not site:
        return []
    entries: list[tuple[Any, ...]] = [(panel.HEADING, t(
        "manager.extensions.about", name=str(record.get("display_name") or record.get("name")
                                             or "")))]
    if said:
        entries.append(panel.intro(said))
    if site:
        shown_site = site.split("//", 1)[-1].rstrip("/")
        entries.append((t("word.website"), panel.links((shown_site, site))))
    return entries


def _foot(entry: dict[str, Any]) -> str:
    record = entry["record"]
    if record is None:
        return ""
    if record.get("comes_with_vpinfe"):
        return t("manager.extensions.shipped_foot")
    if not record.get("from_list"):
        return t("manager.extensions.folder_foot")
    return ""


async def settings_section(context: dict[str, Any]) -> None:
    record = context["extension"]["record"] or {}
    refill = refiller(context)
    found = await ext_page.read(record)
    with ui.column().classes("gap-0 manager-form w-full"):
        panel.facts(ui, ext_page.settings_entries(
            record, found, refill, str(context["state"].pop(ext_page.FOCUS_FIELD, "") or "")))


def has_settings(context: dict[str, Any]) -> bool:
    return bool((context["extension"]["record"] or {}).get("has_settings"))


async def actions_section(context: dict[str, Any]) -> None:
    record = context["extension"]["record"] or {}
    with ui.column().classes("gap-0 manager-form w-full"):
        panel.facts(ui, ext_page.action_entries(record, refiller(context),
                                                context.get("state")))


def has_actions(context: dict[str, Any]) -> bool:
    record = context["extension"]["record"] or {}
    return bool(ext_page.unplaced(record) or ext_page.unlisted_fillers(record))


def _runs_later(entry: dict[str, Any]) -> bool:
    """An update has put a different version on disk than the one running now."""
    installed = str(_release(entry).get("installed") or "")
    return bool(installed) and installed != str((entry["record"] or {}).get("version") or "")


def _said(text: str, tip: str) -> Callable[[], None]:
    def draw() -> None:
        ui.label(text).classes("manager-fact-value truncate min-w-0").tooltip(tip)

    return draw


def _site(address: str) -> str:
    return "GitHub" if address == "github.com" else address


def _release_value(library: Library, entry: dict[str, Any], again: Callable[[], Any],
                   ) -> Callable[[], Any] | str:
    """The Updates row of an extension added by hand: what its author's repository says."""
    release = _release(entry)
    state, where = str(release.get("state") or ""), str(release.get("host") or "")
    ask = panel.action(
        t("manager.extensions.check_updates"),
        lambda: check_one(library, entry, again), icon=verbs.REFRESH, inline=True,
        hint=t("manager.extensions.check_asks",
               repo=ext_mark.source_shown(str(release.get("address") or ""))))
    if state == RELEASE_GIT:
        return _said(t("manager.extensions.git_updated"), t("manager.extensions.git_tip"))
    if state == RELEASE_CURRENT:
        return t("manager.extensions.current")
    if state == RELEASE_NONE:
        return _said(t("manager.extensions.no_releases"), t("manager.extensions.no_releases_tip"))
    if state == RELEASE_UNSUPPORTED:
        return _said(t("manager.extensions.host_unsupported", host=where),
                     t("manager.extensions.no_updates_tip"))
    if state == RELEASE_UNREACHABLE:
        def unreachable() -> None:
            with ui.row().classes("items-center gap-2 no-wrap"):
                _said(t("manager.extensions.unreachable", host=where),
                      t("manager.extensions.unreachable_tip"))()
                ask()
        return unreachable
    if state == RELEASE_NEWER:
        def newer() -> None:
            with ui.row().classes("items-center gap-2 no-wrap"):
                panel.state(t("manager.extensions.update_available"), "warn")()
                panel.action(t("manager.extensions.update_to", version=release.get("version")),
                             lambda: update_one(library, entry, again), icon=verbs.UPDATE,
                             inline=True, hint=panel.NO_HINT)()
                if release.get("page"):
                    panel.link_out(t("manager.extensions.whats_new"), to=str(release["page"]),
                                   hint=str(release["page"]), rel="noopener noreferrer")()
        return newer

    def unchecked() -> None:
        with ui.row().classes("items-center gap-2 no-wrap"):
            ask()
    return unchecked


def _updates_value(library: Library, entry: dict[str, Any], again: Callable[[], Any],
                   check: Callable[[], Any]) -> Callable[[], Any] | str:
    record, listed = entry["record"], entry["listed"] or {}
    if record is not None and _release(entry):
        return _release_value(library, entry, again)
    if record is None:
        def install() -> None:
            panel.action(t("manager.extensions.install"),
                         lambda: _each(entry_run(library, "install_extension"), [entry],
                                       "manager.extensions.installed",
                                       "manager.extensions.install_failed", again),
                         icon=verbs.FETCH, inline=True,
                         hint=t("manager.extensions.install.help"))()
        return install
    if listed.get("update"):
        def newer() -> None:
            with ui.row().classes("items-center gap-2 no-wrap"):
                panel.state(t("manager.extensions.update_available"), "warn")()
                panel.action(t("manager.extensions.update_to", version=listed.get("version")),
                             lambda: _each(entry_run(library, "install_extension"), [entry],
                                           "manager.extensions.updated_to",
                                           "manager.extensions.update_failed", again),
                             icon=verbs.UPDATE, inline=True, hint=panel.NO_HINT)()
        return newer
    if listed:
        return t("manager.extensions.current")
    if entry["checked"]:
        return t("manager.extensions.not_listed")

    def ask() -> None:
        with ui.row().classes("items-center gap-2 no-wrap"):
            panel.action(t("manager.extensions.check_updates"), check, icon=verbs.REFRESH,
                         inline=True, hint=panel.NO_HINT)()
    return ask


def _trust_value(entry: dict[str, Any]) -> Callable[[], Any] | str:
    record = entry["record"] or {}
    kind = trust_state(entry)
    if not kind:
        return t("manager.extensions.trust_shipped") if record.get("comes_with_vpinfe") \
            else t("manager.extensions.trust_listed")
    if record.get("left_list"):
        where = t("manager.extensions.trust_left")
    elif record.get("origin") == accepted.CHANGED:
        where = t("manager.extensions.trust_changed")
    elif kind == COPY:
        where = t("manager.extensions.trust_copy")
    else:
        where = t("manager.extensions.trust_folder")
    return panel.state(TRUST.word(kind), _PANEL_TIER[kind], beside=where,
                       hint=t("manager.ext_page.unofficial_tip"), glyph=ext_mark.GLYPH)


# -- acts ----------------------------------------------------------------------------


def acts(library: Library, entries: list[dict[str, Any]],
         after: Callable[[], Any]) -> list[panel.Verb]:
    """What can be done to these extensions: what the list can give, and what can be taken
    away. An extension nothing offered it for is turned off with its switch, not here."""
    absent = [one for one in entries if one["record"] is None and one["listed"]]
    newer = [one for one in entries if one["record"] and (one["listed"] or {}).get("update")
             and _official(one["record"])]
    broken = [one for one in entries if status(one) == CHANGED and one["listed"]]
    installed = [one for one in entries if one["record"] and one["record"].get("from_list")]
    reverting = [one for one in installed if one["record"].get("comes_with_vpinfe")]
    removable = [one for one in installed if one not in reverting]
    install = entry_run(library, "install_extension")
    replaced = [one for one in entries if _release(one).get("previous")]
    offered: list[panel.Verb] = []
    if absent:
        offered.append(panel.Verb(
            t("manager.extensions.install"),
            lambda: _each(install, absent, "manager.extensions.installed",
                          "manager.extensions.install_failed", after), icon=verbs.FETCH))
    if newer:
        offered.append(panel.Verb(
            t("manager.extensions.update"),
            lambda: _each(install, newer, "manager.extensions.updated_to",
                          "manager.extensions.update_failed", after), icon=verbs.UPDATE))
    if broken:
        offered.append(panel.Verb(
            t("manager.extensions.reinstall"),
            lambda: _each(install, broken, "manager.extensions.reinstalled",
                          "manager.extensions.reinstall_failed", after), icon=verbs.FETCH))
    if reverting:
        offered.append(panel.Verb(t("manager.extensions.use_shipped"),
                                  lambda: use_shipped(library, reverting, after),
                                  icon=verbs.UNINSTALL, danger=True))
    if replaced:
        offered.append(panel.Verb(t("manager.extensions.use_previous"),
                                  lambda: use_previous(library, replaced, after),
                                  icon=verbs.UNINSTALL, danger=True))
    if removable:
        offered.append(panel.Verb(t("word.uninstall"),
                                  lambda: uninstall(library, removable, after), danger=True))
    return offered


@on_page
async def _each(call: Callable[[str], Any], entries: list[dict[str, Any]], done_key: str,
                failed_key: str, again: Callable[[], Any]) -> None:
    """Each in turn; one that fails says so and the rest go on. What was changed takes
    effect the next time VPinFE starts."""
    done: list[str] = []
    failed = Failures()
    for entry in entries:
        name = shown(entry)
        working = ui.notification(t("manager.extensions.working", name=name), spinner=True,
                                  timeout=None)
        try:
            await run.io_bound(call, entry["name"])
        except Exception as exc:  # noqa: BLE001
            failed.add(name, why(exc))
            continue
        finally:
            working.dismiss()
        done.append(name)
    failed.say(failed_key)
    if done:
        ui.notify(t(done_key, count=len(done), name=done[0]), type="positive")
        await again()


@on_page
async def uninstall(library: Library, entries: list[dict[str, Any]],
                    again: Callable[[], Any]) -> None:
    if not await confirm.ask(
            t("manager.extensions.uninstall", name=shown(entries[0])) if len(entries) == 1
            else t("manager.extensions.uninstall_many", count=len(entries)),
            detail=t("manager.extensions.uninstall_detail", count=len(entries)),
            confirm=t("word.uninstall"), icon=verbs.UNINSTALL):
        return
    gone: list[str] = []
    failed = Failures()
    for entry in entries:
        try:
            await run.io_bound(library.remove_extension, entry["name"])
        except Exception as exc:  # noqa: BLE001
            failed.add(shown(entry), why(exc))
            continue
        gone.append(shown(entry))
    failed.say("manager.extensions.uninstall_failed")
    if gone:
        ui.notify(t("manager.extensions.uninstalled", count=len(gone), name=gone[0]),
                  type="positive")
        await again()


@on_page
async def use_shipped(library: Library, entries: list[dict[str, Any]],
                      again: Callable[[], Any]) -> None:
    """Drop the update installed from the list, so the copy that came with VPinFE runs."""
    if not await confirm.ask(
            t("manager.extensions.use_shipped_question", count=len(entries),
              name=shown(entries[0])),
            detail=t("manager.extensions.use_shipped_detail", count=len(entries)),
            confirm=t("manager.extensions.use_shipped_confirm"), icon=verbs.UNINSTALL):
        return
    gone: list[str] = []
    failed = Failures()
    for entry in entries:
        try:
            await run.io_bound(library.remove_extension, entry["name"])
        except Exception as exc:  # noqa: BLE001
            failed.add(shown(entry), why(exc))
            continue
        gone.append(shown(entry))
    failed.say("manager.extensions.use_shipped_failed")
    if gone:
        ui.notify(t("manager.extensions.use_shipped_done", count=len(gone), name=gone[0]),
                  type="positive")
        await again()


@on_page
async def check_one(library: Library, entry: dict[str, Any], again: Callable[[], Any]) -> None:
    """Ask the repository of one extension added by hand for its latest release. An answer of
    none is still drawn from what was stored, so the row says what the check found."""
    working = ui.notification(t("manager.extensions.working", name=shown(entry)),
                              spinner=True, timeout=None)
    try:
        await run.io_bound(library.check_extension_release, entry["name"])
    except Exception as exc:  # noqa: BLE001
        ui.notify(t("manager.extensions.release_check_failed", name=shown(entry)),
                  caption=why(exc), type="negative")
    finally:
        working.dismiss()
    await again()


@on_page
async def update_one(library: Library, entry: dict[str, Any],
                     again: Callable[[], Any]) -> None:
    """Update an extension added by hand to the release its last check found, after the
    notice that says where it comes from and, when it asks for more, what is new."""
    release, record = _release(entry), entry["record"] or {}
    news = str(release.get("page") or "")
    added = ext_page.reach_entries([str(one) for one in release.get("new_access") or []])
    held = [str(one) for one in record.get("dependencies") or []]
    new = [str(one) for one in release.get("dependencies") or [] if str(one) not in held]
    if not await accept.update(
            shown(entry), str(release.get("version") or ""),
            was=str(release.get("installed") or record.get("version") or ""),
            author=author_of(entry), address=str(release.get("address") or ""),
            news=news, news_label=t("manager.extensions.on_site",
                                    site=_site(str(release.get("host") or ""))),
            moved_to=str(release.get("moved_to") or ""), added=added,
            dependencies=ext_page.dependency_rows(new, held)):
        return
    working = ui.notification(t("manager.extensions.working", name=shown(entry)),
                              spinner=True, timeout=None)
    try:
        await run.io_bound(library.update_extension_release, entry["name"],
                           bool(added or new), str(release.get("version") or ""))
    except Exception as exc:  # noqa: BLE001
        ui.notify(t("manager.extensions.update_failed", count=1, name=shown(entry)),
                  caption=why(exc), type="negative")
        await again()
        return
    finally:
        working.dismiss()
    ui.notify(t("manager.extensions.release_updated", name=shown(entry),
                version=str(release.get("version") or "")), type="positive")
    await again()


@on_page
async def use_previous(library: Library, entries: list[dict[str, Any]],
                       again: Callable[[], Any]) -> None:
    """Put back the version an update from the author's repository replaced."""
    if not await confirm.ask(
            t("manager.extensions.use_previous_question", count=len(entries),
              name=shown(entries[0])),
            detail=t("manager.extensions.use_previous_detail", count=len(entries)),
            confirm=t("manager.extensions.use_previous_confirm"), icon=verbs.UNINSTALL):
        return
    gone: list[str] = []
    failed = Failures()
    for entry in entries:
        try:
            await run.io_bound(library.use_previous_extension, entry["name"])
        except Exception as exc:  # noqa: BLE001
            failed.add(shown(entry), why(exc))
            continue
        gone.append(shown(entry))
    failed.say("manager.extensions.use_previous_failed")
    if gone:
        ui.notify(t("manager.extensions.use_previous_done", count=len(gone), name=gone[0]),
                  type="positive")
    await again()


@on_page
async def update_all(library: Library, again: Callable[[], Any]) -> None:
    """Every update the list has, for Needs You: the same act as Update on each row."""
    working = ui.notification(t("manager.extensions.working_many"), spinner=True, timeout=None)
    try:
        await run.io_bound(library.update_extensions)
    except Exception as exc:  # noqa: BLE001
        ui.notify(t("manager.extensions.update_all_failed"), caption=why(exc), type="negative")
        return
    finally:
        working.dismiss()
    ui.notify(t("manager.extensions.updated_all"), type="positive")
    await again()


UPDATE_ALL, REINSTALL, UNINSTALL, GET_DEPENDENCIES = (
    "update_all", "reinstall", "uninstall", "get_dependencies")


@on_page
async def run_fix(library: Library, action: str, name: str, again: Callable[[], Any]) -> None:
    """A Needs You row's button: the same act as the page's, on the extension it names."""
    if action == UPDATE_ALL:
        await update_all(library, again)
        return
    if action == GET_DEPENDENCIES:
        if await ext_page.get_dependencies(name):
            ui.notify(t("manager.ext_page.dependencies_got"), type="positive")
        else:
            ui.notify(t("manager.ext_page.dependencies_failed"),
                      caption=ext_page.could_not_get(name), type="negative")
        await again()
        return
    try:
        entries, _listing = await load(library)
    except Exception as exc:  # noqa: BLE001 - VPinFE may be restarting; say why
        ui.notify(t("manager.extensions.read_failed"), caption=why(exc), type="negative")
        return
    entry = next((one for one in entries if one["name"] == name), None)
    if entry is None:
        return
    if action == REINSTALL:
        await _each(entry_run(library, "install_extension"), [entry],
                    "manager.extensions.reinstalled", "manager.extensions.reinstall_failed",
                    again)
    elif action == UNINSTALL:
        await uninstall(library, [entry], again)
