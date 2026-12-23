"""Slow work as a job: start it, watch it on the bus, ask about it later.

A job is the answer to "this takes minutes and someone wants to watch". The event
shape is the one common/events.py documents, and it does not vary with who started
the work - a scan begun in the Manager looks the same on the stream as one begun
over the API, because both come through here.

Two entry points, one registry behind them. `submit` runs the work on its own thread
and hands back immediately, which is what an HTTP caller needs. `track` wraps work
already running on the caller's thread, which is what a caller with its own callbacks
needs: it keeps them and its own return value, and gains the event stream and the busy
check for free.

Kinds are exclusive. Two library scans at once would interleave writes to the same
.info files, so the second caller is refused rather than queued - a queue would mean
a user who clicked twice waits through two full scans.
"""

from __future__ import annotations

import contextvars
import dataclasses
import json
import logging
import threading
import time
import uuid
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from common import events, service_errors
from common.atomic_write import write_atomic
from common.config import paths
from common.failures import why
from common.i18n import t

logger = logging.getLogger("vpinfe.common.runtime.jobs")

ProgressCallback = Callable[[int, int, str], None]
LogCallback = Callable[[str], None]

RUNNING = "running"
DONE = "done"
FAILED = "failed"

# What a job did to one thing. Not the job's own states: a job is `done` while some of its
# items failed.
ITEM_DONE = "done"
ITEM_NEEDS_YOU = "needs_you"
ITEM_FAILED = "failed"
ITEM_SKIPPED = "skipped"
ITEM_STATES = (ITEM_DONE, ITEM_NEEDS_YOU, ITEM_FAILED, ITEM_SKIPPED)

# What a target or an item can be. `other` names something the Manager has no page for, so
# it carries its own link.
THING_TYPES = ("game", "table", "device", "tool", "collection", "file", "other")

# What started a job. `setting` and `job` carry which, in the key of the same name.
BY_PERSON = "person"
BY_SCHEDULE = "schedule"
BY_STARTUP = "startup"
BY_SETTING = "setting"
BY_JOB = "job"
_STARTERS = (BY_PERSON, BY_SCHEDULE, BY_STARTUP, BY_SETTING, BY_JOB)
_MAX_ACTIONS = 2

# Well-known kinds. Named here because both the Manager and the API start this
# work and the exclusivity rule only means anything if they agree on the name.
KIND_LIBRARY_SCAN = "library.scan"
# Its own kind, not the scan's: this only reads, so it may run beside anything.
KIND_VPS_ROLLUP = "library.vps_rollup"
# Putting games on a device that is not an install. One at a time by design: the far end
# is a phone with one small web server, and two transfers into it would interleave
# chunks of different files.
KIND_DEVICE_SEND = "device.send"
# Filling a new game's empty media slots from the online sources. One at a time: two
# fills of the same game would both see the slot empty and both write it.
KIND_MEDIA_FILL = "library.media_fill"
# The daily comparison of the pictures placed with the ones a source now publishes. It only
# looks, apart from drawing again the backglass pictures made from a file that has changed.
# Its own kind so that a clean look is never taken for the outcome of a fill.
KIND_MEDIA_LOOK = "library.media_look"
# Replacing each picture a source has a newer file for, in one run that Undo takes back whole.
# One at a time and beside nothing else that writes media files.
KIND_MEDIA_UPDATE = "library.media_update"
# Bringing the records of what a source placed in line with the files on disk. One at a time
# and beside nothing else that writes media files: it reads a folder another job is changing.
KIND_MEDIA_SYNC = "library.media_sync"
# Recording the cabinet's screens into media slots.
KIND_MEDIA_CAPTURE = "media.capture"
# Turning pictures and videos in place. One at a time: two turns of one file would each
# read it as it was and the second would undo or double the first.
KIND_MEDIA_ROTATE = "media.rotate"
# Converting pictures, sounds and videos to formats a device plays. One at a time, and not
# beside anything else that writes media files: a file filled, recorded or turned while it is
# converted would be read as it was and overwritten by the result.
KIND_MEDIA_CONVERT = "media.convert"
# Bringing an upload into the library, where it converts files first. One at a time: two
# imports into one folder would each plan against a folder the other is writing.
KIND_UPLOAD_IMPORT = "upload.import"
# Carrying backups into a new backups folder. One at a time: two moves of the same folder
# would each find a file still there and the second would fail on it.
KIND_BACKUPS_MOVE = "backups.move"
# Downloading a Tool VPinFE can get itself, into its own folder.
KIND_TOOL_GET = "tools.get"
# One set of values written into each of several tables' settings. One at a time whichever
# the tables: a second write reaching a table the first has not yet written would be
# overwritten by it.
KIND_TABLE_SETTINGS = "table_settings"
# A selection's ratings, tags and other marks, written into each game's record. One at a
# time: two writes to one game's .info would each read it as it was.
KIND_MARKS = "marks"
# Getting the VPS catalog because there is none on disk, ahead of a read that has games to
# match. The watch's later refreshes are not this: they stay silent.
KIND_SPREADSHEET_DOWNLOAD = "spreadsheet.download"
# Downloading the cabinet's DOF config. One at a time: two downloads write the same folder.
KIND_DOF_CONFIG = "dof.config"
# Bringing each table's own draw order to what its backglass file places, after a change at
# the launcher. One at a time: two passes would write the same table's settings together.
KIND_BACKGLASS_ORDER = "backglass.order"
# Deleting the pictures the automatic cleanup's rules name. One at a time: two passes would
# both list the same files and the second would report them failed.
KIND_PICTURES_CLEAN = "pictures.clean"

# How many finished jobs hold their result in memory. Every finished job is on disk, so an
# older one is read from its file when it is asked for.
RESULTS_IN_MEMORY = 200
# The most one listing returns: a year of jobs.
LIST_MAX = 5000
_LISTING = 20
# [automatic] keep_jobs_for, in days, when the setting cannot be read.
KEEP_DAYS_DEFAULT = 30


_BUSY = {KIND_LIBRARY_SCAN: "error.jobs.library_busy",
         KIND_VPS_ROLLUP: "error.jobs.vps_compare_busy",
         KIND_DEVICE_SEND: "error.jobs.sending_busy",
         KIND_MEDIA_FILL: "error.media_fill.busy",
         KIND_MEDIA_LOOK: "error.media_look.busy",
         KIND_MEDIA_UPDATE: "error.media_update.busy",
         KIND_MEDIA_SYNC: "error.media_sync.busy",
         KIND_MEDIA_CAPTURE: "error.capture.busy",
         KIND_MEDIA_ROTATE: "error.media_rotate.busy",
         KIND_MEDIA_CONVERT: "error.media_convert.busy",
         KIND_UPLOAD_IMPORT: "error.uploads.import_busy",
         KIND_BACKUPS_MOVE: "error.backups.move_busy",
         KIND_TOOL_GET: "error.jobs.getting_tool",
         KIND_TABLE_SETTINGS: "error.jobs.settings_busy",
         KIND_MARKS: "error.jobs.marks_busy",
         KIND_SPREADSHEET_DOWNLOAD: "error.jobs.getting_spreadsheet",
         KIND_DOF_CONFIG: "error.jobs.getting_dof_config",
         KIND_BACKGLASS_ORDER: "error.jobs.order_busy",
         KIND_PICTURES_CLEAN: "error.jobs.pictures_clean_busy"}

# The kinds that write a game's media files, which an update or a sync waits out and which
# wait out an update or a sync.
_MEDIA_WRITERS = (KIND_MEDIA_FILL, KIND_MEDIA_UPDATE, KIND_MEDIA_SYNC, KIND_MEDIA_CAPTURE,
                  KIND_MEDIA_CONVERT, KIND_MEDIA_ROTATE)

# Kinds refused while another kind runs, and what the refusal says.
_BLOCKED_BY = {(KIND_MEDIA_CAPTURE, KIND_MEDIA_FILL): "error.capture.fill_running",
               (KIND_MEDIA_FILL, KIND_MEDIA_CAPTURE): "error.media_fill.recording",
               (KIND_MEDIA_CONVERT, KIND_MEDIA_FILL): "error.media_convert.blocked",
               (KIND_MEDIA_CONVERT, KIND_MEDIA_CAPTURE): "error.media_convert.blocked",
               (KIND_MEDIA_CONVERT, KIND_MEDIA_ROTATE): "error.media_convert.blocked",
               (KIND_MEDIA_FILL, KIND_MEDIA_CONVERT): "error.media_convert.running",
               (KIND_MEDIA_CAPTURE, KIND_MEDIA_CONVERT): "error.media_convert.running",
               (KIND_MEDIA_ROTATE, KIND_MEDIA_CONVERT): "error.media_convert.running",
               **{(wanted, running): reason
                  for wanted, reason, others in (
                      (KIND_MEDIA_UPDATE, "error.media_update.blocked", _MEDIA_WRITERS),
                      (KIND_MEDIA_SYNC, "error.media_sync.blocked", _MEDIA_WRITERS))
                  for running in others if running != wanted},
               **{(wanted, running): reason
                  for running, reason in ((KIND_MEDIA_UPDATE, "error.media_update.running"),
                                          (KIND_MEDIA_SYNC, "error.media_sync.running"))
                  for wanted in _MEDIA_WRITERS if wanted != running}}


class JobBusyError(service_errors.BlockedError):
    """Work of this kind is already running."""


def _busy(kind: str) -> JobBusyError:
    return JobBusyError(t(_BUSY.get(kind, "error.jobs.busy")))


def _refuse_if_busy(kind: str) -> None:
    """Under `_lock`."""
    if kind in _active:
        raise _busy(kind)
    for (wanted, running), key in _BLOCKED_BY.items():
        if wanted == kind and running in _active:
            raise JobBusyError(t(key))


_current: contextvars.ContextVar[Job | None] = contextvars.ContextVar("vpinfe_job", default=None)


def current() -> Job | None:
    """The job whose work is running on this thread, or None from a thread no job started."""
    return _current.get()


def started_by_of(value: object) -> dict[str, str]:
    """What started a job, as the dict the wire carries. A bare word is that starter; an
    unknown one is a person, the default."""
    if isinstance(value, dict):
        by = str(value.get("by") or BY_PERSON)
        found = {"by": by if by in _STARTERS else BY_PERSON}
        for key in (BY_SETTING, BY_JOB):
            if found["by"] == key and value.get(key):
                found[key] = str(value[key])
        return found
    return {"by": value if isinstance(value, str) and value in _STARTERS else BY_PERSON}


def _link_of(link: object) -> str:
    """A Manager address (`/manager...` or `?...`) or an http(s) URL, or empty."""
    found = str(link or "")
    local = found.startswith(("/", "?")) and not found.startswith("//")
    if found and not local and not found.startswith(("https://", "http://")):
        raise ValueError(f"a link is a Manager address or an http(s) URL, not {found!r}")
    return found


def _thing(type_: str, name: str, id_: str, link: str) -> dict[str, str]:
    if type_ not in THING_TYPES:
        raise ValueError(f"unknown type {type_!r}, one of {', '.join(THING_TYPES)}")
    if type_ == "other" and not link:
        raise ValueError("a thing of type 'other' needs a link")
    return {"type": type_, "id": str(id_), "name": str(name), "link": _link_of(link)}


def failure_of(exc: BaseException, text: str = "") -> dict[str, str]:
    """An item's `error` for a caught exception: `text` in words (`why(exc)` unless given),
    `detail` the exception's own text, which the panel keeps behind Details."""
    return {"text": text or why(exc), "detail": str(exc)}


def _error_of(error: object) -> dict[str, str] | None:
    if not error:
        return None
    if isinstance(error, dict):
        return {"text": str(error.get("text") or ""), "detail": str(error.get("detail") or "")}
    return {"text": str(error), "detail": ""}


def _action_of(action: dict) -> dict[str, object]:
    if not action.get("label") or not (action.get("link") or action.get("action")):
        raise ValueError("an action has a label and a link or an action")
    if action.get("link"):
        return {"label": str(action["label"]), "link": _link_of(action["link"])}
    return {"label": str(action["label"]), "action": str(action["action"]),
            "values": dict(action.get("values") or {})}


def _rows_as_items(result: object) -> list[dict[str, object]]:
    """The older form of an extension's report: `rows` of `{name, error}`, where a row with an
    error is a failed item. A row without one is not shown."""
    rows = result.get("rows") if isinstance(result, dict) else None
    if not isinstance(rows, list):
        return []
    return [{"type": "other", "id": "", "name": str(row.get("name") or ""), "link": "",
             "state": ITEM_FAILED, "note": "", "section": "", "actions": [], "caused_by": "",
             "error": _error_of(row["error"])}
            for row in rows if isinstance(row, dict) and row.get("error")]


@dataclass
class JobReporter:
    """The reporting surface a long operation writes to.

    Predates the registry and is still what services accept, so a service needs no
    knowledge of jobs to be run as one.
    """

    logger: logging.Logger
    progress_cb: ProgressCallback | None = None
    log_cb: LogCallback | None = None

    def log(self, message: str) -> None:
        self.logger.info(message)
        if self.log_cb:
            self.log_cb(message)

    def progress(self, current: int, total: int, message: str) -> None:
        if not self.progress_cb:
            return
        try:
            self.progress_cb(current, total, message)
        except Exception:
            self.logger.debug("Progress callback failed", exc_info=True)


@dataclass
class Job:
    """One run of one kind of work.

    `progress`/`log` both publish and chain: whatever callbacks the starter passed
    still fire, so an existing caller keeps its own progress bar while the bus gets
    the same information.
    """

    id: str
    kind: str
    # What this run is called where its kind is shared by several operations, as the person
    # reads it. Empty: the kind's own name.
    title: str = ""
    state: str = RUNNING
    pct: int = 0
    message: str = ""
    error: str | None = None
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    # What the work answered. Some jobs are their own outcome - a library scan leaves a
    # scanned library - and some are not: an import's answer is which games were imported
    # and which did not, and without somewhere to put it every such job has to invent a
    # back channel of its own.
    result: object | None = None
    # Whether whoever started it offers a way to stop it part way, and where that is
    # asked for. Stopping sets `halt`, which the work looks at between its units.
    stoppable: bool = False
    stop_link: str = ""
    halt: threading.Event = field(default_factory=threading.Event)
    # Set by the work when it ended early without failing. The job still finishes `done`:
    # `state` has three values and a consumer branches on `failed`.
    stopped: bool = False
    # How many of its parts failed. The job still finishes `done` with the
    # rest; a consumer that says how it went reads this beside `state`.
    problems: int = 0
    # Accepted and ignored: every job is written to disk when it finishes. `kept` is whether
    # its result is in that file, which a result that is not JSON is not.
    keep_result: bool = False
    kept: bool = False
    # One line on what it did, counts mostly. Written when the work finishes, by the
    # describer registered for its kind or by the work itself.
    detail: str = ""
    # What each named part of the work is doing, for work a caller watches part by part:
    # `{"state": "waiting" | "working" | "done", "pct": 0-100, ...}` per part, in order.
    parts: list[dict[str, object]] = field(default_factory=list)
    # The extension that started it and the tier of the request that did, so the API shows
    # it only to callers who reach that tier. Empty `extension` is core's own work.
    extension: str = ""
    tier: str = ""
    # What the work ran on, and what it did to each thing. Recorded as the work goes
    # (`add_target`, `add_item`), so a running job shows them and a job that raises keeps them.
    target: list[dict[str, str]] = field(default_factory=list)
    items: list[dict[str, object]] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=lambda: dict.fromkeys(ITEM_STATES, 0))
    # Every distinct target and item name, in the order met, for a search to look through.
    names: dict[str, None] = field(default_factory=dict)
    # Where it got what it brought in: `{"name", "link"}`. Set by the work.
    source: dict[str, str] | None = None
    started_by: dict[str, str] = field(default_factory=lambda: {"by": BY_PERSON})
    # Set by work that is run often and mostly finds nothing to do: a run that ends without
    # failing and with no item recorded is forgotten, never listed or kept.
    quiet_if_empty: bool = False
    # The file holds the items, which memory has let go of.
    on_disk: bool = False
    progress_cb: ProgressCallback | None = None
    log_cb: LogCallback | None = None

    def add_target(self, type: str, name: str, *, id: str = "", link: str = "") -> None:  # noqa: A002
        """Something this job ran on. Raises ValueError for a type not in `THING_TYPES`, and
        for `other` without a link."""
        found = _thing(type, name, id, link)
        with _lock:
            self.target.append(found)
            self.names[found["name"]] = None

    def add_item(self, type: str, name: str, *, state: str = ITEM_DONE, id: str = "",  # noqa: A002
                 link: str = "", note: str | Sequence[str] = "",
                 error: str | dict[str, str] | None = None, section: str = "",
                 actions: Sequence[dict] = (), caused_by: str = "") -> None:
        """Something this job did, or could not do, to one thing. `note` is a line or a list of
        short words; `error` the plain reason, or `{text, detail}` with the raw error as
        `detail`; `actions` at most two of `{label, link}` or `{label, action, values}`.
        Raises ValueError as `add_target` does, and for a state not in `ITEM_STATES` or more
        than two actions."""
        found: dict[str, object] = dict(_thing(type, name, id, link))
        if state not in ITEM_STATES:
            raise ValueError(f"unknown state {state!r}, one of {', '.join(ITEM_STATES)}")
        if len(actions) > _MAX_ACTIONS:
            raise ValueError(f"at most {_MAX_ACTIONS} actions")
        found.update(state=state, section=str(section), caused_by=str(caused_by),
                     note=str(note) if isinstance(note, str) else [str(one) for one in note],
                     error=_error_of(error), actions=[_action_of(one) for one in actions])
        with _lock:
            self.items.append(found)
            self.counts[state] += 1
            self.names[str(found["name"])] = None

    def adopt_items(self, found: list[dict[str, object]]) -> None:
        """Items already in their stored shape, counted and named as `add_item` does."""
        with _lock:
            self.items.extend(found)
            for one in found:
                self.counts[str(one["state"])] += 1
                self.names[str(one["name"])] = None

    def progress(self, current: int, total: int, message: str) -> None:
        self.pct = int(100 * current / total) if total else 0
        self.message = message
        if self.progress_cb:
            try:
                self.progress_cb(current, total, message)
            except Exception:
                logger.debug("Progress callback failed", exc_info=True)
        events.emit(events.JOB_PROGRESS, job_id=self.id, pct=self.pct, message=message)

    def log(self, message: str) -> None:
        logger.info(message)
        self.heard(message)

    def heard(self, message: str) -> None:
        """A line handed to whoever started the job, and not logged: for a service whose own
        reporter has logged it, which `log` would repeat."""
        if self.log_cb:
            try:
                self.log_cb(message)
            except Exception:
                logger.debug("Log callback failed", exc_info=True)

    def reporter(self) -> JobReporter:
        """This job as the surface services already accept. The reporter logs a line
        itself, so it hands the job only the listener's half."""
        return JobReporter(logger, progress_cb=self.progress, log_cb=self.heard)

    def snapshot(self, with_result: bool = False, with_items: bool = False) -> dict:
        """What this job is doing. The result and the items are asked for rather than always
        sent: each can be a row per game, and a list of twenty jobs carrying twenty of those
        would make watching the queue expensive."""
        with _lock:
            target = [dict(one) for one in self.target]
            counts = dict(self.counts)
            names = list(self.names)
            items = [dict(one) for one in self.items] if with_items else []
        found = {
            "id": self.id,
            "kind": self.kind,
            "title": self.title,
            "state": self.state,
            "pct": self.pct,
            "message": self.message,
            "error": self.error,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "stoppable": self.stoppable,
            "stopped": self.stopped,
            "problems": self.problems or counts[ITEM_FAILED],
            "report": self.kept,
            "detail": self.detail,
            "parts": [dict(part) for part in self.parts],
            "target": target,
            "counts": counts,
            "started_by": dict(self.started_by),
            "source": dict(self.source) if self.source else None,
            "names": names,
            "extension": self.extension,
        }
        if with_items:
            found["items"] = items
        if with_result:
            found["result"] = self.result
        return found


_lock = threading.RLock()
_active: dict[str, Job] = {}
_history: list[Job] = []
_loaded = False


def keep_days() -> int:
    """How many days a finished job is kept: `[automatic] keep_jobs_for`."""
    from common.config.config_access import cfg_int
    from common.config.paths import get_ini_config

    try:
        days = cfg_int(get_ini_config(), "automatic", "keep_jobs_for", KEEP_DAYS_DEFAULT)
    except Exception:  # noqa: BLE001 - a setting that cannot be read is the default
        logger.debug("Could not read keep_jobs_for", exc_info=True)
        return KEEP_DAYS_DEFAULT
    return days if days > 0 else KEEP_DAYS_DEFAULT


def _detail(job: Job) -> str:
    """What the work wrote, else its result put into words. A line that cannot be written
    is no line: it must not fail a job that finished."""
    if job.detail or job.result is None:
        return job.detail
    from common.runtime import job_details  # imports this module for the kinds

    try:
        return job_details.of(job.kind, job.result)
    except Exception:  # noqa: BLE001
        logger.debug("Describing %s failed", job.kind, exc_info=True)
        return ""


def _finish(job: Job, error: BaseException | None) -> None:
    # The work is over, so nothing else writes these fields; the disk is touched outside the
    # lock, which every reader of the registry waits on.
    finished_at = time.time()
    if error is None and job.quiet_if_empty and not job.items:
        with _lock:
            if _active.get(job.kind) is job:
                del _active[job.kind]
            job.finished_at, job.state, job.pct = finished_at, DONE, 100
        return
    if error is None and not job.items:
        job.adopt_items(_rows_as_items(job.result))
    detail = _detail(job) if error is None else job.detail
    state = DONE if error is None else FAILED
    message = None if error is None else why(error)
    job.problems = job.problems or job.counts[ITEM_FAILED]
    written, kept = _keep(job, finished_at, detail, state, message)
    # Before the state turns: whoever sees this job finished sees the old ones already gone.
    _prune()
    with _lock:
        if _active.get(job.kind) is job:
            del _active[job.kind]
        job.finished_at = finished_at
        # Set before the state turns, so nobody sees a finished job whose file is not
        # yet there.
        job.on_disk = written
        job.kept = kept
        if written:
            job.items = []
        job.state = state
        if error is None:
            job.detail = detail
            job.pct = 100
        else:
            job.error = message
        _history.append(job)
        if len(_history) > RESULTS_IN_MEMORY:
            older = _history[-RESULTS_IN_MEMORY - 1]
            if older.kept:
                older.result = None
    if error is None:
        events.emit(events.JOB_DONE, job_id=job.id)
    else:
        events.emit(events.JOB_FAILED, job_id=job.id, error=job.error)


def _kept_path(job_id: str) -> Path:
    return paths.JOBS_DIR / f"{job_id}.json"


def _keep(job: Job, finished_at: float, detail: str, state: str,
          error: str | None) -> tuple[bool, bool]:
    """Write a finished job to disk. Returns whether the file is there and whether its result
    is in it. A file that cannot be written is no file, and a result that is not JSON is
    left out: neither may fail a job that finished."""
    payload = {**job.snapshot(with_items=True), "state": state, "error": error,
               "pct": 100 if state == DONE else job.pct, "finished_at": finished_at,
               "detail": detail, "extension": job.extension, "tier": job.tier}
    try:
        try:
            text, kept = json.dumps({**payload, "result": job.result}), job.result is not None
        except (TypeError, ValueError):
            text, kept = json.dumps(payload), False
        paths.JOBS_DIR.mkdir(parents=True, exist_ok=True)
        write_atomic(_kept_path(job.id), lambda handle: handle.write(text))
    except (OSError, TypeError, ValueError):
        logger.warning("Could not keep job %s", job.id, exc_info=True)
        return False, False
    return True, kept


def _prune() -> None:
    """Forget the jobs finished longer ago than Keep Jobs For, and delete their files."""
    cutoff = time.time() - keep_days() * 86400
    with _lock:
        gone = {job.id for job in _history if (job.finished_at or 0.0) < cutoff}
        if not gone:
            return
        _history[:] = [job for job in _history if job.id not in gone]
    for job_id in gone:
        try:
            _kept_path(job_id).unlink(missing_ok=True)
        except OSError:
            logger.debug("Could not remove the kept job %s", job_id, exc_info=True)
        _tell_forgotten(job_id)


def _tell_forgotten(job_id: str) -> None:
    for hear in _forgotten:
        try:
            hear(job_id)
        except Exception:  # noqa: BLE001 - a listener never stops the others
            logger.warning("Could not clear what was kept for job %s", job_id,
                           exc_info=True)


_forgotten: list[Callable[[str], None]] = []


def on_forgotten(hear: Callable[[str], None]) -> None:
    """Call `hear` with the id of each job that Keep Jobs For removes, so whatever else was
    kept for it goes with it."""
    if hear not in _forgotten:
        _forgotten.append(hear)


def _read_kept(job_id: str) -> dict | None:
    try:
        said = json.loads(_kept_path(job_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.warning("Could not read the kept job %s", job_id, exc_info=True)
        return None
    return said if isinstance(said, dict) else None


def _stored_items(said: dict) -> list[dict[str, object]]:
    """The items in a kept file, or what its result's rows make of them where the file is
    from before items were kept."""
    items = said.get("items")
    return items if isinstance(items, list) else _rows_as_items(said.get("result"))


def _load_kept() -> None:
    """Under `_lock`. Every kept job as a finished one in the history, read once, with its
    items and result left in its file. A file that cannot be read is left where it is; one
    older than Keep Jobs For is removed."""
    global _loaded
    if _loaded:
        return
    _loaded = True
    cutoff = time.time() - keep_days() * 86400
    found: list[Job] = []
    for path in paths.JOBS_DIR.glob("*.json") if paths.JOBS_DIR.is_dir() else ():
        try:
            said = json.loads(path.read_text(encoding="utf-8"))
            finished = float(said["finished_at"])
            if finished < cutoff:
                path.unlink(missing_ok=True)
                _tell_forgotten(str(said["id"]))
                continue
            job = Job(
                id=str(said["id"]), kind=str(said["kind"]),
                title=str(said.get("title") or ""),
                state=said["state"] if said.get("state") in (DONE, FAILED) else DONE,
                pct=int(said.get("pct") or 100), message=str(said.get("message") or ""),
                error=said.get("error") or None, started_at=float(said["started_at"]),
                finished_at=finished, stopped=bool(said.get("stopped")),
                problems=int(said.get("problems") or 0),
                detail=str(said.get("detail") or ""), kept=said.get("result") is not None,
                extension=str(said.get("extension") or ""), tier=str(said.get("tier") or ""),
                target=list(said.get("target") or []),
                source=said.get("source") or None,
                started_by=started_by_of(said.get("started_by")), on_disk=True)
            job.names.update(dict.fromkeys(one["name"] for one in job.target))
            job.adopt_items(_stored_items(said))
            job.items = []
            found.append(job)
        except (OSError, ValueError, KeyError, TypeError):
            logger.warning("Could not read the kept job %s", path.name, exc_info=True)
    known = {one.id for one in _history}
    found = [one for one in found if one.id not in known]
    _history[:0] = sorted(found, key=lambda one: one.finished_at or 0.0)


def _full(job: Job) -> Job:
    """The job with its items and result, read from its file where memory has let go of them."""
    if not job.on_disk:
        return job
    said = _read_kept(job.id)
    if said is None:
        return job
    return dataclasses.replace(
        job, items=_stored_items(said),
        result=job.result if job.result is not None else said.get("result"))


@contextmanager
def track(kind: str, *, progress_cb: ProgressCallback | None = None,
          log_cb: LogCallback | None = None, title: str = "",
          started_by: object = None) -> Iterator[Job]:
    """Run work on the caller's thread as a job. Raises JobBusyError if one is running.
    `started_by` is what started it, as `started_by_of` reads it: a person unless said."""
    job = Job(id=uuid.uuid4().hex, kind=kind, title=title, progress_cb=progress_cb,
              log_cb=log_cb, started_by=started_by_of(started_by))
    with _lock:
        _refuse_if_busy(kind)
        _active[kind] = job
    token = _current.set(job)
    try:
        yield job
    except BaseException as exc:
        _finish(job, exc)
        raise
    else:
        _finish(job, None)
    finally:
        _current.reset(token)


def submit(kind: str, work: Callable[[Job], object], *,
           progress_cb: ProgressCallback | None = None,
           log_cb: LogCallback | None = None, stoppable: bool = False,
           stop_link: str = "", keep_result: bool = False, title: str = "",
           extension: str = "", tier: str = "", started_by: object = None) -> Job:
    """Start work on its own thread and return its job immediately. Whatever it finishes
    with is on disk, and the job can be opened from the Jobs page after the page that
    started it has gone, and after a restart. `keep_result` is accepted and changes nothing."""
    job = Job(id=uuid.uuid4().hex, kind=kind, title=title, progress_cb=progress_cb,
              log_cb=log_cb, stoppable=stoppable or bool(stop_link), stop_link=stop_link,
              keep_result=keep_result, extension=extension, tier=tier,
              started_by=started_by_of(started_by))
    with _lock:
        _refuse_if_busy(kind)
        _active[kind] = job

    def _run() -> None:
        _current.set(job)
        try:
            job.result = work(job)
        except BaseException as exc:  # noqa: BLE001 - the thread's job is to record it
            logger.exception("Job %s (%s) failed", job.id, job.kind)
            _finish(job, exc)
        else:
            _finish(job, None)

    threading.Thread(target=_run, daemon=True, name=f"job-{kind}").start()
    return job


def get(job_id: str) -> Job | None:
    """One job with its items and result, which a finished one reads from its file."""
    with _lock:
        _load_kept()
        for job in _active.values():
            if job.id == job_id:
                return job
        for job in reversed(_history):
            if job.id == job_id:
                found = job
                break
        else:
            return None
    return _full(found)


def active(kind: str | None = None) -> list[Job]:
    with _lock:
        jobs = list(_active.values())
    return [job for job in jobs if kind is None or job.kind == kind]


def recent(limit: int = _LISTING) -> list[Job]:
    """Running jobs first, then the most recently finished. Each carries what a listing
    shows; `get` has the items and the result."""
    with _lock:
        _load_kept()
        return list(_active.values()) + list(reversed(_history[-limit:] if limit else []))


def reset_for_tests() -> None:
    global _loaded
    with _lock:
        _active.clear()
        _history.clear()
        # Not read: a test that wants the kept results of an earlier run sets this itself,
        # and one that does not must not be handed the machine's.
        _loaded = True
