"""The frontend themes this install knows, and which one plays.

Active first, then installed, then the rest, which is the order somebody scans in: what
am I running, what could I switch to without downloading, what else is there.

**Configure renders the theme's own schema, not ours.** A theme declares its options in
its own manifest and this install has no opinion about what they can be. What a person
chooses is kept *outside* the theme package - an update deletes the package, and values
written into it were reset by the next update every time.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from functools import partial
from typing import Any
from urllib.parse import urlparse

from nicegui import run, ui

from common.config import audio_levels
from common.config.device_facts import DeviceFacts, device_facts
from common.config.paths import get_ini_config
from common.failures import why
from common.host import display_service
from common.i18n import t
from common.online import theme_service
from common.security import accepted
from manager.backups import backup_rows
from manager.frontend import theme_card, theme_presets, theme_shown, theme_sources
from manager.kit import (
    art,
    busy,
    confirm,
    grid,
    offload,
    panel,
    scroll,
    states,
    thumbnails,
    verbs,
    views,
    when,
)
from manager.kit.data import Library
from manager.kit.failed_together import Failures
from manager.kit.on_page import on_page
from manager.library import mediaview
from manager.security import accept
from manager.settings import settings

logger = logging.getLogger("vpinfe.manager.frontend.themes")

SCOPE = "manager.themes.columns"

ACTIVE, UPDATE, INSTALLED, AVAILABLE = "active", "update", "installed", "available"

STATUS = states.Table(
    covers=t("manager.themes.status.help"),
    states=(
        states.State(ACTIVE, t("manager.themes.active"), t("manager.themes.status.active"),
                     tone=states.ACCENT),
        states.State(UPDATE, t("manager.themes.update_available"),
                     t("manager.themes.status.update"), tone=states.WARN),
        states.State(INSTALLED, t("word.installed"), t("manager.themes.status.installed")),
        states.State(AVAILABLE, t("manager.themes.not_installed"),
                     t("manager.themes.status.available"), tone=states.QUIET)))

# The two ways a theme that is not from the VPinFE Theme List is marked: stopped until it is
# accepted, and unofficial. A theme from the list has neither and is Listed.
UNACCEPTED, UNOFFICIAL = "unaccepted", "unofficial"
TRUST = states.Table(
    covers=t("manager.themes.trust.help"),
    states=(
        states.State(UNACCEPTED, t("manager.themes.not_trusted"),
                     t("manager.themes.trust.not_trusted"), tone=states.BAD),
        states.State(UNOFFICIAL, t("manager.themes.unofficial"),
                     t("manager.themes.trust.unofficial"), tone=states.WARN)),
    blank=states.State("", t("manager.themes.trust.listed"),
                       t("manager.themes.trust.listed.help")))

# The panel's chip colors, which are the tiers `panel.state` names.
_PANEL_TIER = {ACTIVE: "on", UPDATE: "warn", UNACCEPTED: "bad", UNOFFICIAL: "warn"}

# What a theme says it is made for.
MADE_FOR = {"cab": t("manager.themes.cabinet"), "desktop": t("manager.themes.desktop"),
            "both": t("manager.themes.both")}

# Width over height of each frame in a pair; a picture of another shape is fitted inside.
PAIR_RATIO = 4 / 3

COLUMNS: list[dict[str, Any]] = [
    grid.identifier("name", t("manager.themes.theme"), 320, subtitle="said",
                    help=grid.NO_HELP,
                    picture="preview", glyph=theme_card.GLYPH, frame=thumbnails.PREVIEW),
    grid.column("made_for", t("manager.themes.made_for"), 190,
                help=grid.NO_HELP,
                **grid.choice_filter([{"value": key, "label": label}
                                      for key, label in MADE_FOR.items()])),
    STATUS.column("status", t("word.status"), 160),
    grid.column("updated", t("manager.themes.updated"), 150,
                help=t("manager.themes.updated.help"), **when.cell("updated")),
    TRUST.column("trust", t("manager.themes.trust"), 140),
    grid.column("author", t("word.author"), 140, help=grid.NO_HELP),
    grid.column("registry", t("manager.themes.list"), 200,
                help=grid.NO_HELP),
    grid.column("repository", t("manager.themes.repository"), 280,
                help=grid.NO_HELP),
]
_ALL = [one["field"] for one in COLUMNS]
_SHOWN = ("name", "made_for", "status", "updated", "trust")

_QUIET = tuple(one for one in _SHOWN if one != "status")

VIEWS: dict[str, list[str] | views.Preset] = {
    "manager.view.everything": views.Preset(
        columns=_SHOWN),
    "manager.view.themes_installed": views.Preset(
        columns=_SHOWN, filters={"status": {"values": [ACTIVE, UPDATE, INSTALLED]}}),
    "manager.view.updates": views.Preset(
        columns=_QUIET, filters={"status": {"values": [UPDATE]}}),
    "manager.view.themes_available": views.Preset(
        columns=_QUIET, filters={"status": {"values": [AVAILABLE]}}),
}


def made_for(theme: dict[str, Any]) -> str:
    """A key of `MADE_FOR`: the one layout a theme supports, `both` when it supports two,
    nothing when it says none."""
    layouts = [one for one in theme.get("layouts") or [] if one in MADE_FOR]
    return "both" if len(layouts) > 1 else layouts[0] if layouts else ""


def status(theme: dict[str, Any]) -> str:
    if theme.get("active"):
        return ACTIVE
    if theme.get("update_available"):
        return UPDATE
    return INSTALLED if theme.get("installed") else AVAILABLE


def trust_state(theme: dict[str, Any]) -> str:
    """UNACCEPTED for an installed theme nobody has accepted, even one from the VPinFE Theme
    List that has no entry yet. UNOFFICIAL for any other not from the list, and nothing for
    one that is."""
    trust = theme.get("trust") or {}
    if not trust:
        return ""
    if theme.get("installed") and not trust.get("accepted"):
        return UNACCEPTED
    return "" if trust.get("origin") == accepted.STOCK else UNOFFICIAL


def stopped(theme: dict[str, Any]) -> bool:
    """Installed and not accepted: the frontend plays the default theme instead."""
    return trust_state(theme) == UNACCEPTED


def repo_name(url: str) -> str:
    """`owner/repo` for a repository on GitHub or Forgejo, or a file in one; the address
    itself for anything else."""
    parsed = urlparse(url)
    parts = [part for part in parsed.path.split("/") if part]
    in_one = len(parts) > 2 and (parsed.netloc == "raw.githubusercontent.com"
                                 or parts[2] == "raw")
    return "/".join(parts[:2]) if len(parts) == 2 or in_one else url


def repo_page(url: str) -> str:
    parsed = urlparse(url)
    named = repo_name(url)
    if named == url:
        return url
    host = "github.com" if parsed.netloc == "raw.githubusercontent.com" else parsed.netloc
    return f"{parsed.scheme or 'https'}://{host}/{named}"


def list_name(theme: dict[str, Any]) -> str:
    """The list a theme comes from, as a person knows it: the VPinFE Theme List's title, the
    name given on Theme Sources, or the repository the list lives in."""
    registry = str(theme.get("registry") or "")
    if not registry:
        return ""
    trust = theme.get("trust") or {}
    if trust.get("origin") == accepted.STOCK:
        return t("manager.theme_sources.stock")
    return str(trust.get("source_name") or "") or repo_name(registry)


def rows(themes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [when.said(_row(theme), "updated") for theme in themes]


def _row(theme: dict[str, Any]) -> dict[str, Any]:
    return {"id": theme["key"], "name": theme.get("name") or theme["key"],
            "preview": theme_card.preview(theme, art.CELL), "status": status(theme),
            "trust": trust_state(theme),
            "made_for": made_for(theme),
            "author": str(theme.get("author") or ""),
            "registry": list_name(theme),
            "repository": repo_name(str(theme["url"])) if theme.get("url") else "",
            "updated": str(theme.get("updated") or ""),
            "said": theme_card.said(theme)}


def build(library: Library, state: dict[str, Any],
          on_select: Callable[[dict | None], Any], redraw: Callable[[], None]) -> None:
    body = ui.column().classes("w-full grow min-h-0 gap-0")
    busy.fill(body, lambda: _fill(library, state, on_select, redraw, body, refresh=False))


async def _fill(library: Library, state: dict[str, Any],
                on_select: Callable[[dict | None], Any], redraw: Callable[[], None],
                body: Any, refresh: bool) -> None:
    # Deferred: `games` imports `workbench.all_settings`, and `workbench.rail` imports this
    # module for its sections.
    from manager.library.games import view_control

    try:
        found = await offload.io(library.themes, refresh)
    except Exception as exc:  # noqa: BLE001 - this page says why, never 500s
        body.clear()
        with body:
            panel.facts(ui, [panel.intro(t("manager.themes.themes_failed"),
                                         hint=why(exc))])
        return

    built = rows(list(found.get("themes") or []))
    by_id = {row["id"]: row for row in built}
    sources = await _sources(library)
    body.clear()
    if not built:
        with body:
            _finding(sources)
            panel.facts(ui, _empty(library, redraw, sources))
        return
    with body:
        _finding(sources)
        _waiting_notice(library, [one for one in found.get("themes") or [] if stopped(one)],
                        redraw)
        with ui.row().classes("w-full items-center gap-2 px-3 py-2 mb-2 shrink-0 "
                              "manager-panel manager-grid-bar"):
            bar = panel.grid_bar()
            wire_views, _picker, showing, describe = view_control(
                library, SCOPE, VIEWS, _ALL, COLUMNS, bar=bar)
            describe()
            with bar.top, panel.bar_end():
                search = panel.search(t("manager.themes.search_themes"))
                panel.add_action([(t("manager.themes.add_theme"),
                                   lambda: theme_sources.add_source(library, redraw))],
                                 main=True)
            with bar.tally():
                count = ui.label(_themes_said(len(built), len(built))) \
                    .classes("text-xs manager-label")
                show_selection = panel.selection_menu(
                    t("manager.themes.themes_menu"), lambda: grid.selection(table),
                    lambda chosen: acts_on(chosen),
                    lambda: table.run_grid_method("deselectAll"))
                panel.refresh(lambda: _fill(library, state, on_select, redraw, body,
                                            refresh=True),
                              t("manager.themes.check_updates"))

        async def on_header_context(col_id: str | None) -> None:
            await grid.header_menu(menu, table, COLUMNS, col_id)

        by_key = {str(one["key"]): one for one in found.get("themes") or []}

        async def redrawn() -> None:
            redraw()

        def acts_on(rows_on: list[dict[str, Any]]) -> list[panel.Verb]:
            chosen = [by_key[str(one["id"])] for one in rows_on if str(one["id"]) in by_key]
            return acts(library, chosen, redrawn) if chosen else []

        picked: list[dict[str, Any]] = []
        shown = {"rows": len(built)}

        def said() -> str:
            if picked:
                return grid.selection_said(table, len(picked), t(
                    "manager.themes.selected", picked=len(picked), shown=shown["rows"]))
            return _themes_said(shown["rows"], len(by_id))

        def on_selected(rows_selected: list[dict[str, Any]]) -> None:
            picked[:] = rows_selected
            show_selection(bool(rows_selected))
            count.text = said()

        def fill(row: dict | None) -> None:
            if row is None or str(row.get("id") or "") not in by_key:
                menu.clear()
                return
            on = grid.menu_rows(table, row)
            theme = by_key[str(row["id"])]
            panel.verb_menu(
                menu, str(theme.get("name") or theme["key"]) if len(on) == 1
                else t("manager.themes.themes", count=len(on)),
                panel.for_selection(acts_on(on), len(on)))

        with ui.element("div").classes("w-full grow min-h-0 flex flex-col"):
            table = grid.build(COLUMNS, built, SCOPE, on_selected, fill, on_header_context,
                               view_of=showing)
            menu = ui.context_menu()
        grid.on_row_focus(SCOPE, lambda event: on_select(by_id.get(grid.focused_row(event))))

        async def counted() -> None:
            seen = await table.run_grid_method("getDisplayedRowCount")
            shown["rows"] = seen if isinstance(seen, int) else len(by_id)
            count.text = said()

        table.on("modelUpdated", counted)

        async def refresh_rows() -> None:
            themes_now = list((await offload.io(library.themes, False)).get("themes") or [])
            by_key.clear()
            by_key.update({str(one["key"]): one for one in themes_now})
            grid.replace_rows(table, built, by_id, rows(themes_now), lambda _row: True)
            count.text = said()

        state["refresh_themes"] = refresh_rows
        wire_views(table)
        search.on_value_change(
            lambda: table.run_grid_method("setGridOption", "quickFilterText",
                                          search.value or ""))


async def _sources(library: Library) -> dict[str, Any] | None:
    """The sources as they last answered, or None when they cannot be read. Their trouble
    is a finding on this page, so a failure to read them leaves the grid as it is."""
    try:
        return await offload.io(library.theme_sources)
    except Exception:  # noqa: BLE001
        logger.warning("manager: the theme sources could not be read", exc_info=True)
        return None


def _finding(sources: dict[str, Any] | None) -> None:
    unread = sum(1 for group in (theme_sources.LISTS, theme_sources.THEMES)
                 for one in (sources or {}).get(group) or [] if one.get("level") == "bad")
    if not unread:
        return
    with ui.row().classes("w-full items-center gap-2 px-3 py-2 mb-2 shrink-0 manager-panel"):
        ui.label(t("manager.themes.sources_bad", count=unread)) \
            .classes("manager-help text-warning")
        panel.link(t("manager.themes.sources_review"), to=settings.address_for("themes"))()


def _empty(library: Library, redraw: Callable[[], None],
           sources: dict[str, Any] | None) -> list[tuple[Any, Any]]:
    """Nothing to list: no source to ask, or sources that offered nothing. Sources that
    could not be read (None) are neither, so only the first line is drawn."""
    add = (panel.ASIDE, panel.action(
        t("manager.theme_sources.add"), partial(theme_sources.add_source, library, redraw),
        icon=verbs.ADD, hint=t("manager.theme_sources.add.help")))
    if sources is None:
        return [panel.intro(t("manager.themes.none_listed"))]
    if any(sources.get(group) for group in (theme_sources.LISTS, theme_sources.THEMES)):
        return [panel.intro(t("manager.themes.none_listed")), add]
    return [panel.intro(t("manager.themes.no_sources")), add,
            (panel.ASIDE, panel.action(
                t("manager.theme_sources.add_default"),
                partial(theme_sources.add_default, library, redraw),
                icon=verbs.ADD, hint=t("manager.theme_sources.add_default.help")))]


def _themes_said(shown: int, total: int) -> str:
    if shown == total:
        return t("manager.themes.themes", count=total)
    return t("manager.themes.themes_of", shown=shown, count=total)


def _found(context: dict[str, Any]) -> dict[str, Any]:
    return context["theme"]


async def changed(context: dict[str, Any]) -> None:
    """The grid's row and this panel, after an act changed the theme."""
    refresh = context["state"].get("refresh_themes")
    if callable(refresh):
        await refresh()
    await context["rebuild"]()


def _frame(theme: dict[str, Any], layout: str = "") -> None:
    """A theme's picture for `layout`, or its main one, with the viewer behind a button. A
    layout's frame is one shape whatever its picture's, so a pair sits level."""
    with ui.element("div").classes("manager-theme-hero"):
        if not theme.get("preview"):
            ui.icon(theme_card.GLYPH).classes("manager-theme-hero-empty")
            return
        image = ui.image(theme_card.preview(theme, art.PANEL, layout)).classes("w-full")
        if layout:
            image.props(f"ratio={PAIR_RATIO} fit=contain")
        name = str(theme.get("name") or "")
        said = t("manager.themes.layout_of", name=name, layout=MADE_FOR[layout]) \
            if layout else name
        ui.button(icon=verbs.ENLARGE,
                  on_click=lambda: mediaview.open_image(
                      theme_card.preview(theme, None, layout), said)) \
            .props("flat dense round size=sm") \
            .classes("manager-slot-zoom").tooltip(t("word.enlarge"))


def _pictures(theme: dict[str, Any]) -> None:
    """One picture, or each layout's side by side when the theme has one of its own for
    two."""
    pictured = theme_card.pictures(theme)
    if len(pictured) < 2:
        _frame(theme)
        return
    with ui.element("div").classes("manager-theme-pair"):
        for layout in pictured:
            with ui.element("div").classes("manager-theme-layout"):
                _frame(theme, layout)
                ui.label(MADE_FOR[layout]).classes("manager-cell-said")


async def details(context: dict[str, Any]) -> None:
    theme = _found(context)
    library = context["library"]
    with ui.column().classes("gap-0 manager-form w-full min-w-0"):
        _pictures(theme)
        entries: list[tuple[Any, ...]] = []
        if theme.get("description"):
            entries.append(panel.intro(str(theme["description"])))
        entries.append((t("word.status"), _status_value(context, library, theme)))
        if not theme.get("url"):
            entries.append(panel.note(t("manager.themes.no_source")))
        if theme.get("trust"):
            entries.append((t("manager.themes.trust"), _trust_value(theme)))
        if theme_card.version_said(theme):
            entries.append((t("word.version"), theme_card.version_said(theme)))
        if theme.get("author"):
            entries.append((t("word.author"), str(theme["author"])))
        if theme.get("updated"):
            entries.append((t("manager.themes.updated"), when.ago(theme["updated"])))
        if made_for(theme):
            entries.append((t("manager.themes.made_for"), MADE_FOR[made_for(theme)]))
        if theme.get("url"):
            repository = repo_page(str(theme["url"]))
            entries.append((t("word.links"), panel.links(
                (t("word.help"), panel.readme_page(repository)),
                (t("word.source_code"), repository))))
        copies = await backup_rows.listed(library, "theme", str(theme["key"]))
        if copies:
            entries.append(backup_rows.entry(
                library, "theme", str(theme["key"]), str(theme.get("name") or theme["key"]),
                copies, lambda: changed(context), back_up_now=False))
        changes = changes_worth_showing(theme)
        if changes:
            entries += [(panel.HEADING, t("manager.themes.whats_new")),
                        panel.intro(changes)]
        panel.facts(ui, entries)


# Text a theme template ships as its changelog, which is not news about any theme.
_PLACEHOLDERS = frozenset({"what changed in this version?"})


def changes_worth_showing(theme: dict[str, Any]) -> str:
    said = str(theme.get("change_log") or "").strip()
    if not said or said.lower() in _PLACEHOLDERS:
        return ""
    return said if not theme.get("installed") or theme.get("update_available") else ""


def acts(library: Library, themes: list[dict[str, Any]],
         after: Callable[[], Any]) -> list[panel.Verb]:
    """What can be done to these themes. For one, the first of these is also drawn beside
    its status, as the one act that state is waiting on."""
    absent = [one for one in themes if not one["installed"]]
    newer = [one for one in themes if one["installed"] and one["update_available"]]
    # Not the active one: uninstalling it would leave the frontend with no theme at all,
    # and the way out of that is a config file.
    idle = [one for one in themes if one["installed"] and not one["active"]]
    offered: list[panel.Verb] = []
    waiting = [one for one in themes if stopped(one)]
    if waiting:
        offered.append(panel.Verb(t("manager.trust.trust"),
                                  lambda: _accept(library, waiting[0], after),
                                  icon=verbs.ACCEPT, one=True))
    if absent:
        offered.append(panel.Verb(t("manager.themes.install"),
                                  lambda: _install(library, absent, after), icon=verbs.FETCH))
    if newer:
        offered.append(panel.Verb(t("manager.themes.update"),
                                  lambda: _install(library, newer, after), icon=verbs.UPDATE))
    if idle:
        offered.append(panel.Verb(t("word.make_active"),
                                  lambda: _activate(library, idle[0], after),
                                  icon=verbs.ACTIVATE, one=True))
        offered.append(panel.Verb(t("word.uninstall"),
                                  lambda: _uninstall(library, idle, after), danger=True))
    elif any(one["active"] for one in themes):
        offered.append(panel.Verb(t("word.uninstall"), danger=True,
                                  hint=t("manager.themes.active_stays")))
    return offered


# The one act `_status_value` offers, named by its icon rather than by which of Install,
# Update or Make Active it is - `acts` already picked that.
_STATUS_HINTS = {
    verbs.ACTIVATE: "manager.themes.make_active.help",
    verbs.ACCEPT: "manager.themes.accept.help",
}


def _status_value(context: dict[str, Any], library: Library,
                  theme: dict[str, Any]) -> Callable[[], None]:
    kind = status(theme)

    async def again() -> None:
        await changed(context)

    waiting = next((one for one in acts(library, [theme], again) if not one.danger), None)

    def draw() -> None:
        with ui.row().classes("items-center gap-2 no-wrap"):
            panel.state(STATUS.word(kind), _PANEL_TIER.get(kind, "off"))()
            if waiting is not None:
                panel.action(waiting.label, waiting.run, icon=waiting.icon, inline=True,
                             hint=t(_STATUS_HINTS[waiting.icon]) if waiting.icon in _STATUS_HINTS
                             else panel.NO_HINT)()
    return draw


def _trust_value(theme: dict[str, Any]) -> Callable[[], None] | str:
    """The chip a theme carries when it is not from the VPinFE Theme List, with where it
    comes from beside it; plain text for one that is."""
    kind = trust_state(theme)
    trust = theme.get("trust") or {}
    if not kind:
        return t("manager.themes.on_stock_list")
    where = (str(trust.get("source_name") or "")
             or (repo_name(str(trust["source"])) if trust.get("source") else "")
             or t("manager.themes.in_folder"))
    return panel.state(TRUST.word(kind), _PANEL_TIER[kind], beside=where,
                       hint=t("manager.themes.unofficial_tip"))


async def _redrawn(holder: ui.element, draw: Callable[[], None]) -> None:
    """`holder` emptied and drawn again with the page left where it was."""
    async def fill() -> None:
        holder.clear()
        with holder:
            draw()

    await scroll.held(fill)


def _this_device() -> DeviceFacts | None:
    """What this device is, or None where it cannot be read, so every setting is drawn."""
    try:
        return device_facts(get_ini_config(), display_service.get_display_monitors())
    except Exception:  # noqa: BLE001
        logger.warning("Could not read this device for the theme settings", exc_info=True)
        return None


async def settings_section(context: dict[str, Any]) -> None:
    theme = _found(context)
    library = context["library"]
    try:
        found = await offload.io(library.theme_options, theme["key"])
    except Exception as exc:  # noqa: BLE001
        panel.facts(ui, [panel.intro(t("manager.themes.settings_failed"),
                                     hint=why(exc))])
        return
    options = _with_picture_addresses(list(found.get("options") or []), theme["key"])
    values = dict(found.get("values") or {})
    wanted = {option["key"]: _stored(option, values) for option in options}
    try:
        held = (await offload.io(library.config_values)).get(audio_levels.SECTION) or {}
    except Exception:  # noqa: BLE001 - settings not read leave every option enabled
        held = {}
    off = audio_levels.off_because(held, audio_levels.THEME)
    options = [{**one, "off": off if one.get("sound") else ""} for one in options]

    @on_page
    async def keep(preview: str = "") -> bool:
        """`preview` names the one setting on its way. Only that one is sent: the server
        merges it into what it holds, and a copy of the others taken now could undo a
        change another control or device has since saved."""
        try:
            if preview:
                await run.io_bound(library.save_theme_options, theme["key"],
                                   {preview: wanted.get(preview)}, preview=True)
            else:
                await run.io_bound(library.save_theme_options, theme["key"], dict(wanted))
        except Exception as exc:  # noqa: BLE001
            if not preview:
                ui.notify(t("manager.themes.save_failed"), caption=why(exc),
                          type="negative")
            return False
        return True

    try:
        waiting = settings.Waiting(library, await offload.io(library.config_waiting),
                                   theme["key"])
    except Exception:  # noqa: BLE001 - a chip not drawn is not a failed page
        waiting = settings.Waiting(library, theme=theme["key"])

    facts = await run.io_bound(_this_device)
    opened = context["state"].setdefault("theme_sections", {}).setdefault(theme["key"], {})
    holder = ui.column().classes("gap-0 manager-form w-full")

    def draw() -> None:
        shown = theme_shown.Shown(options, wanted, found.get("sections") or [], opened,
                                  facts=facts)
        entries: list[tuple[Any, Any]] = []
        if not any(option.get("group") for option in options):
            entries.append((panel.HEADING, t("manager.themes.settings")))
        if found.get("description"):
            entries.append(panel.intro(str(found["description"])))
        saves = keep
        drawn = theme_presets.presets(found, wanted, library=library, key=theme["key"],
                                      keep=keep, again=again)
        if drawn:
            entries += drawn.entries()
            saves = drawn.watching(keep)
        panel.facts(ui, entries + _rows(options, wanted, saves, browse=library.folders,
                                        waiting=waiting, shown=shown, redraw=again))
        shown.reconcile()

    @on_page
    async def again() -> None:
        """Every control drawn afresh from what the settings hold, after a Reset."""
        await _redrawn(holder, draw)

    with holder:
        draw()


@on_page
async def _install(library: Library, themes: list[dict[str, Any]],
                   again: Callable[[], Any]) -> None:
    """Each in turn; one that fails says so and the rest go on."""
    done = 0
    failed = Failures()
    for theme in themes:
        key = theme["key"]
        if not (theme.get("trust") or {}).get("install_accepted", True) \
                and not await _agreed(library, theme, installing=not theme["installed"]):
            continue
        downloading = ui.notification(t("manager.themes.downloading", key=key),
                                      spinner=True, timeout=None)
        try:
            await run.io_bound(library.install_theme, key)
        except Exception as exc:  # noqa: BLE001
            failed.add(str(theme.get("name") or key), why(exc))
            continue
        finally:
            downloading.dismiss()
        done += 1
        ui.notify(t("manager.themes.installed", key=key), type="positive")
    failed.say("manager.themes.install_failed")
    if done:
        await again()


@on_page
async def _activate(library: Library, theme: dict[str, Any], again: Callable[[], Any]) -> None:
    """Saved, and left for the next start: nothing restarts."""
    if stopped(theme) and not await _agreed(library, theme, installing=False):
        return
    try:
        await run.io_bound(library.activate_theme, theme["key"])
    except Exception as exc:  # noqa: BLE001
        ui.notify(t("manager.themes.activate_failed"), caption=why(exc),
                  type="negative")
        return
    ui.notify(t("manager.themes.activated", name=theme["name"]),
            type="positive")
    await again()


def _source_of(theme: dict[str, Any]) -> str:
    """Where a theme comes from, empty for one found in the themes folder."""
    trust = theme.get("trust") or {}
    return "" if trust.get("origin") == accepted.IN_FOLDER else (
        str(trust.get("source_name") or "") or repo_name(str(trust.get("source") or "")))


async def _agreed(library: Library, theme: dict[str, Any], *, installing: bool) -> bool:
    """Ask whether this theme may run, and on a yes write the acceptance. False where the
    answer was no or the acceptance could not be written, which is said."""
    if not await accept.theme(str(theme["name"]), source=_source_of(theme),
                              installing=installing):
        return False
    try:
        await run.io_bound(library.accept_theme, theme["key"])
    except Exception as exc:  # noqa: BLE001
        ui.notify(t("manager.themes.trust_failed"), caption=why(exc), type="negative")
        return False
    return True


@on_page
async def _accept(library: Library, theme: dict[str, Any], again: Callable[[], Any]) -> None:
    if await _agreed(library, theme, installing=False):
        ui.notify(t("manager.themes.trusted", name=theme["name"]), type="positive")
        await again()


@on_page
async def _trust_all(library: Library, themes: list[dict[str, Any]],
                     again: Callable[[], Any]) -> None:
    """One question for all of them, then each in turn; one that fails says so and the
    rest go on."""
    if not await accept.themes([(str(one["name"]), _source_of(one)) for one in themes]):
        return
    done = 0
    failed = Failures()
    for theme in themes:
        try:
            await run.io_bound(library.accept_theme, theme["key"])
        except Exception as exc:  # noqa: BLE001
            failed.add(str(theme["name"]), why(exc))
            continue
        done += 1
    failed.say("manager.themes.trust_failed_many")
    if done:
        ui.notify(t("manager.themes.trusted_many", count=done), type="positive")
        again()


def _waiting_notice(library: Library, waiting: list[dict[str, Any]],
                    redraw: Callable[[], None]) -> None:
    """Several themes stopped for want of trust, with the one answer that covers them. One
    waiting is answered by its own Trust."""
    if len(waiting) < 2:
        return
    with ui.row().classes("w-full items-center gap-2 px-3 py-2 mb-2 shrink-0 manager-panel"):
        ui.label(t("manager.themes.waiting_trust", count=len(waiting))) \
            .classes("manager-help text-warning")
        panel.action(t("manager.themes.trust_all"),
                     partial(_trust_all, library, waiting, redraw),
                     icon=verbs.ACCEPT, hint=t("manager.themes.trust_all.help"))()


@on_page
async def _uninstall(library: Library, themes: list[dict[str, Any]],
                     again: Callable[[], Any]) -> None:
    if not await confirm.ask(
            t("manager.themes.uninstall", name=themes[0]["name"]) if len(themes) == 1
            else t("manager.themes.uninstall_many", count=len(themes)),
            detail=t("manager.themes.uninstall_detail", count=len(themes)),
            confirm=t("word.uninstall"), icon=verbs.UNINSTALL):
        return
    gone = []
    failed = Failures()
    for theme in themes:
        try:
            await run.io_bound(library.remove_theme, theme["key"])
        except Exception as exc:  # noqa: BLE001
            failed.add(theme["name"], why(exc))
            continue
        gone.append(theme)
    failed.say("manager.themes.uninstall_failed")
    if gone:
        ui.notify(t("manager.themes.uninstalled", name=gone[0]["name"]) if len(gone) == 1
                  else t("manager.themes.uninstalled_many", count=len(gone)),
                  type="positive")
        await again()


def _rows(options: list[dict[str, Any]], wanted: dict[str, Any],
          keep: Callable[[], Any],
          browse: Callable[..., dict] | None = None,
          waiting: settings.Waiting | None = None,
          shown: theme_shown.Shown | None = None,
          redraw: Callable[[], Any] | None = None) -> list[tuple]:
    """The theme's options as settings rows, through the same grammar Settings uses.

    A theme's settings are settings. A control vocabulary of their own is a second
    answer to a question already answered, and the two drift the moment one gains a
    type - so the dispatch lives in one place and this only says what a theme option
    *is*.
    """
    rows: list[tuple] = []
    watch: dict[str, list[Callable[[], None]]] = {}
    shown = shown or theme_shown.Shown(options, wanted)
    for section, inside in _sectioned(options, shown.order):
        if section:
            rows.append(shown.header(section))
        for group, members in _grouped(inside):
            if group:
                rows.append(shown.wrap_heading(group, (panel.HEADING, group), section))
            for option in members:
                rows.extend(shown.wrap(option["key"], _option_rows(
                    option, wanted, keep, browse, waiting, watch, shown, redraw)))
    return rows


def _sectioned(options: list[dict[str, Any]],
               order: list[str]) -> list[tuple[str, list[dict[str, Any]]]]:
    """The settings in no section first, then each section in the order the theme lists
    them. A section no setting names is not drawn."""
    found: dict[str, list[dict[str, Any]]] = {"": [], **{name: [] for name in order}}
    for option in options:
        found.setdefault(str(option.get("section") or ""), []).append(option)
    return [(name, members) for name, members in found.items() if members]


def _grouped(options: list[dict[str, Any]]) -> list[tuple[str, list[dict[str, Any]]]]:
    """Settings with no group first, then each group in the order its first setting is
    declared; inside a group the settings keep the order they were declared in."""
    found: dict[str, list[dict[str, Any]]] = {"": []}
    for option in options:
        found.setdefault(str(option.get("group") or ""), []).append(option)
    return list(found.items())


def _option_rows(option: dict[str, Any], wanted: dict[str, Any], keep: Callable[[], Any],
                 browse: Callable[..., dict] | None, waiting: settings.Waiting | None,
                 watch: dict[str, list[Callable[[], None]]],
                 shown: theme_shown.Shown,
                 redraw: Callable[[], Any] | None = None) -> list[tuple]:
    key = option["key"]
    waits = waiting is not None and option.get("applies") != theme_service.APPLIES_NOW
    off = str(option.get("off") or "")
    save, preview = _saver(option, wanted, keep, shown, watch)
    if waiting is not None and waits:
        save = waiting.after(save)
    reset = None
    if redraw is not None and not _as_slider(option) and _has_default(option):
        reset = _Reset(option, wanted, save, redraw)
        save = reset.after(save)
    drawn = _as_option(option, wanted, watch)
    if _as_slider(option) and not waits:
        drawn["live"] = preview
    control = settings.control_for(drawn, _shown(option, wanted), save, browse=browse,
                                   writable=not off)
    if reset is not None:
        control = reset.beside(control)
    if waiting is not None and waits:
        control = waiting.beside(control, {"section": "theme_options", "key": key})
    rows: list[tuple] = [(str(option.get("name") or key), control)]
    if (named := getattr(control, "aside", None)) is not None:
        rows.append(named)
    if said := str(option.get("description") or ""):
        rows.append(panel.note(said))
    if off:
        rows.append((panel.ASIDE, panel.link(
            off, to=settings.address_for(audio_levels.SECTION), classes="manager-help")))
    return rows


def _shown(option: dict[str, Any], wanted: dict[str, Any]) -> Any:
    """What goes into the control. A json option holds an object, and a field handed one
    renders Python's idea of it - single quotes and all - which is not what the theme
    would read back."""
    value = wanted.get(option["key"])
    if _kind(option) == "json":
        return _as_text(value)
    return value


def _kind(option: dict[str, Any]) -> str:
    """The names the theme service normalizes to, not the ones they look like: it emits
    "boolean", and a renderer checking for "bool" draws a switch as a text field."""
    return str(option.get("type") or "text")


def _as_slider(option: dict[str, Any]) -> bool:
    """True when the option asks for a slider and gives a track to draw: both bounds and a
    positive step."""
    low, high = option.get("min"), option.get("max")
    if option.get("control") != "slider":
        return False
    step = option.get("step", 1)
    if isinstance(low, bool) or isinstance(high, bool) or isinstance(step, bool):
        return False
    if not (isinstance(low, int | float) and isinstance(high, int | float)
            and isinstance(step, int | float)):
        return False
    return low < high and step > 0


def _as_tiles(option: dict[str, Any]) -> bool:
    """True when the option asks for tiles and a choice has a picture to draw on one."""
    return option.get("control") == "tiles" and any(
        isinstance(one, dict) and one.get("image") for one in option.get("options") or [])


def _with_picture_addresses(options: list[dict[str, Any]], theme: str) -> list[dict[str, Any]]:
    """The choices' picture paths as the addresses the Manager fetches them from."""
    def address(said: Any) -> Any:
        if isinstance(said, dict):
            return {case: art.theme_picture(theme, path) for case, path in said.items()}
        return art.theme_picture(theme, said) if said else said

    return [{**option, "options": [{**one, "image": address(one["image"])} if isinstance(one, dict)
                                   and one.get("image") else one for one in option["options"]]}
            if option.get("type") == "select" and option.get("options") else option
            for option in options]


def _stored(option: dict[str, Any], values: dict[str, Any]) -> Any:
    """What the settings page shows for an option: the saved value, or the default when
    nothing is saved or a number option holds a value that is not a number."""
    saved = values.get(option["key"], option.get("default"))
    if _kind(option) != "number":
        return saved
    if saved is None or isinstance(saved, bool) or not isinstance(saved, int | float):
        fallback = option.get("default")
        if isinstance(fallback, bool) or not isinstance(fallback, int | float):
            return None
        return fallback
    return saved


def _as_option(option: dict[str, Any], wanted: dict[str, Any] | None = None,
               watch: dict[str, list[Callable[[], None]]] | None = None) -> dict[str, Any]:
    """A theme option in the shape the shared control dispatch reads.

    An unknown type becomes text rather than nothing: a theme declaring something this
    install has never heard of should be editable badly rather than not at all.
    """
    kind = _kind(option)
    if kind == "boolean":
        return {"type": "bool"}
    if kind == "number":
        drawn = {"type": "number", "min": option.get("min"), "max": option.get("max"),
                 "step": option.get("step"), "range_beneath": True}
        if _as_slider(option):
            ends = option.get("ends")
            drawn.update(slider=True, label=str(option.get("name") or ""),
                         default=None if _default_of(option) is _NO_DEFAULT
                         else _default_of(option),
                         ends=[str(one) for one in ends[:2]] if isinstance(ends, list) else [])
        return drawn
    if kind == "select" and _as_tiles(option):
        return {"type": "tiles", "key": option["key"], "tiles": option["options"],
                "follows": str(option.get("image_follows") or ""), "watch": watch,
                "resolve": lambda key: theme_shown.token((wanted or {}).get(key))}
    if kind == "select":
        return {"type": "choice", "choices": _choices(option)}
    if kind in ("textarea", "json"):
        return {"type": "text", "lines": 4}
    if kind == "color":
        return {"type": "color", "key": option["key"], "dots": option.get("options") or [],
                "watch": watch, "resolve": lambda key: _color_of(wanted or {}, key)}
    return {"type": "text"}


def _saver(option: dict[str, Any], wanted: dict[str, Any], keep: Callable[..., Any],
           shown: theme_shown.Shown,
           watch: dict[str, list[Callable[[], None]]] | None = None,
           ) -> tuple[Callable[[Any], Any], Callable[[Any], Any]]:
    """Into the theme's values, and written; the settings that follow this one are then
    shown or hidden before the write is awaited. A json option is parsed first, and one
    that does not parse is said and not written.

    The second function is for a value on its way: sent to the open windows ahead of the
    write. Both go one at a time, and a value passed over while an earlier one was being
    sent is never sent, so the last word is always the one that is kept.
    """
    key = option["key"]
    lock = asyncio.Lock()
    turns = [0]

    async def save(value: Any) -> bool:
        parsed = value
        if _kind(option) == "json":
            text = str(value or "").strip()
            try:
                parsed = json.loads(text) if text else None
            except json.JSONDecodeError as exc:
                ui.notify(t("manager.themes.not_json", name=option.get("name") or key),
                          caption=why(exc), type="warning")
                return False
        turns[0] += 1
        async with lock:
            wanted[key] = parsed
            shown.reconcile()
            if _kind(option) != "color":
                for again in (watch or {}).get(key, []):
                    again()
            return bool(await keep())

    async def preview(value: Any) -> bool:
        turns[0] += 1
        mine = turns[0]
        async with lock:
            if mine != turns[0]:
                return False
            wanted[key] = value
            return bool(await keep(preview=key))

    return save, preview


_NO_DEFAULT = object()


def _default_of(option: dict[str, Any]) -> Any:
    """What the theme says the setting is until a person changes it: `default`, or the
    older `value`. `_NO_DEFAULT` for a setting that declares neither."""
    if "default" in option:
        return option["default"]
    return option.get("value", _NO_DEFAULT)


def _has_default(option: dict[str, Any]) -> bool:
    return _default_of(option) is not _NO_DEFAULT and _default_of(option) is not None


def _is_default(option: dict[str, Any], held: Any) -> bool:
    """Whether what is saved is what the theme starts from, as the control would draw
    both."""
    default = _default_of(option)
    kind = _kind(option)
    if kind == "boolean":
        return bool(held) == bool(default)
    if kind == "number":
        shown = _stored(option, {option["key"]: held})
        return shown is not None and isinstance(default, int | float) \
            and float(shown) == float(default)
    if kind in ("textarea", "json"):
        if kind == "json":
            return held == default
        return str(held or "") == str(default or "")
    if kind == "color":
        return str(held or "").lower() == str(default or "").lower()
    if kind == "select":
        return str(held if held is not None else "") == str(default)
    return str(held or "") == str(default or "")


class _Reset:
    """The arrow after a setting that puts back what the theme starts from, drawn only
    while the setting holds something else - the one a slider already carries.

    Putting back saves the default and then draws the section again, since the control
    holds its own copy of the value and no two kinds of control take a new one the same
    way.
    """

    def __init__(self, option: dict[str, Any], wanted: dict[str, Any],
                 save: Callable[[Any], Any], redraw: Callable[[], Any]) -> None:
        self.option, self.wanted, self.save, self.redraw = option, wanted, save, redraw
        self.home: Any = None

    def after(self, save: Callable[[Any], Any]) -> Callable[[Any], Any]:
        async def saved(value: Any) -> bool:
            done = bool(await save(value))
            self.show()
            return done

        return saved

    def beside(self, draw: Callable[[], None]) -> Callable[[], None]:
        return _Beside(self, draw)

    def show(self) -> None:
        if self.home is None or self.home.is_deleted:
            return
        self.home.clear()
        if _is_default(self.option, self.wanted.get(self.option["key"])):
            return
        default = _default_of(self.option)
        said = json.dumps(default) if _kind(self.option) == "json" else default
        words = (t("word.on") if default else t("word.off")) \
            if _kind(self.option) == "boolean" else _words_of(self.option, default)

        async def back() -> None:
            if await self.save(said):
                await self.redraw()

        with self.home:
            panel.icon_action(t("word.reset"), back, icon=verbs.RESET,
                              hint=t("manager.workbench.reset_to", value=words)
                              if words else "")()


class _Beside:
    """A control and, after it, the slot its Reset arrow draws into."""

    def __init__(self, reset: _Reset, draw: Callable[[], None]) -> None:
        self.reset = reset
        self.draw = draw

    def __getattr__(self, name: str) -> Any:
        return getattr(self.draw, name)

    def __call__(self) -> None:
        with ui.row().classes("items-center gap-1 no-wrap manager-field-line"):
            self.draw()
            self.reset.home = ui.element("div").classes("manager-row-action")
        self.reset.show()


def _words_of(option: dict[str, Any], value: Any) -> str:
    """The value as a person reads it in the control: a choice's label, not its value."""
    if _kind(option) == "select":
        for one in option.get("options") or []:
            if isinstance(one, dict) and str(one.get("value")) == str(value):
                return str(one.get("label") or value)
    if _kind(option) == "color":
        for one in option.get("options") or []:
            if isinstance(one, dict) and str(one.get("value", "")).lower() == str(value).lower():
                return str(one.get("label") or value)
        return str(value).upper()
    if _kind(option) in ("json", "textarea"):
        return ""
    return _as_text(value)


def _color_of(wanted: dict[str, Any], key: str) -> str:
    """The color another setting holds now, for a dot that wears it."""
    held = str(wanted.get(key) or "")
    return held if theme_service.is_hex_color(held) else ""


def _choices(option: dict[str, Any]) -> Any:
    found = option.get("options") or []
    if found and isinstance(found[0], dict):
        return {one.get("value"): str(one.get("label") or one.get("value"))
                for one in found}
    return [one for one in found]


def _as_text(value: Any) -> str:
    if isinstance(value, (dict, list)):
        return json.dumps(value, indent=2)
    return "" if value is None else str(value)
