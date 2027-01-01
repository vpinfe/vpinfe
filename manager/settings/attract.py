"""The Attract Mode group on Frontend Behaviors.

Start After is one picker over two settings: Never is `attract_enabled` off, and any time is
it on with the seconds. The four rows under it cannot act while it reads Never, so they are
disabled where they stand rather than the page being drawn again - a redraw puts a long page
back at its top. Play Game Sound cannot act while game sound cannot be heard. Stop After acts
with attract off too, because a playing video holds the screens awake whether attract moves
the wheel or not.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from nicegui import ui
from nicegui.elements.mixins.disableable_element import DisableableElement

from common.config import audio_levels, setting_groups
from common.i18n import t
from common.online import theme_service
from common.values import is_truthy
from manager.kit import panel

SECTION = "behavior"
ENABLED = "attract_enabled"
IDLE = "attract_idle"
STOP = "attract_stop"
SOUND = "attract_audio"
UNDER_START_AFTER = ("attract_step_time", "attract_order", "attract_on_return", SOUND)

NEVER = "0"
NAMED_SECONDS = (30, 60, 120, 300, 600)
NAMED_STOP_SECONDS = (300, 900, 1800, 3600, 7200, 14400)

Write = Callable[[dict[str, dict[str, Any]]], Awaitable[bool]]


class Attract:
    """What the Attract Mode group needs beyond the schema's own rows."""

    def __init__(self, write: Write, values: dict, options: list[dict], *,
                 writable: bool, theme: str = "", left_to_theme: str = "") -> None:
        by_key = {one["key"]: one for one in options}
        now = dict(values.get(SECTION) or {})
        self.write = write
        self.writable = writable
        self.theme = theme
        self.left_to_theme = left_to_theme
        self.idle_option = by_key.get(IDLE) or {}
        self.stop_option = by_key.get(STOP) or {}
        self.stop = now.get(STOP, self.stop_option.get("default", 1800))
        self.on = is_truthy(now.get(ENABLED, (by_key.get(ENABLED) or {}).get("default", True)))
        self.idle = now.get(IDLE, self.idle_option.get("default", 60))
        self.off = audio_levels.off_because(values.get(audio_levels.SECTION) or {},
                                            audio_levels.MEDIA)
        self.held: dict[str, Any] = {}
        self.default: Any = None
        self.stop_default: Any = None

    # What the page hands to `section_rows`.

    def stands_in(self) -> dict[str, list[tuple[Any, Any]]]:
        """Start After where the switch would be, and nothing where the time was."""
        return {f"{SECTION}.{ENABLED}": [
            (self.idle_option.get("label") or "", self.start_after()), self.default_line()],
            f"{SECTION}.{IDLE}": [],
            f"{SECTION}.{STOP}": [
                (self.stop_option.get("label") or "", self.stop_after()),
                self.default_line(stop=True)]}

    def under_heading(self, group: str) -> list[tuple[Any, Any]]:
        """The group's note and, where core's attract does not run under the current theme,
        the line saying so."""
        if group != setting_groups.ATTRACT:
            return []
        rows: list[tuple[Any, Any]] = []
        if said := self.idle_option.get("group_note"):
            rows.append(panel.lede(said))
        if line := self.theme_line():
            rows.append(line)
        return rows

    def saves(self, key: str, save: Callable[[Any], Any]) -> Callable[[Any], Any]:
        return save

    def draws(self, key: str, control: Callable[[], None]) -> Callable[[], None]:
        """A row that can be switched off by another one, drawn so that it can be."""
        if key not in UNDER_START_AFTER:
            return control

        def draw() -> None:
            with ui.element("div").classes("manager-fact-edit") as holder:
                control()
            self.held[key] = holder
            self.relock(key)

        return draw

    def under(self, key: str) -> list[tuple[Any, Any]]:
        """The line under Play Game Sound that says why it is off."""
        if key != SOUND or not self.off:
            return []
        from manager.settings.settings import address_for

        return [(panel.ASIDE, panel.link(self.off, to=address_for(audio_levels.SECTION),
                                         classes="manager-help"))]

    # Behavior.

    def locked(self, key: str) -> bool:
        return not self.writable or not self.on or (key == SOUND and bool(self.off))

    def relock(self, *keys: str) -> None:
        for key in keys or tuple(self.held):
            holder = self.held.get(key)
            if holder is None:
                continue
            for one in holder.descendants(include_self=True):
                if isinstance(one, DisableableElement):
                    (one.disable if self.locked(key) else one.enable)()

    def start_after(self) -> Callable[[], None]:
        named = self.named()

        async def picked(chosen: Any) -> bool:
            changes: dict[str, Any]
            if str(chosen) == NEVER:
                changes = {ENABLED: False}
            else:
                changes = {ENABLED: True, IDLE: int(chosen)}
            done = await self.write({SECTION: changes})
            if done:
                self.on = bool(changes[ENABLED])
                if IDLE in changes:
                    self.idle = changes[IDLE]
                self.relock()
                self.refresh_default()
            return done

        return panel.named_number(
            self.idle if self.on else NEVER, named, picked, disabled=not self.writable,
            low=self.idle_option.get("min"), high=self.idle_option.get("max"),
            unit=t("word.seconds"))

    def stop_after(self) -> Callable[[], None]:
        async def picked(chosen: Any) -> bool:
            done = await self.write({SECTION: {STOP: int(chosen)}})
            if done:
                self.stop = int(chosen)
                self.refresh_default()
            return done

        return panel.named_number(
            self.stop, self.named(stop=True), picked, disabled=not self.writable,
            low=self.stop_option.get("min"), high=self.stop_option.get("max"),
            unit=t("word.minutes"), per=60)

    def named(self, *, stop: bool = False) -> dict[str, str]:
        """The times that have a name, by their seconds, with Never first."""
        key, seconds = (STOP, NAMED_STOP_SECONDS) if stop else (IDLE, NAMED_SECONDS)
        return {NEVER: t("word.never"),
                **{str(one): t(f"config.behavior.{key}.named.{one}") for one in seconds}}

    def default_said(self, *, stop: bool = False) -> str:
        """The default in the picker's own words: Default, or Default: 1 Minute."""
        option, now = (self.stop_option, self.stop) if stop else (self.idle_option, self.idle)
        standard = option.get("default", 1800 if stop else 60)
        if (stop or self.on) and str(now) == str(standard):
            return t("manager.settings.vpinfe_default")
        words = self.named(stop=stop).get(str(standard)) \
            or t("manager.settings.seconds", value=str(standard))
        return t("manager.settings.vpinfe_default_is", value=words)

    def default_line(self, *, stop: bool = False) -> tuple[Any, Callable[[], None]]:
        def draw() -> None:
            line = panel.line(self.default_said(stop=stop))
            if stop:
                self.stop_default = line
            else:
                self.default = line

        return (panel.ASIDE, draw)

    def refresh_default(self) -> None:
        if self.default is not None:
            self.default.set_text(self.default_said())
        if self.stop_default is not None:
            self.stop_default.set_text(self.default_said(stop=True))

    def theme_line(self) -> tuple[Any, Callable[[], None]] | None:
        """The warn-tone line, by why the current theme does not take core's attract."""
        why = {theme_service.ATTRACT_TWO_X: "config.group.attract.theme_2x",
               theme_service.ATTRACT_OWN: "config.group.attract.theme_own"}.get(
                   self.left_to_theme)
        if why is None:
            return None
        text = t(why, theme=self.theme)

        def draw() -> None:
            with ui.element("div").classes("manager-attention w-full"):
                ui.icon("error_outline").classes("manager-attention-icon")
                ui.label(text).classes("manager-attention-line")

        return (panel.LEDE, draw)


def left_to_theme(listing: dict) -> tuple[str, str]:
    """The current theme's name and why core's attract does not run under it, from the
    themes listing; both blank when nothing is active or it does take core's attract."""
    active: dict = next((one for one in listing.get("themes") or () if one.get("active")), {})
    return str(active.get("name") or ""), str(active.get("attract_left_to_theme") or "")

