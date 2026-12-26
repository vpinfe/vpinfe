"""What an extension says it has waiting, where a person sees it without Overview: the
number on the Extensions entry, the extension's own row, a launcher's panel.

Read from the needs the extensions raised. An extension is counted only for the kinds of
need it declared with `counts`, and shown on a launcher only for those it declared with
`launcher` and then named that launcher for.
"""

from __future__ import annotations

from typing import Any

from common.i18n import t


def counted(raised: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The needs that asked to be counted on the Extensions entry, in the order answered."""
    return [one for one in raised if one.get("counts")]


def chips(raised: list[dict[str, Any]], extension: str) -> str:
    """What the extension's own row says it has waiting: each kind it counts, in one line."""
    said = [str(one["chip"]) for one in counted(raised)
            if one.get("extension") == extension and one.get("chip")]
    if len(said) < 2:
        return "".join(said)
    return t("manager.extensions.notices_and", rest=", ".join(said[:-1]), last=said[-1])


def opening(raised: list[dict[str, Any]], extension: str) -> dict[str, Any] | None:
    """The first counted need of the extension that opens one of its sections, which is
    where its row's button goes."""
    for one in counted(raised):
        if one.get("extension") == extension and one.get("opens") == "section" \
                and one.get("to") and one.get("button"):
            return one
    return None


def for_launcher(raised: list[dict[str, Any]], launcher_id: str) -> list[dict[str, Any]]:
    """The needs that name this launcher and worded a line and a button for its panel."""
    return [one for one in raised
            if launcher_id in (one.get("launchers") or ())
            and one.get("launcher_line") and one.get("launcher_button")]
