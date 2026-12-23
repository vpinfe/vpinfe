"""One job's panel: how it went, what it did to each thing, and where to go from there."""

from __future__ import annotations

import time
from functools import partial
from typing import Any

from nicegui import ui

from common.config import config_schema
from common.i18n import t
from common.runtime import jobs
from manager.extensions import ext_action, ext_lists
from manager.kit import deeplink, offload, panel, verbs, when
from manager.kit.on_page import on_page
from manager.library import import_report
from manager.settings import settings as settings_page
from manager.system import job_report, jobs_list

EVERY_SECONDS = 1.5

# The chip's tone for each outcome, in the vocabulary of `manager-tier--*`.
CHIPS = {jobs.RUNNING: "accent", jobs.DONE: "on", jobs_list.NEEDS_YOU: "table",
         jobs_list.WITH_ERRORS: "table", jobs.FAILED: "bad", jobs_list.STOPPED: "off"}

# The states of an item, in the order the panel lists them.
ITEM_ORDER = (jobs.ITEM_NEEDS_YOU, jobs.ITEM_FAILED, jobs.ITEM_DONE, jobs.ITEM_SKIPPED)

# The Manager page that shows each type of thing, where an item names no link of its own.
NO_WRAP = "whitespace-nowrap"
STRIPE_FROM = 4
OPENS_IN = {"game": "games", "table": "tables", "device": "devices",
            "collection": "collections"}


async def read(library: Any, job_id: str) -> dict[str, Any] | None:
    """The job with its items, and what the panel says about the jobs around it: the job
    that started it, and the fills it led to. None where there is no such job."""
    try:
        job = await offload.io(library.job, job_id)
    except Exception:  # noqa: BLE001 - a job that has gone reads as one that never was
        return None
    return {"job": job, **await offload.io(_around, library, job)}


def _around(library: Any, job: dict[str, Any]) -> dict[str, Any]:
    parent = ""
    started = job.get("started_by") or {}
    try:
        if started.get("by") == jobs.BY_JOB and started.get("job"):
            parent = jobs_list.named(library.job(str(started["job"])))
        filled = _fills(library, job) if job.get("items") else {}
    except Exception:  # noqa: BLE001 - what is around a job is a courtesy
        filled = {}
    return {"parent": parent, "filled": filled}


def _fills(library: Any, job: dict[str, Any]) -> dict[str, tuple[str, int]]:
    """Each thing a fill that came after this job added media to because of it, by id,
    with the fill and how many files."""
    if str(job.get("kind") or "") == jobs.KIND_MEDIA_FILL:
        return {}
    found: dict[str, tuple[str, int]] = {}
    since = float(job.get("started_at") or 0)
    for one in library.jobs(jobs_list.LIMIT):
        if one.get("kind") != jobs.KIND_MEDIA_FILL or float(one.get("started_at") or 0) < since:
            continue
        for item in library.job(str(one["id"])).get("items") or []:
            if item.get("caused_by") == job.get("id") and item.get("state") == jobs.ITEM_DONE:
                note = item.get("note")
                found[str(item.get("id") or "")] = (
                    str(one["id"]), len(note) if isinstance(note, list) else 1)
    return found


def name_of(job: dict[str, Any]) -> str:
    """The panel's title: what ran, and what it ran on."""
    target = jobs_list.target_said(job)
    if not target:
        return jobs_list.named(job)
    return t("manager.job.title", job=jobs_list.named(job), target=target)


def _chip(outcome: str) -> None:
    with ui.row().classes("manager-chips"):
        ui.label(t(f"manager.jobs.outcome.{outcome}")) \
            .classes(f"manager-tier manager-tier--{CHIPS[outcome]}")


def _took(job: dict[str, Any], now: float, running: bool) -> str:
    started = float(job.get("started_at") or 0)
    if not started:
        return ""
    ran = (float(job.get("finished_at") or now)) - started
    said = when.took(ran)
    return t("manager.job.so_far", took=said) if running else said


def _started(job: dict[str, Any], parent: str) -> str:
    at = when.at_second(float(job.get("started_at") or 0))
    started = job.get("started_by") or {}
    by = started.get("by") or jobs.BY_PERSON
    if by == jobs.BY_PERSON:
        return at
    if by == jobs.BY_SETTING:
        key = str(started.get("setting") or "")
        section, _, name = key.partition(".")
        return t("manager.job.started.setting", at=at,
                 setting=config_schema.label_for(name, section=section))
    if by == jobs.BY_JOB:
        return t("manager.job.started.job", at=at, job=parent) if parent else \
            t("manager.job.started.auto", at=at)
    return t(f"manager.job.started.{by}", at=at)


def _source(job: dict[str, Any]) -> Any:
    found = job.get("source")
    if not found:
        return None
    if found.get("link"):
        return panel.link_out(str(found["name"]), to=str(found["link"]))
    return str(found["name"])


def _facts(context: dict[str, Any], job: dict[str, Any], outcome: str) -> list[Any]:
    running = outcome == jobs.RUNNING
    now = time.time()
    entries: list[tuple[Any, Any]] = [
        (t("manager.jobs.outcome"), lambda: _chip(outcome)),
        (t("manager.jobs.started"), _started(job, context["extra"]["parent"]))]
    if took := _took(job, now, running):
        entries.append((t("manager.jobs.took"), took))
    if source := _source(job):
        entries.append((t("manager.job.from"), source))
    said = str((job.get("error") if outcome == jobs.FAILED else job.get("detail")) or "")
    if said and not running:
        entries.append((t("manager.jobs.detail"), said))
    return entries


def _now(context: dict[str, Any], job: dict[str, Any]) -> None:
    """What a running job is doing, and the way to stop it. Kept up to date in place, and
    the panel is built again once the job ends."""
    link = str((job.get("links") or {}).get("stop") or "") if job.get("stoppable") else ""
    with ui.column().classes("gap-1 w-full min-w-0"):
        words = ui.label(str(job.get("message") or "")).classes("manager-help")
        bar = ui.linear_progress(value=int(job.get("pct") or 0) / 100, show_value=False) \
            .props("rounded")
        if not job.get("pct"):
            bar.props("indeterminate")
        if link:
            with ui.row().classes("justify-end w-full"):
                panel.action(t("manager.page.stop"),
                             lambda: context["state"]["stop_job"](link, str(job["kind"])),
                             icon=verbs.STOP, inline=True, hint=panel.NO_HINT)()

    async def tick() -> None:
        try:
            now = await offload.io(context["library"].job, str(job["id"]))
        except Exception:  # noqa: BLE001 - the next tick tries again
            return
        if now.get("state") != jobs.RUNNING:
            await context["rebuild"]()
            return
        words.text = str(now.get("message") or "")
        bar.value = int(now.get("pct") or 0) / 100

    ui.timer(EVERY_SECONDS, tick)


def _address_of(item: dict[str, Any]) -> str:
    """Where an item with no actions of its own is opened."""
    if item.get("link"):
        return str(item["link"])
    kind, ident = str(item.get("type") or ""), str(item.get("id") or "")
    if kind == "tool":
        return settings_page.address_for(settings_page.TOOLS)
    view = OPENS_IN.get(kind)
    if not view:
        return ""
    keys = {"game": ident} if kind == "game" else {"table": ident} if kind == "table" \
        else {"collection": ident} if kind == "collection" else {}
    return "/manager?" + deeplink.query({"view": view, **keys})


@on_page
async def _run_action(extension: str, key: str, values: dict[str, Any]) -> None:
    standing = await offload.io(ext_lists.as_it_stands, {"name": extension})
    if action := ext_lists.declared_action(standing, key):
        rows = [str(one) for one in values.get("rows") or []]
        await ext_action.open_action(extension, action, values=values, rows=rows)
    else:
        ui.notify(t("said.action_failed"), type="negative")


def _own_actions(context: dict[str, Any], item: dict[str, Any]) -> list[dict[str, Any]]:
    """The actions the item names that can be drawn: a link, or one of its extension's."""
    extension = str(context["job"].get("extension") or "")
    return [act for act in item.get("actions") or [] if act.get("link") or extension]


def _actions(context: dict[str, Any], item: dict[str, Any]) -> None:
    extension = str(context["job"].get("extension") or "")
    for act in _own_actions(context, item):
        if act.get("link"):
            panel.link(str(act["label"]), to=str(act["link"]), classes=NO_WRAP)()
        else:
            async def run(one: dict[str, Any] = act) -> None:
                await _run_action(extension, str(one["action"]), dict(one.get("values") or {}))

            panel.link(str(act["label"]), to="#", on_click=run, classes=NO_WRAP)()


def _filled(context: dict[str, Any], item: dict[str, Any]) -> None:
    found = context["extra"]["filled"].get(str(item.get("id") or ""))
    if not found:
        return
    panel.link(t("manager.job.filled", count=found[1]), to=jobs_list.address(found[0]),
               classes="manager-job-quiet manager-job-help")()


def _note(item: dict[str, Any]) -> str:
    note = item.get("note") or ""
    return ", ".join(str(one) for one in note) if isinstance(note, list) else str(note)


def _item(context: dict[str, Any], item: dict[str, Any]) -> None:
    """The thing's name, cut to one line, and where to go from it."""
    name = str(item["name"])
    address = "" if _own_actions(context, item) else _address_of(item)
    with ui.row().classes("items-center gap-3 w-full no-wrap"):
        if address:
            panel.link(name, to=address, hint=name,
                       classes="truncate grow min-w-0 manager-job-quiet")()
        else:
            ui.label(name).classes("manager-fact-value truncate grow min-w-0").tooltip(name)
        with ui.row().classes("items-center gap-3 no-wrap shrink-0"):
            _actions(context, item)


def _record(context: dict[str, Any], item: dict[str, Any], alternate: bool) -> None:
    """An item and what was said of it, as one block, so a stripe covers both."""
    with ui.column().classes("gap-0 w-full min-w-0 manager-job-record").classes(
            add="manager-job-record--alt" if alternate else ""):
        _item(context, item)
        if _said(item) or context["extra"]["filled"].get(str(item.get("id") or "")):
            _under(context, item)


def _under(context: dict[str, Any], item: dict[str, Any]) -> None:
    """What was said of the thing, on the lines under its name."""
    mistake = item.get("error") or {}
    with ui.column().classes("gap-0 w-full min-w-0"):
        for said in (_note(item), mistake.get("text") or ""):
            if said:
                panel.line(said)
        if mistake.get("detail"):
            with panel.disclosure(t("manager.job.details")):
                ui.label(str(mistake["detail"])).classes("manager-help manager-job-detail-raw")
        if context["extra"]["filled"].get(str(item.get("id") or "")):
            _filled(context, item)


def _said(item: dict[str, Any]) -> bool:
    mistake = item.get("error") or {}
    return bool(_note(item) or mistake.get("text") or mistake.get("detail"))


def _groups(items: list[dict[str, Any]]) -> list[tuple[str, list[dict[str, Any]]]]:
    """Items by state in the order they are read, each split by the section they name."""
    found: list[tuple[str, list[dict[str, Any]]]] = []
    for state in ITEM_ORDER:
        held: dict[str, list[dict[str, Any]]] = {}
        for item in items:
            if item["state"] == state:
                held.setdefault(str(item.get("section") or ""), []).append(item)
        for section, group in held.items():
            found.append((section or t(f"manager.job.state.{state}"), group))
    return found


def _items(context: dict[str, Any], items: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    """The items as rows of the panel's one list, so a name, a line under it and a heading
    all start at the same edge."""
    entries: list[tuple[Any, ...]] = []
    for heading, group in _groups(items):
        entries.append((panel.HEADING, t("manager.job.group", heading=heading,
                                         count=len(group))))
        striped = len(group) > STRIPE_FROM
        for number, item in enumerate(group[:job_report.SHOWN]):
            entries.append((panel.FULL, partial(
                _record, context, item, striped and number % 2 == 1)))
        if len(group) > job_report.SHOWN:
            entries.append((panel.FULL, partial(
                panel.line, t("manager.job.more", count=len(group) - job_report.SHOWN))))
    return entries


async def details(context: dict[str, Any]) -> None:
    job = context["job"]
    outcome = jobs_list.outcome_of(job)
    report = str(job.get("kind") or "") in job_report.UNDER
    entries = _facts(context, job, outcome)
    if outcome == jobs.RUNNING:
        entries.append((panel.FULL, partial(_now, context, job)))
    if not report:
        entries.extend(_items(context, list(job.get("items") or [])))
    with ui.column().classes("gap-0 manager-form w-full min-w-0"):
        panel.facts(ui, entries)
        if report:
            await import_report.check(job)
            body = ui.column().classes("w-full gap-0 manager-wizard-body")
            job_report.draw(body, job)
            with ui.row().classes("pt-2"):
                job_report.in_its_own_tab(str(job["id"]))
    if (job.get("links") or {}).get("undo"):
        with ui.row().classes("justify-end w-full pt-2"):
            panel.action(t("manager.job.undo"),
                         lambda: context["state"]["undo_job"](str(job["id"]), context["rebuild"]),
                         icon=verbs.RESTORE, inline=True, hint=panel.NO_HINT)()
