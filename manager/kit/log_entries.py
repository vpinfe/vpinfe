"""Log entries drawn as HTML: the one drawing the Logs page and a device's log share.

An entry is a record the log reader assembled, a traceback already folded into the
message that caused it. The text is built as one string for the page to add to its
scrolling region.
"""

from __future__ import annotations

import html
import re
from collections.abc import Callable, Iterable
from datetime import datetime
from typing import Any

from common.i18n import t
from manager.kit import when

COMPACT, COMFORTABLE, DIGEST = "compact", "comfortable", "digest"

_PREFIX = re.compile(r"^vpinfe\.(common\.)?")
_SHARED_LEVELS = {"CRITICAL": "ERROR", "WARN": "WARNING"}

# The source column fits its longest name between these, so one long source is cut rather
# than widening the column for every entry.
SOURCE_MIN, SOURCE_MAX = 10, 28


def short(source: str) -> str:
    """A logger's name without the package every one of them starts with. The whole name
    stays one hover away."""
    return _PREFIX.sub("", source)


def level_of(record: dict[str, Any]) -> str:
    level = str(record.get("level") or "").upper()
    return _SHARED_LEVELS.get(level, level)


def raw(record: dict[str, Any]) -> str:
    """The entry as the file has it, which is what a pasted entry should look like."""
    return (f"{record.get('when') or ''} {str(record.get('level') or '')} "
            f"[{record.get('logger') or ''}] {record.get('message') or ''}")


def source_width(records: Iterable[dict[str, Any]]) -> int:
    longest = max((len(short(str(r.get("logger") or ""))) for r in records), default=0)
    return min(SOURCE_MAX, max(SOURCE_MIN, longest))


def highlight(text: str, query: str) -> str:
    """`text` escaped, with each place `query` occurs marked."""
    if not query:
        return html.escape(text)
    low, needle = text.lower(), query.lower()
    out, at = [], 0
    while (found := low.find(needle, at)) >= 0:
        out.append(html.escape(text[at:found]))
        out.append(f"<mark>{html.escape(text[found:found + len(needle)])}</mark>")
        at = found + len(needle)
    out.append(html.escape(text[at:]))
    return "".join(out)


def _split(record: dict[str, Any]) -> tuple[str, str]:
    date, _, clock = str(record.get("when") or "").partition(" ")
    return date, clock


def said_day(date: str) -> str:
    try:
        return when.day(datetime.strptime(date, "%Y-%m-%d"))
    except ValueError:
        return date


def dated(record: dict[str, Any]) -> str:
    """Day and time of an entry, the day in the Manager's own date setting."""
    date, clock = _split(record)
    return t("date.day_and_time", day=said_day(date), time=clock)


def day_heading(date: str) -> str:
    said = said_day(date)
    return (f'<div class="manager-log-day" data-day="{html.escape(date, quote=True)}">'
            f'{html.escape(said)}</div>')


def _icon(name: str, label: str, act: str, offset: int) -> str:
    return (f'<button type="button" data-act="{act}" data-o="{offset}">'
            f'<i class="q-icon material-icons" aria-hidden="true">{name}</i>'
            f'{html.escape(label)}</button>')


def actions(record: dict[str, Any], *, narrowed: bool,
            died: Callable[[dict[str, Any]], bool] | None) -> str:
    """What a hover offers on one entry. Show in Log only where the list has been
    narrowed, because on the whole log the entry is already in place."""
    offset = int(record.get("offset", -1))
    parts = []
    if died is not None and died(record):
        parts.append(f'<button type="button" data-act="vp">'
                     f'{html.escape(t("manager.logs.open_vp_log"))}</button>')
    if narrowed and offset >= 0:
        parts.append(_icon("my_location", t("manager.logs.jump_to_entry"), "show", offset))
    parts.append(_icon("content_copy", t("word.copy"), "copy", offset))
    return f'<span class="manager-log-acts">{"".join(parts)}</span>'


def entry(record: dict[str, Any], *, comfortable: bool = False, query: str = "",
          lit: bool = False, narrowed: bool = False,
          died: Callable[[dict[str, Any]], bool] | None = None, hover: bool = False) -> str:
    """One entry. `hover` adds the actions that appear under the pointer; a device's log
    has none, because its entries are not this install's to jump around in."""
    level = level_of(record)
    logger = str(record.get("logger") or "")
    date, clock = _split(record)
    offset = int(record.get("offset", -1))
    source = f'<span class="manager-log-s" title="{html.escape(logger, quote=True)}">' \
             f'{highlight(logger if comfortable else short(logger), query)}</span>'
    shown = dated(record) if comfortable else clock
    stamp = f'<span class="manager-log-t">{html.escape(shown)}</span>'
    flag = f'<span class="manager-log-l">{html.escape(str(record.get("level") or ""))}</span>'
    text = highlight(str(record.get("message") or ""), query)
    message = f'<span class="manager-log-m">{text}</span>'
    body = (f'<div class="manager-log-h">{stamp}{flag}{source}</div>{message}' if comfortable
            else f"{stamp}{flag}{source}{message}")
    classes = "manager-log-entry manager-log-entry--" + html.escape(level or "INFO")
    if lit:
        classes += " manager-log-entry--lit"
    return (f'<div class="{classes}" data-o="{offset}" data-day="{html.escape(date, quote=True)}" '
            f'data-raw="{html.escape(raw(record), quote=True)}">{body}'
            f'{actions(record, narrowed=narrowed, died=died) if hover else ""}</div>')


def entries(records: Iterable[dict[str, Any]], *, comfortable: bool = False, query: str = "",
            lit: int = -1, narrowed: bool = False, day: str = "",
            died: Callable[[dict[str, Any]], bool] | None = None,
            hover: bool = False) -> str:
    """The entries in order. Compact ones are told apart by a heading for each day; `day`
    is the day of the entry already above, so a heading is not repeated."""
    out = []
    for record in records:
        date = _split(record)[0]
        if not comfortable and date != day:
            out.append(day_heading(date))
            day = date
        out.append(entry(record, comfortable=comfortable, query=query,
                         lit=lit >= 0 and int(record.get("offset", -1)) == lit, narrowed=narrowed,
                         died=died, hover=hover))
    return "".join(out)
