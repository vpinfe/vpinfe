"""Settings > Hardware > Recording: what a settings page cannot say from the schema alone.

What this device can record comes from the device (`GET /capture`), read once per draw
and handed round as `offered[EDITOR_CAPTURE_COMMAND]`; a page drawing another device's
settings has none of it, and draws the settings alone.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from nicegui import run, ui
from nicegui.elements.mixins.disableable_element import DisableableElement

from common import tokens
from common.apps.contract import VIEW_CABINET, VIEW_DESKTOP
from common.capture import adapters, commands, preflight, session, trial
from common.capture import settings as capture_settings
from common.config import config_schema, setting_groups
from common.failures import why
from common.i18n import size, t
from common.media.media_specs import media_label_map
from manager.kit import confirm, offload, panel, verbs
from manager.kit.on_page import on_page

logger = logging.getLogger("vpinfe.manager.settings.recording")

SECTION = "capture"
REPORT = config_schema.EDITOR_CAPTURE_COMMAND
H264 = "h264"

RECORDER = "recorder"
# The windows whose Image and Video are ticked, in the order the page lists them.
WINDOWS = ("playfield", "backglass", "scoreview", "topper")
# The views of the Playfield asked for by name, each ticked as its own Image and Video.
VIEWS = tuple(session.VIEW_SETTINGS.values())
# The ones only the app that plays the table can draw.
APP_DRAWN = frozenset({session.VIEW_SETTINGS[VIEW_CABINET],
                       session.VIEW_SETTINGS[VIEW_DESKTOP]})
# Sound is a setting of Screen Recording: Visual Pinball records none.
SOUND = frozenset({"sound", "sound_source"})
# How many waiting recordings Settings names before it counts the rest.
SHOWN = 5
# The names whose meaning differs between the two commands.
PER_COMMAND = frozenset({"input", "fps"})


def report_of(offered: dict[str, Any] | None) -> dict[str, Any]:
    return dict((offered or {}).get(REPORT) or {})


def command_of(option: dict) -> str:
    key = str(option.get("key") or "")
    return next((one for one, setting in commands.SETTINGS.items() if setting == key), "")


def resolved(offered: dict[str, Any]) -> dict[str, str]:
    """What Automatic records on this device, said in Video Format's own menu."""
    codec = report_of(offered).get("video_codec")
    if not codec:
        return {}
    named = H264 if codec == H264 else "vp9"
    return {"video_codec": t(f"config.capture.video_codec.choice.{named}")}


def command_editor(option: dict, value: Any, save: Callable[[Any], Any], *,
                   writable: bool = True, suggestions: dict[str, Any] | None = None,
                   **_: Any) -> Callable[[], None]:
    """A command line, refused at the field where it cannot run. It always holds what runs:
    VPinFE's own for this device until it is edited, and saved empty while it is that, so an
    untouched field keeps up with VPinFE."""
    command = command_of(option)
    own = str((report_of(suggestions).get("commands") or {}).get(command) or "")
    stored = str(value or "").strip()
    now: dict[str, Any] = {"kept": "" if stored == own else stored}
    state: dict[str, Any] = {}
    held: dict[str, str] = {}

    async def keep(text: str) -> str:
        text = text.strip() or own
        wrong = commands.problems(text, command)
        if wrong:
            return commands.words(wrong[0])
        kept = "" if text == own else text
        if kept != now["kept"]:
            if not await save(kept):
                return t("word.not_saved")
            now["kept"] = kept
        control = state.get("control")
        if control is not None and not control.is_deleted and (control.value or "") != text:
            control.value = text
        held["was"] = text
        status()
        return ""

    @on_page
    async def reset() -> None:
        await keep(own)

    def status() -> None:
        row = state.get("row")
        if row is None or row.is_deleted:
            return
        row.clear()
        if not now["kept"] or not writable:
            return
        with row:
            panel.action(t("manager.recording.command_reset"), reset, icon=verbs.RESET,
                         inline=True, hint=t("manager.recording.command_reset.help"))()

    field = panel.field(now["kept"] or own, keep, placeholder=own, disabled=not writable,
                        refuses=True, held=held, wrap=True,
                        on_control=lambda control: state.__setitem__("control", control))

    def draw() -> None:
        if not own:
            field()
            return
        with ui.column().classes("gap-1 min-w-0 w-full items-stretch"):
            field()
            state["row"] = ui.row().classes("items-center gap-2 no-wrap")
            status()

    return draw


def add_under(entries: list[Any], option: dict) -> None:
    """Under a command's field: the names it can use."""
    command = command_of(option)
    names = commands.OFFERED[command]

    def draw() -> None:
        with ui.column().classes("gap-1 min-w-0"):
            with panel.disclosure(t("manager.commands.names_title", count=len(names))) \
                    .classes("manager-tokens"):
                with ui.column().classes("gap-1 pt-1"):
                    ui.label(t("manager.commands.names_note")) \
                        .classes("manager-help")
                    with ui.element("div").classes("manager-token-list"):
                        for name in names:
                            ui.label(tokens.written(name)).classes("manager-token")
                            ui.label(says(name, command)).classes("manager-help")

    entries.append((panel.ASIDE, draw))


def says(name: str, command: str) -> str:
    """What a name stands for in this command."""
    return t(f"capture.token.{name}.{command}") if name in PER_COMMAND \
        else t(f"capture.token.{name}")


def finding(offered: dict[str, Any], library: Any = None,
            refill: Callable[[], None] | None = None,
            values: dict[str, Any] | None = None) -> Callable[[], None] | None:
    """Why this device records nothing, where it does not; or that it could not say.
    With this install's library, Choose Screens beside a desktop that has not been told
    which screens VPinFE may record. Nothing where the tables are all recorded by the app
    that plays them, which needs none of this."""
    found = report_of(offered)
    if found and not Recorder(found, ((values or {}).get(SECTION) or {}).get(RECORDER)) \
            .shows_screen():
        return None
    if found.get("error"):
        failed = str(found["error"])

        def unread() -> None:
            panel.line(t("manager.recording.could_not_read"), hint=failed)

        return unread
    if not found or found.get("available") or not found.get("reason"):
        return None
    blocked = found["reason"]
    gettable = bool((blocked.get("remedy") or {}).get("get"))
    choosable = blocked.get("key") == adapters.NOT_CHOSEN and library is not None
    said = preflight.words({**blocked, "remedy": None} if choosable else blocked)

    def draw() -> None:
        from manager.settings.settings import TOOLS, address_for

        with ui.element("div").classes("manager-attention w-full mt-2"):
            ui.icon("error_outline").classes("manager-attention-icon")
            with ui.column().classes("gap-0 min-w-0 grow"):
                ui.label(said).classes("manager-attention-line")
                if gettable:
                    panel.link(t("manager.settings.page_tools"), to=address_for(TOOLS))()
            if choosable:
                panel.action(t("manager.recording.choose_screens"),
                             _chooser(library, refill or (lambda: None),
                                      str((blocked.get("params") or {}).get("desktop"))),
                             icon=verbs.CHOOSE,
                             hint=t("manager.recording.choose_screens.help"))()

    return draw


def _chooser(library: Any, refill: Callable[[], None],
             desktop: str) -> Callable[[], Any]:
    """Choose Screens: asked first, since the desktop asks on the device's own screen."""
    @on_page
    async def choose() -> None:
        if not await confirm.ask(t("manager.recording.choose_screens_ask"),
                                 detail=t("manager.recording.choose_screens_detail",
                                          desktop=desktop),
                                 confirm=t("manager.recording.choose_screens"),
                                 icon=verbs.CHOOSE, danger=False):
            return
        try:
            job = await offload.io(library.choose_capture_screens)
        except Exception as exc:  # noqa: BLE001 - the reason belongs on screen
            ui.notify(t("manager.recording.could_not_choose"), caption=why(exc),
                      type="negative")
            return
        from manager.library import record  # record imports this module

        ended = await record.ended_job(library, str(job.get("id") or ""))
        if not ended or ended.get("error"):
            ui.notify(t("manager.recording.could_not_choose"),
                      caption=str(ended.get("error") or ""), type="negative")
        elif ended.get("reason"):
            ui.notify(t("manager.recording.could_not_choose"),
                      caption=preflight.words(ended["reason"]), type="warning")
        else:
            every = ended.get("shared") == ended.get("screens")
            ui.notify(t("manager.recording.chose_screens", desktop=desktop,
                        shared=str(ended.get("shared")), screens=str(ended.get("screens"))),
                      type="positive" if every else "warning")
        refill()

    return choose


async def foot(library: Any, refill: Callable[[], None], *,
               offered: dict[str, Any] | None = None,
               test: bool = True) -> list[tuple[Any, Any]]:
    """Test, under the commands, where Screen Recording is in use; then the recordings
    waiting for a decision."""
    found = report_of(offered)
    rows: list[tuple[Any, Any]] = []
    if found and test:
        rows.append((panel.FULL, _tester(library, found)))
    try:
        waiting = await offload.io(library.capture_proposals)
    except Exception as exc:  # noqa: BLE001 - a settings page says why, never 500s
        logger.warning("Could not read the recordings waiting: %s", why(exc))
        return rows
    if int(waiting.get("count") or 0):
        rows.append(_waiting(library, refill, waiting))
    return rows


def _tester(library: Any, found: dict[str, Any]) -> Callable[[], None]:
    blocked = "" if found.get("available") else preflight.words(found.get("reason") or {})

    def draw() -> None:
        with ui.column().classes("gap-1 w-full min-w-0"):
            with ui.row().classes("items-center gap-2 no-wrap min-w-0"):
                panel.action(t("manager.recording.test"), lambda: tried(), icon=verbs.RUN,
                             enabled=not blocked, hint=blocked)()
                ui.label(t("manager.recording.test_what", seconds=f"{trial.SECONDS:g}")) \
                    .classes("manager-help")
            outcome = ui.column().classes("gap-1 min-w-0")

        @on_page
        async def tried() -> None:
            running = ui.notification(t("manager.recording.testing"), spinner=True,
                                      timeout=None)
            try:
                said = await offload.io(library.test_capture)
            except Exception as exc:  # noqa: BLE001 - said, and nothing was kept
                ui.notify(t("manager.recording.could_not_test"), caption=why(exc),
                          type="negative")
                return
            finally:
                running.dismiss()
            outcome.clear()
            with outcome:
                came_out(said)

    return draw


def came_out(said: dict[str, Any]) -> None:
    """What a test made: a picture and its size, rate and frames, or what failed."""
    if not said.get("ok"):
        with ui.element("div").classes("manager-attention w-full"):
            ui.icon("error_outline").classes("manager-attention-icon")
            panel.line(t(str((said.get("reason") or {}).get("key") or "")),
                       hint=str(said.get("detail") or ""), classes="manager-attention-line")
        return
    width, height = (list(said.get("size") or []) + [0, 0])[:2]
    with ui.row().classes("items-center gap-3 no-wrap min-w-0"):
        if said.get("picture"):
            with ui.element("div").classes("manager-source-thumb"):
                ui.image(str(said["picture"]))
        ui.label(t("manager.recording.test_came_out", width=str(width), height=str(height),
                   fps=f"{float(said.get('fps') or 0):g}",
                   frames=str(int(said.get("frames") or 0)))).classes("manager-help")


def _waiting(library: Any, refill: Callable[[], None],
             waiting: dict[str, Any]) -> tuple[Any, Any]:
    count = int(waiting.get("count") or 0)

    @on_page
    async def discard() -> None:
        if not await confirm.ask(t("manager.recording.discard_ask", count=count),
                                 detail=t("manager.recording.discard_detail"),
                                 confirm=t("manager.recording.discard_all"),
                                 icon=verbs.DISCARD):
            return
        try:
            await offload.io(library.discard_proposals)
        except Exception as exc:  # noqa: BLE001 - the reason belongs on screen
            ui.notify(t("manager.recording.could_not_discard"), caption=why(exc),
                      type="negative")
            return
        refill()

    games = {str(row.get("game_id") or "") for row in waiting.get("proposals") or []}

    async def used() -> None:
        await run.io_bound(library.reread_media, games)

    @on_page
    async def review() -> None:
        from manager.library import record  # record imports this module

        await record.review(library, used)
        refill()

    rows = list(waiting.get("proposals") or [])

    def draw() -> None:
        with ui.column().classes("gap-1 min-w-0"):
            with ui.element("div").classes("manager-fact-edit"):
                ui.label(t("manager.recording.waiting_are", count=count,
                           size=size(int(waiting.get("bytes") or 0)))) \
                    .classes("manager-fact-value truncate min-w-0")
                panel.action(t("manager.record.review"), review, icon=verbs.REVIEW,
                             inline=True, hint=t("manager.record.review.help"))()
                panel.action(t("manager.recording.discard_all"), discard, icon=verbs.DISCARD,
                             inline=True, hint=t("manager.recording.discard_all.help"))()
            kinds = media_label_map()
            for row in rows[:SHOWN]:
                kind = str(row.get("kind") or "")
                name = str(row.get("name") or "")
                ui.label(t("manager.recording.waiting_for", name=name, kind=kinds.get(kind, kind))
                         if name else kinds.get(kind, kind)).classes("manager-help truncate")
            if len(rows) > SHOWN:
                ui.label(t("manager.recording.waiting_more", count=len(rows) - SHOWN)) \
                    .classes("manager-help")

    return (t("manager.recording.waiting"), draw)


class Recorder:
    """Record With and the rows that depend on it. Screen Recording's own rows are drawn
    where tables are recorded from the screen, and only then. A window the device has no
    screen for is dimmed with why; Record With is not drawn where no launcher plays tables
    with an app that records them itself, and is dimmed with what is missing where that
    app is too old.

    `tables` is the count of tables that fall back to Screen Recording where the caller
    knows it, in place of the report's tally by app."""

    def __init__(self, report: dict[str, Any], chosen: Any,
                 redraw: Callable[[], None] | None = None,
                 tables: int | None = None, writable: bool = True) -> None:
        self.drawn = dict((report.get("recorders") or {}).get(capture_settings.DRAWN) or {})
        self.screens = {str(one.get("window")): one for one in report.get("screens") or []}
        self.sound = (report.get("sound") or {}).get("reason")
        self.chosen = str(chosen or capture_settings.SCREEN)
        if self.chosen == capture_settings.DRAWN and not self.offered():
            self.chosen = capture_settings.SCREEN
        self.redraw = redraw
        self.writable = writable
        self.apps = [] if tables is not None else list(self.drawn.get("falls_back") or [])
        self.falling = sum(int(one.get("count") or 0) for one in self.apps) \
            if tables is None else tables
        self.held: dict[str, Any] = {}
        self.lines: dict[str, Any] = {}

    def offered(self) -> bool:
        return bool(self.drawn.get("offered", True))

    def shows_screen(self) -> bool:
        """Whether any table is recorded from the screen."""
        return self.chosen != capture_settings.DRAWN or bool(self.falling)

    def shown(self, option: dict[str, Any]) -> bool:
        key = str(option.get("key"))
        if key == RECORDER:
            return self.offered()
        if option.get("group") == setting_groups.SCREEN_RECORDING or key in SOUND:
            return self.shows_screen()
        return True

    def visible(self, options: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [one for one in options if self.shown(one)]

    def missing(self) -> str:
        reason = self.drawn.get("reason")
        return preflight.words(reason) if reason else ""

    def cannot(self, window: str) -> str:
        """Why Screen Recording has no screen for this window, in words; "" where it has
        one, and wherever the app that plays the table records it."""
        if window in APP_DRAWN and self.chosen != capture_settings.DRAWN:
            return t("manager.recording.view_needs_app")
        row = self.screens.get("playfield" if window in VIEWS else window)
        if self.chosen == capture_settings.DRAWN or not row or row.get("output"):
            return ""
        reasons = [(row.get(kind) or {}).get("reason") for kind in ("picture", "video")]
        return preflight.words(reasons[0]) if reasons[0] and reasons[1] else ""

    def locked(self, key: str) -> bool:
        if key == RECORDER:
            return bool(self.missing()) and self.chosen != capture_settings.DRAWN
        if key in SOUND:
            return self.sound is not None
        return bool(self.cannot(key))

    def says(self, key: str) -> str:
        if key == RECORDER:
            return self.missing()
        if key == "sound":
            return preflight.words(self.sound) if self.sound else ""
        return "" if key in SOUND else self.cannot(key)

    def under_heading(self, group: str) -> list[tuple[Any, Any]]:
        if group != setting_groups.SCREEN_RECORDING or self.chosen != capture_settings.DRAWN \
                or not self.falling:
            return []
        names = ", ".join(t("manager.recording.falls_back_app", name=str(one["name"]),
                            count=int(one["count"])) for one in self.apps)
        said = t("manager.recording.falls_back", count=self.falling, apps=names) \
            if names else t("manager.recording.falls_back_some", count=self.falling)
        return [(panel.ASIDE, lambda: panel.line(said))]

    def saves(self, key: str, save: Callable[[Any], Any]) -> Callable[[Any], Any]:
        if key != RECORDER:
            return save

        async def saved(now: Any) -> bool:
            done = bool(await save(now))
            if done:
                self.chosen = str(now)
                if self.redraw is not None:
                    self.redraw()
            return done

        return saved

    def _owns(self, key: str) -> bool:
        return key == RECORDER or key in WINDOWS or key in VIEWS or key in SOUND

    def draws(self, key: str, control: Callable[[], None]) -> Callable[[], None]:
        if not self._owns(key):
            return control

        def draw() -> None:
            with ui.element("div").classes("manager-fact-edit") as holder:
                control()
            self.held[key] = holder
            self.relock(key)

        return draw

    def under(self, key: str) -> list[tuple[Any, Any]]:
        if not self._owns(key):
            return []

        def draw() -> None:
            self.lines[key] = panel.line(self.says(key))
            self.lines[key].set_visibility(bool(self.says(key)))

        return [(panel.ASIDE, draw)]

    def relock(self, *keys: str) -> None:
        for key in keys or tuple(self.held):
            holder = self.held.get(key)
            if holder is not None:
                for one in holder.descendants(include_self=True):
                    if isinstance(one, DisableableElement):
                        if self.locked(key) or not self.writable:
                            one.disable()
                        else:
                            one.enable()
            line = self.lines.get(key)
            if line is not None and not line.is_deleted:
                line.set_text(self.says(key))
                line.set_visibility(bool(self.says(key)))


def kinds_editor(option: dict, value: Any, save: Callable[[Any], Any], *,
                 writable: bool = True, **_: Any) -> Callable[[], None]:
    """A window's Image and Video, ticked each on its own: the choice it saves is Both,
    Image, Video or None."""
    kept = str(value or option.get("default") or capture_settings.NONE)
    held = {"image": kept in (capture_settings.BOTH, capture_settings.IMAGE),
            "video": kept in (capture_settings.BOTH, capture_settings.VIDEO)}

    def draw() -> None:
        with ui.row().classes("items-center gap-4 no-wrap"):
            for family in ("image", "video"):
                async def ticked(event: Any, family: str = family) -> None:
                    held[family] = bool(event.value)
                    await save(chosen(held))

                ui.checkbox(t(f"manager.recording.{family}"), value=held[family],
                            on_change=ticked).props("dense").set_enabled(writable)

    return draw


def chosen(held: dict[str, bool]) -> str:
    """What the ticks of a window's Image and Video are as a setting."""
    if held.get("image") and held.get("video"):
        return capture_settings.BOTH
    if held.get("image"):
        return capture_settings.IMAGE
    return capture_settings.VIDEO if held.get("video") else capture_settings.NONE
