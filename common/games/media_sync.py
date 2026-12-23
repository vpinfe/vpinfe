"""Sync: the library as a review site is told about it, and the plan that comes back.

`scan` builds what is sent: each non-private game's folder name, its VPS id and, for each
media file, a tagged name, size and fingerprint. The files themselves, their paths and
anything from a private game never leave. What a scan sent is remembered on disk under a
token so that the plan, which names files by that tagged name, can be turned back into the
person's real files after a restart.

`apply` writes the plan inside one journalled job. It trusts nothing the plan says about a
place: a file goes to a game the scan held, through `media_places`, under the name the
Kinds settings give it, and only an item that was chosen as a replacement takes over any
file, found through the scan's own map.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import tempfile
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from contextlib import nullcontext
from pathlib import Path, PurePosixPath
from typing import Any, NamedTuple

from common import service_errors
from common.atomic_write import write_atomic
from common.config import paths
from common.games import media_places
from common.games.game_metadata import game_label, game_private, load_game_meta, section
from common.i18n import size as written_size
from common.i18n import t
from common.media.media_specs import MEDIA_SPECS, supported_named
from common.runtime import jobs, shutdown

logger = logging.getLogger("vpinfe.common.games.media_sync")

MAX_TABLES = 5000
MAX_BYTES = 5 * 1024 * 1024
MAX_FILES = 200
MAX_ROOTS = 20
FORMAT = 1

# What a payload is allowed to carry, by level: anything else is a bug that would send
# something the person was not told about.
PAYLOAD_KEYS = frozenset({"format", "profile", "client", "roots", "tables"})
CLIENT_KEYS = frozenset({"name", "version"})
ROOT_KEYS = frozenset({"label"})
TABLE_KEYS = frozenset({"folder", "root", "vps_id", "media"})
MEDIA_KEYS = frozenset({"file", "size", "sha1"})

LEFT_OUT_FILES = "files"
LEFT_OUT_NAME = "name"

PROFILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,39}")
_SHA1 = re.compile(r"[0-9a-fA-F]{40}")
# Longer than the longest schedule an extension offers: the sync after a list was sent reads
# the plan against what that list held.
_KEPT_DAYS = 60


def _folder() -> Path:
    return paths.STATE_DIR / "syncs"


class Scan(NamedTuple):
    token: str
    payload: dict[str, Any]
    tables: int
    # Games not sent for a reason the person should be told, each `{"folder", "reason"}`.
    left_out: list[dict[str, str]]
    bytes: int


def clean_profile(name: str) -> str:
    """The library's name on the site, as the site accepts it, or a refusal."""
    value = " ".join(str(name or "").split())
    if not PROFILE.fullmatch(value):
        raise service_errors.RefusedError(t("error.media_sync.profile"))
    return value


def _safe_part(name: str) -> bool:
    return bool(name) and "/" not in name and "\\" not in name and not name.startswith(".")


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(path, lambda handle: json.dump(data, handle, separators=(",", ":")))


# -- fingerprints --------------------------------------------------------------

class _Fingerprints:
    """sha1 and md5 of files, remembered by path, size and modified time so a second scan
    reads only what is new. md5 is what a place-list checks a file against."""

    def __init__(self) -> None:
        stored = _read_json(_folder() / "fingerprints.json")
        self._held: dict[str, list[Any]] = stored if isinstance(stored, dict) else {}
        self._seen: dict[str, list[Any]] = {}

    def of(self, path: Path) -> tuple[int, str, str]:
        stat = path.stat()
        key = str(path)
        known = self._held.get(key)
        if (isinstance(known, list) and len(known) == 4 and known[0] == stat.st_size
                and known[1] == stat.st_mtime_ns):
            self._seen[key] = known
            return stat.st_size, str(known[2]), str(known[3])
        sha1, md5 = hashlib.sha1(), hashlib.md5()  # noqa: S324 - fingerprints, not secrets
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                sha1.update(chunk)
                md5.update(chunk)
        found: list[Any] = [stat.st_size, stat.st_mtime_ns, sha1.hexdigest(), md5.hexdigest()]
        self._seen[key] = found
        return stat.st_size, found[2], found[3]

    def save(self) -> None:
        try:
            _write_json(_folder() / "fingerprints.json", self._seen)
        except OSError:
            logger.warning("Could not remember file fingerprints", exc_info=True)


# -- the tables folders ----------------------------------------------------------

def _labels(parents: list[str]) -> dict[str, str]:
    """A short label for each tables folder: its last name, made unique, and the same one as
    last time for the same folder."""
    held = _read_json(_folder() / "labels.json")
    labels: dict[str, str] = {k: str(v) for k, v in held.items()} if isinstance(held, dict) else {}
    for parent in sorted(set(parents)):
        if parent in labels:
            continue
        base = (Path(parent).name or "tables").replace("/", "-").replace("\\", "-")
        base = base.lstrip(".") or "tables"
        label, number = base, 1
        while label in labels.values():
            number += 1
            label = f"{base}-{number}"
        labels[parent] = label
    try:
        _write_json(_folder() / "labels.json", labels)
    except OSError:
        logger.warning("Could not remember the tables folder labels", exc_info=True)
    return {parent: labels[parent] for parent in set(parents)}


# -- the files of one game ---------------------------------------------------------

def _tagged_files(game_dir: Path, by_kind: Mapping[str, str]
                  ) -> list[tuple[str, str, Path, str]]:
    """`(tagged name, kind, path, relative path)` for each media file of the game a kind
    here is a type there. A fixed name (`wheel.png`) is a file of its kind like any other,
    and only page 1 of a kind with pages is reported."""
    found: list[tuple[str, str, Path, str]] = []
    taken: set[str] = set()
    for rel_dir in ("", "medias"):
        folder = game_dir / rel_dir if rel_dir else game_dir
        try:
            entries = sorted(os.scandir(folder), key=lambda one: one.name)
        except OSError:
            continue
        for entry in entries:
            try:
                if not entry.is_file(follow_symlinks=False):
                    continue
            except OSError:
                continue
            named = supported_named(entry.name)
            if named is None or named.page != 1 or named.kind not in by_kind:
                continue
            extension = PurePosixPath(entry.name).suffix
            stem = named.stem or game_dir.name
            tagged = f"({by_kind[named.kind]}) {stem}{extension}"
            number = 1
            while tagged.lower() in taken:
                number += 1
                tagged = f"({by_kind[named.kind]}) {stem} {number}{extension}"
            taken.add(tagged.lower())
            rel = f"{rel_dir}/{entry.name}" if rel_dir else entry.name
            found.append((tagged, named.kind, Path(entry.path), rel))
    return found


def _vps_id(meta: Mapping[str, Any]) -> str:
    value = section(meta, "Info").get("VPSId")
    return str(value).strip() if value else ""


def scan(kinds: Mapping[str, str], profile: str, client: Mapping[str, str],
         progress: Callable[[int, int], None] | None = None) -> Scan:
    """What to send about this library, with `kinds` saying which of the library's kinds the
    site knows and by what type. Refuses, sending nothing, where the library is over what
    the site takes."""
    from common.games import game_repository

    profile = clean_profile(profile)
    catalog = game_repository.catalog()
    candidates = []
    for game_id, game in catalog.items():
        meta = load_game_meta(game)
        if game_private(meta):
            continue
        candidates.append((game_id, game, meta))
    if not candidates:
        raise service_errors.RefusedError(t("error.media_sync.nothing"))
    if len(candidates) > MAX_TABLES:
        raise service_errors.RefusedError(t("error.media_sync.too_many", limit=MAX_TABLES,
                                            count=len(candidates)))
    parents = {str(Path(str(game.full_path_game)).parent) for _id, game, _m in candidates}
    if len(parents) > MAX_ROOTS:
        raise service_errors.RefusedError(t("error.media_sync.too_many_roots", limit=MAX_ROOTS,
                                            count=len(parents)))
    labels = _labels(list(parents))
    prints = _Fingerprints()
    tables: list[dict[str, Any]] = []
    left_out: list[dict[str, str]] = []
    left_ids: list[str] = []
    held: dict[str, Any] = {}
    sent_ids: list[str] = []
    for index, (game_id, game, meta) in enumerate(candidates, 1):
        if progress is not None:
            progress(index, len(candidates))
        game_dir = Path(str(game.full_path_game))
        folder = game_dir.name
        if not _safe_part(folder):
            left_out.append({"folder": folder, "reason": LEFT_OUT_NAME})
            left_ids.append(game_id)
            continue
        files = _tagged_files(game_dir, kinds)
        if len(files) > MAX_FILES:
            left_out.append({"folder": folder, "reason": LEFT_OUT_FILES})
            left_ids.append(game_id)
            continue
        label = labels[str(game_dir.parent)]
        media, mapped = [], {}
        for tagged, kind, path, rel in files:
            try:
                length, sha1, md5 = prints.of(path)
            except OSError:
                continue
            media.append({"file": tagged, "size": length, "sha1": sha1})
            mapped[tagged] = {"path": rel, "md5": md5, "kind": kind}
        table: dict[str, Any] = {"folder": folder, "root": label}
        if vps := _vps_id(meta):
            table["vps_id"] = vps
        if media:
            table["media"] = media
        tables.append(table)
        sent_ids.append(game_id)
        held[f"{label}/{folder}"] = {"game_id": game_id, "folder": folder, "root": label,
                                     "files": mapped}
    prints.save()
    if not tables:
        raise service_errors.RefusedError(t("error.media_sync.nothing"))
    payload: dict[str, Any] = {
        "format": FORMAT, "profile": profile,
        "client": {key: str(client[key]) for key in CLIENT_KEYS if client.get(key)},
        "roots": [{"label": label} for label in sorted({row["root"] for row in tables})],
        "tables": tables}
    length = len(json.dumps(payload).encode("utf-8"))
    if length > MAX_BYTES:
        raise service_errors.RefusedError(t(
            "error.media_sync.too_big", limit=written_size(MAX_BYTES), size=written_size(length)))
    token = uuid.uuid4().hex
    _remember(token, {"profile": profile, "kinds": dict(kinds),
                      "roots": sorted({row["root"] for row in tables}), "tables": held,
                      "left": left_ids, "sent": sent_ids})
    return Scan(token, payload, len(tables), left_out, length)


def _remember(token: str, found: dict[str, Any]) -> None:
    """Keep what this scan sent, and clear what older scans left."""
    _write_json(_folder() / f"{token}.json", found)
    cutoff = time.time() - _KEPT_DAYS * 86400
    try:
        for old in _folder().glob("*.json"):
            if re.fullmatch(r"[0-9a-f]{32}", old.stem) and old.stem != token \
                    and old.stat().st_mtime < cutoff:
                old.unlink(missing_ok=True)
    except OSError:
        logger.warning("Could not clear old syncs", exc_info=True)


def unsent(token: str) -> int:
    """How many games the library holds that the list under `token` did not: not Private, and
    not left out for a reason the person was told. 0 for a list no longer remembered."""
    from common.games import game_repository

    held = _read_json(_folder() / f"{token}.json") if known(token) else None
    if not isinstance(held, dict):
        return 0
    sent = {str(one.get("game_id")) for one in (held.get("tables") or {}).values()
            if isinstance(one, dict)} | {str(one) for one in held.get("left") or []} \
        | {str(one) for one in held.get("sent") or []}
    return sum(1 for game_id, game in game_repository.catalog().items()
               if game_id not in sent and not game_private(load_game_meta(game)))


def known(token: str) -> bool:
    return bool(re.fullmatch(r"[0-9a-f]{32}", str(token))) and (
        _folder() / f"{token}.json").is_file()


# -- applying a plan ----------------------------------------------------------------

OK = "ok"
SKIPPED = "skipped"
FAILED = "failed"


def _item_refusal(item: Mapping[str, Any]) -> str:
    """Why a plan item must not be touched, from its own fields, or empty."""
    if not isinstance(item.get("n"), int):
        return "no_number"
    for key in ("table", "name"):
        value = item.get(key)
        if not isinstance(value, str) or not _safe_part(value) or value in (".", ".."):
            return f"unsafe_{key}"
    replaces = item.get("replaces") or []
    if not isinstance(replaces, list):
        return "unsafe_replaces"
    for one in replaces:
        if not isinstance(one, str) or not _safe_part(one) or one in (".", ".."):
            return "unsafe_replaces"
    if item.get("action") not in ("add", "replace"):
        return "unknown_action"
    if not isinstance(item.get("type"), str) or not isinstance(item.get("url"), str):
        return "no_type_or_url"
    if not _SHA1.fullmatch(str(item.get("sha1") or "")):
        return "no_fingerprint"
    if not isinstance(item.get("size"), int) or item["size"] <= 0:
        return "no_size"
    return ""


def _kind_of(type_name: str, name: str, kinds: Mapping[str, str]) -> str:
    """The kind a plan item's type and file are, by the extension the kind reads."""
    extension = PurePosixPath(name).suffix.lower()
    for spec in MEDIA_SPECS:
        if kinds.get(spec.kind, "").lower() == type_name.lower() and extension in spec.family:
            return spec.kind
    return ""


def _result(item: Mapping[str, Any], result: str, error: str = "") -> dict[str, Any]:
    found: dict[str, Any] = {"n": item.get("n"), "result": result}
    if error:
        found["error"] = error
    return found


def _download(item: Mapping[str, Any], kind: str, source: Any, staging: Path) -> Path:
    from common.media.media_specs import media_family
    from common.security.http_client import CEILINGS, download_checked

    staged = staging / f"{uuid.uuid4().hex}{PurePosixPath(str(item['name'])).suffix.lower()}"
    download_checked(str(item["url"]), staged, hosts=source.hosts, size=int(item["size"]),
                     ceiling=CEILINGS.get(media_family(kind), CEILINGS["video"]),
                     digest=str(item["sha1"]).lower(), algorithm="sha1")
    return staged


def apply(token: str, plan: Sequence[Mapping[str, Any]], source_id: str,
          title: str = "") -> dict[str, Any]:
    """Write a plan as one job with one Undo, or inside the sync job already running on this
    thread. Answers `{"items": [{n, result, error?}], "counts": {...}}` for the site's
    report, with nothing in `error` a path or a name of the person's."""
    from common.online import sources

    held = _read_json(_folder() / f"{token}.json") if known(token) else None
    source = sources.get(source_id)
    if not isinstance(held, dict) or source is None:
        raise service_errors.NotFoundError(t("error.media_sync.unknown_scan"))
    answers: dict[int, dict[str, Any]] = {}
    _folder().mkdir(parents=True, exist_ok=True)
    running = jobs.current()
    own = nullcontext(running) if running is not None and running.kind == jobs.KIND_MEDIA_SYNC \
        else jobs.track(jobs.KIND_MEDIA_SYNC, title=title)
    with own as job, tempfile.TemporaryDirectory(dir=_folder(), prefix="staging-") as staging:
        reporter = job.reporter()
        waiting: list[_Waiting] = []
        for number, item in enumerate(plan):
            reporter.progress(number + 1, len(plan),
                              t("said.media_sync_fetch", done=number + 1, total=len(plan)))
            if shutdown.requested():
                answers[number] = _result(item, SKIPPED, "stopped")
                continue
            try:
                game_id, place = _prepare(item, held, source, Path(staging))
            except LeftError as exc:
                answers[number] = _result(item, SKIPPED, exc.code)
                _note_unused(job, item, held, jobs.ITEM_SKIPPED, exc.code)
            except Exception as exc:  # noqa: BLE001 - one bad download does not end the run
                logger.warning("Sync: could not fetch an item: %s", exc)
                answers[number] = _result(item, FAILED, "download")
                _note_unused(job, item, held, jobs.ITEM_FAILED, "download",
                             error=jobs.failure_of(exc))
            else:
                waiting.append(_Waiting(number, item, game_id, place))
        _write(job, waiting, answers)
        out = [answers[number] for number in sorted(answers)]
        counts = {OK: 0, SKIPPED: 0, FAILED: 0}
        for one in out:
            counts[str(one["result"])] += 1
        written = [one for one in waiting if answers[one.number]["result"] == OK]
        replaced = sum(one.item["action"] == "replace" for one in written)
        job.result = {"games": len({one.game_id for one in written}),
                      "added": len(written) - replaced, "replaced": replaced,
                      "skipped": counts[SKIPPED], "failed": counts[FAILED]}
        return {"items": out, "counts": counts, "job": job.id}


_GONE_CODES = frozenset({"folder_gone"})
_CHANGED_CODES = frozenset({"not_in_the_scan"})


def _note_unused(job: jobs.Job, item: Mapping[str, Any], held: Mapping[str, Any],
                 state: str, code: str, error: str | dict[str, str] | None = None) -> None:
    """Say in the job what the plan asked for and could not be used, so a sync that did
    nothing for a choice does not look like one that was asked for nothing."""
    from common.games import game_repository

    table = str(item.get("table") or "")
    root = str(item.get("root") or "")
    entry = (held.get("tables") or {}).get(f"{root}/{table}")
    game = game_repository.catalog().get(str(entry.get("game_id"))) \
        if isinstance(entry, dict) else None
    name = game_label(game) if game is not None else table
    if not name:
        return
    if state == jobs.ITEM_FAILED:
        job.add_item("game", name, state=state, error=error)
        return
    reason = ("gone" if code in _GONE_CODES else "changed" if code in _CHANGED_CODES
              else "unusable")
    job.add_item("game", name, state=state, section=t("media_sync.section.left"),
                 note=t(f"media_sync.left.{reason}"))


class LeftError(Exception):
    """An item that is not applied; `code` is the one-word reason the site's report carries."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class _Waiting(NamedTuple):
    number: int
    item: Mapping[str, Any]
    game_id: str
    place: media_places.Place


def _prepare(item: Mapping[str, Any], held: Mapping[str, Any], source: Any,
             staging: Path) -> tuple[str, media_places.Place]:
    from common.file_md5 import file_md5
    from common.games import game_repository

    if reason := _item_refusal(item):
        raise LeftError(reason)
    root, table = str(item.get("root") or ""), str(item["table"])
    entry = (held.get("tables") or {}).get(f"{root}/{table}")
    if root not in (held.get("roots") or []) or not isinstance(entry, dict):
        raise LeftError("not_in_the_scan")
    game = game_repository.catalog().get(str(entry["game_id"]))
    if game is None or not Path(str(game.full_path_game)).is_dir() \
            or Path(str(game.full_path_game)).name != table:
        raise LeftError("folder_gone")
    kind = _kind_of(str(item["type"]), str(item["name"]), held.get("kinds") or {})
    if not kind:
        raise LeftError("unknown_kind")
    replacing: tuple[media_places.Replace, ...] = ()
    if item["action"] == "replace":
        files = entry.get("files") or {}
        names = sorted((str(name) for name in item.get("replaces") or []),
                       key=lambda name: name.lower() != str(item["name"]).lower())
        found = [files.get(name) for name in names]
        mapped = [one for one in found if isinstance(one, dict) and one.get("kind") == kind]
        if not mapped or len(mapped) != len(found):
            raise LeftError("not_in_the_scan")
        replacing = tuple(media_places.Replace(str(one["path"]), str(one["md5"]))
                          for one in mapped)
    staged = _download(item, kind, source, staging)
    return str(entry["game_id"]), media_places.Place(
        kind, "", staged, source.id, file_md5(staged), str(item["sha1"]).lower(), False,
        replacing)


def _write(job: jobs.Job, waiting: list[_Waiting], answers: dict[int, dict[str, Any]]) -> None:
    from common.games import game_repository
    from common.media.media_specs import media_label_map

    words = media_label_map()
    catalog = game_repository.catalog()
    by_game: dict[str, list[_Waiting]] = {}
    for one in waiting:
        by_game.setdefault(one.game_id, []).append(one)
    for game_id, rows in by_game.items():
        game = catalog.get(game_id)
        label = game_label(game) if game is not None else game_id
        done: list[str] = []
        left: list[str] = []
        for one in rows:
            word = words.get(one.place.kind, one.place.kind)
            try:
                outcome = media_places.apply(game_id, [one.place])[0]
            except Exception as exc:  # noqa: BLE001 - recorded on the game, the rest go on
                logger.warning("Sync: could not write to a game: %s", exc)
                answers[one.number] = _result(one.item, FAILED, "write")
                job.add_item("game", label, id=game_id, state=jobs.ITEM_FAILED,
                             error=jobs.failure_of(exc))
                continue
            if outcome.skipped:
                answers[one.number] = _result(one.item, SKIPPED, outcome.skipped)
                left.append(word)
            else:
                answers[one.number] = _result(one.item, OK)
                done.append(t("media_sync.note.replaced", kind=word)
                            if one.item["action"] == "replace" else word)
        if done:
            job.add_item("game", label, id=game_id, section=t("media_sync.section.synced"),
                         note=done)
        if left:
            job.add_item("game", label, id=game_id, state=jobs.ITEM_SKIPPED,
                         section=t("media_sync.section.left"), note=left)
