"""The file an offer stands for, brought into a staging folder, wherever the source keeps it.

An offer with a `url` is downloaded from a host its source declares. An offer with an
`index_key` is a file in one of the folders its source says it reads: the source turns the key
into a path, and core copies the file only if that path, with every link followed, is inside
one of those folders and no larger than the kind's ceiling. A path never comes from the person
or the page, and nothing in the source's folder is ever moved, renamed or changed.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from common.atomic_write import staged_for
from common.i18n import t
from common.online.sources import Offer, Source
from common.security import http_client
from common.security.http_client import CEILINGS, Downloaded

_CHUNK = 1024 * 1024


class FolderFileError(OSError):
    """A key that names no file inside the source's folders, or one that is too large."""


def resolve(source: Source, key: str) -> Path:
    """The file the source's key names, once it is known to be a file inside a folder the
    source declared. Raises `FolderFileError` for anything else."""
    if source.files is None or source.roots is None or not key:
        raise FolderFileError(t("said.why.folder_file_refused"))
    try:
        named = source.files(key)
        if not named:
            raise FolderFileError(t("said.why.folder_file_refused"))
        found = Path(named).resolve()
        roots = [Path(one).resolve() for one in source.roots()]
        if not any(found == root or root in found.parents for root in roots):
            raise FolderFileError(t("said.why.folder_file_refused"))
        if not found.is_file():
            raise FolderFileError(t("said.why.folder_file_gone"))
    except FolderFileError:
        raise
    except OSError as exc:
        raise FolderFileError(t("said.why.folder_file_gone")) from exc
    return found


def preview_path(source_id: str, key: str) -> Path:
    """The file a key of a registered source stands for, so it can be shown before it is
    taken. Raises `FolderFileError` as `resolve` does, and for a source that is not one."""
    from common.online import sources

    held = sources.get(source_id)
    if held is None:
        raise FolderFileError(t("said.why.folder_file_refused"))
    return resolve(held, key)


def _copy(found: Path, dest: Path, ceiling: int) -> Downloaded:
    if found.stat().st_size > ceiling:
        raise FolderFileError(t("said.why.folder_file_big"))
    dest.parent.mkdir(parents=True, exist_ok=True)
    md5 = hashlib.md5()
    written = 0
    with found.open("rb") as source, staged_for(dest) as staged, staged.open("wb") as handle:
        while chunk := source.read(_CHUNK):
            written += len(chunk)
            if written > ceiling:
                raise FolderFileError(t("said.why.folder_file_big"))
            handle.write(chunk)
            md5.update(chunk)
    return Downloaded(size=written, md5=md5.hexdigest())


def bring(source: Source, offer: Offer, staging: Path, family: str) -> tuple[Path, Downloaded]:
    """The offer's file in `staging`, and its size and md5. `family` is the kind's media
    family, which sets the ceiling."""
    ceiling = CEILINGS.get(family, CEILINGS["video"])
    if offer.index_key:
        found = resolve(source, offer.index_key)
        staged = staging / (Path(offer.name).name or found.name)
        return staged, _copy(found, staged, ceiling)
    from urllib.parse import urlsplit

    staged = staging / Path(urlsplit(offer.url).path).name
    algorithm, wanted = offer.check
    done = http_client.download_checked(
        offer.url, staged, hosts=source.hosts, size=offer.length, ceiling=ceiling,
        digest=wanted, algorithm=algorithm)
    return staged, done
