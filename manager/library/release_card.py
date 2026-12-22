"""A match to VPS, drawn as one card: `release` for a table, `game` for a game's entry."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from nicegui import ui

from common import icons
from common.i18n import t
from common.online import vps_formats
from manager.kit import candidates, deeplink, game_tables, panel, when
from manager.library import vps_match

# Stands for the base's name in "Mod of {told}", so the name alone can be the link.
_TOLD = "\x00"
_COUNT_TAIL = re.compile(r" (\+\S+)$")


def _title(version: str, authors: list[str]) -> str:
    """The release's name; the last author stays with its "+N" so the count never
    wraps onto a line alone."""
    said = game_tables.version_by(version, authors, named=3)
    return _COUNT_TAIL.sub("\u00a0\\1", said) if said else t("manager.workbench.no_version")


def card(*, image: str, glyph: str, title: str, facts: list[str], url: str = "",
         url_hint: str = "", note: str = "",
         below: Callable[[], None] | None = None) -> None:
    """The card itself. `facts` are the gray line's parts, set apart by dots wide and one
    to a line narrow. `below` draws under the note, set off by a rule."""
    with ui.element("div").classes("manager-release"):
        with ui.element("div").classes("manager-release-head"):
            candidates.thumb(image, glyph, missing=vps_match.NO_PICTURE)
            with ui.element("div").classes("manager-release-body"):
                with ui.element("div").classes("manager-release-title-row"):
                    ui.label(title).classes("manager-release-title")
                    if url:
                        panel.out(to=url, hint=url_hint)()
                if facts:
                    with ui.element("div").classes("manager-release-facts"):
                        for number, fact in enumerate(facts):
                            if number:
                                ui.label(" \u00b7 ").classes("manager-release-sep")
                            ui.label(fact)
        if note:
            ui.label(note).classes("manager-release-note")
        if below is not None:
            below()


def release(found: dict[str, Any]) -> None:
    """A VPS release: its version and makers, its type and when it was updated, VPS's
    note, and what it is a mod of."""
    mod = found.get("mod_of") or None
    facts = [vps_formats.name(str(found.get("format") or ""))]
    if mod is not None and not mod.get("vps_file_id"):
        facts.append(t("manager.games.mod"))
    if found.get("updated_at"):
        facts.append(t("manager.release_match.updated", when=when.ago(found["updated_at"])))
    card(image=str(found.get("img_url") or ""), glyph=icons.TABLES,
         title=_title(str(found.get("version") or ""), list(found.get("authors") or [])),
         facts=[fact for fact in facts if fact], url=str(found.get("url") or ""),
         url_hint=t("manager.workbench.open_release"),
         note=str(found.get("comment") or "").strip(),
         below=_base(mod) if mod is not None and mod.get("vps_file_id") else None)


def game(found: dict[str, Any]) -> None:
    """A VPS entry: the game, who made it and when."""
    made = game_tables.made(found)
    card(image=str(found.get("img_url") or ""), glyph=icons.GAMES,
         title=str(found.get("name") or ""), facts=[made] if made else [],
         url=str(found.get("url") or ""), url_hint=t("manager.vps_match.open_in_vps"))


def _base(mod: dict[str, Any]) -> Callable[[], None]:
    """What a mod is a mod of. The name opens that table where the library holds it;
    where it does not, the line says so and the way out goes to where it is published."""
    said = t("manager.game_tables.mod_of", told=_TOLD)
    before, _, after = said.partition(_TOLD)
    told = game_tables.mod_of_said(mod)
    here = str(mod.get("table_id") or "")
    if mod.get("release_url"):
        url, hint = str(mod["release_url"]), t("manager.workbench.open_release")
    else:
        url, hint = str(mod.get("url") or ""), t("manager.vps_match.open_in_vps")

    def draw() -> None:
        with ui.element("div").classes("manager-release-base"):
            with ui.element("div").classes("manager-release-base-text"):
                with ui.element("div"):
                    if before:
                        ui.label(before).classes("inline")
                    if here:
                        panel.link(told, to="/manager?" + deeplink.query(
                            {"view": "tables", "game": str(mod.get("game_id") or ""),
                             "table": here}))()
                    else:
                        ui.label(told).classes("inline")
                    if after:
                        ui.label(after).classes("inline")
                if not here:
                    ui.label(t("manager.community.not_held")).classes("manager-release-quiet")
            if not here and url:
                panel.out(to=url, hint=hint)()

    return draw
