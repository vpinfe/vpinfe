"""One logger tree, configured once, written to a file that cannot grow forever."""

from __future__ import annotations

import hashlib
import logging
import logging.handlers
import re
import sys
from pathlib import Path
from typing import Any

DEFAULT_LOG_FILE_NAME = "vpinfe.log"
DEFAULT_LOG_LEVEL = "INFO"
# Rotate rather than grow without bound: a cab can run for days, and the Logs page
# reads the whole file. Keeping backups also means restarting to reproduce a problem
# no longer destroys the log of the run that showed it.
LOG_MAX_BYTES = 2 * 1024 * 1024
LOG_BACKUP_COUNT = 3
_CONFIGURED = False
_FILE_LOG_INITIALIZED = False
_LOCATED: Path | None = None
_INCLUDE_THIRD_PARTY = False
_INCLUDE_WINDOWS = False
_THIRD_PARTY_LOGGERS = (
    "asyncio",
    "multipart",
    "nicegui",
    "PIL",
    "PIL.Image",
    "PIL.PngImagePlugin",
    "python_multipart",
    "python_multipart.multipart",
    "urllib3",
    "urllib3.connectionpool",
    "uvicorn",
    "uvicorn.error",
    "uvicorn.access",
    "websockets",
    "websockets.client",
    "websockets.server",
)


def _coerce_bool(value: object, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if str(value).strip() == "":
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _resolve_level(value: str | None) -> int:
    if not value:
        return logging.INFO
    return getattr(logging, str(value).strip().upper(), logging.INFO)


def _parse_level_and_flags(value: str | None) -> tuple[int, bool, bool]:
    if not value:
        return logging.INFO, False, False

    include_third_party = False
    include_windows = False
    level_token = None
    tokens = [token.strip().lower() for token in re.split(r"[|,]", str(value)) if token.strip()]

    for token in tokens:
        if token == "thirdparty":
            include_third_party = True
            continue
        if token == "windows":
            include_windows = True
            continue
        level_token = token

    return _resolve_level(level_token), include_third_party, include_windows


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)


def _is_third_party_logger(logger_name: str) -> bool:
    for name in _THIRD_PARTY_LOGGERS:
        if logger_name == name or logger_name.startswith(f"{name}."):
            return True
    return False


# Warnings from a library that are true of it and expected of us, with why. Demoted to
# debug rather than dropped: turning third-party debug on still shows them, so this hides
# nothing from somebody looking - it stops them crowding out the lines that need reading.
#
# Each one is a decision. If a library warns about something we could fix, fix it; this
# is for the ones where the shape it objects to is the shape we chose.
_EXPECTED = (
    # The Manager draws its shell, waits for the browser to have it, and only then reads
    # the library and builds the page - so handlers are attached to elements the client
    # has already seen, and it re-renders those. That staging is deliberate: reading
    # first meant a page function too slow to return, which nicegui abandons. The cost
    # is a few elements re-rendered once per page load.
    ("nicegui", "Event listeners changed after initial definition"),
)


class _ExpectedNoiseFilter(logging.Filter):
    """Turn a library's expected warnings into debug, so the log keeps its meaning."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.levelno == logging.WARNING:
            said = record.getMessage()
            for name, fragment in _EXPECTED:
                if record.name.startswith(name) and fragment in said:
                    record.levelno = logging.DEBUG
                    record.levelname = "DEBUG"
                    break
        return True


# A record that carries `extra={TERMINAL_ONLY: True}` is for the screen in front of the
# machine and is never written to the log file, which the Manager shows to others.
TERMINAL_ONLY = "terminal_only"


class _TerminalOnlyFilter(logging.Filter):
    """Drops the terminal-only records, or with `wanted` keeps nothing else."""

    def __init__(self, wanted: bool = False) -> None:
        super().__init__()
        self.wanted = wanted

    def filter(self, record: logging.LogRecord) -> bool:
        return bool(getattr(record, TERMINAL_ONLY, False)) == self.wanted


class _ThirdPartyFilter(logging.Filter):
    def __init__(self, include_third_party: bool) -> None:
        super().__init__()
        self.include_third_party = include_third_party

    def filter(self, record: logging.LogRecord) -> bool:
        if not _is_third_party_logger(record.name):
            return True
        if self.include_third_party:
            return True
        return record.levelno >= logging.WARNING


class _WindowsFilter(logging.Filter):
    def __init__(self, include_windows: bool) -> None:
        super().__init__()
        self.include_windows = include_windows

    def filter(self, record: logging.LogRecord) -> bool:
        if "windows" not in record.name:
            return True
        if self.include_windows:
            return True
        return record.levelno >= logging.WARNING


def _normalize_third_party_loggers() -> None:
    for name in _THIRD_PARTY_LOGGERS:
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.setLevel(logging.NOTSET)
        logger.propagate = True


def configure_logging(log_dir: Path, ini_config: Any = None,
                      enable_file: bool = True) -> Path:
    global _CONFIGURED, _FILE_LOG_INITIALIZED, _INCLUDE_THIRD_PARTY, _INCLUDE_WINDOWS

    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)

    log_level = DEFAULT_LOG_LEVEL
    terminal_enabled = True
    file_enabled = enable_file
    log_path = log_dir / DEFAULT_LOG_FILE_NAME

    if ini_config is not None:
        from common.config.config_access import cfg_get

        log_level = cfg_get(ini_config, "logger", "level", DEFAULT_LOG_LEVEL)
        # Through cfg_get rather than off the section directly: the key was `console`
        # before the web UI took that word, and logging is configured early enough that
        # it cannot assume the file has been migrated yet.
        terminal_enabled = _coerce_bool(
            cfg_get(ini_config, "logger", "terminal") or None, True)

    resolved_level, include_third_party, include_windows = _parse_level_and_flags(log_level)
    _INCLUDE_THIRD_PARTY = include_third_party
    _INCLUDE_WINDOWS = include_windows

    root_logger = logging.getLogger()
    root_logger.setLevel(resolved_level)

    for handler in list(root_logger.handlers):
        root_logger.removeHandler(handler)
        try:
            handler.close()
        except Exception:
            pass

    formatter = logging.Formatter(
        fmt="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    if terminal_enabled:
        terminal_handler = logging.StreamHandler(sys.stdout)
        terminal_handler.setFormatter(formatter)
        terminal_handler.addFilter(_ExpectedNoiseFilter())
        terminal_handler.addFilter(_ThirdPartyFilter(include_third_party))
        terminal_handler.addFilter(_WindowsFilter(include_windows))
        root_logger.addHandler(terminal_handler)
    else:
        # Turning the terminal log off must not hide what a person at the machine has to read.
        screen_handler = logging.StreamHandler(sys.stdout)
        screen_handler.setFormatter(formatter)
        screen_handler.addFilter(_TerminalOnlyFilter(wanted=True))
        root_logger.addHandler(screen_handler)

    if file_enabled:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.handlers.RotatingFileHandler(
            log_path,
            maxBytes=LOG_MAX_BYTES,
            backupCount=LOG_BACKUP_COUNT,
            encoding="utf-8",
        )
        if not _FILE_LOG_INITIALIZED and log_path.exists() and log_path.stat().st_size:
            # Start each run in a fresh file, with the previous run kept as a backup.
            try:
                file_handler.doRollover()
            except OSError:
                # Windows refuses to rename a log another VPinFE process still has open;
                # this run appends to it instead of failing to start.
                pass
        file_handler.setFormatter(formatter)
        file_handler.addFilter(_TerminalOnlyFilter())
        file_handler.addFilter(_ExpectedNoiseFilter())
        file_handler.addFilter(_ThirdPartyFilter(include_third_party))
        file_handler.addFilter(_WindowsFilter(include_windows))
        root_logger.addHandler(file_handler)
        _FILE_LOG_INITIALIZED = True

    _normalize_third_party_loggers()

    _CONFIGURED = True
    return log_path


def is_configured() -> bool:
    return _CONFIGURED


def include_thirdparty_logs() -> bool:
    return _INCLUDE_THIRD_PARTY


def include_windows_logs() -> bool:
    return _INCLUDE_WINDOWS


def log_file() -> Path | None:
    """Where the log is being written, asked of the handler doing it.

    Rebuilding the path from the log folder would name a file nothing is writing to on
    an install started with file logging off, and would go stale the moment the handler
    rolls over to a name of its own choosing.
    """
    for handler in logging.getLogger().handlers:
        written = getattr(handler, "baseFilename", "")
        if written:
            return Path(written)
    return _LOCATED


def locate_for_reading(log_dir: Path) -> None:
    """Name the log without opening it. A run that only reports on the logs uses this
    instead of `configure_logging`, which rolls the file over at the first write."""
    global _LOCATED
    _LOCATED = Path(log_dir) / DEFAULT_LOG_FILE_NAME


# `%(asctime)s %(levelname)s [%(name)s] %(message)s`, which is what a record starts with.
# Anything not matching is a continuation - a traceback is a dozen of them - and belongs
# to the record above it rather than being a line in its own right.
_RECORD = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) (\w+) \[([^\]]*)\] (.*)$")

# A log rotates at 2MB, so this is only reached by a file somebody else keeps growing.
# Past it the newest part is read and the answer says it was cut.
MAX_READ_BYTES = 32 * 1024 * 1024

# What the log page reads out of a record without matching its English. A launch line,
# and the line saying a table never came up, are written under these names.
LAUNCH_LOGGER = "vpinfe.common.host.launch"
LAUNCHED_LOGGER = LAUNCH_LOGGER + ".started"
NOT_STARTED_LOGGER = LAUNCH_LOGGER + ".failed"

# A level at or above the floor shows. A level this does not know counts as INFO.
LEVEL_RANK = {"DEBUG": 0, "INFO": 1, "WARNING": 2, "ERROR": 3, "CRITICAL": 3}

# Another program's name for a level that has one of ours.
_ALIASES = {"WARN": "WARNING"}


def log_files() -> list[Path]:
    """The current log and the rotations kept beside it, newest first.

    Named separately rather than read as one stream: a rotation boundary is where an
    install restarted, and a reader looking for what happened before a restart wants to
    say so rather than scroll past it.
    """
    current = log_file()
    if current is None:
        return []
    found = [current] if current.exists() else []
    for index in range(1, LOG_BACKUP_COUNT + 1):
        rolled = current.with_name(f"{current.name}.{index}")
        if rolled.exists():
            found.append(rolled)
    return found


def read_log(limit: int = 200, level: str = "", contains: str = "",
             source: str = "") -> list[dict]:
    """The most recent records, oldest first.

    `source` names one of `log_files()` and is checked against that list rather than
    opened as given - a caller must not be able to read an arbitrary file through this.
    """
    path = log_file()
    if source:
        path = next((one for one in log_files() if one.name == source), None)
    if path is None:
        return []
    return read_records(path, limit, level, contains)


def read_records(path: Path, limit: int, level: str = "", contains: str = "",
                 record: re.Pattern[str] | None = None) -> list[dict]:
    """The most recent records of any file, oldest first. `path` is opened as given, so
    only a caller that has already checked it against a list may pass one."""
    return read_window(path, record, limit=limit, level=level, contains=contains)["records"]


# One parsed file per path, for the few files the page reads again every couple of
# seconds. Keyed on what the file is now, so a write or a replacement misses.
_PARSED: dict[str, tuple[tuple, list[dict], bool]] = {}
_PARSED_KEPT = 4


def _parse(data: bytes, base: int, start: re.Pattern[str]) -> list[dict]:
    """Records of `data`, which begins at byte `base` of the file.

    Records rather than lines. A traceback is one thing that happened, and splitting it
    into fourteen rows both buries the message that caused it and makes a level filter
    drop the half that carries the reason. `start` matches a record's first line with
    four groups: when, level, source, message. Every record carries the byte offset it
    starts at, which is how a later read says where to go on from.
    """
    records: list[dict] = []
    position = 0
    pieces = data.split(b"\n")
    for index, raw in enumerate(pieces):
        here = base + position
        position += len(raw) + 1
        if index == len(pieces) - 1 and not raw:
            break
        line = raw.decode("utf-8", "replace").rstrip("\r")
        if here == 0:
            line = line.lstrip("\ufeff")
        found = start.match(line)
        if found is None:
            # Dropped rather than kept when it is the first thing read: it is the tail of
            # a record whose head is before where this began.
            if records:
                records[-1]["message"] += "\n" + line
            continue
        when, name, source, message = found.groups()
        records.append({"when": when, "level": _ALIASES.get(name, name),
                        "logger": source, "message": message, "offset": here})
    for one in records:
        one["message"] = one["message"].rstrip()
    return records


def _stamp(path: Path) -> str:
    """What the file started with: its first line, which stays put as the file grows. A
    file replaced by another one starts differently, which its size alone would not
    show."""
    try:
        with open(path, "rb") as handle:
            return hashlib.sha1(handle.read(256).split(b"\n", 1)[0]).hexdigest()[:12]
    except OSError:
        return ""


def first_time(path: Path, record: re.Pattern[str] | None = None) -> str:
    """When the file's first record was written, or "" for a file with none. Read from
    its first few lines, so naming a rotated log by it costs no parse."""
    start = record or _RECORD
    try:
        with open(path, "rb") as handle:
            head = handle.read(4096).decode("utf-8", "replace").lstrip("\ufeff")
    except OSError:
        return ""
    for line in head.splitlines():
        found = start.match(line)
        if found is not None:
            return found.group(1)
    return ""


def _parsed(path: Path, start: re.Pattern[str]) -> tuple[list[dict], bool]:
    """Every record of the file, and whether its beginning was cut off for size."""
    try:
        status = path.stat()
        key = (status.st_size, status.st_mtime_ns, start.pattern)
        kept = _PARSED.get(str(path))
        if kept is not None and kept[0] == key:
            return kept[1], kept[2]
        with open(path, "rb") as handle:
            cut = max(0, status.st_size - MAX_READ_BYTES)
            handle.seek(cut)
            data = handle.read()
    except OSError:
        return [], False
    base = cut
    if cut:
        # Begin at the first whole line after the cut.
        newline = data.find(b"\n")
        data = data[newline + 1:] if newline >= 0 else b""
        base = cut + newline + 1 if newline >= 0 else cut + len(data)
    records = _parse(data, base, start)
    _PARSED.pop(str(path), None)
    _PARSED[str(path)] = (key, records, bool(cut))
    while len(_PARSED) > _PARSED_KEPT:
        _PARSED.pop(next(iter(_PARSED)))
    return records, bool(cut)


def _wanted(records: list[dict], level: str, floor: str, contains: str) -> list[dict]:
    exact = (level or "").strip().upper()
    exact = _ALIASES.get(exact, exact)
    if exact:
        records = [r for r in records if r["level"] == exact]
    least = (floor or "").strip().upper()
    if least:
        rank = LEVEL_RANK.get(_ALIASES.get(least, least), 0)
        records = [r for r in records
                   if LEVEL_RANK.get(r["level"], LEVEL_RANK["INFO"]) >= rank]
    needle = (contains or "").strip().lower()
    if needle:
        records = [r for r in records
                   if needle in r["message"].lower() or needle in r["logger"].lower()]
    return records


def read_window(path: Path, record: re.Pattern[str] | None = None, *, limit: int = 200,
                level: str = "", floor: str = "", contains: str = "",
                before: int | None = None, after: int | None = None,
                around: int | None = None, stamp: str = "") -> dict:
    """A slice of one file's records, oldest first, with what the page needs to go on.

    Search and level cover the whole file. Without a position the slice is the newest
    `limit` matches; `before` is the newest ones ahead of that byte offset, `around` a
    slice with that entry in the middle, and `after` what has been written from there
    on, read without parsing the rest of the file.

    `after` is the offset of the last record the caller has. That record may still have
    been receiving lines, so it comes back again, whole. A file that is shorter than the
    offset, or that no longer starts as `stamp` says, is a different file: the answer is
    then the newest slice with `reset` set.
    """
    start = record or _RECORD
    count = max(1, int(limit))
    reset = False
    if after is not None:
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        if size < after or (stamp and stamp != _stamp(path)):
            after, reset = None, True
    if after is not None:
        try:
            with open(path, "rb") as handle:
                handle.seek(after)
                data = handle.read(MAX_READ_BYTES)
        except OSError:
            data, after, reset = b"", None, True
    if after is not None:
        fresh = _parse(data, after, start)
        found = _wanted(fresh, level, floor, contains)
        if len(found) <= count:
            return {"records": found, "matched": len(found), "total": len(fresh),
                    "cursor": fresh[-1]["offset"] if fresh else after,
                    "stamp": stamp or _stamp(path), "more_before": False, "more": False,
                    "reset": False, "partial": False, "started": "", "last_launch": -1}
        after, reset = None, True

    records, partial = _parsed(path, start)
    found = _wanted(records, level, floor, contains)
    matched = len(found)
    if around is not None:
        centre = next((i for i, r in enumerate(found) if r["offset"] >= around),
                      max(0, len(found) - 1))
        first = min(max(0, centre - count // 2), max(0, len(found) - count))
        last = min(len(found), first + count)
    else:
        if before is not None:
            found_before = [r for r in found if r["offset"] < before]
            last = len(found_before)
            found = found_before
        else:
            last = len(found)
        first = max(0, last - count)
    shown = found[first:last]
    return {"records": shown, "matched": matched,
            "total": len(records),
            "cursor": records[-1]["offset"] if records else 0, "stamp": _stamp(path),
            "more_before": first > 0,
            "more": last < len(found), "reset": reset, "partial": partial,
            "started": records[0]["when"] if records else "",
            "last_launch": next((r["offset"] for r in reversed(records)
                                 if r["logger"] == LAUNCHED_LOGGER), -1)}
