"""Score view files that older builds named `(DMD)`.

They still play, as Score View. Nothing renames them unless asked: this finds them, and
renames them to `(ScoreView)` when a person says to, keeping a copy of each first.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from common.failures import why
from common.games import file_move, game_identity, game_repository
from common.media.media_specs import supported_named

logger = logging.getLogger("vpinfe.common.games.score_view_names")

KINDS = ("scoreview", "scoreview_video")
OLD = "(DMD)"
NEW = "(ScoreView)"
# Room left beside a pass's own entries for moves of other files that can still be undone.
KEPT_AFTER = 32

# What each game folder held the last time it was listed, by the time its folders last
# changed, so an unchanged library costs two stats a game and no listing.
_seen: dict[str, tuple[tuple[int, int], list[tuple[Path, Path]]]] = {}


def _stamp(game_dir: Path) -> tuple[int, int]:
    def changed(folder: Path) -> int:
        try:
            return folder.stat().st_mtime_ns
        except OSError:
            return 0
    return changed(game_dir), changed(game_dir / "medias")


def renames_in(game_dir: Path, *, fresh: bool = False) -> list[tuple[Path, Path]]:
    """Each older-named score view file of a game folder, with the name it would take.
    A file whose new name is already taken is left out: nothing is replaced. `fresh` lists
    the folders again where the answer held for them would do."""
    stamp = _stamp(game_dir)
    if not fresh and (held := _seen.get(str(game_dir))) and held[0] == stamp:
        return list(held[1])
    found = []
    for folder in (game_dir / "medias", game_dir):
        try:
            files = sorted((entry for entry in folder.iterdir() if entry.is_file()),
                           key=lambda entry: entry.name.lower())
        except OSError:
            continue
        names = {entry.name.lower() for entry in files}
        for entry in files:
            if not entry.name.lower().startswith(f"{OLD.lower()} "):
                continue
            named = supported_named(entry.name)
            target = NEW + entry.name[len(OLD):]
            if named is None or named.kind not in KINDS or target.lower() in names:
                continue
            found.append((entry, folder / target))
    _seen[str(game_dir)] = (stamp, found)
    return list(found)


def older_games(*, fresh: bool = False) -> list[tuple[Any, list[tuple[Path, Path]]]]:
    """The games holding an older-named score view file, each with its renames."""
    found = []
    for game in game_repository.all_games():
        if not game.full_path_game:
            continue
        if pairs := renames_in(Path(str(game.full_path_game)), fresh=fresh):
            found.append((game, pairs))
    return found


def older_game_names() -> list[str]:
    return sorted((str(game.game_dir_name) for game, _pairs in older_games()), key=str.lower)


def rename_all(*, job: Any = None) -> dict[str, Any]:
    """Rename every older-named score view file. A game that cannot be renamed is named
    in `failures` with why, and the rest go on. `undo` has what `undo` takes."""
    games = older_games(fresh=True)
    renamed = files = 0
    undo: list[dict[str, str]] = []
    failures: list[list[str]] = []
    for number, (game, pairs) in enumerate(games, start=1):
        game_id = game_identity.game_id(game)
        try:
            token = file_move.rename_in_game(game_id, pairs, keep=len(games) + KEPT_AFTER)
        except Exception as exc:  # noqa: BLE001 - said by name, the others go on
            logger.warning("Could not rename score view files of %s", game.game_dir_name,
                           exc_info=True)
            failures.append([str(game.game_dir_name), why(exc)])
        else:
            undo.append({"game": game_id, "token": token})
            renamed += 1
            files += len(pairs)
        if job is not None:
            job.progress(number, len(games), str(game.game_dir_name))
    return {"renamed": renamed, "files": files, "failed": len(failures),
            "failures": failures, "undo": undo}


def undo(entries: list[dict[str, str]]) -> dict[str, Any]:
    """Put back what `rename_all` renamed. Each game goes back on its own."""
    put_back = 0
    failures: list[list[str]] = []
    for entry in entries:
        try:
            file_move.undo(str(entry["game"]), str(entry["token"]))
        except Exception as exc:  # noqa: BLE001 - said, and the rest go back
            failures.append([game_repository.called(str(entry.get("game") or "")), why(exc)])
            continue
        put_back += 1
    return {"undone": put_back, "failed": len(failures), "failures": failures}
