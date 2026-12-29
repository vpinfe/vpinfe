"""The row of pictures at the top of a game: what it looks like, at a glance."""

from __future__ import annotations

import logging
from collections.abc import Callable
from functools import partial
from typing import Any

from nicegui import background_tasks, ui

from common.config.paths import get_ini_config
from common.config.playfield_shape import AUTO, playfield_view_of
from common.host import display_service
from common.i18n import t
from common.media.media_specs import PLAYFIELD_VIEWS, media_label_map
from manager.kit import art, offload, panel, verbs
from manager.library import mediamap, mediasource, uploads
from manager.overview import needs
from manager.settings import displays
from manager.workbench import core

logger = logging.getLogger("vpinfe.manager.workbench.game_media_row")

# A picture is this tall at most, in its own shape, so a wheel and a backglass share a line.
CARD_ART_HEIGHT = 64


def kinds_in_row(variant: str, held: dict[str, Any], kept: set[str] | None,
                 screens: dict[str, bool]) -> list[str]:
    """The kinds the row shows, in order: the wheel, the playfield the frontend plays, then
    the backglass and score view where this library has a screen for them.

    `screens` says whether a screen is set for each of `backglass` and `scoreview`. With none
    set, both show: nothing has said which the cabinet has. A kind the library switched off
    is left out.
    """
    pairs = [pair for pair in PLAYFIELD_VIEWS.get(variant, PLAYFIELD_VIEWS["table"])
             if kept is None or pair[0] in kept] or [PLAYFIELD_VIEWS["table"][0]]
    playfield = next((image for image, _video in pairs if (held.get(image) or {}).get("present")),
                     pairs[0][0])
    anywhere = any(screens.values())
    wanted = ["wheel", playfield]
    wanted += [kind for kind in ("backglass", "scoreview") if screens.get(kind) or not anywhere]
    return [kind for kind in wanted if kept is None or kind in kept]


def _screens(values: dict[str, Any]) -> dict[str, bool]:
    return {part: displays.number_of((values.get(f"windows.{part}") or {}).get("screen_id"))
            is not None for part in ("backglass", "scoreview")}


def draw(context: dict[str, Any]) -> None:
    """The row, into the current container, filled once the media is read and drawn again
    whenever this game's media changes."""
    box = ui.element("div").classes("manager-mediacards-box")

    async def fill() -> None:
        if box.is_deleted:
            return
        library, game_id = context["library"], context["game_id"]
        entries = await offload.io(library.media_for, game_id, None)
        try:
            values = await offload.io(library.config_values)
        except Exception:  # noqa: BLE001 - the row shows every screen it can
            logger.debug("Could not read the screens for the media row", exc_info=True)
            values = {}
        variant = str((values.get("media") or {}).get("playfield_variant") or "table")
        if variant == AUTO:
            variant = await offload.io(_view_here)
        kept = set(library.kept_kinds()["media"]) or None
        kinds = kinds_in_row(variant, entries, kept, _screens(values))

        async def again() -> None:
            library.forget_media(game_id)
            for redraw in context["redraws"]:
                await redraw()

        if box.is_deleted:
            return
        box.clear()
        with box, ui.element("div").classes("manager-mediacards"):
            for kind in kinds:
                _card(context, kind, entries.get(kind) or {}, again)

    context["redraws"].append(fill)
    background_tasks.create(fill(), name="game-media-row")


def _view_here() -> str:
    """What Auto plays on this device: its playfield screen decides, as it does for the
    frontend. Blocking."""
    return playfield_view_of(get_ini_config(), display_service.get_display_monitors())


def _open(context: dict[str, Any], kind: str) -> None:
    """Media, with this kind's card opened on the page: what pressing its tile there does."""
    context["slot"]["kind"] = kind
    context["slot"].pop("file", None)
    core._choose(context, "media")


def _card(context: dict[str, Any], kind: str, entry: dict[str, Any], again: Any) -> None:
    label = media_label_map().get(kind, kind)
    ratio = mediamap.TILE_AR.get(kind, 1.6)
    present = bool(entry.get("present"))
    card = ui.element("div").classes(
        "manager-mediatile manager-mediacard"
        + ("" if present else " manager-mediacard--empty")
    )
    uploads.declare(card, game=context["game_id"], table="", slot=kind)
    card._props["data-media-kind"] = kind
    with card:
        with ui.element("div").classes("manager-mediacard-well"), \
                ui.element("div").classes("manager-mediatile-art").style(
                    f"aspect-ratio:{ratio}; width:min(100%, {round(CARD_ART_HEIGHT * ratio)}px)"):
            if present:
                src = art.media(context["game_id"], kind, "", version=entry.get("version"),
                                size=art.CELL)
                ui.html(f'<img src="{src}" loading="lazy" draggable="false">') \
                    .classes("manager-mediatile-media")
                mediamap.enlarge_button(context["game_id"], "", kind, entry, label)
            else:
                ui.icon("add", size="20px").classes("manager-mediacard-add")
        ui.label(label).classes("manager-mediatile-cap")
    if present:
        card.classes("cursor-pointer").on("click", partial(_open, context, kind))
        card.tooltip(t("manager.mediamap.card_file", kind=label, file=entry.get("file") or ""))
    else:
        card.classes("cursor-pointer").on("click", lambda: mediasource.open_sources(
            context, kind, label, again, ""))
        card.tooltip(t("manager.mediamap.no_kind", kind=label))


def other_media(context: dict[str, Any], kept: set[str] | None,
                draw_again: Callable[[], Any]) -> None:
    """Under the tiles: add a kind the library does not show yet, and the way to the switches.

    The kind is turned on by saving a file for it, so a cancelled dialog leaves it off.
    """
    labels = media_label_map()
    off = sorted((kind for kind in mediamap.ORDER if kept is not None and kind not in kept),
                 key=lambda kind: labels.get(kind, kind))

    def add(kind: str) -> None:
        mediasource.open_sources(context, kind, labels.get(kind, kind), draw_again, "")

    with ui.row().classes("items-center gap-2 w-full manager-mediakinds"):
        if off:
            with panel.menu_action(t("manager.media_kinds.add_other"), icon=verbs.ADD_ART), \
                    ui.element("div").classes("manager-mediakinds-menu"):
                for kind in off:
                    ui.item(labels.get(kind, kind),
                            on_click=partial(add, kind)).props("dense clickable")
        panel.action(t("manager.media_kinds.choose"),
                     lambda: context["state"]["open_on"](needs.Opens(
                         "settings", keys={"settings_page": "library.media"})),
                     icon=verbs.GO, hint=t("manager.media_kinds.choose.help"))()
