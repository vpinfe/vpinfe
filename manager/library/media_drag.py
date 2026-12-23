"""A media tile dragged to another slot of its game: the drag, the places it can be let
go, and what a drop does, which is Change Kind for that one file."""

from __future__ import annotations

import json
import logging
from typing import Any

from nicegui import ui

from common.i18n import t
from common.media.media_specs import media_family, media_label_map
from manager.library import change_kind

logger = logging.getLogger("vpinfe.manager.library.media_drag")

# The attribute a tile declares itself with: JSON naming its game, table, kind, the kind's
# label, the sort of file it holds and, on a tile that has a file to drag, its path.
SLOT = "data-media-slot"
DROPPED = "hub_media_dropped"
# What a drag starting from a tile carries, so a file dragged in from the desktop is not
# taken for one.
_TYPE = "application/x-vpinfe-media"

_SCRIPT = r"""
if (!window.__hubMediaDrag) {
  window.__hubMediaDrag = true;
  const TYPE = '__TYPE__';
  let held = null, ring = null;

  const slotOf = (el) => {
    const tile = el && el.closest ? el.closest('[__SLOT__]') : null;
    if (!tile) return null;
    try { return Object.assign(JSON.parse(tile.getAttribute('__SLOT__')), {el: tile}); }
    catch (err) { return null; }
  };
  const carries = (event) => held && event.dataTransfer
    && Array.from(event.dataTransfer.types || []).includes(TYPE);
  const clear = () => {
    if (ring) ring.classList.remove('manager-drop-hot');
    ring = null;
  };
  // Only another slot of the same game and table that holds the same sort of file.
  const takes = (slot) => slot && slot.game === held.game && slot.table === held.table
    && slot.kind !== held.kind && slot.family === held.family;

  document.addEventListener('dragstart', (event) => {
    const slot = slotOf(event.target);
    if (!slot || !slot.path || event.target !== slot.el) return;
    held = slot;
    const moving = event.dataTransfer;
    moving.effectAllowed = 'move';
    moving.setData(TYPE, slot.kind);
    moving.setData('text/plain', slot.label);
    const image = document.createElement('div');
    image.className = 'manager-drag-image';
    const name = document.createElement('span');
    name.className = 'manager-drag-name';
    name.textContent = slot.label;
    image.appendChild(name);
    document.body.appendChild(image);
    moving.setDragImage(image, 16, 16);
    setTimeout(() => image.remove());
  }, true);

  document.addEventListener('dragover', (event) => {
    if (!carries(event)) return;
    const slot = slotOf(event.target);
    if (!takes(slot)) {
      event.dataTransfer.dropEffect = 'none';
      clear();
      return;
    }
    event.preventDefault();
    event.dataTransfer.dropEffect = 'move';
    if (ring !== slot.el) { clear(); ring = slot.el; ring.classList.add('manager-drop-hot'); }
  }, true);

  document.addEventListener('dragleave', (event) => {
    if (!ring) return;
    const into = event.relatedTarget;
    if (into && ring.contains(into)) return;
    clear();
  }, true);

  document.addEventListener('drop', (event) => {
    if (!carries(event)) return;
    event.preventDefault();
    event.stopPropagation();
    const slot = slotOf(event.target);
    const from = held;
    clear();
    if (!takes(slot)) return;
    emitEvent('__DROPPED__', {game: from.game, table: from.table, kind: from.kind,
                              path: from.path, to: slot.kind});
  }, true);

  document.addEventListener('dragend', () => { clear(); held = null; }, true);
}
"""


def install() -> None:
    """Put the drag and the drop on the page. Once per page."""
    ui.run_javascript(_SCRIPT.replace("__TYPE__", _TYPE).replace("__SLOT__", SLOT)
                      .replace("__DROPPED__", DROPPED))


def declare(tile: Any, game_id: str, table_id: str, kind: str, path: str) -> None:
    """Make `tile` a place a media tile can be let go on, and where it has a file to
    drag, a thing that can be dragged. A tile for a kind that cannot be filed under another
    takes neither."""
    family = media_family(kind)
    if family not in ("image", "video") or kind not in change_kind.KINDS:
        return
    tile._props[SLOT] = json.dumps({
        "game": game_id, "table": table_id, "kind": kind, "family": family, "path": path,
        "label": media_label_map().get(kind, kind)})
    if path:
        tile._props["draggable"] = "true"


async def dropped(library: Any, state: dict[str, Any], args: Any) -> None:
    """A tile let go on another slot: the same as Change Kind, moved."""
    said = args if isinstance(args, dict) else {}
    game_id, kind = str(said.get("game") or ""), str(said.get("kind") or "")
    path, to_kind = str(said.get("path") or ""), str(said.get("to") or "")
    if not (game_id and kind and path and to_kind):
        ui.notify(t("manager.change_kind.nothing"), type="info")
        return
    opened = state.get("media_drag")
    after = opened[1] if opened and opened[0] == game_id else _nothing
    await change_kind.dropped(library, game_id, kind, path, to_kind, after,
                              table=str(said.get("table") or ""),
                              name=str(opened[2]) if opened and opened[0] == game_id else "")


async def _nothing(_games: list[str]) -> None:
    return None
