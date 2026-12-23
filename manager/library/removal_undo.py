"""Say a removal was made, with Undo while the copy in Backups is still there."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from nicegui import ui

from common.i18n import t
from manager.kit import offload, undo

After = Callable[[list[str]], Awaitable[Any]]


def said(library: Any, results: list[tuple[str, dict[str, Any]]], count: int,
         after: After) -> None:
    """Say `count` files went. Each of `results` is a game's id and what the removal
    answered; Undo puts them all back, last removed first."""
    taken = [(game_id, str(one["undo"])) for game_id, one in results if one.get("undo")]
    said_count = t("manager.workbench.removed_files", count=count)
    if not taken:
        ui.notify(said_count, type="positive")
        return

    async def put_back() -> None:
        for game_id, token in reversed(taken):
            await offload.io(library.undo_file_move, game_id, token)
        await after(list(dict.fromkeys(game_id for game_id, _token in taken)))

    everything = len(taken) == len(results)
    undo.offer(said_count, put_back, caption=t("manager.removed.kept") if everything else "")
