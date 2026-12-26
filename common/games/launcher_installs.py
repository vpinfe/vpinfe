"""The Visual Pinball launchers, as an extension that keeps them up to date reads and changes
them: what each one runs, whether it can be touched now, which plugins it has on, and where
its program is."""

from __future__ import annotations

from typing import Any

from apps.vpx import installs
from common import service_errors
from common.apps.contract import SCOPE_LAUNCHER
from common.games import game_repository, launcher_ops, launchers
from common.host import launch_state
from common.i18n import t
from common.launcher_path import resolve_launcher_path

VISUAL_PINBALL = "vpx"


def visual_pinball() -> list[dict[str, Any]]:
    """Every Visual Pinball launcher, each with its install's facts and whether a table is
    running."""
    return [_entry(one) for one in launchers.get_launcher_store().launchers()
            if one.app == VISUAL_PINBALL]


def set_plugin(launcher_id: str, plugin_id: str, on: bool) -> dict[str, Any]:
    """Turn one plugin of this launcher's program on or off, in its settings file, leaving
    every setting of the plugin where it is. Refused while a table runs, and for a
    plugin the program does not have."""
    found = _launcher(launcher_id)
    wanted = str(plugin_id or "").strip()
    if not installs.has_plugin(launcher_ops.settings_of(found), wanted):
        raise service_errors.RefusedError(t(
            "error.launchers.no_such_plugin", name=_name(found), plugin=wanted))
    _refuse_while_running(found)
    launcher_ops.write_config(found.launcher_id, {
        "scope": SCOPE_LAUNCHER,
        "values": {installs.enable_key(wanted): "1" if on else "0"},
    })
    return _entry(_launcher(launcher_id))


def set_program(launcher_id: str, path: str) -> dict[str, Any]:
    """Point this launcher at another program, keeping everything else it holds. Refused
    while a table runs, and for a path that is not a program."""
    found = _launcher(launcher_id)
    wanted = str(path or "").strip()
    if not wanted or not resolve_launcher_path(wanted).is_file():
        raise service_errors.RefusedError(t("error.launchers.no_program_there", path=wanted))
    _refuse_while_running(found)
    launcher_ops.put(found.launcher_id, {
        "app": found.app, "display_name": found.display_name, "enabled": found.enabled,
        "owns_ini": found.owns_ini, "settings": {**found.settings, "bin_path": wanted},
    })
    game_repository.touch()
    return _entry(_launcher(launcher_id))


def _launcher(launcher_id: str) -> launchers.Launcher:
    found = launcher_ops.launcher_or_refuse(launcher_id)
    if found.app != VISUAL_PINBALL:
        raise service_errors.RefusedError(t(
            "error.launchers.other_app", name=_name(found)))
    return found


def _name(one: launchers.Launcher) -> str:
    return one.display_name or one.launcher_id


def _entry(one: launchers.Launcher) -> dict[str, Any]:
    default = launchers.default_launcher(VISUAL_PINBALL)
    return {
        "launcher_id": one.launcher_id,
        "name": _name(one),
        "enabled": one.enabled,
        "default": default is not None and default.launcher_id == one.launcher_id,
        "running": _running(),
        **installs.describe(launcher_ops.settings_of(one)),
    }


def _running() -> bool:
    """Any table running holds every launcher: a program saves its settings when it exits,
    and which launcher the running table uses is not recorded."""
    return launch_state.current().launching


def _refuse_while_running(one: launchers.Launcher) -> None:
    if _running():
        raise service_errors.RefusedError(t("error.launchers.table_running", name=_name(one)))
