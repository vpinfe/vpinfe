"""The folder PinMAME reads for a game.

A game that carries its own `pinmame/roms` reads everything from its own `pinmame` folder.
Any other game reads the library's PinMAME Folder, when this install has one. PinMAME
takes one folder per game, all or nothing: ROMs, nvram, cfg and `alias.txt` come from the
same place.

The PinMAME Folder is this install's own path to the library's. On the device that holds
the library it is read and written directly; on one that only plays it is the path VPinFE
writes into VPX's PinMAME Path before a launch.
"""

from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from common.config import path_state
from common.config.paths import CONFIG_DIR, get_ini_config
from common.i18n import t

SECTION = "library"
KEY = "pinmame_folder"
OPTION = f"{SECTION}.{KEY}"

# Where a ROM that arrives for a game with no PinMAME files of its own is put.
NEW_ROMS_KEY = "new_roms_in"
IN_GAME = "game"
IN_SHARED = "shared"

# The folder inside a game, and inside the PinMAME Folder, that holds one kind of file.
ROMS = "roms"
NVRAM = "nvram"
CFG = "cfg"
ALIAS_FILE = "alias.txt"
GAME_FOLDER = "pinmame"

# Whose folder PinMAME reads for a game.
GAME = "game"
SHARED = "shared"


@dataclass(frozen=True)
class Place:
    """Where PinMAME reads one game's files from.

    `base` is the folder holding `roms`, `nvram`, `cfg` and `alias.txt`. `state` is what
    the disk says about the PinMAME Folder and is only set when `where` is `shared`: a
    game's own folder is read through the game's, which is already known to be there.
    `hides_shared` is a `pinmame` folder in the game with no ROMs in it, which VPX 10.8.0 on
    Linux and macOS reads instead of the PinMAME Folder.
    """

    where: str
    base: Path
    state: path_state.PathState | None = None
    hides_shared: bool = False

    @property
    def roms(self) -> Path:
        return self.base / ROMS

    @property
    def nvram(self) -> Path:
        return self.base / NVRAM

    @property
    def cfg(self) -> Path:
        return self.base / CFG

    @property
    def alias_file(self) -> Path:
        return self.base / ALIAS_FILE

    @property
    def reachable(self) -> bool:
        """False only for the library's PinMAME Folder when the disk cannot be asked: a
        file that is not in a folder nobody can read is not a file that is missing."""
        return self.state is None or self.state.reachable


def configured() -> str:
    """The PinMAME Folder as set on this install, or "" when there is none."""
    return str(get_ini_config().value(SECTION, KEY) or "").strip()


def library_settings() -> dict[str, str]:
    """What an app is told of the PinMAME Folder beside its launcher's own settings."""
    return {"pinmame_folder": configured()}


_WRITTEN_FILE = "pinmame_folder_written.txt"


def written() -> str:
    """The folder this install last asked an app to use, or "" when it never has. An app
    whose setting still holds it, after the library's folder is cleared, was set by
    VPinFE and is emptied again; a value the person typed is theirs and stays."""
    try:
        return (CONFIG_DIR / _WRITTEN_FILE).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def remember_written(folder: str) -> None:
    folder = str(Path(folder).expanduser()) if folder else ""
    if not folder or folder == written():
        return
    try:
        (CONFIG_DIR / _WRITTEN_FILE).write_text(folder + "\n", encoding="utf-8")
    except OSError:
        pass


def launch_settings() -> dict[str, str]:
    """`library_settings` and what an app needs to undo its own earlier write."""
    return {**library_settings(), "pinmame_written": written()}


def _own_roms(game_dir: str | os.PathLike[str]) -> bool:
    return (Path(game_dir) / GAME_FOLDER / ROMS).is_dir()


_LOOK_SECONDS = 2.0
_looks: dict[str, tuple[float, path_state.PathState]] = {}
_looks_lock = threading.Lock()


def look(folder: str) -> path_state.PathState:
    """What the disk says about the PinMAME Folder. A listing places every game in the
    library, so the answer is held for a moment instead of starting a probe per game."""
    now = time.monotonic()
    with _looks_lock:
        held = _looks.get(folder)
        if held is not None and now - held[0] < _LOOK_SECONDS:
            return held[1]
    answer = path_state.look(folder)
    with _looks_lock:
        _looks[folder] = (time.monotonic(), answer)
    return answer


def place(game_dir: str | os.PathLike[str]) -> Place:
    """Where PinMAME reads this game's files."""
    own = Place(GAME, Path(game_dir) / GAME_FOLDER)
    if _own_roms(game_dir):
        return own
    shared = configured()
    if not shared:
        return own
    return Place(SHARED, Path(os.path.expanduser(shared)), look(shared),
                 hides_shared=(Path(game_dir) / GAME_FOLDER).is_dir())


def new_rom_base(game_dir: str | os.PathLike[str]) -> Path:
    """The folder a ROM arriving for this game goes into, with the nvram, cfg and alias
    that come with it.

    The game's own `pinmame` folder where it already has ROMs, where the PinMAME Folder
    cannot be written, and where an empty `pinmame` folder would hide the PinMAME Folder
    from the game: the ROM then goes in beside it.
    """
    here = place(game_dir)
    own = Path(game_dir) / GAME_FOLDER
    if here.where != SHARED or here.hides_shared:
        return own
    if str(get_ini_config().value(SECTION, NEW_ROMS_KEY) or IN_GAME) != IN_SHARED:
        return own
    if here.state is None or here.state.state != path_state.OK:
        return own
    return here.base


def files_base(game_dir: str | os.PathLike[str]) -> Path:
    """The folder a score, settings or name-map file for a game already in play goes into:
    the one PinMAME reads the game from. A game on the PinMAME Folder is not given a
    `pinmame` folder of its own, which VPX 10.8.0 would read in its place."""
    here = place(game_dir)
    if here.where == SHARED and not here.hides_shared \
            and here.state is not None and here.state.state == path_state.OK:
        return here.base
    return Path(game_dir) / GAME_FOLDER


def rom_count(folder: str | os.PathLike[str]) -> int:
    """How many ROM sets a PinMAME Folder holds."""
    try:
        return sum(1 for one in os.scandir(Path(folder) / ROMS)
                   if one.is_file() and one.name.lower().endswith(".zip"))
    except OSError:
        return 0


def refusal() -> str:
    """Why a launch that needs the PinMAME Folder cannot go ahead, or "" when it can,
    or when there is no PinMAME Folder to need."""
    folder = configured()
    if not folder:
        return ""
    return path_state.refusal(t("config.library.pinmame_folder.label"), look(folder))
