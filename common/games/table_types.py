"""What the file types a Generic launcher plays say about the library."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable

from common.games import asset_registry, launchers


def not_usually_a_table() -> frozenset[str]:
    """The types the library already reads as something other than a table: archives and
    every kind of file that sits beside one. Taken from the asset kinds, so a kind added
    there is covered here."""
    beside = {extension for spec in asset_registry.ASSET_SPECS if spec.kind != "table"
              for extension in spec.extensions}
    return frozenset(asset_registry.ARCHIVE_EXTENSIONS | asset_registry.MEDIA_EXTENSIONS
                     | beside)


def tables_of_each_kind(files: Iterable[tuple[str, str]],
                        held: list[launchers.Launcher]) -> dict[str, int]:
    """How many of the library's tables each listed type has, from (app, file name)."""
    return dict(Counter(kind for app_id, filename in files
                        if app_id == launchers.GENERIC
                        and (kind := launchers.type_of(filename, held))))
