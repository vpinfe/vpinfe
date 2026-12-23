"""Update on a tile and Update All on the shelf of Home that lists the games with a newer file.

Update takes one game's newer files and never asks. Update All takes the rest as one job with
one Undo, and asks first while the API says a source's files all changed at once.
"""

from __future__ import annotations

import asyncio
import html
import logging
from collections.abc import Awaitable, Callable
from functools import partial
from typing import Any

from nicegui import ui

from common.failures import why
from common.i18n import t
from manager.kit import confirm, media_ownership, offload, panel, verbs
from manager.kit.api import ApiClient, ApiError
from manager.kit.data import Library
from manager.kit.on_page import on_page

logger = logging.getLogger("vpinfe.manager.library.discovery_update")

After = Callable[[], Awaitable[None]]

# Stands where a source's name goes in a sentence, which is drawn with the name in bold.
NAME_MARK = "\x1f"
_POLL_S = 1.0
_POLLS = 3600


def source_names(moves: list[dict[str, Any]]) -> list[str]:
    """The sources that replaced the pictures of a game, in the order they come."""
    seen: dict[str, None] = {}
    for move in moves:
        if move.get("md5"):
            seen.setdefault(media_ownership.source_name(str(move["source"])), None)
    return list(seen)


def listed(names: list[str]) -> str:
    return t("manager.collection_rules.and_last", rest=t(
        "manager.collection_rules.list_join").join(names[:-1]), last=names[-1]) \
        if len(names) > 1 else (names[0] if names else "")


def bold(text: str, name: str) -> str:
    """`text` with `NAME_MARK` replaced by `name` in bold. Both are escaped: the result is
    markup, and neither is."""
    return html.escape(text).replace(NAME_MARK, f"<strong>{html.escape(name)}</strong>")


def named_line(text: str, name: str, classes: str) -> None:
    """A line of a sentence that names a source, with the name in bold."""
    ui.html(bold(text, name), sanitize=False, tag="div").classes(classes)


def unusual_lines(batch: dict[str, dict[str, int]]) -> list[tuple[str, str]]:
    """The warning above a batch where a source's files all changed at once, one for each
    source: its sentence and the name to set in bold."""
    return [(t("manager.discovery.update.unusual", source=NAME_MARK,
               changed=int(counts.get("changed", 0)), of=int(counts.get("of", 0))),
             media_ownership.source_name(str(host)))
            for host, counts in sorted(batch.items())]


def tile_button(library: Library, state: dict[str, Any], game: dict[str, Any],
                after: After) -> None:
    """Update on a tile that opens the game when pressed: the press stops here."""
    names = source_names(game["moves"])
    if not names:
        return
    with ui.element("div").classes("shrink-0").on("click.stop", lambda: None) \
            .on("keydown.enter.stop", lambda: None):
        panel.icon_action(t("manager.discovery.update.button"),
                          lambda: update_one(library, state, game, names, after),
                          icon=verbs.UPDATE,
                          hint=t("manager.discovery.update.button_from",
                                 source=listed(names)))()


# One take at a time on a page; the flag lives in the page's state, so a page that is closed
# mid-take leaves nothing behind.
_BUSY = "taking_media"


@on_page
async def update_one(library: Library, state: dict[str, Any], game: dict[str, Any],
                     names: list[str], after: After) -> None:
    if state.get(_BUSY):
        return
    state[_BUSY] = True
    try:
        result = await _finished(state, lambda: library.update_media(str(game["game_id"])))
    except Exception as exc:  # noqa: BLE001 - the reason belongs on screen
        ui.notify(t("manager.discovery.update.failed"), caption=why(exc), type="negative")
        return
    finally:
        state[_BUSY] = False
    if int(result.get("updated") or 0):
        ui.notify(t("manager.discovery.update.took_one", game=game["game"],
                    source=listed(names)), type="positive")
    else:
        ui.notify(t("manager.discovery.update.left_one", game=game["game"]))
    await after()


@on_page
async def update_all(library: Library, state: dict[str, Any], count: int,
                     after: After) -> None:
    if state.get(_BUSY):
        return
    state[_BUSY] = True
    try:
        result = await _take_all(library, state, count)
    except Exception as exc:  # noqa: BLE001 - the reason belongs on screen
        ui.notify(t("manager.discovery.update.failed"), caption=why(exc), type="negative")
        return
    finally:
        state[_BUSY] = False
    if result is None:
        return
    taken = int(result.get("updated") or 0)
    ui.notify(t("manager.discovery.update.took_all", count=taken) if taken
              else t("manager.discovery.update.took_none"), type="positive" if taken else "info")
    await after()


async def _take_all(library: Library, state: dict[str, Any],
                    count: int) -> dict[str, Any] | None:
    """The result of Update All, asking first where the API says a source's files all changed
    at once. None where the person said no."""
    try:
        return await _finished(state, partial(library.update_media, None, False))
    except ApiError as exc:
        batch = exc.details.get("unusual")
        if not isinstance(batch, dict) or not batch:
            raise
        names = [media_ownership.source_name(str(host)) for host in sorted(batch)]
        if not await confirm.ask(
                t("manager.discovery.update.confirm_title",
                  count=int(exc.details.get("count") or count)),
                detail=t("manager.discovery.update.confirm_detail", source=listed(names)),
                confirm=t("manager.discovery.update.confirm_yes"), icon=verbs.UPDATE,
                danger=False):
            return None
    return await _finished(state, partial(library.update_media, None, True))


async def _finished(state: dict[str, Any], start: Callable[[], dict]) -> dict[str, Any]:
    """Start the job and wait for its end: what it answered. Raises where it did not start,
    failed or could not be read."""
    job = await offload.io(start)
    watch = state.get("watch_jobs")
    if callable(watch):
        watch()
    client = ApiClient()
    for _ in range(_POLLS):
        await asyncio.sleep(_POLL_S)
        found = await offload.io(client.job, str(job.get("id") or ""))
        if found.get("state") == "running":
            continue
        if found.get("state") == "failed":
            raise RuntimeError(str(found.get("error") or ""))
        return dict(found.get("result") or {})
    raise TimeoutError(str(job.get("id") or ""))


def all_button(library: Library, state: dict[str, Any], count: int, after: After) -> None:
    """Update All, in the shelf's heading, with the number of files it takes."""
    panel.action(t("manager.discovery.update.all", count=count),
                 lambda: update_all(library, state, count, after), icon=verbs.UPDATE,
                 hint=t("manager.discovery.update.all_hint"))()
