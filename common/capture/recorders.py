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
