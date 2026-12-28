"""Writing a file so a reader never sees half of one."""

from __future__ import annotations

import contextlib
import os
import secrets
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import IO

# Underscores, not the BACKUP_MARKER hyphen: must not read as a restore point.
STAGED_PREFIX = ".vpinfe_write_"
STAGED_SUFFIX = ".tmp"

# Only Windows waits: a held file lets go there, while elsewhere a refusal stays.
RETRY_REFUSED_REPLACE = sys.platform == "win32"
REPLACE_RETRY_FOR = 2.0
REPLACE_RETRY_EVERY = 0.2


def _named(exc: OSError) -> str:
    if isinstance(exc.filename, (str, bytes, os.PathLike)):
        return os.path.abspath(os.fsdecode(exc.filename))
    return ""


@contextlib.contextmanager
def naming_folder(path: str | Path) -> Iterator[None]:
    """An OSError raised inside that names a file in `path`'s folder, other than `path`
    itself, names the folder instead.

    Wrap only what touches a file made beside `path`: a failure on another real file in
    the folder, one being unlinked say, would lose that file's name.
    """
    target = os.path.abspath(path)
    folder = os.path.dirname(target)
    try:
        yield
    except OSError as exc:
        named = _named(exc)
        if named and named != target and os.path.dirname(named) == folder:
            exc.filename = folder
        raise


def _may_clear(target: Path) -> bool:
    """Whether waiting can help: a folder or a read-only target stays refused."""
    return not target.is_dir() and os.access(target, os.W_OK)


def _replace(staged: Path, target: Path) -> None:
    """Move `staged` over `target`, waiting out a refusal where one can clear by itself.
    A refusal names `target`, not the staged file or the folder."""
    give_up = time.monotonic() + REPLACE_RETRY_FOR
    while True:
        try:
            os.replace(staged, target)
            return
        except PermissionError as exc:
            if not (RETRY_REFUSED_REPLACE and _may_clear(target)) \
                    or time.monotonic() >= give_up:
                exc.filename = str(target)
                exc.filename2 = None
                raise
            time.sleep(REPLACE_RETRY_EVERY)


@contextlib.contextmanager
def staged_for(path: str | Path, *, follow_link: bool = False) -> Iterator[Path]:
    """A path beside `path` to write, moved over `path` when the block ends cleanly and
    removed when it does not.

    Nothing is made here; whatever writes the staged path makes it. An OSError on it names
    the folder, and a refused move names `path`. A `path` that is a symlink is replaced by
    the new file, unless `follow_link` writes the file it points to and keeps the link: only
    for a file the person put there, since a link inside a game folder may point to a file
    another table shares.
    """
    target = Path(os.path.abspath(path))
    if follow_link and target.is_symlink():
        target = Path(os.path.realpath(target))
    staged = target.with_name(f"{STAGED_PREFIX}{secrets.token_hex(6)}{STAGED_SUFFIX}")
    try:
        yield staged
        _replace(staged, target)
    except OSError as exc:
        if _named(exc) == str(staged):
            exc.filename = str(target.parent)
        raise
    finally:
        with contextlib.suppress(OSError):
            staged.unlink(missing_ok=True)


def write_atomic(path: str | Path, write: Callable[[IO[str]], object], *,
                 follow_link: bool = False) -> None:
    """Write a file so a reader sees the old one or the new one, never half of one.

    open(path, "w") truncates before writing, and the id backfill rewrites every .info in
    one burst at first launch - the worst moment to be interrupted. `write` is handed the
    open handle.
    `follow_link` is as for `staged_for`.
    """
    with (staged_for(path, follow_link=follow_link) as staged,
          open(staged, "w", encoding="utf-8") as handle):
        write(handle)
        handle.flush()
        os.fsync(handle.fileno())
