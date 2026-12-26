"""What this install has written down.

Entries are added to the region as HTML by the browser's own scripting. Redrawing the
region from the server loses the reader's place and selection.
"""

from __future__ import annotations

import html
import json
import logging
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from nicegui import ui

from common.failures import why
from common.i18n import t
from common.runtime import log_setup
from manager.kit import (
    busy,
    clipboard,
    deeplink,
    dropdown,
    offload,
    panel,
    remembered,
    verbs,
    when,
)
from manager.kit import log_entries as entries
from manager.kit.data import Library
from manager.kit.on_page import on_page
from manager.system import support as support_dialog

logger = logging.getLogger("vpinfe.manager.system.logs")

EVERY_SECONDS = 2.0

# What a first read and each step up the file bring. A digest reads more at once, because
# what it counts is spread over the whole file.
RECORDS = 500
DIGEST_RECORDS = 5000

COMPACT, COMFORTABLE, DIGEST = entries.COMPACT, entries.COMFORTABLE, entries.DIGEST
VIEWS = (COMPACT, COMFORTABLE, DIGEST)

# The level choices, by the lowest level each one shows.
LEVELS = {"": "manager.logs.level_all", "INFO": "manager.logs.level_info",
          "WARNING": "manager.logs.level_warning", "ERROR": "manager.logs.level_error"}
DIGEST_LEVEL = "WARNING"

_RANK = {"DEBUG": 0, "INFO": 1, "WARNING": 2, "ERROR": 3}

# Run in the browser once, on the region the entries go in. The functions on `vp` are what
# the page calls afterwards; every one leaves the entries it does not name where they
# are.
_SETUP = """(() => {
  const el = document.getElementById('c%(id)s');
  if (!el || el.vp) return;
  const end = () => el.scrollHeight - el.scrollTop - el.clientHeight < 40;
  const vp = el.vp = {
    unseen: 0,
    set(html, where, before, width, path) {
      el.innerHTML = html;
      el.dataset.before = before ? '1' : '';
      el.dataset.busy = '';
      el.dataset.path = path;
      el.style.setProperty('--sw', width + 'ch');
      vp.unseen = 0;
      if (where === 'end') el.scrollTop = el.scrollHeight;
      else if (where === 'top') el.scrollTop = 0;
      else if (where === 'lit') {
        const lit = el.querySelector('.manager-log-entry--lit');
        if (lit) el.scrollTop = lit.offsetTop - el.clientHeight / 3;
      } else el.scrollTop = Number(where) || 0;
    },
    prepend(html, before) {
      const was = el.scrollHeight, top = el.scrollTop, first = el.firstElementChild;
      el.insertAdjacentHTML('afterbegin', html);
      const last = first && first.previousElementSibling;
      if (first && last && first.classList.contains('manager-log-day')
          && last.dataset.day === first.dataset.day) first.remove();
      el.scrollTop = top + (el.scrollHeight - was);
      el.dataset.before = before ? '1' : '';
      el.dataset.busy = '';
    },
    append(html, count) {
      const stay = end() && window.getSelection().isCollapsed;
      el.insertAdjacentHTML('beforeend', html);
      if (stay) el.scrollTop = el.scrollHeight; else vp.unseen += count;
      return vp.unseen;
    },
    put(offset, html) {
      const old = el.querySelector('.manager-log-entry[data-o="' + offset + '"]');
      if (!old) return;
      const next = document.createElement('div');
      next.innerHTML = html;
      if (next.firstElementChild.dataset.raw !== old.dataset.raw)
        old.replaceWith(next.firstElementChild);
    },
    jump() { el.scrollTop = el.scrollHeight; vp.unseen = 0; },
    top() { return el.scrollTop; },
    lines() { return [...el.querySelectorAll('.manager-log-entry')].map(x => x.dataset.raw); },
    busy() { el.dataset.busy = ''; },
  };
  el.addEventListener('copy', (event) => {
    const picked = window.getSelection();
    if (!picked || picked.isCollapsed) return;
    const rows = [...el.querySelectorAll('[data-raw]')].filter(x => picked.containsNode(x, true));
    if (rows.length < 2 || el.querySelector('.manager-log-group')) return;
    event.clipboardData.setData('text/plain', rows.map(x => x.dataset.raw).join('\\n'));
    event.preventDefault();
  });
})()"""

# `emit` is the page's own; the copy half is the one every Copy on the Manager uses, which
# must run inside the click that asked for it. A fold is the browser's alone.
_CLICK = """(event) => {
  const button = event.target.closest('[data-act]');
  if (!button) {
    document.querySelectorAll('.manager-log-entry--tap')
      .forEach(x => x.classList.remove('manager-log-entry--tap'));
    const row = event.target.closest('.manager-log-entry');
    if (row && window.getSelection().isCollapsed) row.classList.add('manager-log-entry--tap');
    return;
  }
  const act = button.dataset.act;
  if (act === 'fold') {
    const group = button.closest('.manager-log-group');
    const open = group.classList.toggle('manager-log-group--open');
    button.setAttribute('aria-expanded', open);
    button.querySelector('.q-icon').textContent = open ? 'expand_less' : 'expand_more';
    return;
  }
  if (act === 'copy') {
    const raw = button.closest('[data-raw]').dataset.raw;
    const send = emit;
    { const emit = (ok) => send({act: 'copied', ok, text: raw}); (%(copy)s)(); }
    return;
  }
  emit({act, o: Number(button.dataset.o)});
}"""

_SCROLL = """(event) => {
  const el = event.target, vp = el.vp;
  if (!vp) return;
  if (el.scrollTop < 120 && el.dataset.before === '1' && el.dataset.busy !== '1') {
    el.dataset.busy = '1';
    emit({act: 'older'});
  }
  if (vp.unseen && el.scrollHeight - el.scrollTop - el.clientHeight < 40) {
    vp.unseen = 0;
    emit({act: 'seen'});
  }
}"""


def _remembered_view(state: dict[str, Any]) -> str:
    """An address names a view for this visit and is not kept; otherwise the one left last."""
    asked = state.get("log_view")
    if asked in VIEWS:
        return str(asked)
    kept = remembered.get("logs.view", COMPACT)
    return kept if kept in VIEWS else COMPACT


def _remembered_level(key: str, default: str) -> str:
    kept = remembered.get(key, default)
    return kept if kept in LEVELS else default


def build(library: Library, state: dict[str, Any], redraw: Callable[[], None]) -> None:
    held: dict[str, Any] = {
        "view": _remembered_view(state),
        "levels": {"flat": _remembered_level("logs.level", ""),
                   "digest": _remembered_level("logs.digest_level", DIGEST_LEVEL)},
        "contains": "", "source": "",
        "want": str(remembered.get("logs.source", "") or ""),
        "wrap": bool(remembered.get("logs.wrap", True)),
        "follow": bool(remembered.get("logs.follow", True)),
        "records": [], "matched": 0, "total": 0, "cursor": 0, "stamp": "",
        "more_before": False, "more": False, "last_launch": -1, "lit": -1,
        "files": [], "sources": [], "visual_pinball": "", "path": "", "error": "",
        "back": None, "serial": 0, "inflight": 0, "ready": False,
        "options": None,
    }
    widgets: dict[str, Any] = {}

    def digest() -> bool:
        return bool(held["view"] == DIGEST)

    def floor() -> str:
        return str(held["levels"]["digest" if digest() else "flat"])

    def narrowed() -> bool:
        return bool(held["contains"] or floor())

    def current() -> bool:
        """The log being written, as opposed to an earlier run's."""
        return held["source"] in ("", *held["sources"][:1])

    def live() -> bool:
        return current() or held["source"] == held["visual_pinball"]

    def died(record: dict[str, Any]) -> bool:
        """A table that did not start, with no launch since: the one place Visual Pinball's
        own log holds the reason."""
        return bool(
            current() and held["visual_pinball"]
            and record.get("logger") == log_setup.NOT_STARTED_LOGGER
            and int(record.get("offset", -1)) > held["last_launch"])

    def dom(element: ui.element) -> str:
        return f"document.getElementById('c{element.id}')"

    def call(element: ui.element, method: str, *args: Any) -> Any:
        said = ", ".join(json.dumps(one) for one in args)
        return ui.run_javascript(f"{dom(element)}.vp.{method}({said})", timeout=5)

    # ---- bar ------------------------------------------------------------------------

    with ui.column().classes("w-full grow min-h-0 gap-2"):
        bar = ui.row().classes("items-center gap-2 w-full px-3 pt-2 manager-filter-row")
        back_row = ui.row().classes("px-3 w-full")
        with ui.element("div").classes("manager-log-frame w-full grow min-h-0") as frame:
            body = ui.element("div").classes(f"manager-log manager-log--{held['view']}") \
                .props(f'tabindex=0 role=log aria-label="{html.escape(t("manager.logs.log"))}"')
            jump = ui.button(t("manager.logs.show_latest"), icon="arrow_downward") \
                .props("rounded unelevated dense no-caps color=primary") \
                .classes("manager-log-jump")

    jump.set_visibility(False)

    def source_options() -> dict[str, str]:
        options = {"": t("manager.logs.vpinfe")}
        for one in held["files"][1:]:
            options[one["name"]] = t("manager.logs.vpinfe_at",
                                     when=_started(one.get("started", "")) or one["name"])
        if held["visual_pinball"]:
            options[held["visual_pinball"]] = t("manager.logs.visual_pinball")
        options.setdefault(held["source"], held["source"])
        return options

    def apply_classes() -> None:
        body.classes(remove="manager-log--compact manager-log--comfortable "
                            "manager-log--digest manager-log--nowrap",
                     add=f"manager-log--{held['view']}"
                         + ("" if held["wrap"] or digest() else " manager-log--nowrap"))

    def refresh_bar() -> None:
        options = source_options()
        if options != held["options"]:
            held["options"] = options
            widgets["source"].set_options(options, value=held["source"])
        widgets["source"].set_value(held["source"])
        older = bool(held["source"]) and held["source"] != held["visual_pinball"]
        if older:
            widgets["source"].classes(add="manager-log-source-select--dated")
        else:
            widgets["source"].classes(remove="manager-log-source-select--dated")
        widgets["view"].set_value(held["view"])
        widgets["level"].set_value(floor())
        widgets["wrap"].set_visibility(not digest())
        widgets["follow"].set_visibility(live() and not digest())
        widgets["follow"].set_value(held["follow"] and not held["more"])
        widgets["copy_lines"].set_visibility(narrowed() and not digest())
        for one, check in widgets["checks"].items():
            check.set_visibility(held["view"] == one)
        counted = narrowed() and not digest()
        widgets["count"].set_text(t("manager.logs.count_of", shown=held["matched"],
                                    total=held["total"]) if counted else "")
        widgets["clear"].set_visibility(bool(widgets["search"].value))
        back_row.set_visibility(held["back"] is not None)
        apply_classes()

    def unseen(count: int) -> None:
        jump.set_text(t("manager.logs.new_lines", count=count))
        jump.set_visibility(count > 0)

    # ---- drawing --------------------------------------------------------------------

    def block(text: str, detail: str = "", link: bool = False) -> str:
        more = f'<div class="manager-log-detail">{html.escape(detail)}</div>' if detail else ""
        clear = (f'<button type="button" class="manager-log-link" data-act="reset">'
                 f'{html.escape(t("manager.logs.clear_filters"))}</button>' if link else "")
        return f'<div class="manager-log-empty">{html.escape(text)}{more}{clear}</div>'

    def empty_html() -> str:
        if held["error"]:
            return block(t("manager.logs.read_failed"), held["error"])
        if not narrowed():
            return block(t("manager.logs.empty"))
        level = t(LEVELS[floor()])
        if held["contains"] and floor():
            said = t("manager.logs.empty_both", query=held["contains"], level=level)
        elif held["contains"]:
            said = t("manager.logs.empty_search", query=held["contains"])
        else:
            said = t("manager.logs.empty_level", level=level)
        return block(said, link=True)

    def listing(records: list[dict[str, Any]], day: str = "") -> str:
        return entries.entries(records, comfortable=held["view"] == COMFORTABLE,
                               query=held["contains"], lit=held["lit"], narrowed=narrowed(),
                               day=day, died=died, hover=True)

    def digest_html(records: list[dict[str, Any]]) -> str:
        groups: dict[tuple[str, str], dict[str, Any]] = {}
        for record in records:
            message = str(record.get("message") or "")
            key = (str(record.get("logger") or ""), message.split("\n", 1)[0])
            group = groups.setdefault(key, {"n": 0, "first": record, "last": record})
            group["n"] += 1
            group["last"] = record
        ordered = sorted(groups.values(), key=lambda g: (
            -_RANK.get(entries.level_of(g["last"]), 1), -g["n"],
            -int(g["last"].get("offset", 0))))
        spans = len({str(r.get("when") or "")[:10] for r in records}) > 1
        note = (f'<div class="manager-log-later manager-log-note">'
                f'{html.escape(t("manager.logs.digest_newest", count=len(records)))}</div>'
                if held["more_before"] else "")
        return note + "".join(_group(g, held["contains"], died, spans) for g in ordered)

    def body_html() -> str:
        if held["error"] or not held["records"]:
            return empty_html()
        if digest():
            return digest_html(held["records"])
        later = ""
        if held["more"]:
            later = ('<div class="manager-log-later"><button type="button" '
                     f'class="manager-log-link" data-act="latest">'
                     f'{html.escape(t("manager.logs.show_latest"))}</button></div>')
        return listing(held["records"]) + later

    async def show(where: Any) -> None:
        held["ready"] = True
        if digest() and where == "end":
            where = "top"
        await call(body, "set", body_html(), where, held["more_before"] and not digest(),
                   entries.source_width(held["records"]), held["path"])
        unseen(0)
        refresh_bar()

    # ---- reading --------------------------------------------------------------------

    def limit() -> int:
        return DIGEST_RECORDS if digest() else RECORDS

    async def fetch(**place: Any) -> dict[str, Any]:
        return dict(await offload.io(library.logs, limit(), "", held["contains"],
                                     held["source"], floor=floor(), **place))

    def take(found: dict[str, Any]) -> None:
        held.update(
            records=list(found.get("records") or []), matched=int(found.get("matched") or 0),
            total=int(found.get("total") or 0), cursor=int(found.get("cursor") or 0),
            stamp=str(found.get("stamp") or ""), more_before=bool(found.get("more_before")),
            more=bool(found.get("more")), path=str(found.get("path") or ""),
            sources=list(found.get("sources") or []),
            visual_pinball=str(found.get("visual_pinball") or ""),
            last_launch=int(found.get("last_launch", -1)),
            files=list(found.get("files") or held["files"]))

    def resolve(token: str) -> str:
        """The file a kept choice names: a run is known by when it began, because a rotation
        renames the files and the name would then be a different run."""
        if token == "vpx":
            return str(held["visual_pinball"])
        started = token.removeprefix("at:")
        return next((one["name"] for one in held["files"] if one.get("started") == started
                     and one is not held["files"][0]), "")

    @on_page
    async def load(where: Any = "end", **place: Any) -> None:
        held["serial"] += 1
        mine = held["serial"]
        held["inflight"] += 1
        try:
            try:
                found = await fetch(**place)
            except Exception as exc:  # noqa: BLE001 - this page says why, never 500s
                if mine == held["serial"]:
                    held.update(error=why(exc), records=[], more=False, more_before=False)
                    await show(where)
                return
            if mine != held["serial"]:
                return
            held["error"] = ""
            take(found)
            want = held.pop("want", "")
            wanted = resolve(want) if want else ""
            if wanted or held["source"] not in ("", *held["sources"], held["visual_pinball"]):
                held["source"] = wanted
                held["serial"] -= 1
                await load(where)
                return
            await show(where)
        finally:
            held["inflight"] -= 1

    def forget_trail() -> None:
        held["back"] = None
        held["lit"] = -1

    @on_page
    async def poll() -> None:
        if not (held["ready"] and held["follow"] and live() and not digest()
                and not held["more"] and not held["inflight"]):
            return
        mine = held["serial"]
        try:
            found = await fetch(after=held["cursor"], stamp=held["stamp"])
        except Exception:  # noqa: BLE001 - the next tick tries again
            logger.debug("Could not follow the log", exc_info=True)
            return
        if mine != held["serial"] or held["inflight"]:
            return
        if found.get("reset"):
            await load("end")
            return
        fresh = list(found.get("records") or [])
        cursor = held["cursor"]
        held["cursor"] = int(found.get("cursor") or cursor)
        record_count = int(found.get("total") or 0)
        if record_count:
            held["total"] += record_count - 1
        if not fresh:
            return
        if held["error"] or not held["records"]:
            await load("end")
            return
        held["last_launch"] = max([held["last_launch"], *(
            int(r.get("offset", -1)) for r in fresh
            if r.get("logger") == log_setup.LAUNCHED_LOGGER)])
        replaced = (int(fresh[0].get("offset", -1)) == cursor
                    and int(held["records"][-1].get("offset", -2)) == cursor)
        held["matched"] += int(found.get("matched") or 0) - (1 if replaced else 0)
        if replaced:
            held["records"][-1:] = fresh[:1]
            await call(body, "put", cursor, entries.entry(
                fresh[0], comfortable=held["view"] == COMFORTABLE, query=held["contains"],
                narrowed=narrowed(), died=died, hover=True))
            if mine != held["serial"]:
                return
            fresh = fresh[1:]
        if fresh:
            day = (str(held["records"][-1].get("when") or "")[:10]
                   if held["records"] else "")
            held["records"].extend(fresh)
            waiting = await call(body, "append", listing(fresh, day), len(fresh))
            unseen(int(waiting or 0))
        refresh_bar()

    @on_page
    async def older() -> None:
        if not held["records"] or held["inflight"]:
            return
        mine = held["serial"]
        try:
            found = await fetch(before=int(held["records"][0].get("offset", 0)))
        except Exception:  # noqa: BLE001 - the page keeps what it has
            logger.debug("Could not read earlier entries", exc_info=True)
            await call(body, "busy")
            return
        if mine != held["serial"]:
            return
        if found.get("stamp") != held["stamp"]:
            await load("end")
            return
        fresh = list(found.get("records") or [])
        held["records"][:0] = fresh
        held["more_before"] = bool(found.get("more_before"))
        await call(body, "prepend", listing(fresh), held["more_before"])

    # ---- what a person does ---------------------------------------------------------

    def trail(top: Any) -> dict[str, Any]:
        return {"source": held["source"], "contains": held["contains"], "view": held["view"],
                "levels": dict(held["levels"]), "top": top}

    async def leave_for(**changes: Any) -> None:
        """Somewhere else in the log, with a way back to the list as it was."""
        top = await call(body, "top")
        held["back"] = trail(top)
        held["contains"] = ""
        widgets["search"].set_value("")
        held["levels"] = {"flat": "", "digest": ""}
        if held["view"] == DIGEST:
            held["view"] = COMPACT
        held.update({k: v for k, v in changes.items() if k in held})
        refresh_bar()

    @on_page
    async def show_in_log(offset: int) -> None:
        await leave_for()
        held["lit"] = offset
        await load("lit", around=offset)

    @on_page
    async def visual_pinball_log() -> None:
        await leave_for(source=held["visual_pinball"])
        held["lit"] = -1
        await load("end")

    @on_page
    async def back() -> None:
        before = held["back"]
        if before is None:
            return
        held.update(source=before["source"], contains=before["contains"], view=before["view"],
                    levels=before["levels"], lit=-1, back=None)
        widgets["search"].set_value(held["contains"])
        refresh_bar()
        await load(int(before["top"] or 0))

    @on_page
    async def reset() -> None:
        held["contains"] = ""
        widgets["search"].set_value("")
        held["levels"]["digest" if digest() else "flat"] = ""
        remembered.put("logs.digest_level" if digest() else "logs.level", "")
        forget_trail()
        refresh_bar()
        await load("end")

    @on_page
    async def acted(event: Any) -> None:
        args = event.args if isinstance(event.args, dict) else {}
        act, offset = args.get("act"), int(args.get("o", -1) or -1)
        if act == "older":
            await older()
        elif act == "seen":
            unseen(0)
        elif act == "copied":
            clipboard.copied(bool(args.get("ok")), str(args.get("text") or ""))
        elif act == "show":
            await show_in_log(offset)
        elif act == "vp":
            await visual_pinball_log()
        elif act == "latest":
            held["lit"] = -1
            await load("end")
        elif act == "reset":
            await reset()

    body.on("click", acted, js_handler=_CLICK % {"copy": clipboard.COPY_JS % "raw"})
    body.on("scroll", acted, js_handler=_SCROLL, throttle=0.15)

    @on_page
    async def chose_source(value: str) -> None:
        value = value or ""
        if value == held["source"]:
            return
        held["source"] = value
        remembered.put("logs.source", _token(held, value))
        forget_trail()
        await load("end")

    @on_page
    async def chose_view(value: str) -> None:
        if value not in VIEWS or value == held["view"]:
            return
        held["view"] = value
        remembered.put("logs.view", value)
        state["log_view"] = value
        deeplink.sync(state, push=True)
        forget_trail()
        refresh_bar()
        await load("end")

    @on_page
    async def chose_level(value: str) -> None:
        value = value or ""
        if value == floor():
            return
        held["levels"]["digest" if digest() else "flat"] = value
        remembered.put("logs.digest_level" if digest() else "logs.level", value)
        forget_trail()
        refresh_bar()
        await load("end")

    @on_page
    async def searched(value: str) -> None:
        value = value or ""
        if value == held["contains"]:
            return
        held["contains"] = value
        forget_trail()
        refresh_bar()
        await load("end")

    @on_page
    async def chose_follow(value: bool) -> None:
        if value == (held["follow"] and not held["more"]):
            return
        held["follow"] = value
        remembered.put("logs.follow", value)
        if value:
            await load("end")

    def chose_wrap(value: bool) -> None:
        held["wrap"] = value
        remembered.put("logs.wrap", value)
        apply_classes()

    @on_page
    async def clear_search() -> None:
        widgets["search"].set_value("")
        await searched("")

    # ---- controls -------------------------------------------------------------------

    with bar:
        widgets["source"] = dropdown.Select(
            {"": t("manager.logs.vpinfe")}, look=dropdown.OUTLINED, value="") \
            .classes("manager-log-source-select").props(f'aria-label="{t("manager.logs.log")}"') \
            .on_value_change(lambda e: chose_source(e.value))
        widgets["view"] = dropdown.Select(
            {COMPACT: t("manager.logs.compact"), COMFORTABLE: t("manager.logs.comfortable"),
             DIGEST: t("manager.logs.digest")}, look=dropdown.OUTLINED, value=held["view"]) \
            .classes("manager-log-view-select manager-log-desk-only") \
            .props(f'aria-label="{t("manager.logs.view")}"') \
            .on_value_change(lambda e: chose_view(e.value))
        widgets["level"] = dropdown.Select(
            {key: t(label) for key, label in LEVELS.items()}, look=dropdown.OUTLINED,
            value=floor()) \
            .classes("manager-log-level-select") \
            .props(f'aria-label="{t("manager.logs.level")}"') \
            .on_value_change(lambda e: chose_level(e.value))
        widgets["search"] = ui.input(placeholder=t("manager.logs.find")) \
            .props(f'dense outlined debounce=250 aria-label="{t("manager.logs.find")}"') \
            .classes("manager-log-search") \
            .on_value_change(lambda e: searched(e.value)) \
            .on("keydown.esc", clear_search)
        with widgets["search"].add_slot("append"), ui.row().classes("items-center gap-1 no-wrap"):
            widgets["count"] = ui.label().classes("manager-log-count")
            widgets["clear"] = panel.icon_only(
                "close", clear_search, hint=t("manager.logs.clear_search")).props("size=sm")
        with ui.row().classes("items-center gap-3 no-wrap manager-log-switches"):
            widgets["wrap"] = ui.switch(t("manager.logs.wrap"), value=held["wrap"],
                                        on_change=lambda e: chose_wrap(bool(e.value))) \
                .props("dense")
            widgets["follow"] = ui.switch(t("manager.logs.follow"), value=held["follow"],
                                          on_change=lambda e: chose_follow(bool(e.value))) \
                .props("dense")
        widgets["checks"] = {}
        more, file_menu = panel.menu_button(verbs.MORE, t("manager.logs.file_menu"))
        more.classes("manager-log-more")
        with file_menu:
            for one, label in ((COMPACT, "compact"), (COMFORTABLE, "comfortable"),
                               (DIGEST, "digest")):
                item = ui.menu_item(on_click=lambda one=one: chose_view(one)) \
                    .classes("manager-menu-item manager-log-mobile-only")
                with item, ui.row().classes("items-center gap-2 no-wrap w-full"):
                    ui.label(t(f"manager.logs.{label}")).classes("grow min-w-0")
                    widgets["checks"][one] = ui.icon("check").classes("manager-menu-check")
            ui.separator().classes("manager-log-mobile-only")
            widgets["copy_lines"] = ui.menu_item(t("manager.logs.copy_lines")) \
                .classes("manager-menu-item") \
                .on("click", lambda e: _lines_copied(e, held, body),
                    js_handler=clipboard.COPY_JS % (dom(body) + ".vp.lines().join('\\n')"))
            ui.menu_item(t("word.copy_path")).classes("manager-menu-item") \
                .on("click", lambda e: clipboard.copied(bool(e.args), held["path"]),
                    js_handler=clipboard.COPY_JS % (dom(body) + ".dataset.path"))
            ui.menu_item(t("manager.logs.download"), lambda: _download(library, held)) \
                .classes("manager-menu-item")
            ui.separator()
            ui.menu_item(t("manager.about.support_package"),
                         support_dialog.open_support_package).classes("manager-menu-item")

    with back_row:
        ui.button(t("manager.logs.back"), icon="arrow_back", on_click=back) \
            .props("flat dense no-caps")

    def jumped() -> None:
        ui.run_javascript(f"{dom(body)}.vp.jump()")
        unseen(0)

    jump.on("click", jumped)

    @on_page
    async def first() -> None:
        await ui.run_javascript(_SETUP % {"id": body.id}, timeout=5)
        await load("end")

    busy.fill(frame, first)
    ui.timer(EVERY_SECONDS, poll)
    refresh_bar()
    support_dialog.open_again_if_asked()


def _started(stamp: str) -> str:
    try:
        at = datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return ""
    return t("manager.logs.started_at", day=when.day(at), time=when.clock(at))


def _token(held: dict[str, Any], source: str) -> str:
    """How a choice of file is kept: by when the run began, never by a name a rotation
    would hand to another run."""
    if not source:
        return ""
    if source == held["visual_pinball"]:
        return "vpx"
    started = next((one.get("started", "") for one in held["files"]
                    if one["name"] == source), "")
    return f"at:{started}" if started else ""


def _group(group: dict[str, Any], query: str,
           died: Callable[[dict[str, Any]], bool], spans: bool = False) -> str:
    last, first = group["last"], group["first"]
    level = entries.level_of(last)
    logger_name = str(last.get("logger") or "")
    lines = str(last.get("message") or "").split("\n")
    count = (f'<span class="manager-log-n">{html.escape(t("manager.logs.times", count=group["n"]))}'
             "</span>" if group["n"] > 1 else '<span class="manager-log-n"></span>')
    head = (f'<button type="button" class="manager-log-group-head" data-act="fold" '
            f'aria-expanded="false">{count}'
            f'<span class="manager-log-l">{html.escape(str(last.get("level") or ""))}</span>'
            f'<span class="manager-log-t">{html.escape(_stamp(last, spans))}</span>'
            f'<span class="manager-log-s" title="{html.escape(logger_name, quote=True)}">'
            f'{entries.highlight(entries.short(logger_name), query)}</span>'
            f'<span class="manager-log-first">{entries.highlight(lines[0], query)}</span>'
            '<i class="q-icon material-icons" aria-hidden="true">expand_more</i></button>')
    more = []
    if len(lines) > 1:
        more.append(f'<div class="manager-log-m">'
                    f'{entries.highlight(chr(10).join(lines[1:]), query)}</div>')
    if group["n"] > 1:
        more.append('<p class="manager-log-span">' + html.escape(t(
            "manager.logs.first_last", first=_stamp(first, spans),
            last=_stamp(last, spans))) + "</p>")
    links = []
    if died(last):
        links.append(f'<button type="button" class="manager-log-link" data-act="vp">'
                     f'{html.escape(t("manager.logs.open_vp_log"))}</button>')
    links.append(f'<button type="button" class="manager-log-link" data-act="show" '
                 f'data-o="{int(last.get("offset", -1))}">'
                 f'{html.escape(t("manager.logs.jump_to_entry"))}</button>')
    links.append(f'<button type="button" class="manager-log-link" data-act="copy">'
                 f'{html.escape(t("word.copy"))}</button>')
    more.append(f'<div class="manager-log-links">{"".join(links)}</div>')
    return (f'<div class="manager-log-group manager-log-group--{html.escape(level or "INFO")}'
            f'{" manager-log-group--dated" if spans else ""}" '
            f'data-raw="{html.escape(entries.raw(last), quote=True)}">{head}'
            f'<div class="manager-log-group-more">{"".join(more)}</div></div>')


def _stamp(record: dict[str, Any], dated: bool) -> str:
    return entries.dated(record) if dated else str(record.get("when") or "").partition(" ")[2]


@on_page
async def _lines_copied(event: Any, held: dict[str, Any], body: ui.element) -> None:
    if event.args:
        loaded, matched = len(held["records"]), int(held["matched"])
        said = (t("manager.logs.lines_copied_some", count=loaded, total=matched)
                if matched > loaded else t("manager.logs.lines_copied", count=loaded))
        ui.notify(said, type="positive")
        return
    text = await ui.run_javascript(
        f"document.getElementById('c{body.id}').vp.lines().join('\\n')", timeout=5)
    clipboard.copied(False, str(text or ""))


@on_page
async def _download(library: Library, held: dict[str, Any]) -> None:
    try:
        content = await offload.io(library.log_file, held["source"])
    except Exception as exc:  # noqa: BLE001 - say why, never a bare 500
        ui.notify(t("said.action_failed"), caption=why(exc), type="negative")
        return
    ui.download.content(content, Path(held["path"]).name, "text/plain")
