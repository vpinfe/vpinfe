"""Record Media for one game or table: which kinds, and what becomes of the files already
there. How it records is the device's Recording settings, one press away. Then the
recording as a job, and a look at what it kept for a decision.

What a choice fills and replaces, and how long it takes, are the device's answer to
`POST /capture/plan`, asked again at each change rather than worked out here.
"""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from functools import partial
from typing import Any, Literal

from nicegui import ui

from common.capture import preflight
from common.capture import settings as capture_settings
from common.capture.adapters import PLAYFIELD
from common.capture.recorders import NO_SOUND
from common.capture.run import CHOOSE, FILL, INTERRUPTED, NO_VIEW, REPLACED, SAME_AS_PLAYFIELD
from common.capture.session import ASKED_BY_VIEW, AUDIO, KINDS, VIEW_SETTINGS, filed
from common.failures import why
from common.games import asset_origin
from common.i18n import size, t
from common.media.media_specs import media_label_map
from manager.kit import art, confirm, media_ownership, offload, panel, undo, verbs
from manager.kit import dialog as frame
from manager.kit.on_page import on_page
from manager.library import mediaview
from manager.settings import recording, settings

# Media's ticks are the device's What to Record: they are not rows of their own here.
TICKED_ELSEWHERE = frozenset({"sound", *recording.VIEWS, *recording.WINDOWS})
# Decides which rows the dialog lists, so it is set in Settings, not for one recording.
DEVICE_ONLY = frozenset({"scoreview_saves_as"})
# Whose file is a person's own, where a count says how many of what goes are theirs.
YOURS = frozenset({"user", asset_origin.UNKNOWN})
# What a recording's file is, by its kind's family: the session writes these.
MADE_AS = {"video": ".mp4", "image": ".png", "audio": ".mp3"}
_POLL_S = 1.0
_POLLS = 3600
# A run of a library can take a night.
_RUN_POLL_S = 2.0
_RUN_POLLS = 43200


def windows_of(library: Any, report: dict[str, Any] | None = None) -> dict[str, tuple[str, ...]]:
    """The picture and video kinds each window records on the device, which the device's
    Score View Shows decides: from `report` where there is one, else from discovery. A
    device that does not say records the DMD's."""
    said = {str(one["window"]): one["kinds"] for one in (report or {}).get("screens") or []
            if one.get("kinds")} or (capability(library) or {}).get("kinds")
    if not said:
        return dict(KINDS)
    return {str(window): tuple(pair) for window, pair in said.items()}


def _rows(windows: dict[str, tuple[str, ...]] | None = None) -> list[tuple[str, ...]]:
    """What the Record dialog lists: each window's kinds, the Playfield's Standard, Desktop
    and Full Single Screen image and video after the Playfield's own, then Audio."""
    rows: list[tuple[str, ...]] = []
    for window, pair in (windows or KINDS).items():
        rows.append(pair)
        if window == PLAYFIELD:
            rows.extend(ASKED_BY_VIEW.values())
    return [*rows, (AUDIO,)]


def order(kept: set[str] | None = None,
          windows: dict[str, tuple[str, ...]] | None = None) -> list[str]:
    """Every kind this dialog lists, window by window, then Audio; only the kinds the
    library keeps, where it says."""
    kinds = [kind for pair in _rows(windows) for kind in pair]
    return [kind for kind in kinds if not kept or filed(kind, "") in kept]


Target = tuple[str, str]


def targets(named: Sequence[Target]) -> dict[str, Any]:
    """The games and the tables of a plan's or a run's body, each `(game, table)` with
    "" for a game's own."""
    games = [game_id for game_id, table_id in named if not table_id]
    tables = [{"game": game_id, "table": table_id} for game_id, table_id in named if table_id]
    return {**({"games": games} if games else {}), **({"tables": tables} if tables else {})}


def target(game_id: str, table_id: str) -> dict[str, Any]:
    return targets([(game_id, table_id)])


def asked(named: Sequence[Target], existing: str, kinds: Sequence[str],
          chosen: dict[str, bool], changed: dict[str, Any]) -> dict[str, Any]:
    """The plan's and the run's body: the kinds ticked, and the settings changed here."""
    return {**targets(named), "existing": existing,
            "kinds": [kind for kind in kinds if chosen.get(kind)], "settings": dict(changed)}


def wanted(game_id: str, table_id: str, existing: str, kinds: Sequence[str],
           chosen: dict[str, bool], changed: dict[str, Any]) -> dict[str, Any]:
    return asked([(game_id, table_id)], existing, kinds, chosen, changed)


def confirmed(body: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    """A run that deletes files carries the count its plan said it would."""
    replacing = int(plan.get("replacing") or 0)
    return {**body, "confirmed": {"count": replacing}} if replacing else body


def notes_of(report: dict[str, Any]) -> dict[str, str]:
    """What the device says of each kind's screen besides whether it can record: by kind,
    the words of a screen's note."""
    return {kind: preflight.words(one["note"])
            for one in report.get("screens") or [] if one.get("note")
            for kind in one.get("kinds") or []}


def blocked(row: dict[str, Any] | None) -> str:
    """Why the device cannot record a plan row's kind, in words; "" where it can. A view
    the Playfield's own recording already draws is not blocked: the run leaves the second
    one out when both are ticked."""
    reason = (row or {}).get("reason")
    if not reason or reason.get("key") == SAME_AS_PLAYFIELD:
        return ""
    return preflight.words(reason)


def silent(row: dict[str, Any] | None) -> bool:
    """Whether a plan row is Table Audio under a recorder that records no sound, which the
    dialog leaves out rather than dims."""
    return ((row or {}).get("reason") or {}).get("key") == NO_SOUND


@dataclass
class Lists:
    """What the dialog offers: the kinds with files to fill, the kinds with files to
    replace, and why the device cannot record the rest, each reason with its kinds."""

    missing: list[str] = field(default_factory=list)
    replace: list[str] = field(default_factory=list)
    cannot: dict[str, list[str]] = field(default_factory=dict)


def lists_of(kinds: Sequence[str], slots: dict[str, dict[str, Any]]) -> Lists:
    """Sort the kinds into the lists. A kind the Playfield's own recording already draws,
    a view the tables are not played in, and Table Audio under a recorder that makes no
    sound, are in none of them."""
    found = Lists()
    for kind in kinds:
        row = slots.get(kind)
        if silent(row) or ((row or {}).get("reason") or {}).get("key") in (SAME_AS_PLAYFIELD,
                                                                           NO_VIEW):
            continue
        if said := blocked(row):
            found.cannot.setdefault(said, []).append(kind)
            continue
        if int((row or {}).get("missing") or 0):
            found.missing.append(kind)
        if int((row or {}).get("have") or 0):
            found.replace.append(kind)
    return found


def partly_downloaded(lists: Lists, slots: dict[str, dict[str, Any]]) -> bool:
    """Whether the files to replace are a mix of ones a catalog gave and others."""
    rows = [slots.get(kind) or {} for kind in lists.replace]
    return any(int(row.get("downloaded") or 0) for row in rows) \
        and any(int(row.get("have") or 0) > int(row.get("downloaded") or 0) for row in rows)


def replaceable(row: dict[str, Any] | None, downloaded_only: bool) -> int:
    """How many of a kind's files a Replace tick would record again."""
    return int((row or {}).get("downloaded" if downloaded_only else "have") or 0)


def body_of(named: Sequence[Target], fill: Sequence[str], replace: Sequence[str], *,
            downloaded_only: bool, existing: str) -> dict[str, Any]:
    """The body of a plan or a run. `existing` means something only for Choose After
    Recording."""
    return {**targets(named), "fill": list(fill), "replace": list(replace),
            "downloaded_only": downloaded_only, "existing": existing}


def kind_labels() -> dict[str, str]:
    """The kinds' names, with each view of the Playfield spelled out."""
    names = {"playfield": "auto", "playfield_video": "auto_video",
             "playfield_standard": "standard", "playfield_standard_video": "standard_video",
             "playfield_desktop": "desktop", "playfield_desktop_video": "desktop_video",
             "playfield_fss": "fss", "playfield_fss_video": "fss_video"}
    return {**media_label_map(), **{kind: t(f"manager.record.{name}")
                                    for kind, name in names.items()}}


def holds(row: dict[str, Any] | None) -> str:
    source = (row or {}).get("source")
    if source is None:
        return t("manager.media_ownership.missing")
    if source in YOURS:
        return t("manager.record.yours")
    if media_ownership.checked_for_updates(str(source)):
        return t("manager.record.downloaded")
    return media_ownership.source_name(str(source))


def record_label(plan: dict[str, Any]) -> str:
    """Record, with how many files it will make where there are some."""
    files = int(plan.get("fills") or 0) + int(plan.get("replacing") or 0) \
        + int(plan.get("asks") or 0)
    return t("manager.record.record_count", count=files) if files else t("manager.record.record")


def ticked(kinds: Sequence[str], slots: dict[str, dict[str, Any]],
           held: dict[str, bool]) -> dict[str, bool]:
    """Which kinds start ticked: what `held` says. A kind the device cannot record never
    is."""
    return {kind: not blocked(slots.get(kind)) and bool(held.get(kind, False))
            for kind in kinds}


def device_ticks(device: dict[str, Any], windows: dict[str, tuple[str, ...]]
                 ) -> dict[str, bool]:
    """The ticks the device's What to Record holds, by kind."""
    held: dict[str, bool] = {}
    for window, pair in windows.items():
        choice = str(device.get(window) or capture_settings.BOTH)
        held[pair[0]] = choice in (capture_settings.BOTH, capture_settings.IMAGE)
        held[pair[1]] = choice in (capture_settings.BOTH, capture_settings.VIDEO)
    for view, (picture, video) in ASKED_BY_VIEW.items():
        choice = str(device.get(VIEW_SETTINGS[view]) or capture_settings.NONE)
        held[picture] = choice in (capture_settings.BOTH, capture_settings.IMAGE)
        held[video] = choice in (capture_settings.BOTH, capture_settings.VIDEO)
    held[AUDIO] = bool(settings.value_for({"type": "bool"}, device.get("sound", False)))
    return held


def carried(held: dict[str, bool], slots: dict[str, dict[str, Any]],
            windows: dict[str, tuple[str, ...]]) -> dict[str, bool]:
    """`held` with a view the dialog leaves out as the Playfield's own picture ticked on the
    Playfield instead, so what the device was set to record is still recorded."""
    out = dict(held)
    for pair in ASKED_BY_VIEW.values():
        for place, kind in enumerate(pair):
            if held.get(kind) and ((slots.get(kind) or {}).get("reason") or {}
                                   ).get("key") == SAME_AS_PLAYFIELD:
                out[windows[PLAYFIELD][place]] = True
    return out


def fell_back_of(plan: dict[str, Any]) -> int | None:
    """How many tables of a plan are recorded from the screen instead; None before there
    is a plan, when the library's own tally stands."""
    return int(plan.get("fell_back") or 0) if plan else None


def _minutes(seconds: int) -> int:
    return max(1, round(seconds / 60))


def about(seconds: int) -> str:
    return t("manager.record.about_minutes", count=_minutes(seconds))


def recording_for(seconds: int) -> str:
    return t("manager.record.recording_for", count=_minutes(seconds))


def recorded_by(plan: dict[str, Any], held: Settings) -> str:
    """Who records and for how long, as the Recording row says it: the table's own
    recorder for one table, the device's over many."""
    targets_of = plan.get("targets") or []
    option = {one["key"]: one for one in held.options}
    recorder = str(targets_of[0].get("recorder") or "") if len(targets_of) == 1 else ""
    recorder = recorder or str(held.value(option.get(recording.RECORDER, {})) or "")
    length = held.value(option.get("length", {}))
    return t("manager.record.recorded_by",
             recorder=t("manager.record.recorder_vpx" if recorder == capture_settings.DRAWN
                        else "manager.record.recorder_screen"),
             length=t("manager.settings.seconds", value=length))


def slots_of(plan: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Each kind's row: over every target, and for a plan of one, that target's own."""
    found = {str(row["kind"]): dict(row) for row in plan.get("kinds") or []}
    if len(plan.get("targets") or []) == 1:
        for row in plan["targets"][0].get("kinds") or []:
            found[str(row["kind"])] = {**found.get(str(row["kind"]), {}), **row}
    return found


def by_source(plan: dict[str, Any]) -> list[str]:
    """How many files a run would delete, counted by whose they are."""
    theirs: dict[str, int] = {}
    yours = recorded = 0
    for source, count in (plan.get("replacing_by_source") or {}).items():
        if source == asset_origin.RECORDED:
            recorded += int(count)
        elif source in YOURS:
            yours += int(count)
        else:
            name = media_ownership.source_name(str(source))
            theirs[name] = theirs.get(name, 0) + int(count)
    return [t("manager.record.count_from", count=count, source=name)
            for name, count in theirs.items()] \
        + ([t("manager.record.count_recorded", count=recorded)] if recorded else []) \
        + ([t("manager.record.count_yours", count=yours)] if yours else [])


def going(plan: dict[str, Any]) -> list[str]:
    """Each file a recording would replace."""
    return [str(row.get("file") or "")
            for target in plan.get("targets") or [] for row in target.get("kinds") or []
            if row.get("does") == REPLACED and row.get("goes")]


def stopped(report: dict[str, Any], row: dict[str, Any] | None, running: bool) -> str:
    """Why Record cannot run now, in words; "" where it can."""
    if not preflight.offered(report):
        return preflight.words(report.get("reason") or {})
    return blocked(row) or (t("manager.record.table_running") if running else "")


def device_default(option: dict[str, Any], device: Any, value: Any) -> str:
    """The line under a setting changed for this recording, naming the device's value;
    "" while it holds the device's."""
    if settings.value_for(option, value) == settings.value_for(option, device):
        return ""
    said = settings.value_words(option, settings.value_for(option, device)) \
        or str(option.get("blank") or "") \
        or (t("manager.record.vpinfe_own") if recording.command_of(option) else "")
    return t("manager.record.device_default", value=said)


class Settings:
    """The Recording settings as this recording holds them: the device's, and the
    values changed for it alone."""

    def __init__(self, options: list[dict[str, Any]], device: dict[str, Any]) -> None:
        self.options = options
        self.device = device
        self.changed: dict[str, Any] = {}

    def value(self, option: dict[str, Any]) -> Any:
        key = option["key"]
        return self.changed.get(key, self.device.get(key, option.get("default")))

    def set(self, option: dict[str, Any], value: Any) -> None:
        """A number left empty, or a value the same as the device's, is the device's."""
        key = option["key"]
        held = self.device.get(key, option.get("default"))
        if (value in ("", None) and option.get("type") == "int") \
                or settings.value_for(option, value) == settings.value_for(option, held):
            self.changed.pop(key, None)
        else:
            self.changed[key] = value


def options_of(schema: list[dict[str, Any]]) -> list[dict[str, Any]]:
    section = next((block for block in schema
                    if str(block.get("name")) == recording.SECTION), {})
    return [option for option in section.get("options") or []
            if option["key"] not in TICKED_ELSEWHERE | DEVICE_ONLY]


def setting_rows(held: Settings, report: dict[str, Any], changed: Callable[[], Any],
                 rerender: Callable[[], None], falling: int | None = None,
                 browse: Callable[..., dict] | None = None) -> list[tuple[Any, Any]]:
    """The settings rows; Screen Recording's are drawn where `falling` of the tables, or
    the recorder chosen, record from the screen."""
    entries: list[tuple[Any, Any]] = []
    heading = ""
    offered = {recording.REPORT: report}
    recorder = recording.Recorder(
        report, held.value(next((one for one in held.options
                                 if one["key"] == recording.RECORDER), {})),
        rerender, tables=falling)
    for option in settings.by_group(recorder.visible(held.options)):
        group = str(option.get("group_label") or "")
        if group and group != heading:
            entries.append((panel.HEADING, group))
            entries += recorder.under_heading(str(option.get("group") or ""))
        heading = group
        device = held.device.get(option["key"], option.get("default"))
        shown: dict[str, Any] = {}

        def line(option: dict[str, Any] = option, device: Any = device,
                 shown: dict[str, Any] = shown) -> None:
            said = device_default(option, device, held.value(option))
            shown["line"] = panel.line(said)
            shown["line"].set_visibility(bool(said))

        async def save(value: Any, option: dict[str, Any] = option, device: Any = device,
                       shown: dict[str, Any] = shown) -> bool:
            held.set(option, value)
            said = device_default(option, device, held.value(option))
            if shown.get("line") is not None:
                shown["line"].set_text(said)
                shown["line"].set_visibility(bool(said))
            answer = changed()
            if inspect.isawaitable(answer):
                await answer
            return True

        # A number cleared shows what it goes back to.
        blank = settings.value_words(option, settings.value_for(option, device)) \
            if option.get("type") == "int" else str(option.get("blank") or "")
        entries.append((str(option.get("label") or option["key"]),
                        recorder.draws(option["key"], settings.control_for(
                            {**option, "blank": blank}, held.value(option),
                            recorder.saves(option["key"], save), suggestions=offered,
                            browse=browse))))
        entries += recorder.under(option["key"])
        entries.append((panel.ASIDE, line))
        if recording.command_of(option):
            recording.add_under(entries, option)
    return entries


@dataclass
class Read:
    """What the device answered when the dialog opened, and again each time it is left for
    its Recording settings and returned to."""

    report: dict[str, Any]
    schema: list[dict[str, Any]]
    values: dict[str, Any]
    playing: dict[str, Any]
    windows: dict[str, tuple[str, ...]]
    kinds: list[str]
    whole: dict[str, Any]
    slots: dict[str, dict[str, Any]] = field(default_factory=dict)

    @property
    def device(self) -> dict[str, Any]:
        return dict((self.values or {}).get(recording.SECTION) or {})


async def _read(library: Any, named: Sequence[Target]) -> Read:
    report, schema, values, playing = await asyncio.gather(
        offload.io(library.capture_report), offload.io(library.config_schema),
        offload.io(library.config_values), offload.io(library.play_state))
    windows = windows_of(library, report)
    kinds = order(set(library.kept_kinds().get("media") or ()) or None, windows)
    whole = await offload.io(library.plan_capture, {**targets(named), "kinds": kinds})
    return Read(report, schema, values, playing or {}, windows, kinds, whole, slots_of(whole))


@on_page
async def ask(library: Any, named: Sequence[Target], title: str,
              state: dict[str, Any], then: Callable[[], Any], *,
              only: Sequence[str] | None = None) -> None:
    """The Record dialog for these games or tables, then the recording. `only` offers the
    Missing list alone, with those kinds ticked."""
    try:
        read = await _read(library, named)
    except Exception as exc:  # noqa: BLE001 - said, and nothing was recorded
        ui.notify(t("manager.record.could_not_read"), caption=why(exc), type="warning")
        return
    if not preflight.offered(read.report):
        ui.notify(preflight.words(read.report.get("reason") or {}), type="warning")
        return

    def starting(now: Read) -> dict[str, bool]:
        if only is not None:
            return {kind: kind in only for kind in now.kinds}
        return carried(device_ticks(now.device, now.windows), now.slots, now.windows)

    chosen = ticked(read.kinds, read.slots, starting(read))
    answer = await _dialog(library, list(named), title, read, chosen, starting, {},
                           only is None)
    if answer is None:
        return
    if len(named) == 1:
        await _start(library, answer, state, then)
    else:
        await _start_run(library, answer, state, then)


async def _dialog(library: Any, named: list[Target], title: str, read: Read,
                  chosen: dict[str, bool], starting: Callable[[Read], dict[str, bool]],
                  swap: dict[str, bool], with_replace: bool) -> dict[str, Any] | None:
    """`chosen` is the Missing list's ticks and `swap` the Replace list's, by kind."""
    labels = kind_labels()
    now: dict[str, Any] = {"plan": {}, "asked": 0, "settings": False, "downloaded": False}
    held = Settings(options_of(read.schema), read.device)
    many = len(named) > 1
    touched: set[str] = set()
    client = ui.context.client

    def running() -> bool:
        return bool(read.playing.get("launching"))

    def lists() -> Lists:
        found = lists_of(read.kinds, read.slots)
        if not with_replace:
            found.replace = []
        return found

    def downloaded_only(found: Lists) -> bool:
        return many and now["downloaded"] and partly_downloaded(found, read.slots)

    def request(existing: str = FILL) -> dict[str, Any]:
        found = lists()
        only = downloaded_only(found)
        return body_of(
            named, [kind for kind in found.missing if chosen.get(kind)],
            [kind for kind in found.replace
             if swap.get(kind) and replaceable(read.slots.get(kind), only)],
            downloaded_only=only, existing=existing)

    def show() -> None:
        go.set_enabled(bool(now["plan"].get("recording")) and not running())
        go.set_text(record_label(now["plan"]))
        aside.refill()

    async def replan() -> None:
        now["asked"] += 1
        asked_at = now["asked"]
        body_asked = request()
        try:
            plan = await offload.io(library.plan_capture, body_asked) \
                if body_asked["fill"] or body_asked["replace"] \
                else {"recording": [], "kinds": [], "targets": now["plan"].get("targets") or []}
        except Exception as exc:  # noqa: BLE001 - the refusal is what the line says
            plan = {"error": why(exc)}
        if asked_at == now["asked"]:
            now["plan"] = plan
            show()

    def tick(kind: str, on: bool) -> Any:
        chosen[kind] = on
        touched.add(kind)
        return replan()

    def tick_replace(kind: str, on: bool) -> Any:
        swap[kind] = on
        return replan()

    async def only_downloaded(event: Any) -> None:
        now["downloaded"] = bool(event.value)
        ticks.refill()
        await replan()
        client.run_javascript("setTimeout(() => { const it = document.getElementById("
                              f"'c{held_switch['it'].id}'); if (it) it.focus(); }}, 80);")

    held_switch: dict[str, Any] = {}

    def draw_ticks() -> None:
        found = lists()
        _what(read, found, labels, many=many, fill=chosen, swap=swap,
              downloaded=downloaded_only(found),
              mixed=many and partly_downloaded(found, read.slots),
              on_fill=tick, on_replace=tick_replace, on_only=only_downloaded,
              held_switch=held_switch)

    def draw_ask() -> None:
        plan = now["plan"]
        who = {**plan, "targets": plan.get("targets") or read.whole.get("targets") or []}
        falling = fell_back_of(plan) if many else 0
        entries: list[tuple[Any, Any]] = []
        if said := plan.get("error"):
            entries.append((panel.ASIDE, lambda: panel.line(said)))
        if plan.get("recording"):
            entries.append((t("manager.record.estimate"),
                            lambda: ui.label(about(int(plan.get("estimate_seconds") or 0)))
                            .classes("manager-fact-value")))
        entries.append((t("manager.record.recording"), lambda: _uses(who, held, settings_page)))
        if falling:
            entries.append((panel.ASIDE,
                            lambda: panel.line(t("manager.record.from_screen", count=falling))))
        with ui.column().classes("w-full manager-record-facts"):
            panel.facts(ui, entries)

    ticks = panel.region(draw_ticks)
    aside = panel.region(draw_ask)

    async def settings_page() -> None:
        """The device's Recording settings, in this dialog: Record Media stays where it
        was, with what it was holding, for the way back."""
        now["settings"] = True
        try:
            held_height = int(await ui.run_javascript(
                f"getHtmlElement({held_area.id}).offsetHeight"
                f" + getHtmlElement({heading.id}).offsetHeight", timeout=3.0) or 0)
        except TimeoutError:
            held_height = 0
        if held_height:
            page_area.style(f"height: {held_height}px")
        heading.set_visibility(False)
        held_area.set_visibility(False)
        ticks_foot.set_visibility(False)
        page_area.clear()
        page_area.set_visibility(True)
        page_foot.set_visibility(True)
        page = settings.SchemaPage(library, "hardware.recording", (recording.SECTION,),
                                   None, [], t("manager.record.recording_settings"))
        with page_area:
            page.region()
        await page.region.refilled()

    @on_page
    async def come_back() -> None:
        try:
            fresh = await _read(library, named)
        except Exception as exc:  # noqa: BLE001 - the dialog keeps what it had
            ui.notify(t("manager.record.could_not_read"), caption=why(exc), type="warning")
        else:
            was_blocked = {kind: bool(blocked(read.slots.get(kind))) for kind in read.kinds}
            kept = {kind: on for kind, on in chosen.items() if kind in touched}
            read.__dict__.update(fresh.__dict__)
            held.options, held.device = options_of(read.schema), read.device
            wants = starting(read)
            chosen.clear()
            chosen.update(ticked(read.kinds, read.slots,
                                 {kind: kept[kind] if kind in kept and not was_blocked.get(kind)
                                  else wants.get(kind, False) for kind in read.kinds}))
        now["settings"] = False
        now["plan"] = {}
        show()
        page_area.set_visibility(False)
        page_foot.set_visibility(False)
        heading.set_visibility(True)
        held_area.set_visibility(True)
        ticks_foot.set_visibility(True)
        ticks.refill()
        await replan()

    @on_page
    async def record() -> None:
        plan = now["plan"]
        replacing = int(plan.get("replacing") or 0)
        if replacing:
            answer = await confirm.ask(
                t("manager.record.replace_ask", count=replacing),
                detail=t("manager.record.replace_detail", count=replacing),
                lines=by_source(plan) if many else going(plan),
                confirm=t("manager.record.replace_confirm"), icon=verbs.RECORD, danger=False,
                second=(t("manager.record.replace_later"), verbs.REVIEW), wide=True)
            if answer is confirm.Answer.CANCEL:
                return
            if answer is confirm.Answer.SECOND:
                box.submit(request(CHOOSE))
                return
        box.submit(confirmed(request(), plan))

    with frame.opened("", size="wide", ignore_outside_click=True) as box:
        heading = ui.label(title).classes("manager-dialog-title")
        held_area = ui.element("div").classes("manager-dialog-body")
        with held_area:
            if running():
                with ui.element("div").classes("manager-attention w-full"):
                    ui.icon("error_outline").classes("manager-attention-icon")
                    ui.label(t("manager.record.table_running")) \
                        .classes("manager-attention-line")
            ticks()
            aside()
        page_area = ui.element("div").classes("manager-dialog-body") \
            .style("max-height: calc(100vh - 12rem); overflow-y: auto")
        page_area.set_visibility(False)
        ticks_foot = frame.footer()
        with ticks_foot:
            frame.cancel(lambda: box.submit(None))
            go = frame.answer(t("manager.record.record"), record, icon=verbs.RECORD)
        page_foot = frame.footer()
        with page_foot:
            frame.back(t("manager.record.back"), come_back)
        page_foot.set_visibility(False)
        go.set_enabled(False)
    await replan()
    answer: dict[str, Any] | None = await box
    return answer


def _uses(plan: dict[str, Any], held: Settings,
          open_settings: Callable[[], Any]) -> None:
    """Who records, and for how long, with the way to change it."""
    with ui.row().classes("items-center gap-3 no-wrap min-w-0"):
        ui.label(recorded_by(plan, held)).classes("manager-fact-value")
        panel.action(t("manager.record.recording_settings"), open_settings, icon=verbs.TUNE,
                     hint=panel.NO_HINT)()


def _what(read: Read, found: Lists, labels: dict[str, str], *, many: bool,
          fill: dict[str, bool], swap: dict[str, bool], downloaded: bool, mixed: bool,
          on_fill: Callable[[str, bool], Any], on_replace: Callable[[str, bool], Any],
          on_only: Callable[[Any], Any], held_switch: dict[str, Any]) -> None:
    """The lists of kinds, each under its own heading. Over several games each box counts
    the games it covers."""
    with ui.column().classes("w-full gap-y-2 manager-record-ticks"):
        if found.missing:
            _list(t("manager.record.missing_list"), found.missing, labels, fill, on_fill,
                  {kind: int(read.slots[kind].get("missing") or 0) for kind in found.missing},
                  many, first=True)
        if found.replace:
            def only() -> None:
                held_switch["it"] = ui.switch(t("manager.record.downloaded_only"),
                                              value=downloaded, on_change=on_only) \
                    .props("dense color=positive")

            _list(t("manager.record.replace_list"), found.replace, labels, swap, on_replace,
                  {kind: replaceable(read.slots[kind], downloaded) for kind in found.replace},
                  many, extra=only if mixed else None, first=not found.missing)
        if found.cannot:
            with ui.row().classes("w-full manager-heading-row"
                                  + ("" if found.missing or found.replace
                                     else " manager-heading-row--first")):
                ui.label(t("manager.record.cant_record")).classes("manager-fact-heading")
            for said, kinds in found.cannot.items():
                ui.label(t("manager.record.cant_these", why=said,
                           kinds=", ".join(labels.get(kind, kind) for kind in kinds))) \
                    .classes("manager-help")


def _list(heading: str, kinds: Sequence[str], labels: dict[str, str], ticks: dict[str, bool],
          on_tick: Callable[[str, bool], Any], counts: dict[str, int], many: bool, *,
          extra: Callable[[], None] | None = None, first: bool = False) -> None:
    """One list of boxes: pictures down the left and videos down the right where there are
    both. A kind with none to record is dimmed and never ticked."""
    with ui.row().classes("w-full items-center justify-between gap-x-6 manager-heading-row"
                          + (" manager-heading-row--first" if first else "")):
        ui.label(heading).classes("manager-fact-heading")
        if extra is not None:
            extra()
    pictures = [kind for kind in kinds if not kind.endswith("_video")]
    videos = [kind for kind in kinds if kind.endswith("_video")]
    columns = [pictures, videos] if pictures and videos else [list(kinds)]
    with ui.grid(columns="repeat(auto-fill, minmax(15rem, 1fr))").classes("w-full gap-x-6 gap-y-0"):
        for column in columns:
            with ui.column().classes("gap-0 min-w-0" if len(columns) == 2 else "contents"):
                for kind in column:
                    count = counts[kind]
                    with ui.row().classes("w-full items-center no-wrap gap-x-2 min-w-0"):
                        box = ui.checkbox(labels.get(kind, kind),
                                          value=bool(ticks.get(kind)) and count > 0) \
                            .props("dense")
                        if many:
                            ui.label(t("manager.record.games_count", count=count)) \
                                .classes("manager-help ml-auto whitespace-nowrap")
                        if count:
                            box.on_value_change(
                                lambda event, kind=kind: on_tick(kind, bool(event.value)))
                        else:
                            box.set_enabled(False)


def capability(library: Any) -> dict[str, Any] | None:
    """Discovery's `capture`: whether this install records, and why not; None where it
    does not record at all."""
    return next((one for one in library.discovery().get("capabilities") or []
                 if one.get("name") == "capture"), None)


def verb(library: Any, run_it: Callable[[], Any]) -> panel.Verb | None:
    """Record Media, refused with the device's reason where it records nothing, and left
    out where the install does not record."""
    able = capability(library)
    if able is None:
        return None
    available = bool(able.get("available"))
    return panel.Verb(t("manager.record.record_media"), run_it if available else None,
                      hint="" if available else str(able.get("reason") or ""))


@on_page
async def _start(library: Any, body: dict[str, Any], state: dict[str, Any],
                 then: Callable[[], Any]) -> None:
    try:
        job = await offload.io(library.start_capture, body)
    except Exception as exc:  # noqa: BLE001 - said, and nothing was recorded
        ui.notify(t("manager.record.could_not_start"), caption=why(exc), type="warning")
        return
    watch = state.get("watch_jobs")
    if callable(watch):
        watch()
    await finished(library, str(job.get("id") or ""), then)


async def ended_job(library: Any, job_id: str, *, every: float = _POLL_S,
                    polls: int = _POLLS) -> dict[str, Any]:
    """A recording's job once it ends: what it answered, or `error` where the job itself
    failed; {} where the job could not be read."""
    for _ in range(polls):
        await asyncio.sleep(every)
        try:
            found = await offload.io(library.capture_job, job_id)
        except Exception:  # noqa: BLE001 - the job line still reports it
            return {}
        if found.get("state") == "running":
            continue
        if found.get("state") == "failed":
            return {"error": str(found.get("error") or "")}
        return dict(found.get("result") or {})
    return {}


async def ended(library: Any, job_id: str) -> dict[str, Any]:
    """A recording's job once it ends: its table's outcome, with `error` where the job
    itself failed; {} where the job could not be read."""
    result = await ended_job(library, job_id)
    if not result or "error" in result:
        return result
    return dict((result.get("tables") or [{}])[0])


@on_page
async def _start_run(library: Any, body: dict[str, Any], state: dict[str, Any],
                     then: Callable[[], Any]) -> None:
    try:
        job = await offload.io(library.start_capture, body)
    except Exception as exc:  # noqa: BLE001 - said, and nothing was recorded
        ui.notify(t("manager.record.could_not_start"), caption=why(exc), type="warning")
        return
    watch = state.get("watch_jobs")
    if callable(watch):
        watch()
    await follow_run(library, str(job.get("id") or ""), state, then)


@on_page
async def follow_run(library: Any, job_id: str, state: dict[str, Any],
                     then: Callable[[], Any]) -> None:
    """Wait for a run's job, however long, and say how it ended."""
    await say_run(library, await ended_job(library, job_id, every=_RUN_POLL_S,
                                           polls=_RUN_POLLS), state, then)


def waiting(run: dict[str, Any]) -> tuple[str, str]:
    """What the job line says of a run left waiting, and why on hover; ("", "") for one
    that is going, or none."""
    if run.get("state") != "paused":
        return "", ""
    reason = dict(run.get("reason") or {})
    at, of = int(run.get("done") or 0) + 1, int(run.get("of") or 0)
    if reason.get("key") == INTERRUPTED:
        return t("manager.record.run_stopped", at=at, of=of), preflight.words(reason)
    return (t("manager.record.run_paused", at=at, of=of),
            preflight.words(reason) if reason else "")


def run_failures(tables: Sequence[dict[str, Any]]) -> str:
    """Why a run's games or kinds failed, each reason once: with the kinds it stopped, or
    how many games it stopped where they failed whole."""
    labels = media_label_map()
    kinds: dict[str, list[str]] = {}
    games: dict[str, int] = {}
    for one in tables:
        if one.get("state") == "failed" and one.get("reason"):
            said = failed_because(one)
            games[said] = games.get(said, 0) + 1
        for kind in one.get("failed") or []:
            label = labels.get(str(kind.get("kind") or ""), str(kind.get("kind") or ""))
            stopped = kinds.setdefault(failed_because(kind), [])
            if label not in stopped:
                stopped.append(label)
    return "; ".join(
        [t("manager.record.failed_kinds", kinds=", ".join(names), reason=said)
         for said, names in kinds.items()]
        + [t("manager.record.failed_games", reason=said, count=count)
           for said, count in games.items()])


def fell_back(tables: Sequence[dict[str, Any]]) -> str:
    """That tables went to Screen Recording, said once; empty where none did."""
    count = sum(1 for one in tables if one.get("fell_back") and one.get("placed"))
    return t("manager.record.fell_back", count=count) if count else ""


def run_outcome(result: dict[str, Any]) -> tuple[str, Level, str]:
    """What a run of many says when its job ends: the words, the notice type, and a
    caption with why anything failed, or why it paused."""
    tables = list(result.get("tables") or [])
    ending = dict(result.get("run") or {})
    if ending.get("state") == "paused":
        reason = ending.get("reason")
        return (t("manager.record.run_paused", at=int(ending.get("done") or 0) + 1,
                  of=int(ending.get("of") or 0)), "warning",
                preflight.words(reason) if reason else "")
    recorded = sum(1 for one in tables if one.get("state") == "recorded")
    failed = sum(1 for one in tables if one.get("state") == "failed")
    waiting = sum(len(one.get("proposed") or []) for one in tables)
    caption = "; ".join(found for found in (run_failures(tables), fell_back(tables)) if found)
    if not recorded:
        if failed:
            return t("manager.record.could_not_record"), "negative", caption
        return t("manager.record.empty"), "info", ""
    said = t("manager.record.run_recorded", count=recorded)
    if failed:
        said = t("manager.record.recorded_failed", recorded=said, failed=failed)
    if waiting:
        said = t("manager.record.run_waiting", said=said, count=waiting)
    return said, "warning" if caption else "positive", caption


@on_page
async def say_run(library: Any, result: dict[str, Any], state: dict[str, Any],
                  then: Callable[[], Any]) -> None:
    """The end of a run of many: one notice, with Review where it ended leaving
    recordings for a decision, else Show where anything was placed."""
    if not result:
        return
    if "error" in result:
        ui.notify(t("manager.record.could_not_record"), caption=str(result["error"]),
                  type="negative")
        return
    said, level, caption = run_outcome(result)
    tables = list(result.get("tables") or [])
    placed = any(one.get("placed") for one in tables)
    waiting = [] if (result.get("run") or {}).get("state") == "paused" else [
        str(one.get("id") or "") for table in tables for one in table.get("proposed") or []]
    show = state.get("show_recorded")
    if waiting:
        undo.act(said, t("manager.record.review"), lambda: review(library, then, waiting),
                 warn=level != "positive", caption=caption)
    elif placed and callable(show):
        undo.act(said, t("manager.page.show"), show, warn=level != "positive",
                 caption=caption)
    else:
        ui.notify(said, type=level, caption=caption, multi_line=bool(caption))
    if placed:
        await _call(then)


@on_page
async def finished(library: Any, job_id: str, then: Callable[[], Any]) -> dict[str, Any]:
    """Wait for a recording's job and say what it did. Answers the table's outcome, {}
    where the job failed."""
    ran = await ended(library, job_id)
    await say(library, ran, then)
    return {} if "error" in ran else ran


@on_page
async def say(library: Any, ran: dict[str, Any], then: Callable[[], Any]) -> None:
    """The end of one table's recording: the notice, the panel read again where files were
    placed, and the review of what was kept for a decision."""
    if not ran:
        return
    if "error" in ran:
        ui.notify(t("manager.record.could_not_record"), caption=str(ran["error"]),
                  type="negative")
        return
    said, level, caption = outcome(ran)
    ui.notify(said, type=level, caption=caption, multi_line=bool(caption))
    if ran.get("placed"):
        await _call(then)
    proposed = [str(one.get("id") or "") for one in ran.get("proposed") or []]
    if proposed:
        await review(library, then, proposed)


async def _call(then: Callable[[], Any]) -> None:
    answer = then()
    if inspect.isawaitable(answer):
        await answer


def failed_because(one: dict[str, Any]) -> str:
    """Why one kind failed, with what the program said where it said something."""
    reason = dict(one.get("reason") or {})
    said = preflight.words(reason)
    detail = str(reason.get("detail") or "")
    return t("manager.record.said_detail", said=said, detail=detail) if detail else said


def failures(failed: Sequence[dict[str, Any]]) -> str:
    """Why kinds failed, each reason once with the kinds it stopped."""
    labels = media_label_map()
    stopped: dict[str, list[str]] = {}
    for one in failed:
        kind = str(one.get("kind") or "")
        stopped.setdefault(failed_because(one), []).append(labels.get(kind, kind))
    return "; ".join(t("manager.record.failed_kinds", kinds=", ".join(kinds), reason=said)
                     for said, kinds in stopped.items())


Level = Literal["positive", "negative", "warning", "info"]


def outcome(ran: dict[str, Any]) -> tuple[str, Level, str]:
    """What one table's recording says when it ends: the words, the notice type, and a
    caption with why anything failed."""
    reason = dict(ran.get("reason") or {})
    failed = list(ran.get("failed") or [])
    made = len(ran.get("placed") or []) + len(ran.get("proposed") or [])
    if ran.get("state") == "skipped":
        return preflight.words(reason), "info", ""
    if ran.get("state") == "closed":
        return preflight.words(reason), "warning", ""
    if not made and reason:
        detail = str(reason.get("detail") or "")
        return (t("manager.record.could_not_record"), "negative",
                t("manager.record.said_detail", said=preflight.words(reason), detail=detail)
                if detail else preflight.words(reason))
    if not made:
        return t("manager.record.could_not_record"), "negative", failures(failed)
    recorded = t("manager.record.recorded", count=made)
    note = fell_back([ran])
    if failed:
        return (t("manager.record.recorded_failed", recorded=recorded, failed=len(failed)),
                "warning", "; ".join(found for found in (failures(failed), note) if found))
    return recorded, "warning" if note else "positive", note


def grouped(rows: Sequence[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Recordings waiting, a game at a time and a table apart from its game, in the
    order the first of each was kept; on each, window by window."""
    pages: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in rows:
        pages.setdefault((str(row.get("game_id") or ""), str(row.get("table_id") or "")),
                         []).append(row)
    rank = {kind: at for at, kind in enumerate(order())}
    return [sorted(page, key=lambda row: rank.get(str(row.get("kind") or ""), len(rank)))
            for page in pages.values()]


def waiting_in(listing: dict[str, Any], game_id: str, table_id: str,
               kind: str) -> list[dict[str, Any]]:
    """The recordings kept for a decision on one slot."""
    return [row for row in listing.get("proposals") or []
            if str(row.get("game_id") or "") == game_id
            and str(row.get("table_id") or "") == table_id
            and str(row.get("kind") or "") == kind]


async def waiting_on(library: Any, game_id: str, table_id: str,
                     kind: str) -> list[dict[str, Any]]:
    """`waiting_in`, read from the device; none where they cannot be read."""
    try:
        listing = await offload.io(library.capture_proposals)
    except Exception:  # noqa: BLE001 - a slot draws without the line, never fails for it
        return []
    return waiting_in(listing, game_id, table_id, kind)


def waiting_line(library: Any, rows: Sequence[dict[str, Any]],
                 then: Callable[[], Any]) -> None:
    """Under a slot: that a recording waits, with Review and Discard. `then` runs once
    either has settled it."""
    ids = [str(row.get("id") or "") for row in rows]

    async def settled() -> None:
        for game_id in {str(row.get("game_id") or "") for row in rows}:
            library.forget_media(game_id)
        await _call(then)

    @on_page
    async def look() -> None:
        await review(library, settled, ids)

    @on_page
    async def throw() -> None:
        try:
            for one in ids:
                await offload.io(library.use_proposal, one, False)
        except Exception as exc:  # noqa: BLE001 - it still waits on the device
            ui.notify(t("manager.record.could_not_discard"), caption=why(exc),
                      type="negative")
            return
        await _call(then)

    with ui.row().classes("items-center gap-2 w-full"):
        ui.label(t("manager.record.waiting_here", count=len(ids),
                   size=size(sum(int(row.get("size") or 0) for row in rows)))) \
            .classes("manager-help")
        panel.action(t("manager.record.review"), look, icon=verbs.REVIEW, inline=True,
                     hint=t("manager.record.review.help"))()
        panel.action(t("manager.record.discard"), throw, icon=verbs.DISCARD, inline=True,
                     hint=panel.NO_HINT)()


SKIP, NEXT, DONE = "skip", "next", "done"


def onward(at: int, of: int, settled: bool) -> str:
    """The way on from a review's game: Done from the last, Next once every file on it
    is decided, and Skip before that."""
    if at >= of - 1:
        return DONE
    return NEXT if settled else SKIP


@on_page
async def review(library: Any, then: Callable[[], Any],
                 proposed: Sequence[str] | None = None) -> None:
    """The recordings kept for a decision, a game at a time, each beside the file its
    slot holds now; `proposed` narrows them to those. `then` runs once the review closes
    where any was used."""
    try:
        listing = await offload.io(library.capture_proposals)
    except Exception as exc:  # noqa: BLE001 - they still wait on the device
        ui.notify(t("manager.record.waiting_failed"), caption=why(exc),
                  type="warning")
        return
    pages = grouped([row for row in listing.get("proposals") or []
                     if proposed is None or row.get("id") in proposed])
    if not pages:
        return
    many = len(pages) > 1
    now: dict[str, Any] = {"at": 0, "decided": set(), "used": False}

    def decided(proposal_id: str, use: bool) -> None:
        now["decided"].add(proposal_id)
        now["used"] = now["used"] or use
        foot()

    def foot() -> None:
        way = onward(now["at"], len(pages),
                     all(row.get("id") in now["decided"] for row in pages[now["at"]]))
        stop.set_visibility(way != DONE)
        skip.set_visibility(way == SKIP)
        ahead.set_visibility(way == NEXT)
        done.set_visibility(way == DONE)

    def draw() -> None:
        page = pages[now["at"]]
        title.set_text(t("manager.record.review_title", name=str(page[0].get("name") or "")))
        if many:
            bar.set_value((now["at"] + 1) / len(pages))
            place.set_text(t("manager.record.review_at", at=now["at"] + 1, of=len(pages)))
        body.clear()
        with body:
            for row in page:
                proposal(library, row, partial(decided, str(row.get("id") or "")))
        foot()

    def on() -> None:
        now["at"] += 1
        draw()
        ui.run_javascript(f"document.getElementById('c{body.id}')?.scrollTo(0, 0)")

    with frame.opened("", size="wide", tall=many, ignore_outside_click=True,
                      classes="manager-dialog--series" if many else "") as box:
        title = ui.label("").classes("manager-dialog-title")
        if many:
            with ui.row().classes("w-full items-center gap-3 no-wrap pb-2"):
                bar = ui.linear_progress(value=0, show_value=False).props("rounded") \
                    .classes("grow")
                place = ui.label("").classes("manager-help whitespace-nowrap shrink-0")
        body = ui.column().classes("w-full gap-2 no-wrap manager-series-body")
        with frame.footer():
            stop = frame.quiet(t("manager.record.stop"), lambda: box.submit(True),
                               icon=verbs.STOP)
            skip = frame.quiet(t("manager.record.skip"), on, icon=verbs.SKIP)
            ahead = frame.answer(t("word.next"), on, icon=verbs.NEXT)
            done = frame.answer(t("word.done"), lambda: box.submit(True), icon=verbs.DONE)
        draw()
    await box
    if now["decided"]:
        await _call(then)
    left = [str(row.get("id") or "") for page in pages for row in page
            if row.get("id") not in now["decided"]]
    if left:
        undo.act(t("manager.record.still_waiting", count=len(left)), t("manager.record.review"),
                 lambda: review(library, then, left), warn=True)


def deleted(displaced: Sequence[str], replaces: dict[str, Any] | None) -> list[str]:
    """Every file placing a recording deletes: those its name displaces at its tier, and
    the file serving the slot where that goes too."""
    going = list(displaced)
    path = str((replaces or {}).get("path") or "")
    if path and (replaces or {}).get("goes") and path not in going:
        going.append(path)
    return going


def proposal(library: Any, row: dict[str, Any], decided: Callable[[bool], Any], *,
             titled: bool = True) -> None:
    """One recording beside the file it would take the place of. Use This and Discard are
    under the new recording only; the current file has no buttons. `decided` hears which,
    once it is done."""
    kind, game_id = str(row.get("kind") or ""), str(row.get("game_id") or "")
    table_id = str(row.get("table_id") or "")
    label = media_label_map().get(kind) or kind_labels().get(kind, kind)
    replaces = row.get("replaces") or None
    if titled:
        panel.facts(ui, [(panel.HEADING, label)])
    with ui.row().classes("w-full gap-3 no-wrap items-start"):
        with ui.column().classes("gap-0 flex-1 min-w-0"):
            ui.label(t("manager.record.current")).classes("manager-card-title")
            if replaces:
                with ui.element("div").classes("manager-slot-art"):
                    mediaview.preview(art.media(game_id, kind, table_id, size=art.PANEL),
                                      kind, label)
                panel.line(holds(replaces), hint=str(replaces.get("path") or ""))
            else:
                ui.label(t("manager.record.nothing_there")).classes("manager-help")
        with ui.column().classes("gap-0 flex-1 min-w-0"):
            ui.label(t("manager.record.new_recording")).classes("manager-card-title")
            with ui.element("div").classes("manager-slot-art"):
                mediaview.preview(str(row.get("url") or ""), kind, label)
            ui.label(size(int(row.get("size") or 0))).classes("manager-help")
            strip = ui.row().classes("items-center gap-2 w-full manager-slot-actions")

    def settled(word: str, level: str) -> None:
        strip.clear()
        with strip:
            panel.state(word, level)()

    @on_page
    async def use() -> None:
        try:
            going = deleted(await offload.io(library.displaced_by, game_id, table_id, kind,
                                             str(row.get("file") or "")), replaces)
        except Exception as exc:  # noqa: BLE001 - nothing is placed unasked
            ui.notify(t("manager.mediasource.slot_failed"), caption=why(exc),
                      type="negative")
            return
        if going and not await confirm.replace(label, going):
            return
        try:
            await offload.io(library.use_proposal, str(row["id"]), True)
        except Exception as exc:  # noqa: BLE001 - it still waits on the device
            ui.notify(t("manager.record.could_not_use"), caption=why(exc), type="negative")
            return
        settled(t("manager.record.used"), "on")
        await _call(lambda: decided(True))

    @on_page
    async def discard() -> None:
        try:
            await offload.io(library.use_proposal, str(row["id"]), False)
        except Exception as exc:  # noqa: BLE001 - it still waits on the device
            ui.notify(t("manager.record.could_not_discard"), caption=why(exc),
                      type="negative")
            return
        settled(t("manager.record.discarded"), "off")
        await _call(lambda: decided(False))

    with strip:
        panel.action(t("manager.record.use_this"), use, icon=verbs.ACCEPT,
                     hint=t("manager.record.use_this.help"))()
        panel.action(t("manager.record.discard"), discard, icon=verbs.DISCARD,
                     hint=panel.NO_HINT)()
