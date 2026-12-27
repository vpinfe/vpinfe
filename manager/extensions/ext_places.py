"""Where a place an extension names lands in the Manager, and the address that is."""

from __future__ import annotations

from manager.kit import deeplink
from manager.overview import needs

PLUGINS_SECTION = "launcher_plugins"


def opens(place: str, of: str = "") -> needs.Opens:
    """The view and state a place arrives on. `of` is a launcher's or a job's id."""
    if place == "plugins":
        return needs.Opens("launchers", keys={"launcher": of, "section": PLUGINS_SECTION})
    if place == "launchers":
        return needs.Opens("launchers", keys={"launcher": of} if of else {})
    if place == "jobs":
        return needs.Opens("jobs", keys={"job": of} if of else {})
    return needs.Opens(place)


def address(place: str, of: str = "") -> str:
    where = opens(place, of)
    return "/manager?" + deeplink.query({"view": where.view, **where.keys})
