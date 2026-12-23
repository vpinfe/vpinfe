"""How other frontends lay their media out, and the matching of a file to a game.

PinballX, PinballY and PinUP Popper each keep a game's artwork in a folder per kind, named
for the game. This reads those folders: which folder is which of our kinds, which files
sit in them, and which game each file belongs to. It reads names and paths only and opens
no file.

Pure functions of a folder and the names a game may be filed under, so everything that
reads a layout reads it the same way.
"""

from __future__ import annotations

import os
import re
import unicodedata
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PINBALLX = "pinballx"
POPPER = "popper"

# PinballY files a flyer's pages in a folder each, in this order.
FLYER_PAGES = ("Front", "Inside1", "Inside2", "Inside3", "Inside4", "Inside5", "Inside6", "Back")

# PinballX files a still and a moving version of one subject in two folders, so each
# folder has one answer. Instruction cards and flyer pages are not filed per system.
PINBALLX_KINDS = {
    "Table Images": "playfield",
    "Table Videos": "playfield_video",
    "Backglass Images": "backglass",
    "Backglass Videos": "backglass_video",
    "DMD Images": "scoreview",
    "DMD Videos": "scoreview_video",
    "Topper Images": "topper",
    "Topper Videos": "topper_video",
    "Real DMD Images": "real_dmd",
    "Real DMD Color Images": "real_dmd_color",
    "Real DMD Videos": "real_dmd_video",
    "Real DMD Color Videos": "real_dmd_color_video",
    "FullDMD Videos": "full_dmd_video",
    "Instruction Cards": "instruction_card",
    **{f"Flyer Images/{page}": "flyer" for page in FLYER_PAGES},
    "Wheel Images": "wheel",
    "Table Audio": "audio",
    "Launch Audio": "audio_launch",
    "Logos": "logo",
}

# Popper does not split a still from a moving one: a PlayField folder holds both, and
# which of ours a file is follows its extension.
POPPER_KINDS = {
    "PlayField": "playfield",
    "BackGlass": "backglass",
    "DMD": "scoreview",
    "Wheel": "wheel",
    "Topper": "topper",
    "Loading": "loading",
    "Menu": "full_dmd",
    "GameInfo": "flyer",
    "GameHelp": "instruction_card",
    "Audio": "audio",
    "AudioLaunch": "audio_launch",
}

KINDS = {PINBALLX: PINBALLX_KINDS, POPPER: POPPER_KINDS}

# Folders PinballX reads per system, in the order they are walked.
_PINBALLX_FOLDERS = (
    "Table Images",
    "Table Videos",
    "Backglass Images",
    "Backglass Videos",
    "DMD Images",
    "DMD Videos",
    "Topper Images",
    "Topper Videos",
    "FullDMD Videos",
    "Real DMD Images",
    "Real DMD Color Images",
    "Real DMD Videos",
    "Real DMD Color Videos",
    "Wheel Images",
    "Logos",
    "Table Audio",
    "Launch Audio",
)

# `Media/Instruction Cards/<name>.ext` and `Media/Flyer Images/<page>/<name>.ext`.
_PINBALLX_SHARED = (
    "Instruction Cards",
    *(f"Flyer Images/{page}" for page in FLYER_PAGES),
)

# Popper's folders beyond the ones that map to a kind of ours, so a media directory is
# recognized by them too.
_POPPER_FOLDERS = (*POPPER_KINDS, "GameSelect", "Other1", "Other2")
_POPPER_NOT_MEDIA = ("pthumbs", "vsthumbs")

# What a frontend leaves behind when it replaces a media file: `<name>.old[1]`.
BACKUP_SUFFIX = re.compile(r"\.old\[\d+\]$", re.IGNORECASE)

# What a filesystem leaves lying about, which is not something somebody filed.
_HOUSEKEEPING = ("@eadir", ".ds_store", "thumbs.db", "$recycle.bin", "system volume information")

_NOT_IN_A_FILE_NAME = str.maketrans("", "", '<>:"/\\|?*')

Listed = list[tuple[str, str]]


def housekeeping(name: str) -> bool:
    """Whether a folder name is what a filesystem or a share leaves, not something filed."""
    folded = name.strip().lower()
    return folded.startswith(".") or folded in _HOUSEKEEPING


def _files_in(folder: Path) -> Listed:
    """The files directly in a folder as (name, path); nothing where it cannot be read.

    The listing carries the file-or-folder answer with each name, where `is_file()` on
    each is another call across the same mount.
    """
    try:
        with os.scandir(folder) as entries:
            return [(entry.name, entry.path) for entry in entries if entry.is_file()]
    except OSError:
        return []


def _files_across(root: Path, folders: Sequence[str]) -> list[Listed]:
    """`_files_in` for each of `folders` under `root`, in the order given, together rather
    than one by one: each is a round trip on a share."""
    if not folders:
        return []
    with ThreadPoolExecutor(max_workers=len(folders)) as pool:
        return list(pool.map(lambda name: _files_in(root / name), folders))


def _folders_in(folder: Path) -> list[str]:
    try:
        with os.scandir(folder) as entries:
            return sorted(entry.name for entry in entries if entry.is_dir())
    except OSError:
        return []


def _composed(name: str) -> str:
    """One Unicode form for comparing names: a share hands names back decomposed where a
    database has the composed letter."""
    return unicodedata.normalize("NFC", name)


def _filed_as(name: str) -> tuple[str, str]:
    """The names a game's media might be filed under: as written, and with the characters
    a Windows file name cannot hold dropped. Either may be "" when it says nothing."""
    written = _composed(name).lower()
    dropped = " ".join(written.translate(_NOT_IN_A_FILE_NAME).split())
    return written.strip(), "" if dropped == written.strip() else dropped


def flyer_place(folder: str) -> int:
    """Which page of a flyer a folder is, from 0; 0 for any folder that is not one of its
    pages."""
    page = folder.removeprefix("Flyer Images/")
    return FLYER_PAGES.index(page) if page in FLYER_PAGES else 0


def pinballx_shared(root: Path | str) -> dict[str, Listed]:
    """The files in the folders every system shares, as (name, path) by folder. Listed once
    for a source rather than once for each of its systems."""
    return dict(zip(_PINBALLX_SHARED, _files_across(Path(root), _PINBALLX_SHARED), strict=True))


def pinballx_unlisted(media_root: Path | str) -> list[str]:
    """The folders under a media root that no kind of ours is read from: whatever else a
    person filed art in."""
    named = {one.lower() for one in (*_PINBALLX_FOLDERS, "Instruction Cards", "Flyer Images")}
    return [
        name
        for name in _folders_in(Path(media_root))
        if name.lower() not in named and not housekeeping(name)
    ]


def popper_folders(media_root: Path | str) -> list[tuple[str, str]]:
    """(folder as Popper names it, folder name on disk) for each folder under an emulator's
    media directory. Compared without regard to case: a share can hold `playfield` where
    Popper wrote `PlayField`. The folders of generated thumbnails are not media."""
    known = {name.lower(): name for name in _POPPER_FOLDERS}
    skip = set(_POPPER_NOT_MEDIA)
    try:
        with os.scandir(media_root) as entries:
            on_disk = sorted(
                entry.name for entry in entries if entry.is_dir() and not entry.name.startswith(".")
            )
    except OSError:
        return []
    return [(known.get(name.lower(), name), name) for name in on_disk if name.lower() not in skip]


def holds_popper_media(folder: Path | str) -> bool:
    """Whether a folder is an emulator's media directory: it has one of Popper's folders."""
    known = {name.lower() for name in _POPPER_FOLDERS}
    return any(name.lower() in known for _folder, name in popper_folders(folder))


def read_pinballx(
    media_root: Path | str,
    names: Mapping[str, Sequence[str]],
    shared: Mapping[str, Sequence[tuple[str, str]]] | None = None,
) -> dict[str, list[tuple[str, str, bool]]]:
    """(folder, path, shared) for each file filed under each game, by game.

    `names` maps a game to the names its files may be filed under. A file belongs to a game
    when its name starts with one of them, compared without regard to case: a prefix, so
    `<name>.png` and `<name> (alt).png` both count. PinballX names media after the table
    file and PinballY after the display name, so both are given.

    The longest name wins, decided across every game given rather than one at a time:
    `Taxi 2.png` starts with `Taxi`, and a library holding both would otherwise hand Taxi
    its neighbour's art. The shared folders come from `shared` where a caller has listed
    them, else from under `media_root`, which is the layout of a folder of artwork.
    """
    media_root = Path(media_root)
    folded: dict[str, str] = {}
    for game, filed in names.items():
        for name in filed:
            if form := _filed_as(name)[0]:
                folded.setdefault(form, game)
    for game, filed in names.items():
        for name in filed:
            if form := _filed_as(name)[1]:
                folded.setdefault(form, game)
    order = sorted(folded, key=len, reverse=True)

    found: dict[str, list[tuple[str, str, bool]]] = {game: [] for game in names}
    folders = (*_PINBALLX_FOLDERS, *pinballx_unlisted(media_root))
    listed: list[tuple[str, Sequence[tuple[str, str]], bool]] = [
        (folder, files, False)
        for folder, files in zip(folders, _files_across(media_root, folders), strict=True)
    ]
    listed += [
        (folder, files, True)
        for folder, files in (pinballx_shared(media_root) if shared is None else shared).items()
    ]
    for folder, files, in_shared in listed:
        for filename, path in files:
            stem = Path(filename).stem
            if BACKUP_SUFFIX.search(stem):
                continue
            stem = _composed(stem).lower()
            owner = next((folded[name] for name in order if stem.startswith(name)), None)
            if owner is not None:
                found[owner].append((folder, path, in_shared))
    return found


def read_popper(
    media_root: Path | str, names: Mapping[str, Sequence[str]]
) -> dict[str, list[tuple[str, str, bool]]]:
    """(folder, path, False) for each file filed under each game, by game.

    `names` maps a game to the names its files may be filed under, as `read_pinballx`
    takes them. The longest name that starts a file's name wins, decided across every
    game given, for the reason `read_pinballx` gives; Popper's names are compared as
    written, without the Unicode and file-name forms PinballX needs.
    """
    media_root = Path(media_root)
    folded = {name.lower(): game for game, filed in names.items() for name in filed if name}
    found: dict[str, list[tuple[str, str, bool]]] = {game: [] for game in names}
    folders = popper_folders(media_root)
    for (folder, _name), files in zip(
        folders, _files_across(media_root, [name for _folder, name in folders]), strict=True
    ):
        for filename, path in files:
            stem = Path(filename).stem.lower()
            owner = max((key for key in folded if stem.startswith(key)), key=len, default=None)
            if owner is not None:
                found[folded[owner]].append((folder, path, False))
    return found
