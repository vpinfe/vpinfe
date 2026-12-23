"""Setup's Media step: the key that turns VPXMedia on, taken before the Tables step.

The key is written through the extension's own settings, so VPXMedia checks it on the way
in; a refusal comes back as the reason, drawn under the key with the step still open.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from nicegui import ui

from common.failures import why
from common.i18n import t
from manager.kit import offload, panel
from manager.kit.api import ApiClient

logger = logging.getLogger("vpinfe.manager.setup.setup_media")

KEY = "media"
SKIP = "media_skip"
EXTENSION = "vpxmedia"
FIELD = "api_key"
ROUTE = f"/ext/{EXTENSION}/settings"
WAITING = ("needs_setup", "needs_key")


class RefusedError(Exception):
    """VPXMedia would not take the key, with its own words for why."""


@dataclass
class Media:
    """What the step knows about VPXMedia, read when Setup opens."""
    # VPXMedia is running on this install; where it is not the step is not asked.
    here: bool = False
    # A key is already held, so Next needs nothing typed.
    held: bool = False
    # Where the key is got.
    url: str = ""
    # What VPXMedia said about the key last, drawn under it once.
    refusal: str = ""


def _read() -> Media:
    for one in ApiClient().media_sources():
        if one.get("id") == EXTENSION and one.get("enabled", True):
            return Media(here=True, held=one.get("status") not in WAITING,
                         url=str(one.get("url") or ""))
    return Media()


async def gather() -> Media:
    try:
        return await offload.io(_read)
    except Exception:
        logger.warning("Could not read the media sources", exc_info=True)
        return Media()


def _typed(values: dict[str, Any]) -> str:
    return str(values.get(FIELD) or "").strip()


async def ask(media: Media) -> dict[str, Any]:
    refusal, media.refusal = media.refusal, ""

    def draw(_values: dict[str, Any]) -> None:
        with ui.column().classes("gap-1"):
            if media.url:
                panel.link_out(t("manager.setup.media.get_key"), to=media.url)()
            ui.label(t("manager.setup.media.get_key_help")).classes("manager-help")

    step: dict[str, Any] = {
        "title": t("manager.setup.media.title"),
        "help": t("manager.setup.media.lead"),
        "fields": [{"key": FIELD, "type": "secret", "label": t("manager.setup.media.key"),
                    "set": media.held}],
        "gate": lambda values: media.held or bool(_typed(values)),
        "acts": [{"key": SKIP, "label": t("word.skip")}],
        "draw": draw,
    }
    if refusal:
        step["errors"] = {FIELD: refusal}
    return step


async def answer(media: Media, values: dict[str, Any]) -> None:
    """Writes the key typed, if one was. Raises `RefusedError` with VPXMedia's reason when it is
    not taken, and holds nothing then."""
    key = _typed(values)
    if not key:
        return
    try:
        await offload.io(ApiClient().ext_put, ROUTE, {"values": {FIELD: key}})
    except Exception as exc:
        media.refusal = why(exc)
        raise RefusedError(media.refusal) from exc
    media.held = True
