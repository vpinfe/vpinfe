"""What VPinFE does when it starts, and what the frontend's Quit does while it runs.

Two settings answer it: When VPinFE Starts (`device.start_with`) and When the Frontend Quits
(`behavior.on_frontend_quit`). Everything that reads either asks here, so a stored value
the device cannot honor - a link to open on a device with no browser, the frontend on one
that is not a frontend - is read as the nearest thing it can do in one place.

VPinOS shows neither setting. It always opens the frontend and Quit always ends VPinFE:
the VPinOS menu is how a person at the cabinet gets back to updates and power, and a run
with no window leaves a black screen.
"""

from __future__ import annotations

from common.config.config_access import ConfigSource, cfg_get
from common.devices import browser_opener, install_identity, install_setup, vpinos

FRONTEND = "frontend"
MANAGER = "manager"
BACKGROUND = "background"
STARTS = (FRONTEND, MANAGER, BACKGROUND)

QUIT = "quit"
KEEP = "keep"
QUITS = (QUIT, KEEP)


def read_start(said: object) -> str:
    """A stored start, with anything unrecognized read as the default."""
    said = str(said or "").strip().lower()
    return said if said in STARTS else FRONTEND


def stored_start(config: ConfigSource) -> str:
    return read_start(cfg_get(config, "device", "start_with", FRONTEND))


def stored_quit(config: ConfigSource) -> str:
    said = cfg_get(config, "behavior", "on_frontend_quit", QUIT).strip().lower()
    return said if said in QUITS else QUIT


def offered_for(frontend_on: bool) -> tuple[str, ...]:
    """The starts this device can honor, in the order they are listed."""
    if vpinos.detected():
        return (FRONTEND,)
    found = []
    if frontend_on:
        found.append(FRONTEND)
    if browser_opener.can_open():
        found.append(MANAGER)
    found.append(BACKGROUND)
    return tuple(found)


def offered_starts(config: ConfigSource) -> tuple[str, ...]:
    return offered_for(install_identity.has_feature(config, install_identity.FRONTEND))


def honored(chosen: str, offered: tuple[str, ...]) -> str:
    """`chosen` where this device offers it, else the nearest thing it can do. The
    frontend is the only one a stored value can name that a device may lack: it is read
    as the Manager, which is where a library-only device goes, else as nothing."""
    if chosen in offered:
        return chosen
    return MANAGER if MANAGER in offered else BACKGROUND


def start(config: ConfigSource, *, headless: bool = False) -> str:
    """What this start does. `--headless` is a run that opens nothing, whatever is stored.
    A start with Setup still to do opens the frontend, where Setup is."""
    if headless:
        return BACKGROUND
    if vpinos.detected() or install_setup.pending(config):
        return FRONTEND
    return honored(stored_start(config), offered_starts(config))


def opens_frontend(started: str) -> bool:
    return started == FRONTEND


def quit_keeps_running(config: ConfigSource, *, started_with_frontend: bool) -> bool:
    """Whether closing the frontend leaves VPinFE running. Read when the close arrives.

    A run that began without the frontend always keeps going, because there was no
    frontend to quit with. Otherwise VPinOS always ends the run.
    """
    if not started_with_frontend:
        return True
    if vpinos.detected():
        return False
    return stored_quit(config) == KEEP


def is_plain_start(argv: list[str]) -> bool:
    """No flag but --configdir: not a command, and not --headless, which is a script or a
    container and expects a start that cannot take its port to fail."""
    return all(a == "--configdir" or a.startswith("--configdir=")
               for a in argv if a.startswith("-"))
