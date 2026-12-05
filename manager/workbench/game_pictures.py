"""The pictures section."""

from __future__ import annotations

from typing import Any

from common.i18n import t
from manager.library import pictures


def _pictures_label(context: dict[str, Any]) -> str:
    held = pictures.count(context)
    return t("manager.workbench.pictures_counted", count=held) if held \
        else t("manager.workbench.pictures")


async def _pictures_block(context: dict[str, Any]) -> None:
    await pictures.section(context)
