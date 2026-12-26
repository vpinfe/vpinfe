"""The pieces of one extension's panel on the Extensions page that are about the
extension itself: whether it is on, what it is set to, what it can be asked to do and what
it says it can reach.

Core draws all of it. The extension says what its settings are, what its actions are and
what it is holding; none of the treatment is its own, so an extension looks like the
Manager rather than like whoever wrote it - and it keeps working if that extension later
runs somewhere else. Where it came from and whether it can be updated belong to the page
itself (`manager.extensions.extensions`).
"""

from __future__ import annotations

import copy
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import quote

from nicegui import run, ui

from common.extensions import dependencies, host
from common.extensions.context import IN_PANEL
from common.failures import why
from common.i18n import t
from common.media.media_specs import media_family, media_label_map
from common.security import accepted
from manager.extensions import ext_action, ext_links, ext_mark
from manager.kit import confirm, deeplink, folder_picker, offload, panel, verbs
from manager.kit.api import ApiClient
from manager.kit.on_page import on_page
from manager.security import accept

# The Extensions grid's saved views, and the one that lists what is not installed.
LIST_SCOPE = "manager.extensions.columns"
AVAILABLE_VIEW = "manager.view.extensions_available"

# The rail key of an extension's Settings, and the page state that puts the cursor in one of
# its fields once: a need that opens a setting sets both.
SETTINGS_RAIL = "extension_settings"
FOCUS_FIELD = "focus_field"

STATE_WORDS = {host.FAILED: "manager.ext_page.failed",
               host.DISABLED: "manager.ext_page.stopped"}


def address(name: str, section: str = "") -> str:
    """Where one extension is, for a link from anywhere in the Manager, at one of the
    sections it declared where that is given."""
    where = {"view": "extensions", "extension": name}
    if section:
        where["section"] = deeplink.SECTION_PREFIX + section
    return "/manager?" + deeplink.query(where)


def settings_address(name: str) -> str:
    """Where one extension's Settings are, for a link from anywhere in the Manager."""
    return "/manager?" + deeplink.query(
        {"view": "extensions", "extension": name, "section": SETTINGS_RAIL})


async def read(extension: dict) -> dict[str, Any]:
    """What its settings say, for the draw to use: nothing for one that is not running or
    has none, and `error` for one that would not answer."""
    surfaces = dict(extension.get("surfaces") or {})
    if extension.get("state") != host.LOADED or not surfaces.get("settings"):
        return {}
    base = f"/ext/{extension.get('name')}{surfaces['settings']}"
    try:
        return await offload.io(ApiClient().ext_get, base)
    except Exception as exc:  # noqa: BLE001 - the page says why, never 500s
        return {"error": why(exc)}


async def switch(extension: dict, on: bool) -> bool:
    """Turn `extension` on or off as its panel does: asking first where VPinFE does not stand
    behind it, and getting what it lacks. False where it was declined or could not be done; a
    failure is said on screen."""
    if on and asks_before_on(extension):
        return await trust_and_turn_on(extension, extension)
    name = str(extension.get("name") or "")
    try:
        found = await offload.io(ApiClient().set_extension_enabled, name, on)
    except Exception as exc:  # noqa: BLE001
        ui.notify(t("said.on_failed" if on else "said.off_failed"), caption=why(exc),
                  type="negative")
        return False
    if on and found.get("reason_key") == host.LACKS_DEPENDENCIES:
        await get_dependencies(name)
    return True


def is_on(extension: dict) -> bool:
    """What its switch shows. One with a single online source has one switch with that
    source's, so it is off where either is."""
    held = extension.get("sources") or []
    if len(held) == 1 and not held[0].get("on", True):
        return False
    return bool(extension.get("enabled", True))


@on_page
async def _show_only_source(name: str) -> None:
    """Take the single online source of `name` off the hidden list, where it is on it."""
    client = ApiClient()
    try:
        own = [one for one in await offload.io(client.media_sources)
               if one.get("contributor") == name]
        if len(own) != 1 or own[0].get("enabled", True):
            return
        policy = await offload.io(client.library_policy)
        kept = [one for one in policy.get("hidden_sources") or ()
                if str(one).lower() != str(own[0]["id"]).lower()]
        await offload.io(client.put_library_policy, {"hidden_sources": kept})
    except Exception as exc:  # noqa: BLE001
        ui.notify(t("said.on_failed"), caption=why(exc), type="negative")


def enabled_row(extension: dict, refill: Callable[[], None]) -> tuple[Any, ...]:
    """The switch, which shows what was chosen and not what is running."""
    name = str(extension.get("name") or "")

    @on_page
    async def flip(event: Any) -> None:
        wanted = bool(event.value)
        # Already enabled where only its source was hidden: nothing to switch or ask.
        done = True if wanted and extension.get("enabled", True) \
            else await switch(extension, wanted)
        if done and wanted:
            await _show_only_source(name)
        refill()

    return (t("manager.ext_page.enabled"), panel.switch(is_on(extension), flip))


def settings_entries(extension: dict, settings: dict[str, Any],
                     refill: Callable[[], None], focus: str = "") -> list[tuple[Any, ...]]:
    """What the extension is set to, from what `read` found, with the cursor in the field
    `focus` names."""
    name = str(extension.get("name") or "")
    running = extension.get("state") == host.LOADED
    surfaces = dict(extension.get("surfaces") or {})
    entries = setting_rows(ApiClient(), f"/ext/{name}{surfaces.get('settings', '')}",
                           settings, refill, focus)
    if extension.get("has_settings") and not running and not cannot_run(extension):
        entries.append(panel.note(t("manager.ext_page.settings_when_running")))
    return entries


def line_only(extension: dict) -> set[str]:
    """The actions that mean something only over a line of the extension's own list: a
    list verb opens one over the rows chosen, and no + opens it with nothing."""
    lists = extension.get("lists") or []
    over_rows = {str(verb["action"]) for one in lists for verb in one.get("verbs") or []
                 if verb.get("action") and (verb.get("one") or verb.get("each"))}
    from_add = {str(key) for one in lists for key in one.get("add") or []}
    from_page = {str(one["key"]) for one in extension.get("actions") or [] if one.get("add")}
    return over_rows - from_add - from_page


def unplaced(extension: dict) -> list[dict]:
    """What the Actions entry holds: every action of a running extension that its author
    has not placed in a section, less the ones that need a line chosen."""
    if extension.get("state") != host.LOADED:
        return []
    only = line_only(extension) | panel_list_adds(extension)
    return [one for one in extension.get("actions") or []
            if not one.get("section") and not one.get("hidden") and one.get("key") not in only]


def panel_list_adds(extension: dict) -> set[str]:
    """The actions that put something into a list the extension keeps in its own panel: the
    list draws them, so Actions does not repeat them."""
    return {str(each["action"]) for one in extension.get("lists") or []
            if one.get("area") == IN_PANEL for each in one.get("add") or []}


def placed(extension: dict, section: str) -> list[dict]:
    """The actions the author put in one section."""
    if extension.get("state") != host.LOADED:
        return []
    return [one for one in extension.get("actions") or []
            if one.get("section") == section and not one.get("hidden")]


def fillers(extension: dict) -> list[dict]:
    """The online sources the extension contributed that can fill what games are missing."""
    if extension.get("state") != host.LOADED:
        return []
    return [one for one in extension.get("sources") or [] if one.get("fills")]


def unlisted_fillers(extension: dict) -> list[dict]:
    """The sources whose fill is offered in Actions: a list kept in the panel offers it
    with its own buttons."""
    if any(one.get("area") == IN_PANEL for one in extension.get("lists") or []):
        return []
    if any(one.get("fills") for one in extension.get("sections") or []):
        return []
    return fillers(extension)


def section_fillers(extension: dict, section: dict) -> list[dict]:
    """The fill lines core draws at the top of `section`, where the extension put them
    there."""
    return fillers(extension) if section.get("fills") else []


def action_entries(extension: dict, refill: Callable[[], None],
                   state: dict[str, Any] | None = None) -> list[tuple[Any, ...]]:
    """What the extension can be asked to do, where its author has not said where, then
    what core offers for the sources it contributed."""
    offered = unplaced(extension)
    fills = unlisted_fillers(extension)
    if not offered and not fills:
        return []
    return [(panel.FULL, lambda: action_lines(offered, str(extension.get("name") or ""),
                                              refill, fills, state))]


def fill_label(source: dict, among: list[dict]) -> str:
    """What filling from `source` is called: named by it where there are several, and Copy
    for a source that copies files from folders."""
    key = "copy" if source.get("copies") else "fill"
    return t(f"manager.ext_page.{key}_label") if len(among) == 1 else \
        t(f"manager.ext_page.{key}_label_for", name=str(source["name"]))


@on_page
async def fill(source: dict, state: dict[str, Any]) -> None:
    """Open the choice of what to get from `source`, or say why there is nothing to get."""
    from manager.library import media_fill

    await media_fill.ask_source(source, state)


def _press_line(one: dict, press: Callable[[str], Any] | None) -> None:
    async def run(_event: Any = None) -> None:
        if press is not None:
            await press(str(one["key"]))

    address = str(one.get("url") or "")
    if address.startswith(("https://", "http://")):
        line: ui.element = panel.link_tile(to=address, classes="manager-act", new_tab=True,
                                           rel="noopener noreferrer")
    else:
        line = ui.element("div").props("role=button tabindex=0").classes("manager-act") \
            .on("click", run).on("keydown.enter", run)
    with line:
        ui.icon(str(one.get("icon") or verbs.RUN)).classes("manager-act-icon")
        with ui.element("div").classes("min-w-0"):
            with ui.row().classes("items-center gap-1"):
                ui.label(str(one["label"])).classes("manager-act-name")
                if one.get("out"):
                    ui.icon("open_in_new").classes("manager-act-out")
            if one.get("description"):
                ui.label(str(one["description"])).classes("manager-act-does")


def _fill_line(source: dict, among: list[dict], state: dict[str, Any], help_: str = "") -> None:
    async def run(_event: Any = None) -> None:
        await fill(source, state)

    with ui.element("div").props("role=button tabindex=0").classes("manager-act") \
            .on("click", run).on("keydown.enter", run):
        ui.icon(verbs.FETCH).classes("manager-act-icon")
        with ui.element("div").classes("min-w-0"):
            ui.label(fill_label(source, among)).classes("manager-act-name")
            if help_:
                ui.label(help_).classes("manager-act-does")


def origin_chip(extension: dict) -> Callable[[], None] | None:
    """What not coming from VPinFE makes it, by its name, for anything VPinFE did not
    ship or list. The picture is the author's to choose, so this is what stops it passing
    as official."""
    trust = dict(extension.get("trust") or {})
    if not trust or (accepted.is_official(str(trust.get("origin")))
                     and not extension.get("left_list")):
        return None
    stopped = not trust.get("accepted")
    tip = t("manager.ext_page.unofficial_tip")
    if trust.get("origin") == accepted.REPLACES:
        tip = "\n".join((tip, t("manager.trust.replaces",
                                name=extension.get("display_name") or "")))
    return panel.state(t("manager.ext_page.not_trusted_chip" if stopped
                         else "manager.ext_page.unofficial_chip"),
                       "bad" if stopped else "warn", hint=tip, glyph=ext_mark.GLYPH)


def picture(extension: dict) -> Callable[[], None] | None:
    """The frame beside the name in the pane's title: its own picture once it is shipped or
    accepted, and the mark every extension has until then or when its picture will not load.
    None for one whose manifest was refused, which has no identity to show."""
    if not extension.get("author"):
        return None
    name = quote(str(extension.get("name") or ""), safe="")
    address = f"/api/v1/extensions/{name}/picture?v={quote(str(extension.get('version') or ''))}"
    shown = bool(extension.get("picture_shown"))

    def draw() -> None:
        with ui.element("div").classes("manager-ext-picture manager-ext-picture--title"):
            mark = ui.icon(ext_mark.PICTURE_GLYPH).classes("manager-ext-picture-glyph")
            if shown:
                mark.set_visibility(False)
                image = ui.image(address).props("fit=cover no-spinner").classes(
                    "manager-ext-picture-image")

                def failed() -> None:
                    image.set_visibility(False)
                    mark.set_visibility(True)

                image.on("error", failed)

    return draw


def media_served(extension: dict) -> str:
    """The media kinds its sources hold, in the order VPinFE lists them, or "" for none."""
    held = {kind for source in extension.get("sources") or () for kind in source.get("kinds") or ()}
    labels = media_label_map()
    if not held.intersection(labels):
        return ""
    # A rule sheet is a document: a source holding every picture, video and sound is every kind.
    if held.issuperset(kind for kind in labels if media_family(kind) != "doc"):
        return t("manager.ext_page.media_every")
    return ", ".join(label for kind, label in labels.items() if kind in held)


def reported_rows(extension: dict, help_line: str) -> list[tuple[Any, ...]]:
    """What it is for and what the author says it uses, one row for each thing it touches,
    with `help_line` under the second when there is something to say about how far that can
    be trusted. Media comes first, then what reaches outside VPinFE."""
    entries = reach_entries([*(str(one) for one in extension.get("scopes") or []),
                             *(str(one) for one in extension.get("capabilities") or []),
                             *(f"{PLAY_PREFIX}{one}" for one in extension.get("play") or [])])
    if entries and help_line:
        entries.append(panel.note(help_line))
    if media := media_served(extension):
        entries.insert(0, (t("manager.ext_page.area_media"), panel.wrapped(media)))
    return entries


def reach_entries(words: list[str]) -> list[tuple[Any, ...]]:
    """The rows for a list of scopes, capabilities and `play:` surfaces, in sentences that
    run onto further lines where the panel is narrow. A `dependency:` word is not one of them:
    `dependency_rows` draws those."""
    used, remote = _remote_names([one for one in words if not one.startswith(DEPENDENCY_PREFIX)])
    entries: list[tuple[Any, ...]] = [
        (t(area), panel.wrapped(_sentence(does))) for area, does in _by_area(used)]
    if remote:
        entries.append((t("manager.trust.remote"), panel.wrapped(", ".join(remote))))
    return entries


def _by_area(used: list[str]) -> list[tuple[str, list[str]]]:
    """What a manifest names, gathered under what it touches and in the order of AREAS. A name
    VPinFE has no words for is shown as it is, under Other."""
    found: dict[str, list[str]] = {}
    unknown: list[str] = []
    for name in used:
        area_does = SAYS.get(name)
        if area_does is None:
            unknown.append(name)
            continue
        area, does = area_does
        if t(does) not in found.setdefault(area, []):
            found[area].append(t(does))
    rows = [(area, found[area]) for area in AREAS if area in found]
    if unknown:
        rows.append(("manager.ext_page.area_other", unknown))
    return rows


def _sentence(parts: list[str]) -> str:
    """Several short phrases as one line, only the first capitalized."""
    return ", ".join([parts[0], *(one[:1].lower() + one[1:] for one in parts[1:])])


def cannot_run(extension: dict) -> bool:
    """Not offered on this machine, so it never starts and its settings never show."""
    return extension.get("state") == host.OFF and extension.get("reason_key") in (
        host.WRONG_PLATFORM, host.LACKS_FEATURES)


def findings(extension: dict, open_this_device: Callable[[], None],
              refill: Callable[[], None]) -> list[Callable[[], None]]:
    """What stops it, under the header. Nothing for one that is running or only switched
    off, which the switch already says."""
    state, said = extension.get("state"), str(extension.get("reason") or "")
    if extension.get("reason_key") == host.NOT_ACCEPTED:
        return [_unaccepted(extension, extension, refill)]
    waiting = extension.get("waiting") or {}
    if waiting.get("reason_key") == host.NOT_ACCEPTED:
        return [_unaccepted(extension, waiting, refill)]
    if waiting.get("reason_key") == host.STARTS_AT_RESTART:
        return [finding(t("manager.ext_page.replacement_trusted"),
                         t(host.STARTS_AT_RESTART))]
    if (extension.get("state") == host.OFF
            and extension.get("reason_key") == host.LACKS_DEPENDENCIES):
        return [_lacks_dependencies(extension, refill)]
    if extension.get("state") == host.OFF and extension.get("reason_key") in (
            host.DEPENDENCY_CLASH, host.DEPENDENCY_HELD):
        return [finding(t("manager.ext_page.dependency_waiting"), said)]
    if cannot_run(extension):
        fix = panel.action(t("manager.ext_page.open_device"), open_this_device,
                           icon=verbs.GO, hint=t("manager.ext_page.open_hint")) \
            if extension.get("reason_key") == host.LACKS_FEATURES else None
        return [finding(t("manager.ext_page.cannot_run"), said, fix)]
    if state in STATE_WORDS:
        log = panel.link_action(t("manager.ext_page.open_log"), icon=verbs.GO,
                                to="/manager?" + deeplink.query({"view": "logs"}))
        pointer = extension.get("reason_key") == "extension.reason.start_failed"
        return [finding(t(STATE_WORDS[str(state)]), "" if pointer else said, log)]
    return []


# What the last try at getting an extension's dependencies said, by extension, until one works.
_COULD_NOT_GET: dict[str, str] = {}


def _lacks_dependencies(extension: dict, refill: Callable[[], None]) -> Callable[[], None]:
    """It is trusted and switched on, and waits for dependencies this device does not have."""
    name = str(extension.get("name") or "")
    failed = _COULD_NOT_GET.get(name, "")

    @on_page
    async def get() -> None:
        await get_dependencies(name)
        refill()

    fix = panel.action(
        t("manager.page.try_again" if failed else "manager.ext_page.get_dependencies"),
        get, icon=verbs.GO, hint=t("manager.ext_page.get_dependencies_hint"))
    if failed:
        return finding(t("manager.ext_page.dependencies_failed"), failed, fix)
    return finding(t("manager.ext_page.dependencies_needed"), str(extension.get("reason") or ""),
                   fix)


def could_not_get(name: str) -> str:
    """Why the last fetch of `name`'s dependencies failed, or nothing."""
    return _COULD_NOT_GET.get(name, "")


async def get_dependencies(name: str) -> bool:
    """Fetch the dependencies of the extension `name`, which starts it when they were all it
    lacked. False when they could not be got; the reason stays for the page to show."""
    working = ui.notification(t("manager.ext_page.getting_dependencies"), spinner=True,
                              timeout=None)
    try:
        await offload.io(ApiClient().get_extension_dependencies, name)
    except Exception as exc:  # noqa: BLE001
        _COULD_NOT_GET[name] = why(exc)
        return False
    finally:
        working.dismiss()
    _COULD_NOT_GET.pop(name, None)
    return True


def _unaccepted(extension: dict, copy: dict, refill: Callable[[], None]
                ) -> Callable[[], None]:
    """It is stopped until the Owner says yes. `copy` is what would run: the extension
    itself, or the installed copy that would replace this built-in."""
    own = copy is extension

    @on_page
    async def decide() -> None:
        await trust_and_turn_on(extension, copy)
        refill()

    fix = panel.action(t("manager.trust.ext_button"), decide, icon=verbs.ACCEPT,
                       hint=t("manager.ext_page.accept_hint"))
    if own:
        return finding(t("manager.ext_page.not_trusted"),
                        t("manager.ext_page.not_trusted_detail"), fix)
    return finding(t("manager.ext_page.replacement_waiting"),
                    t("manager.ext_page.replacement_detail",
                      version=str(copy.get("version") or ""),
                      author=str(copy.get("author") or "")),
                    fix)


def asks_before_on(extension: dict) -> bool:
    """Whether turning it on asks first: anything VPinFE did not ship. One whose manifest was
    refused has nothing to ask about."""
    trust = dict(extension.get("trust") or {})
    return bool(trust and extension.get("author")
                and not accepted.is_official(str(trust.get("origin"))))


async def trust_and_turn_on(extension: dict, copy: dict) -> bool:
    """Ask the notice about `copy`, the extension itself or the installed copy waiting behind
    an included one, and on a yes record the answer and turn it on. False when it was
    declined or could not be done; a failure is said on screen."""
    name = str(extension.get("name") or "")
    trust = dict(copy.get("trust") or {})
    shown = str(extension.get("display_name") or name)
    before = bool(trust.get("accepted_before"))
    yes = await accept.extension(
        shown, str(copy.get("version") or ""), author=str(copy.get("author") or ""),
        source=str(copy.get("source") or ""), path=str(copy.get("path") or ""),
        reach=reach_entries([str(one) for one in trust.get("uses") or copy.get("uses") or []]),
        replaces=shown if trust.get("origin") == accepted.REPLACES else "",
        changed=len(trust.get("changed_files") or []),
        claims_team=bool(trust.get("claims_team")),
        added=reach_entries([str(one) for one in trust.get("new_access") or []])
        if before else [],
        was=str(trust.get("accepted_version") or "") if before else "",
        dependencies=dependency_rows(dependency_pins(
            [str(one) for one in trust.get("uses") or copy.get("uses") or []])))
    if not yes:
        return False
    try:
        client = ApiClient()
        await offload.io(client.accept_extension, name)
        started = (await offload.io(client.set_extension_enabled, name, True)
                   if copy is extension else {})
    except Exception as exc:  # noqa: BLE001
        ui.notify(t("manager.ext_page.trust_failed"), caption=why(exc), type="negative")
        return False
    if started.get("reason_key") == host.LACKS_DEPENDENCIES:
        await get_dependencies(name)
    return True


def finding(line: str, detail: str,
             fix: Callable[[], None] | None = None) -> Callable[[], None]:
    def draw() -> None:
        with ui.element("div").classes("manager-attention w-full"):
            ui.icon("error_outline").classes("manager-attention-icon")
            with ui.column().classes("gap-0 min-w-0 grow"):
                ui.label(line).classes("manager-attention-line")
                if detail:
                    ui.label(detail).classes("manager-member-table")
            if fix is not None:
                fix()

    return draw


def setting_rows(client: Any, base: str, found: dict[str, Any],
                  refill: Callable[[], None], focus: str = "") -> list[tuple[Any, ...]]:
    """What the extension is configured with, saved as each field is left."""
    if found.get("error"):
        return [panel.intro(t("manager.ext_page.list_failed"), hint=str(found["error"]))]
    entries: list[tuple[Any, ...]] = []
    if found.get("help"):
        entries.append(panel.intro(str(found["help"])))
    for field in found.get("fields") or []:
        name = str(field.get("key") or "")
        if not name:
            continue
        entries.append((str(field.get("label") or name),
                        _control(client, base, name, field, found, refill, name == focus)))
        if field.get("help"):
            entries.append(panel.note(str(field["help"])))
        link = field.get("link") or {}
        if link.get("url"):
            entries.append((panel.ASIDE, panel.link_out(str(link["label"]), to=str(link["url"]),
                                                        rel=ext_links.REL)))
    return entries


def _control(client: Any, base: str, key: str, field: dict, held: dict[str, Any],
             refill: Callable[[], None], focus: bool = False) -> Any:
    """One setting, in the control its type asks for. A text field shows the extension's
    refusal under itself and keeps what was typed. A switch or a select has no place for
    one, so it says so in a notice and goes back to what is stored."""
    @on_page
    async def save(new_value: Any, *, under: bool = False) -> str:
        try:
            await run.io_bound(client.ext_put, base, {"values": {key: new_value}})
        except Exception as exc:  # noqa: BLE001
            if under:
                return why(exc)
            ui.notify(t("said.save_failed"), caption=why(exc), type="negative")
            refill()
            return ""
        if not await _stands(client, base, held, key, new_value):
            refill()
        return ""

    async def reveal() -> str:
        found = await offload.io(client.ext_get, f"{base}/{quote(key, safe='')}/secret")
        return str((found or {}).get("value") or "")

    return control(client, field, save, reveal=reveal, focus=focus)


async def _stands(client: Any, base: str, held: dict[str, Any], key: str,
                  new_value: Any) -> bool:
    """Whether the page still describes the extension after `key` was set to `new_value`:
    it does where the extension reads back what the page held except that one value. The
    page then keeps its controls, and anything else it reads back is drawn again. A secret
    box is emptied by a save, so a secret always draws again."""
    if any(one.get("key") == key and one.get("type") == "secret"
           for one in held.get("fields") or []):
        return False
    try:
        fresh = await run.io_bound(client.ext_get, base)
    except Exception:  # noqa: BLE001 - what cannot be read is drawn again
        return False
    expected = copy.deepcopy(held)
    for one in expected.get("fields") or []:
        if one.get("key") == key and "value" in one:
            one["value"] = new_value
    if fresh != expected:
        return False
    held.clear()
    held.update(fresh)
    return True


def control(client: Any, field: dict, save: Callable[..., Awaitable[str]],
            reveal: Callable[[], Awaitable[str]] | None = None, focus: bool = False) -> Any:
    """A field in the control its type asks for, wherever it is kept: `save(value)` writes
    it, and `save(value, under=True)` answers why it was refused where a text field can show
    that. A secret saves `None` for Clear, and `reveal` answers the saved one when its eye is
    pressed. The same for a setting and for an account. With `focus`, a box that takes typing
    has the cursor in it once it is drawn."""
    into = _autofocus if focus else None
    kind = str(field.get("type") or "string")
    value = field.get("value")
    key = str(field.get("key") or "")
    label = str(field.get("label") or key)
    if kind == "switch":
        return panel.switch(bool(value), lambda event: save(bool(event.value)))
    if kind == "select":
        choices = {str(one[0]): str(one[1]) for one in field.get("choices") or []}
        return panel.select(choices, str(value or ""), lambda event: save(event.value))
    if kind == "multi":
        choices = {str(one[0]): str(one[1]) for one in field.get("choices") or []}
        return panel.multi_select(choices, list(value or []),
                                  lambda event: save(list(event.value or [])))
    if kind == "number":
        return panel.number(_figure(value), lambda event: save(event.value), whole=False,
                            low=field.get("min"), high=field.get("max"),
                            unit=str(field.get("unit") or ""), on_leave=True)
    if kind == "path":
        return _path_control(client, field, str(value or ""), lambda text: save(text, under=True),
                             into)
    if kind == "secret":
        return secret_control(label, bool(field.get("set")),
                               lambda typed: save(typed, under=True) if typed.strip() else None,
                               lambda: save(None), reveal=reveal, on_control=into)
    return panel.field(str(value or ""), lambda typed: save(typed, under=True),
                       refuses=True, placeholder=str(field.get("placeholder") or ""),
                       on_control=into)


def _autofocus(box: Any) -> None:
    box.props("autofocus")


def _figure(stored: Any) -> float | None:
    try:
        return float(stored)
    except (TypeError, ValueError):
        return None


def secret_control(label: str, is_set: bool, save_typed: Callable[[str], Any],
                   clear: Callable[[], Awaitable[Any]],
                   detail: str = "", disabled: bool = False,
                   reveal: Callable[[], Awaitable[str]] | None = None,
                   on_control: Callable[[Any], Any] | None = None) -> Callable[[], None]:
    """A saved secret is not in the page: the box starts empty and reads as dots where one is
    held, and `reveal` is asked for it only when the eye is pressed. Saving an empty box
    would clear it, so only a typed value is saved; Clear is the way to empty it, and asks
    first, saying `detail` of what follows. With `disabled`, neither the box nor Clear can
    be used."""
    @on_page
    async def forget() -> None:
        if await confirm.ask(t("manager.ext_page.clear_question", label=label),
                             detail=detail or t("manager.ext_page.clear_detail"),
                             confirm=t("manager.ext_page.clear"), icon=verbs.CLEAR):
            await clear()

    def draw() -> None:
        with ui.row().classes("items-center gap-2 no-wrap"):
            panel.field("", save_typed, refuses=True, secret=True, saved=is_set,
                        reveal=reveal if is_set else None,
                        placeholder=t("manager.ext_page.secret_not_set"),
                        disabled=disabled, on_control=on_control)()
            if is_set:
                panel.action(t("manager.ext_page.clear"), forget, icon=verbs.CLEAR,
                             inline=True, hint=t("manager.ext_page.clear_hint"),
                             enabled=not disabled)()

    return draw


def _path_control(client: Any, field: dict, value: str,
                  save_text: Callable[[str], Awaitable[str]],
                  on_control: Callable[[Any], Any] | None = None) -> Callable[[], None]:
    """A path, saved when the field is left, and at once when Browse chose it. It is the
    settings page's own path field, so it sits in the row as the boxes beside it do."""
    wants = str(field.get("wants") or "dir")

    async def browsed(current: str) -> str | None:
        return await folder_picker.pick_path(client.folders, current, kind=wants)

    return panel.field(value, save_text, refuses=True, browse=browsed,
                       placeholder=str(field.get("placeholder") or ""), on_control=on_control)


PAGES = {"games": "manager.section.games", "tables": "manager.section.tables",
         "media": "manager.section.media", "assets": "manager.section.assets"}
MENUS = {("game",): "manager.ext_page.also_menu_game",
         ("table",): "manager.ext_page.also_menu_table",
         ("game", "table"): "manager.ext_page.also_menu_both"}


def also_in(action: dict) -> str:
    """Where else the action is offered, from its `add` and `menu`: empty for one that is
    only on its own line."""
    pages = [t(PAGES[one]) for one in PAGES if one in (action.get("add") or [])]
    menu = MENUS.get(tuple(one for one in ("game", "table") if one in (action.get("menu") or [])))
    plus = t("manager.ext_page.also_plus", pages=_and(pages)) if pages else ""
    menus = t(menu) if menu else ""
    if plus and menus:
        return t("manager.ext_page.also_in", where=t("manager.ext_page.also_both",
                                                      plus=plus, menu=menus))
    return t("manager.ext_page.also_in", where=plus or menus) if plus or menus else ""


def _and(names: list[str]) -> str:
    if len(names) < 2:
        return "".join(names)
    return t("manager.ext_page.also_and", head=", ".join(names[:-1]), last=names[-1])


def action_lines(offered: list[dict], name: str, refill: Callable[[], None],
                 fills: list[dict] | None = None,
                 state: dict[str, Any] | None = None, fills_help: str = "",
                 pressable: list[dict] | None = None,
                 press: Callable[[str], Any] | None = None) -> None:
    """One line for each action: its picture, its name, what it does. The whole line opens
    the dialog, and the panel is drawn again once it has run, since it may have changed
    what is shown beside it.

    A line for each of `pressable` comes first: an act of the section the extension names,
    which `press` does. A line for each of `fills` follows. Pressing it starts one undoable
    job that fetches what games are missing from that source."""
    open_now: set[str] = set()

    @on_page
    async def run_one(action: dict) -> None:
        key = str(action.get("key"))
        if key in open_now:
            return
        open_now.add(key)
        try:
            if await ext_action.open_action(name, action):
                refill()
        finally:
            open_now.discard(key)

    with ui.element("div").classes("manager-acts"):
        for one in pressable or []:
            _press_line(one, press)
        for action in offered:
            with ui.element("div").props("role=button tabindex=0") \
                    .classes("manager-act") \
                    .on("click", lambda _e=None, action=action: run_one(action)) \
                    .on("keydown.enter", lambda _e=None, action=action: run_one(action)):
                ui.icon(str(action.get("icon") or verbs.RUN)).classes("manager-act-icon")
                with ui.element("div").classes("min-w-0"):
                    ui.label(str(action.get("label") or action.get("key") or "")) \
                        .classes("manager-act-name")
                    if action.get("description"):
                        ui.label(str(action["description"])).classes("manager-act-does")
                    if also := also_in(action):
                        ui.label(also).classes("manager-act-also")
        for source in fills or []:
            _fill_line(source, fills or [], state or {}, fills_help)


# The rows of What It Can Do, outside VPinFE first, so what could matter most is read first.
AREAS = (
    "manager.ext_page.area_internet", "manager.ext_page.area_programs",
    "manager.ext_page.area_usb", "manager.ext_page.area_device",
    "manager.ext_page.area_files", "manager.ext_page.area_library",
    "manager.ext_page.area_players", "manager.ext_page.area_controls",
    "manager.ext_page.area_vpinfe",
)

# Each scope or capability: the row it belongs to and what it lets the extension do there.
SAYS = {
    "net:outbound": ("manager.ext_page.area_internet", "manager.ext_page.does_internet"),
    "proc:spawn": ("manager.ext_page.area_programs", "manager.ext_page.does_programs"),
    "hardware:usb": ("manager.ext_page.area_usb", "manager.ext_page.does_usb"),
    "launchers:read": ("manager.ext_page.area_programs", "manager.ext_page.does_launchers_read"),
    "launchers:write": ("manager.ext_page.area_programs", "manager.ext_page.does_launchers_write"),
    "os:updates": ("manager.ext_page.area_device", "manager.ext_page.does_updates"),
    "fs:read": ("manager.ext_page.area_files", "manager.ext_page.does_files_read"),
    "fs:write": ("manager.ext_page.area_files", "manager.ext_page.does_files_write"),
    "filesystem:read": ("manager.ext_page.area_files", "manager.ext_page.does_folders"),
    "games:read": ("manager.ext_page.area_library", "manager.ext_page.does_library_read"),
    "games:write": ("manager.ext_page.area_library", "manager.ext_page.does_games_write"),
    "config:read": ("manager.ext_page.area_library", "manager.ext_page.does_where_kept"),
    "players:read": ("manager.ext_page.area_players", "manager.ext_page.does_players"),
    "input:read": ("manager.ext_page.area_controls", "manager.ext_page.does_controls"),
    "config:write": ("manager.ext_page.area_vpinfe", "manager.ext_page.does_folders_add"),
    "ui:mount": ("manager.ext_page.area_vpinfe", "manager.ext_page.does_page"),
    "config:own": ("manager.ext_page.area_vpinfe", "manager.ext_page.does_settings"),
}

PLAY_PREFIX = "play:"
DEPENDENCY_PREFIX = "dependency:"


def dependency_pins(words: list[str]) -> list[str]:
    """The `name==version` of each `dependency:` word in a list of what an extension uses."""
    return [one[len(DEPENDENCY_PREFIX):] for one in words if one.startswith(DEPENDENCY_PREFIX)]


def dependency_rows(pins: list[str], was: list[str] | None = None) -> list[tuple[Any, ...]]:
    """A row for each dependency: its name and its version. `was` is the pins an update
    replaces, so a version that changed says what it was."""
    before = {one.name: one.version for one in dependencies.of(was or [])}
    rows: list[tuple[Any, ...]] = []
    for one in dependencies.of(pins):
        old = before.get(one.name)
        rows.append((one.name, t("manager.trust.dependency_was", version=one.version, was=old)
                     if old and old != one.version else one.version))
    return rows


def _remote_name(surface: str) -> str:
    """A surface the manifest names, as a person would call it: its kind and its key."""
    kind, _, rest = surface.partition(":")
    if kind == "router":
        return t("manager.ext_page.play_router")
    subject, _, key = rest.partition(":") if kind == "verb" else ("", "", rest)
    return t(f"manager.ext_page.play_{kind}", key=_spaced_words(key),
             subject=_spaced_words(subject))


def _spaced_words(identifier: str) -> str:
    """A manifest's snake_case key as capitalized words. A key is an identifier, not a name
    the catalog spells, so it is capitalized here to sit in a Title Case phrase."""
    return " ".join(word.capitalize() for word in identifier.split("_"))


def _remote_names(words: list[str]) -> tuple[list[str], list[str]]:
    """Split what an extension uses from what a Remote can open, the second named by kind."""
    rest = [one for one in words if not one.startswith(PLAY_PREFIX)]
    return rest, [_remote_name(one[len(PLAY_PREFIX):])
                  for one in words if one.startswith(PLAY_PREFIX)]
