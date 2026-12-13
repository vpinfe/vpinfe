"""Which recorders a device has: Screen Recording, which films each screen, and the app
that plays the table drawing its screens itself."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from common import apps, i18n
from common.apps.contract import Draws
from common.config.config_access import cfg_get

NO_LAUNCHER = "capture.recorder.no_launcher"
NOT_DRAWN = "capture.recorder.not_drawn"
TOO_OLD = "capture.recorder.too_old"
NO_SOUND = "capture.recorder.no_sound"
TOPPER_NEEDS_IT = "capture.screen.topper_needs_recorder"


def unable(game: Any = None, table: str | None = None) -> tuple[str, dict[str, str]] | None:
    """Why the app that plays this table cannot record it itself, as a reason's key and
    params; None where it can. With no game, the install's default launcher's. Nothing
    is launched."""
    from common.host import launch

    try:
        found = launch.launched_by(game, table or None)
    except launch.LaunchUnavailableError:
        return NO_LAUNCHER, {}
    if found is None:
        return NO_LAUNCHER, {}
    app, _entry, settings = found
    if not isinstance(app.capture, Draws):
        return NOT_DRAWN, {"app": apps.app_name(app.id)}
    needs = app.capture.draw_needs(settings)
    if not needs:
        return None
    return TOO_OLD, {"needs": i18n.literal_or("", f"app.{app.id}.{needs}", fallback=needs)[0]}


def library_unable() -> tuple[str, dict[str, str]] | None:
    """Why no launcher in the library can record its tables itself, as a reason's key and
    params; None where one can. `NO_LAUNCHER` is where no enabled launcher plays tables with
    an app that draws them, and Record With has nothing to offer. Nothing is launched."""
    from common.games import launchers as launcher_store
    from common.host import launch

    drawing: list[tuple[Any, str, Draws]] = []
    for one in launcher_store.get_launcher_store().launchers():
        app = apps.get(one.app)
        if one.enabled and isinstance(app, apps.App) and isinstance(app.capture, Draws):
            drawing.append((one, app.id, app.capture))
    if not drawing:
        return NO_LAUNCHER, {}
    found = ("", "")
    for one, app_id, capture in drawing:
        needs = capture.draw_needs(launch.settings_of(one))
        if not needs:
            return None
        found = (app_id, needs)
    return TOO_OLD, {"needs": i18n.literal_or("", f"app.{found[0]}.{found[1]}",
                                              fallback=found[1])[0]}


def falls_back() -> list[dict[str, Any]]:
    """The library's tables that an app drawing its own windows cannot record, counted by
    the app that plays each, most first: those whose launcher's app does not draw, whose
    launcher is too old, or that no launcher plays."""
    from common.games import launcher_ops
    from common.games import launchers as launcher_store
    from common.host import launch

    store = launcher_store.get_launcher_store()
    held, mappings = store.launchers(), store.mappings()
    draws: dict[str, bool] = {}
    counts: dict[str, int] = {}
    for app_id, table_id, filename in launcher_ops.library_tables():
        one = launcher_store.launcher_for_entry(app_id, table_id, held, mappings, filename)
        if one is None:
            able = False
        else:
            if one.launcher_id not in draws:
                app = apps.get(one.app)
                draws[one.launcher_id] = isinstance(app, apps.App) \
                    and isinstance(app.capture, Draws) \
                    and not app.capture.draw_needs(launch.settings_of(one))
            able = draws[one.launcher_id]
        if not able:
            counts[app_id] = counts.get(app_id, 0) + 1
    return [{"app": app_id, "name": apps.app_name(app_id), "count": count}
            for app_id, count in sorted(counts.items(), key=lambda one: (-one[1], one[0]))]


def sizes(config: Any, monitors: Sequence[Any]) -> dict[str, tuple[int, int] | None]:
    """Each window's screen as the desktop shows it, width and height; None where the
    window has no screen in the Settings or it is not on this device."""
    from . import adapters

    found: dict[str, tuple[int, int] | None] = {}
    for window, section in adapters.SCREEN_SECTIONS.items():
        raw = str(cfg_get(config, section, "screen_id") or "").strip()
        try:
            monitor = monitors[int(raw)]
            found[window] = (int(monitor.width), int(monitor.height))
        except (ValueError, IndexError, TypeError, AttributeError):
            found[window] = None
    return found
