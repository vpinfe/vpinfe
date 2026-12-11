"""What has run since this install started, one row per job.

Drawn on the Jobs page. Every finished job is kept on disk for Keep Jobs For, so a restart
does not empty the list.
"""

from __future__ import annotations

from typing import Any

from common.i18n import t
from common.runtime import jobs
from manager.kit import deeplink, grid, states, when

SCOPE = "manager.jobs"

LIMIT = jobs.LIST_MAX

STOPPED = "stopped"
# Finished, with parts that failed. A `done` job to the registry, which has
# three states; to the person reading the list it is a run to open.
WITH_ERRORS = "with_errors"
# Finished, with something waiting on the person.
NEEDS_YOU = "needs_you"
OUTCOMES = (jobs.RUNNING, jobs.DONE, NEEDS_YOU, WITH_ERRORS, jobs.FAILED, STOPPED)


def _outcome(one: str, tone: str, glyph: str = "") -> states.State:
    return states.State(one, t(f"manager.jobs.outcome.{one}"),
                        t(f"manager.jobs.outcome.{one}.help"), tone=tone, glyph=glyph)


# In the order a job lives: running, then how it ended.
OUTCOME_STATES = states.Table(
    covers=t("manager.jobs.outcome.help"),
    states=(_outcome(jobs.RUNNING, states.ACCENT),
            _outcome(jobs.DONE, states.PLAIN, states.TICK),
            _outcome(NEEDS_YOU, states.WARN),
            _outcome(WITH_ERRORS, states.WARN),
            _outcome(jobs.FAILED, states.BAD),
            _outcome(STOPPED, states.QUIET)))


def _said(field: str) -> dict[str, Any]:
    """A column whose cell holds a number to sort by, and shows the row's `<field>_said`."""
    return {":valueFormatter": f"params => (params.data || {{}}).{field}_said || ''"}


COLUMNS = [
    grid.identifier("what", t("manager.jobs.what"), 230, pinned="left",
                    help=grid.NO_HELP),
    grid.column("target", t("manager.jobs.target"), 200,
                help=t("manager.jobs.target.help")),
    grid.column("started", t("manager.jobs.started"), 190, filter=False,
                help=t("manager.jobs.started.help"), **_said("started")),
    grid.column("took", t("manager.jobs.took"), 130, filter=False,
                help=t("manager.jobs.took.help"), **_said("took")),
    OUTCOME_STATES.column("outcome", t("manager.jobs.outcome"), 140),
    grid.column("detail", t("manager.jobs.detail"), 420, help=grid.NO_HELP),
]


def address(job_id: str) -> str:
    """The Manager address of one job's panel."""
    return "/manager?" + deeplink.query({"view": "jobs", "job": job_id})


def outcome_of(job: dict[str, Any]) -> str:
    """The first that holds: running, failed, needs you, stopped, done with errors, done."""
    state = str(job.get("state") or "")
    if state != jobs.DONE:
        return state
    if int((job.get("counts") or {}).get(jobs.ITEM_NEEDS_YOU) or 0):
        return NEEDS_YOU
    if job.get("stopped"):
        return STOPPED
    if int(job.get("problems") or 0):
        return WITH_ERRORS
    return state


# The outcomes worth going to read, which the rail's Jobs entry counts.
TO_LOOK_AT = (jobs.FAILED, NEEDS_YOU, WITH_ERRORS)
# Named in the tooltip up to here, and counted past it.
NAMED_UP_TO = 3


def unseen(found: list[dict[str, Any]], since: float) -> list[dict[str, Any]]:
    """The jobs that ended Failed, Needs You or Done with Errors after `since`."""
    return [job for job in found
            if outcome_of(job) in TO_LOOK_AT and float(job.get("finished_at") or 0) > since]


def unseen_said(items: list[dict[str, Any]]) -> str:
    """One phrase to a job, in the grid's words, and a count once there are too many."""
    if len(items) > NAMED_UP_TO:
        return t("manager.page.jobs_unseen", count=len(items))
    return "; ".join(
        t("manager.page.job_outcome", what=named(job),
          outcome=t(f"manager.jobs.outcome.{outcome_of(job)}")) for job in items)


def named(job: dict[str, Any]) -> str:
    """What the job calls itself, else its kind in words."""
    return str(job.get("title") or "") or what_ran(str(job.get("kind") or ""))


def what_ran(kind: str) -> str:
    """The kind in words, or as written where nothing names it: an extension's kinds are
    its own and carry its name."""
    key = f"manager.jobs.kind.{kind.replace('.', '_')}"
    said = t(key)
    return kind if said == key else said


def target_said(job: dict[str, Any]) -> str:
    """What the job ran on in one cell: the name, or a count of one type, or the first name
    and how many more."""
    found = [one for one in job.get("target") or [] if one.get("name")]
    if not found:
        return ""
    if len(found) == 1:
        return str(found[0]["name"])
    kinds = {str(one.get("type") or "") for one in found}
    if len(kinds) == 1:
        return t(f"manager.jobs.target.type.{kinds.pop()}", count=len(found))
    return t("manager.jobs.target.and_more", name=found[0]["name"], count=len(found) - 1)


def _detail(job: dict[str, Any], outcome: str) -> str:
    """The error for a failure, what it is doing now for a running job, else its counts."""
    field = {jobs.FAILED: "error", jobs.RUNNING: "message"}.get(outcome, "detail")
    return str(job.get(field) or "")


def row(job: dict[str, Any], now: float) -> dict[str, Any]:
    started = float(job.get("started_at") or 0)
    finished = job.get("finished_at")
    outcome = outcome_of(job)
    ran = (float(finished) if finished else now) - started
    return {"id": str(job.get("id") or ""),
            "what": named(job),
            "kind": str(job.get("kind") or ""),
            "target": target_said(job),
            "started": started, "started_said": when.at_second(started),
            "took": ran, "took_said": when.took(ran) if started else "",
            "outcome": outcome,
            "detail": _detail(job, outcome)}


def kinds_present(found: list[dict[str, Any]]) -> dict[str, str]:
    """The kinds of job in the list, by the words a person knows them by."""
    said = {str(job.get("kind") or ""): what_ran(str(job.get("kind") or "")) for job in found}
    return dict(sorted(said.items(), key=lambda one: one[1].casefold()))


def matches(job: dict[str, Any], shown: dict[str, Any], find: str) -> bool:
    """Whether the typed words are in the row's text, or in the name of any thing the job
    ran on or did something to."""
    wanted = find.strip().casefold()
    if not wanted:
        return True
    text = [shown["what"], shown["target"], shown["started_said"], shown["took_said"],
            t(f"manager.jobs.outcome.{shown['outcome']}"), shown["detail"],
            *(str(name) for name in job.get("names") or [])]
    return any(wanted in one.casefold() for one in text)


def rows(found: list[dict[str, Any]], now: float, outcome: str = "", kind: str = "",
         find: str = "") -> list[dict[str, Any]]:
    """Newest first, narrowed to one outcome, one kind and what was typed where asked."""
    kept = []
    for job in found:
        if kind and job.get("kind") != kind:
            continue
        shown = row(job, now)
        if (not outcome or shown["outcome"] == outcome) and matches(job, shown, find):
            kept.append(shown)
    return sorted(kept, key=lambda one: one["started"], reverse=True)
