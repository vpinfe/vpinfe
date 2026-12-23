"""Search in Settings: the box above the index, and the settings it shows in place of a page.

A found setting is the setting on its page, drawn from the entries the page is built from
and saved the same way. A page drawn by a function of its own is drawn whole and then
trimmed to the headings that answer, each heading with the names of its settings and the
words it is known by. Below the pages, "Outside Settings" points to the launchers whose own
settings match and to the other places a typed word could mean.

The page that was open stays on screen until the results are ready. What was read is kept
until a setting changes, so a second search does not read the pages again.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from nicegui import background_tasks, ui

from common.config.labels import humanize
from common.i18n import t, under
from manager.kit import busy, offload, panel
from manager.settings import find
from manager.workbench import all_settings

logger = logging.getLogger(__name__)

# The pages a setting leads to once its page is among the results, so they are not offered
# a second time below.
LEADS_TO = {"frontend.themes": "themes"}
OUTSIDE = ("launchers", "themes", "players", "vpinplay", "extensions", "backups", "logs", "metrics",
           "devices")
LAUNCHERS = "launchers"
LAUNCHER_ICON = "rocket_launch"
DEBOUNCE_MS = 250
LAUNCHERS_WAIT = 100
HIDDEN = "manager-find-hidden"
Row = tuple[str, str, str, int, Callable[[], Any]]

# The headings of the pages drawn whole that carry words of their own, and the name of
# those words under `manager.settings.heading_words`.
WHOLE_HEADINGS = {
    "manager.security.sign_in": "sign_in", "manager.authenticator.heading": "authenticator",
    "manager.tokens.heading": "tokens", "manager.encrypted.heading": "encrypted",
    "manager.encrypted.proxies": "proxies", "manager.encrypted.networks": "networks",
    "manager.encrypted.https": "https", "manager.settings.heading_updates": "updates",
    "manager.settings.heading_shelves": "shelves", "manager.settings.heading_sources": "sources",
    "word.identity": "identity", "word.version": "version",
    "manager.folders.heading_library": "library_folders", "config.group.pinmame": "pinmame",
    "manager.settings.features": "features", "config.group.startup": "startup",
}

# Numbers each heading's rows and answers the headings with the names of their settings, or,
# for "kinds", the switches of a long list. A grid inside a row of another is the row's own,
# except the input buttons, which are a page of their own.
_GROUPS_JS = """async (id, mode) => {
  const want = mode === 'kinds' ? '.manager-kind' : '.manager-facts';
  let root = null;
  for (let tries = 0; tries < 60; tries++) {
    root = document.getElementById('c' + id);
    if (root && root.querySelector(want)) break;
    await new Promise((done) => setTimeout(done, 50));
  }
  const out = [];
  if (!root) return out;
  let next = 0;
  const text = (el) => (el ? el.textContent.trim() : '');
  if (mode === 'kinds') {
    root.querySelectorAll('.manager-kind').forEach((el) => {
      el.dataset.findGroup = next;
      out.push({id: next++, heading: '', labels: [text(el.querySelector('.manager-fact-label'))],
                keep: false});
    });
    return out;
  }
  root.querySelectorAll('.manager-facts').forEach((grid) => {
    const outer = grid.parentElement.closest('.manager-facts');
    if (outer && root.contains(outer) && !grid.classList.contains('manager-bindings')) return;
    let group = null;
    for (const el of grid.children) {
      const heading = el.classList.contains('manager-fact-heading');
      if (!group || heading) {
        group = {id: next++, heading: heading ? text(el) : '', labels: [], keep: false};
        out.push(group);
      }
      el.dataset.findGroup = group.id;
      if (el.classList.contains('manager-fact-label')) group.labels.push(text(el));
      if (el.classList.contains('manager-binding-row'))
        group.labels.push(text(el.querySelector('.manager-binding-label')));
      if (el.querySelector('.manager-bindings')) group.keep = true;
    }
  });
  return out;
}"""
_HIDE_JS = """(id, groups, hidden) => {
  const root = document.getElementById('c' + id);
  groups.forEach((group) => root.querySelectorAll('[data-find-group="' + group + '"]')
    .forEach((el) => el.classList.add(hidden)));
}"""


@dataclass
class Hooks:
    """What the finder asks of the page that owns it."""
    collects: Callable[[Any], bool]
    collect: Callable[..., Awaitable[Any]]
    whole: Callable[[Any, Any], Awaitable[None]]
    schema: Callable[[], Awaitable[list[dict]]]
    block_names: Callable[[Any, list[dict]], Sequence[str]]
    marked: Callable[[Any], Awaitable[Any]]
    recheck: Callable[[], Awaitable[None]]
    label: Callable[[str], str]
    reindex: Callable[[str], None]
    current: Callable[[], str]
    kinds: Callable[[str], dict[str, str]]
    fingerprint: Callable[[], Awaitable[Any]]


@dataclass
class _Held:
    entries: list = field(default_factory=list)
    words: dict[str, str] = field(default_factory=dict)
    kinds: dict[str, str] = field(default_factory=dict)
    read: Any = None


class Finder:
    def __init__(self, library: Any, state: dict[str, Any],
                 pages: Callable[[], Sequence[Any]], hooks: Hooks) -> None:
        self.library, self.state, self.hooks = library, state, hooks
        self.listed = pages
        self.cache: dict[str, _Held] = {}
        self.whole: dict[str, list[dict]] = {}
        self.reading: dict[str, asyncio.Future] = {}
        self.seen: Any = None
        self.schema: list[dict] | None = None
        self.launchers: dict[str, tuple[list, dict]] = {}
        self.text = ""
        self.turn = 0
        self.on = False
        self.box: Any = None
        self.input: Any = None
        self.panes: list[Any] = []
        self.live: int | None = None
        self.drawing = asyncio.Lock()
        self.status: Any = None
        self.scratch: Any = None
        self.body: Any = None
        self.client: Any = None

    @property
    def pages(self) -> list[Any]:
        return [page for _group, page in self.listed()]

    def head(self, box: Any) -> None:
        self.box = box
        with ui.element("div").classes("manager-find"):
            self.input = panel.search(t("manager.settings.search")) \
                .props(f'debounce={DEBOUNCE_MS} aria-label="{t("manager.settings.search")}"') \
                .classes("w-full")
            self.input.on_value_change(self._typed)
            self.input.on("keydown.esc", lambda: self.input.set_value(""))
            self.input.on("focus", lambda: background_tasks.create(self._warm(),
                                                                    name="settings-search-read"))

    def mount(self, work: Any, body: Any) -> None:
        self.body = body
        self.client = ui.context.client
        with work:
            for _ in range(2):
                pane = ui.column().classes("min-w-0 overflow-auto gap-0 manager-workbench-body "
                                           "manager-settings-body manager-find-results")
                pane.set_visibility(False)
                self.panes.append(pane)
            self.status = ui.label().classes("sr-only").props("role=status aria-live=polite")
            self.scratch = ui.element("div").classes("hidden")
        if saved := str(self.state.pop("settings_search", "")):
            self.input.set_value(saved)

    def end(self) -> None:
        """A page picked while results show ends the search, so the page opens alone."""
        if self.on:
            self.input.set_value("")

    async def _typed(self, event: Any) -> None:
        self.text = str(event.value or "")
        self.turn += 1
        typed = find.words(self.text)
        if not typed:
            self._leave()
            return
        self._enter()
        await self._render(typed, self.turn)

    def _enter(self) -> None:
        if self.on:
            return
        self.on = True
        self.box.classes(add="manager-sections-searching")
        self.hooks.reindex("")

    def _spare(self) -> Any:
        return self.panes[0 if self.live is None else 1 - self.live]

    def _show(self, pane: Any) -> None:
        """The pane just drawn put on screen, and what it replaces taken off it."""
        old = None if self.live is None else self.panes[self.live]
        pane.set_visibility(True)
        self.body.set_visibility(False)
        if old is not None:
            old.set_visibility(False)
            old.clear()
        self.live = self.panes.index(pane)

    def _leave(self) -> None:
        if not self.on:
            return
        self.on = False
        self.live = None
        self.box.classes(remove="manager-sections-searching")
        for pane in self.panes:
            pane.clear()
            pane.set_visibility(False)
        self.body.set_visibility(True)
        self.status.text = ""
        self.hooks.reindex(self.hooks.current())

    def _again(self) -> None:
        if not self.on:
            return
        self.turn += 1
        background_tasks.create(self._redo(self.turn), name="settings-search")

    async def _redo(self, turn: int) -> None:
        self.seen = await self.hooks.fingerprint()
        await self._render(find.words(self.text), turn)

    async def _warm(self) -> None:
        """Read the pages when the box is first reached for, so the first word typed finds
        them read."""
        try:
            await self._ready()
        except Exception:  # noqa: BLE001 - the pages are read again when a word is typed
            logger.exception("Settings search could not read ahead")

    async def _ready(self) -> None:
        """Every page read, and what was kept dropped if a setting has changed since."""
        now = await self.hooks.fingerprint()
        if now != self.seen:
            self.cache.clear()
            self.whole.clear()
            self.launchers.clear()
            self.seen = now
        pages = self.pages
        waiting = any(page[0] not in self.cache and page[0] not in self.whole for page in pages)
        if not waiting:
            return
        if self.on:
            region = self.body if self.live is None else self.panes[self.live]
            with busy.held(region, over=True):
                await asyncio.gather(*(self._read(page) for page in pages))
        else:
            await asyncio.gather(*(self._read(page) for page in pages))

    async def _read(self, page: Any) -> None:
        key = page[0]
        if key in self.cache or key in self.whole:
            return
        task = self.reading.get(key)
        if task is None:
            task = asyncio.ensure_future(self._held(page) if self.hooks.collects(page)
                                         else self._structure(page))
            self.reading[key] = task
            task.add_done_callback(lambda _done: self.reading.pop(key, None))
        await asyncio.shield(task)

    async def _structure(self, page: Any) -> None:
        """The headings of a page drawn whole and the names of its settings, read from the
        page drawn out of sight."""
        key = page[0]
        try:
            with self.scratch:
                drawn = ui.element("div")
                try:
                    await self.hooks.whole(page, drawn)
                    self.whole[key] = await self._groups(drawn, "headings")
                finally:
                    drawn.delete()
        except Exception:  # noqa: BLE001 - one page that cannot be read is left out
            logger.exception("Settings search could not read %s", key)

    async def _groups(self, article: Any, mode: str) -> list[dict]:
        found = await self.client.run_javascript(
            f"({_GROUPS_JS})({article.id}, {mode!r})", timeout=30)
        return list(found or [])

    async def _hide(self, article: Any, groups: list[int]) -> None:
        if groups:
            await self.client.run_javascript(
                f"({_HIDE_JS})({article.id}, {groups!r}, {HIDDEN!r})", timeout=30)

    async def _held(self, page: Any) -> None:
        key = page[0]
        sink: list = []
        held = _Held()

        def refill() -> None:
            self.cache.pop(key, None)
            self._again()

        async def saved() -> None:
            await self.hooks.recheck()
            kept = self.cache.pop(key, None)
            if kept is not None and await self.hooks.marked(page) != kept.read:
                self._again()

        try:
            if self.schema is None:
                self.schema = await self.hooks.schema()
            with self.scratch:
                held.read = await self.hooks.collect(page, sink, refill, saved)
        except Exception:  # noqa: BLE001 - one page that cannot be read is left out
            logger.exception("Settings search could not read %s", key)
            return
        held.entries = sink
        held.words = _words_by_label(self.schema, self.hooks.block_names(page, self.schema))
        held.kinds = self.hooks.kinds(key)
        _add_block_words(held.words, self.hooks.label(key), key, held.kinds)
        self.cache[key] = held

    async def _render(self, typed: list[str], turn: int) -> None:
        await self._ready()
        if turn != self.turn:
            return
        outside = await self._outside(typed)
        async with self.drawing:
            if turn != self.turn:
                return
            await self._draw(typed, turn, outside)

    async def _draw(self, typed: list[str], turn: int, outside: list[Row]) -> None:
        pane = self._spare()
        pane.clear()
        page_words = under("manager.settings.page_words")
        spoken = under("manager.settings.heading_words")
        said = {t(key): str(spoken.get(name, "")) for key, name in WHOLE_HEADINGS.items()}
        total = 0
        led: set[str] = set()
        for page in self.pages:
            key, label = page[0], self.hooks.label(page[0])
            more = str(page_words.get(key, ""))
            if self.hooks.collects(page):
                held = self.cache.get(key)
                if held is None:
                    continue
                entries, count = find.narrow(held.entries, typed, label, held.words)
                if not count:
                    continue
                with pane, ui.element("article").classes("manager-find-page") as article:
                    panel.header(label)
                    panel.facts(ui, entries)
                if held.kinds and any(one[0] is panel.FULL for one in entries
                                      if isinstance(one, tuple)):
                    count += max(await self._trim_kinds(article, held.kinds, typed, label) - 1, 0)
            else:
                groups = self.whole.get(key)
                if groups is None or self._unseen(groups, typed, label, more, said) is None:
                    continue
                with pane, ui.element("article").classes("manager-find-page") as article:
                    pass
                await self.hooks.whole(page, article)
                drawn = await self._groups(article, "headings")
                hide = self._unseen(drawn, typed, label, more, said)
                if hide is None:
                    continue
                await self._hide(article, [one["id"] for one in drawn if one["id"] in hide])
                count = max(sum(len(one["labels"]) for one in drawn
                                if one["id"] not in hide and not one["keep"]), 1)
            if turn != self.turn:
                return
            total += count
            if key in LEADS_TO:
                led.add(LEADS_TO[key])
        rows = [row for row in outside if row[0] not in led]
        with pane:
            if rows:
                self._outside_list(rows)
            elif not total:
                ui.label(t("manager.workbench.settings_empty")).classes("manager-find-none")
        self._show(pane)
        found = [t("manager.settings.found_count", count=total)] if total else []
        if rows:
            found.append(t("manager.settings.found_places", count=len(rows)))
        self.status.text = " ".join(found) or t("manager.workbench.settings_empty")

    def _unseen(self, groups: list[dict], typed: list[str], label: str, more: str,
                said: dict[str, str]) -> set[int] | None:
        """The numbers of the groups of a page drawn whole that the typed words do not find;
        `None` when none is found and the page is left out."""
        if find.names_page(typed, label) or find.other_page(typed, label, more):
            return set()
        hidden = {one["id"] for one in groups
                  if not one["keep"] and not find.answers(
                      [one["heading"], *one["labels"]],
                      " ".join((label, said.get(one["heading"], ""))), typed)}
        shown = [one for one in groups if one["id"] not in hidden]
        return hidden if any(not one["keep"] for one in shown) else None

    async def _trim_kinds(self, article: Any, kinds: dict[str, str], typed: list[str],
                          label: str) -> int:
        """Leaves the switches of a kind the typed words find; every one when the page's own
        name is typed or none is found by itself."""
        found = await self._groups(article, "kinds")
        if find.names_page(typed, label):
            return len(found)
        hide = [one["id"] for one in found
                if not find.said(one["labels"][0], kinds.get(one["labels"][0], ""), typed)]
        if len(hide) == len(found):
            return len(found)
        await self._hide(article, hide)
        return len(found) - len(hide)

    def _outside_list(self, rows: list[Row]) -> None:
        with ui.element("article").classes("manager-find-page manager-find-outside"):
            panel.header(t("manager.settings.search_outside"))
            with ui.element("ul").classes("manager-find-list"):
                for _view, icon, name, count, go in rows:
                    with ui.element("li"), ui.element("button").props("type=button") \
                            .classes("manager-find-out").on("click", go):
                        ui.icon(icon)
                        with ui.element("span"):
                            ui.label(name)
                            sub = [t("manager.settings.search_launcher")] \
                                if icon == LAUNCHER_ICON else []
                            if count:
                                sub.append(t("manager.settings.found_count", count=count))
                            if sub:
                                ui.label(", ".join(sub)).classes("manager-find-sub")

    async def _outside(self, typed: list[str]) -> list[Row]:
        """Where else a typed word could mean: the launchers with a matching setting of their
        own, then the other places that go by it."""
        views: dict[str, Any] = self.state.get("nav_views") or {}
        rows: list[Row] = []
        if LAUNCHERS in views:
            rows += await self._launcher_rows(typed)
        words = under("manager.settings.outside_words")
        for known in OUTSIDE:
            view = next((one for one in views if one.endswith(known)), "") \
                if known == "vpinplay" else known
            if view not in views:
                continue
            name, icon = views[view]
            if find.other_page(typed, t(name), str(words.get(known, ""))):
                rows.append((view, icon, t(name), 0, self._goer(view)))
        return rows

    async def _launcher_rows(self, typed: list[str]) -> list[Row]:
        try:
            listed = (await offload.io(self.library.launchers)).get("launchers") or []
        except Exception:  # noqa: BLE001 - the launchers are left out, not the search
            logger.exception("Settings search could not list the launchers")
            return []
        rows = []
        for launcher in listed:
            ident = str(launcher.get("launcher_id") or "")
            name = str(launcher.get("display_name") or ident)
            count = 0
            if launcher.get("has_config") and not find.few(typed):
                count = await self._launcher_count(ident, self.text)
            named = find.names_page(typed, " ".join((name, str(launcher.get("app_name") or ""))))
            if count or named:
                rows.append((LAUNCHERS, LAUNCHER_ICON, name, count,
                             self._launcher_goer(ident, bool(count))))
        return rows

    async def _launcher_count(self, ident: str, text: str) -> int:
        try:
            if ident not in self.launchers:
                groups = await offload.io(self.library.launcher_config_groups, ident)
                values = await offload.io(self.library.launcher_config_values, ident)
                shown = all_settings._listed_groups({"config_groups": groups})
                self.launchers[ident] = (shown, values or {})
            shown, values = self.launchers[ident]
            return sum(len(fields) for _label, fields in
                       all_settings.found_settings(shown, values, {"query": text}))
        except Exception:  # noqa: BLE001 - a launcher that cannot be read has no count
            logger.exception("Settings search could not read launcher %s", ident)
            return 0

    def _goer(self, view: str) -> Callable[[], None]:
        return lambda: self.state["go"](view)

    def _launcher_goer(self, ident: str, searched: bool) -> Callable[[], Awaitable[None]]:
        async def go() -> None:
            from manager.frontend import launchers as launchers_page

            query, client = self.text, ui.context.client
            self.state.pop("show_launcher", None)
            self.state["go"](LAUNCHERS)
            self.state["settings_search"] = query
            self.state["section"] = "launcher_all"
            self.state["all_settings"] = {"query": query} if searched else {}
            for _ in range(LAUNCHERS_WAIT):
                if self.state.get("show_launcher"):
                    break
                await asyncio.sleep(0.05)
            with client:
                await launchers_page.open_launcher(self.state, ident)

        return go


def _words_by_label(schema: list[dict], names: Sequence[str]) -> dict[str, str]:
    """What else each setting on a page is known by: its other words and its choices, by
    the label its row carries."""
    words = under("manager.settings.words")
    out: dict[str, str] = {}
    for block in schema:
        name = str(block.get("name") or "")
        if name not in names:
            continue
        for option in block.get("options") or []:
            key = str(option["key"])
            label = str(option.get("label") or humanize(key))
            own = words.get(f"{name}.{key}") or (
                words.get(f"windows.{key}") if name.startswith("windows.") else "")
            choices = option.get("choice_labels") or {}
            more = [out.get(label, ""), str(own or ""),
                    *(str(one) for one in (choices.values() if isinstance(choices, dict)
                                           else ()))]
            out[label] = " ".join(filter(None, more))
    return out


# Headings that name a block drawn as one picture or list, and the words it answers to.
BLOCK_HEADINGS = {"manager.settings.section_screens": "screens"}
KIND_HEADINGS = ("manager.settings.heading_kinds",)


def _add_block_words(out: dict[str, str], page_label: str, key: str,
                     kinds: dict[str, str]) -> None:
    """What a full-width block with no setting of its own answers to: its heading's words,
    and where it has no heading, its page's; for a page of kinds, every kind's name and
    words."""
    page_words = under("manager.settings.page_words")
    known = [*kinds, *kinds.values(), str(page_words.get(key, ""))]
    if joined := " ".join(filter(None, known)):
        out[page_label] = " ".join((out.get(page_label, ""), joined)).strip()
        for heading in KIND_HEADINGS:
            out[t(heading)] = joined
    heading_words = under("manager.settings.heading_words")
    for heading, word in BLOCK_HEADINGS.items():
        out[t(heading)] = str(heading_words.get(word, ""))
