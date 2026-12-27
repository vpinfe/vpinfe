"""The places of the Manager an extension may send a person to.

An extension names a place and, where the place holds more than one thing, which. It never
writes an address of the Manager, so the Manager can move its pages without breaking one.
"""

from __future__ import annotations

# name -> whether `of` names the thing in it: "" none, "?" may, "!" must. A launcher is named
# by its `launcher_id`, a job by its id.
PLACES: dict[str, str] = {
    "launchers": "?",
    "plugins": "!",
    "backups": "",
    "jobs": "?",
}


class PlaceError(ValueError):
    """What is wrong with a place, as `code`: `unknown`, `none` (given an `of` it takes none
    of) or `needs` (given none where it needs one)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def place_of(place: str, of: str = "") -> tuple[str, str]:
    """`place` and `of` as they are kept, or PlaceError saying what the place wants."""
    wants = PLACES.get(place)
    if wants is None:
        raise PlaceError("unknown")
    if wants == "" and of:
        raise PlaceError("none")
    if wants == "!" and not of:
        raise PlaceError("needs")
    return place, of
