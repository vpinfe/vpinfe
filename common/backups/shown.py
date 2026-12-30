"""What a person needs to tell one copy from another: which art it was, its picture, and
what differs from what is there now.

Nothing here believes a path it was not given by `places.find`.
"""

from __future__ import annotations

import configparser
import filecmp
import json
import mimetypes
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from common import service_errors
from common.games import game_repository
from common.games.info_migration import copied_from
from common.i18n import t
from common.media import media_specs, sized_media

from . import copies as kept

IMAGE, VIDEO = "image", "video"

# Records whose two versions are read as keys and values, so only what differs is listed.
READ_AS_KEYS = frozenset({kept.KIND_GAME, kept.KIND_SETTINGS, kept.KIND_COLLECTIONS,
                           kept.KIND_DEVICES, kept.KIND_PLAYERS, kept.KIND_RECORDS,
                           kept.KIND_LAUNCHER})
CHANGES_AT_MOST = 200
VALUE_AT_MOST = 300


def shows(file: str) -> str:
    """"image" or "video" where a file of this name is drawn as one, else ""."""
    suffix = PurePosixPath(file).suffix.lower()
    if suffix in media_specs.IMAGE_FAMILY:
        return IMAGE
    return VIDEO if suffix in media_specs.VIDEO_FAMILY else ""


def media_kind(file: str) -> str:
    """The kind of art a file in a game's folder is, or "" where it is named by its owner."""
    name = PurePosixPath(file).name
    found = media_specs.supported_named(name) or media_specs.spec_named(name)
    return found.kind if found is not None else ""


def fields(copy: kept.Copy) -> dict[str, str]:
    """What the listing adds to a copy of an image or video so a list can draw it."""
    if copy.kind != kept.KIND_MEDIA:
        return {"shows": "", "media_kind": "", "media_label": ""}
    kind = media_kind(copy.file)
    return {"shows": shows(copy.file), "media_kind": kind,
            "media_label": t(f"media.kind.{kind}.label") if kind else ""}


def _under(folder: Path, relative: str) -> Path | None:
    parts = relative.split("/")
    if not parts or any(part in ("", ".", "..") or PureWindowsPath(part).drive
                        for part in parts):
        return None
    return folder.joinpath(*parts)


def current_of(copy: kept.Copy) -> Path | None:
    """The file this copy was taken of, as it is now, or None where there is none."""
    if not copy.path:
        return None
    path = Path(copy.path)
    if copy.kind in (kept.KIND_MEDIA, kept.KIND_ASSET, kept.KIND_TABLE):
        folder = game_repository.game_folder(copy.subject_id) if copy.subject_id else None
        found = _under(Path(folder), copy.file) if folder is not None else None
    else:
        found = copied_from(path)
    if found is None or found == path or not found.is_file() or found.is_symlink():
        return None
    return found


def _picture(path: Path) -> dict[str, int]:
    try:
        from PIL import Image

        with Image.open(path) as opened:
            return {"width": opened.width, "height": opened.height}
    except Exception:  # noqa: BLE001 - a file PIL cannot read is simply drawn without a size
        return {}


def _facts(path: Path, file: str) -> dict[str, Any]:
    found = path.stat()
    return {"size": found.st_size, "version": str(found.st_mtime_ns),
            **(_picture(path) if shows(file) == IMAGE else {})}


def _key_values(path: Path) -> dict[str, str] | None:
    """A JSON or ini file as `key -> text`, nested keys joined with a dot, or None where it
    is neither."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return None
    flat: dict[str, str] = {}

    def add(prefix: str, value: Any) -> None:
        if isinstance(value, dict) and value:
            for key, inner in value.items():
                add(f"{prefix}.{key}" if prefix else str(key), inner)
            return
        said = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        flat[prefix] = said

    try:
        add("", json.loads(text))
        return flat
    except ValueError:
        pass
    reader = configparser.RawConfigParser(strict=False, interpolation=None)
    reader.optionxform = str  # type: ignore[assignment,method-assign]
    try:
        reader.read_string(text)
    except configparser.Error:
        return None
    for section in reader.sections():
        for key, value in reader.items(section):
            flat[f"{section}.{key}"] = value
    return flat


def _changes(backup: Path, now: Path) -> list[dict[str, str]] | None:
    """Each key whose value differs, in the order the backup has them, then the ones only
    now has. None where either file is not read as keys."""
    before, after = _key_values(backup), _key_values(now)
    if before is None or after is None:
        return None
    keys = [*before, *(key for key in after if key not in before)]
    differing = [{"key": key, "backup": before.get(key, "")[:VALUE_AT_MOST],
                  "now": after.get(key, "")[:VALUE_AT_MOST]}
                 for key in keys if before.get(key) != after.get(key)]
    return differing[:CHANGES_AT_MOST]


def compare(copy: kept.Copy) -> dict[str, Any]:
    """The copy against what is there now: sizes and pixels of art, or the keys that differ
    of a record. `current` is None where nothing is there."""
    path = Path(copy.path) if copy.path else None
    held = path is not None and path.is_file()
    now = current_of(copy)
    answer: dict[str, Any] = {
        "id": copy.id, "shows": shows(copy.file) if copy.kind == kept.KIND_MEDIA else "",
        "backup": _facts(path, copy.file) if held and path is not None else None,
        "current": _facts(now, copy.file) if now is not None else None,
        "same": bool(held and now is not None and path is not None
                     and filecmp.cmp(path, now, shallow=False)),
        "changes": None}
    if copy.kind in READ_AS_KEYS and held and now is not None and path is not None:
        answer["changes"] = _changes(path, now)
    return answer


def served(copy: kept.Copy, size: int | None) -> tuple[Path, str]:
    """The file of an image or video copy, or its copy at `size`, and its media type."""
    if copy.kind != kept.KIND_MEDIA or not copy.path or not shows(copy.file):
        raise service_errors.NotFoundError(t("error.backups.no_picture"))
    path = Path(copy.path)
    if not path.is_file():
        raise service_errors.NotFoundError(t("error.backups.gone"))
    family = shows(copy.file)
    sized = sized_media.size_or_refuse(size, family)
    kind = mimetypes.guess_type(copy.file)[0] or "application/octet-stream"
    if sized is None:
        return path, kind
    made = sized_media.served(path, sized).path
    return made, "image/webp" if made != path else kind


def now_served(copy: kept.Copy, size: int | None) -> Path:
    """What is there now where `copy` was taken from, or its copy at `size`."""
    now = current_of(copy)
    if copy.kind != kept.KIND_MEDIA or not shows(copy.file) or now is None:
        raise service_errors.NotFoundError(t("error.backups.no_picture"))
    sized = sized_media.size_or_refuse(size, shows(copy.file))
    return now if sized is None else sized_media.served(now, sized).path
