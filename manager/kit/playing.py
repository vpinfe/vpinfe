"""What is playing now, as every page of the Manager shows it.

One watch per page asks the play host on a timer and keeps the answer in the page's state.
Whatever draws a Play, a row or the foot of the side menu reads it from there and is told
when it moves, so none of them asks the host itself.
"""

from __future__ import annotations

import inspect
import logging
from collections.abc import Callable
from typing import Any

from nicegui import run, ui

from common.failures import why
from common.host.launch_state import SOURCE_CAPTURE
from common.i18n import t
from manager.kit import grid, offload
from manager.kit.api import ApiClient
from manager.kit.data import Library
from manager.kit.on_page import on_page

logger = logging.getLogger("vpinfe.manager.kit.playing")

POLL_S = 3.0
KEY = "playing"
# The row field the grids draw after a name: the word, or absent.
FIELD = grid.PLAYING_FIELD


def now(state: dict[str, Any]) -> dict[str, str]:
    """`game_id`, `table_id` and `name` of what is playing, or an empty dict."""
    return state.get(KEY) or {}


def is_played(play: dict[str, Any]) -> bool:
    """A table is up and someone is playing it: one being recorded is not."""
    return bool(play.get("launching")) and play.get("source") != SOURCE_CAPTURE


def reading(play: dict[str, Any], games: list[dict[str, Any]]) -> dict[str, str]:
    """The play host's answer as `now` holds it. The name is the library's, and the
    host's own where the library does not hold the game."""
    if not is_played(play):
        return {}
    game_id = str(play.get("game_id") or "")
    name = next((str(one.get("name") or "") for one in games if str(one.get("id")) == game_id),
                "") or str(play.get("game_name") or "")
    return {"game_id": game_id, "table_id": str(play.get("table_id") or ""), "name": name}


def stamp(rows: list[dict[str, Any]], state: dict[str, Any], *,
          of_table: bool = False) -> list[dict[str, Any]]:
    """Copies of `rows`, the one playing carrying the word for it. `of_table` matches a
    table's own id, so a game's other tables carry nothing."""
    up = now(state)
    if not up:
        return rows
    wanted = up.get("table_id") if of_table else up.get("game_id")
    word = t("manager.games.playing")
    return [{**row, FIELD: word} if wanted and str(row.get("id")) == wanted else row
            for row in rows]


def busy_hint(state: dict[str, Any]) -> str:
    """Why Play is off while something else is up, naming it."""
    return t("manager.games.play_busy", name=now(state).get("name") or "")


@on_page
async def quit_table(library: Library) -> bool:
    """End what is playing, said on screen where it cannot. True where it ended."""
    try:
        await run.io_bound(ApiClient().stop_play)
    except Exception as exc:  # noqa: BLE001 - the reason belongs on screen
        ui.notify(t("manager.remote.quit_failed"), caption=why(exc), type="negative")
        return False
    library.forget_front()
    return True


class Watch:
    """One per Manager page."""

    def __init__(self, library: Library, state: dict[str, Any]) -> None:
        self.library = library
        self.state = state
        state[KEY] = {}
        state["refresh_playing"] = self.refresh
        self._listeners: list[Callable[[dict[str, str], dict[str, str]], Any]] = []

    def listen(self, listener: Callable[[dict[str, str], dict[str, str]], Any]) -> None:
        """`listener(before, after)` is called each time the answer moves."""
        self._listeners.append(listener)

    @on_page
    async def refresh(self) -> None:
        try:
            play = await offload.io(self.library.play_state)
        except Exception:  # noqa: BLE001 - no answer leaves what the page shows
            logger.debug("Could not read what is playing", exc_info=True)
            return
        after = reading(play, self.library.games)
        before = now(self.state)
        if after == before:
            return
        self.state[KEY] = after
        for listener in self._listeners:
            try:
                done = listener(before, after)
                if inspect.isawaitable(done):
                    await done
            except Exception:  # noqa: BLE001 - one page part failing leaves the rest drawn
                logger.debug("A listener for what is playing failed", exc_info=True)
