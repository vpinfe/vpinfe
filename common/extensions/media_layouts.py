"""How other frontends lay their media out, as an extension is allowed to read it:
`ctx.media_layouts`.

The readers themselves are `common.media.layouts`. This is the door: it checks the
manifest and hands the answer back as plain data.

Listing a folder needs the `fs:read` capability, and no declared folder: an importer learns where a
frontend keeps its media from that frontend's own database, which is read before there is
anything to declare. Only the folder it is handed is listed, and no file is opened.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

from .contract import ContractError

LAYOUTS = ("pinballx", "popper")


class ExtensionMediaLayouts:
    def __init__(self, name: str, capabilities: Iterable[str]) -> None:
        self._name = name
        self._allowed = "fs:read" in frozenset(capabilities)

    def _needs(self) -> None:
        if not self._allowed:
            raise ContractError(
                f"{self._name} reads a frontend's media layout, which needs the fs:read "
                "capability its manifest does not declare"
            )

    def _layout(self, layout: str) -> str:
        if layout not in LAYOUTS:
            raise ContractError(
                f"{self._name} asks for the media layout {layout!r}; "
                f"core knows {', '.join(LAYOUTS)}"
            )
        return layout

    def layouts(self) -> tuple[str, ...]:
        """The layouts core can read: `pinballx` (which PinballY shares) and `popper`."""
        return LAYOUTS

    def kinds(self, layout: str) -> dict[str, str]:
        """Which kind of ours each of the layout's folders holds, by the folder's name as
        the frontend writes it. A layout's folders with no entry hold nothing of ours."""
        from common.media import layouts

        return dict(layouts.KINDS[self._layout(layout)])

    def flyer_pages(self) -> tuple[str, ...]:
        """The pages of a PinballY flyer, in the order it shows them."""
        from common.media import layouts

        return layouts.FLYER_PAGES

    def shared(self, root: str | Path) -> dict[str, list[tuple[str, str]]]:
        """PinballX's folders every system shares, as (file name, path) by folder, for
        the `Media` folder `root` names. Listed once for a source and passed to `read`."""
        self._needs()
        from common.media import layouts

        return layouts.pinballx_shared(root)

    def unlisted(self, media_root: str | Path) -> list[str]:
        """The folders under a PinballX `Media/<system>` folder that no kind of ours is
        read from."""
        self._needs()
        from common.media import layouts

        return layouts.pinballx_unlisted(media_root)

    def popper_folders(self, media_root: str | Path) -> list[tuple[str, str]]:
        """(folder as Popper names it, folder name on disk) under an emulator's media
        directory, matched without regard to case."""
        self._needs()
        from common.media import layouts

        return layouts.popper_folders(media_root)

    def holds_popper_media(self, folder: str | Path) -> bool:
        """Whether a folder is an emulator's media directory."""
        self._needs()
        from common.media import layouts

        return layouts.holds_popper_media(folder)

    def read(
        self,
        layout: str,
        media_root: str | Path,
        names: Mapping[str, Sequence[str]],
        shared: Mapping[str, Sequence[tuple[str, str]]] | None = None,
    ) -> dict[str, list[tuple[str, str, bool]]]:
        """The files filed under each game: (folder, path, shared) by the game's key.

        `names` maps a key to the names its files may be filed under, and the longest
        match wins across every key given, so pass the whole database at once. `shared`
        is `shared(...)`'s answer for PinballX, so a source with several systems lists
        the shared folders once.
        """
        self._needs()
        from common.media import layouts

        if self._layout(layout) == "popper":
            return layouts.read_popper(media_root, names)
        return layouts.read_pinballx(media_root, names, shared)
