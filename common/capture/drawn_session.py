"""One table recorded by the app that plays it, which draws each of its windows itself."""

from __future__ import annotations

import logging
import shutil
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from common import service_errors
from common.apps.contract import (
    DRAW_DONE,
    DRAW_FAILED,
    DRAW_PROGRESS,
    VIEW_DESKTOP,
    VIEW_FSS,
    DrawEvent,
    Drawing,
)
from common.failures import why
from common.games import media_rotate
from common.games.media_files import SkipError
from common.host import launch, launch_state
from common.i18n import t

from . import adapters, geometry, pipeline, settings
from .session import (
    CLOSE_TIMEOUT,
    CLOSED,
    CLOSED_AT_CABINET,
    FAILED,
    KINDS,
    NOT_TURNED,
    NOT_WRITTEN,
    NOTHING_TO_RECORD,
    RECORDED,
    SAME_PICTURE,
    SKIPPED,
    STOPPED,
    WOULD_NOT_START,
    Kit,
    Result,
    Target,
    kinds_of,
    land,
    refresh,
    said,
)

logger = logging.getLogger("vpinfe.common.capture.drawn_session")

NOTHING_DRAWN = "capture.outcome.nothing_drawn"
# What a Desktop or Full Single Screen picture is drawn at, whatever Size says.
FSS_SIZE = (1920, 1080)
# Seconds between looks at whether the run was halted while the app draws.
WATCH = 0.2

# The folder in the work folder where a playfield turned to Playfield Orientation is made.
TURNED = "turned"

Hears = Callable[[str], DrawEvent | None]
Progress = Callable[[int], None]


def fitted(size: tuple[int, int] | None, cap: int | None) -> tuple[int, int]:
    """`size` kept in shape and brought down to `cap` on its long side, each side even as
    4:2:0 needs. (0, 0) asks the app for the window's own size, where it has no screen."""
    if not size:
        return 0, 0
    wide, high = float(size[0]), float(size[1])
    long = max(wide, high)
    if cap and long > cap:
        wide, high = wide * cap / long, high * cap / long
    return max(2, int(wide) // 2 * 2), max(2, int(high) // 2 * 2)


def drawn_way_up(size: tuple[int, int]) -> str | None:
    """The way up of a cabinet playfield the app drew in a frame of this size: with its own
    cabinet fit it lays a landscape frame out with the bottom at the right and a portrait
    one upright. None where the frame says nothing, so the file is left as it is."""
    wide, high = size
    if not wide or not high or wide == high:
        return None
    return geometry.UPRIGHT if high > wide else geometry.BOTTOM_RIGHT


class DrawnSession:
    """Draws the table's windows in one or two launches of the app, the videos in one and
    the pictures in the other, and places what it wrote."""

    def __init__(self, target: Target, chosen: settings.Settings, *, hears: Hears,
                 sizes: Mapping[str, tuple[int, int] | None], work: Path, config: Any,
                 kit: Kit | None = None, halt: threading.Event | None = None,
                 progress: Progress | None = None) -> None:
        self.target = target
        self.chosen = chosen
        self.hears = hears
        self.sizes = sizes
        self.work = work
        self.config = config
        self.kit = kit or Kit()
        self.halt = halt or threading.Event()
        self.progress = progress
        self.result = Result(CLOSED)
        self.asked = set(target.kinds)
        self.wanted = {SAME_PICTURE.get(kind, kind) for kind in self.asked} \
            if target.view == VIEW_DESKTOP else self.asked
        self.kinds = kinds_of(self.wanted, config)
        self.ffmpeg = media_rotate.FfmpegOnce()

    def _size(self, window: str) -> tuple[int, int]:
        if self.target.view in (VIEW_DESKTOP, VIEW_FSS) and window == adapters.PLAYFIELD:
            return FSS_SIZE
        return fitted(self.sizes.get(window), pipeline.cap_of(self.chosen.size))

    def _drawings(self) -> list[Drawing]:
        """The launches to make: the videos' first, then the pictures'."""
        wanted = self.wanted
        videos = [window for window, (_, video) in self.kinds.items() if video in wanted]
        pictures = [window for window, (picture, _) in self.kinds.items()
                    if picture in wanted]
        found: list[Drawing] = []
        if videos:
            found.append(Drawing(
                folder=str(self.work), view=self.target.view,
                sizes={window: self._size(window) for window in videos},
                length=self.chosen.length, wait=self.chosen.wait, fps=self.chosen.fps,
                crf=pipeline.CRF[settings.H264]))
        if pictures:
            found.append(Drawing(
                folder=str(self.work), view=self.target.view, picture=True,
                sizes={window: self._size(window) for window in pictures},
                wait=self.chosen.wait))
        return found

    def _kind(self, drawing: Drawing, window: str) -> str:
        picture, video = self.kinds[window]
        return picture if drawing.picture else video

    def _draw(self, drawing: Drawing) -> tuple[str, dict[str, str], dict[str, Any] | None]:
        """How the launch ended (`RECORDED`, `FAILED`, `CLOSED` where the app was ended
        before it said it finished, or `STOPPED`), the files it wrote by window, and why it
        failed. An app that finished and wrote none is `RECORDED` with no files, so each
        window is said to have nothing drawn."""
        files: dict[str, str] = {}
        said_failed: list[str] = []
        said_done: list[bool] = []
        finished = threading.Event()
        raised: list[BaseException] = []

        def heard(line: str) -> None:
            event = self.hears(line)
            if event is None:
                return
            if event.kind == DRAW_DONE:
                files.update(event.files)
                said_done.append(True)
            elif event.kind == DRAW_FAILED:
                said_failed.append(event.message)
            elif event.kind == DRAW_PROGRESS and self.progress and event.total:
                self.progress(min(100, event.frame * 100 // event.total))

        drawn = launch.Drawn(drawing, heard)

        def launching() -> None:
            try:
                self.kit.launch(self.target.game, self.config,
                                source=launch_state.SOURCE_CAPTURE, table=self.target.table,
                                drawn=drawn)
            except BaseException as exc:  # noqa: BLE001 - said as the table's outcome
                raised.append(exc)
            finally:
                finished.set()

        thread = threading.Thread(target=launching, daemon=True, name="capture-draw")
        thread.start()
        while not finished.wait(WATCH):
            if self.halt.is_set():
                self._end(finished)
                return STOPPED, {}, None
        if self.halt.is_set():
            return STOPPED, {}, None
        detail = why(raised[0]) if raised else said_failed[0] if said_failed else None
        if detail is None and not files and drawn.exit_code:
            detail = t("capture.outcome.exit_code", code=drawn.exit_code)
        if detail is not None:
            return FAILED, {}, {"key": WOULD_NOT_START, "params": {}, "detail": detail}
        return (RECORDED, files, None) if files or said_done else (CLOSED, {}, None)

    def _end(self, finished: threading.Event) -> None:
        """Ends the app, asking again until it is ending: a stop asked before the launch
        has started the app finds nothing to end."""
        deadline = time.monotonic() + CLOSE_TIMEOUT
        while not finished.is_set() and time.monotonic() < deadline:
            self.kit.stop()
            finished.wait(WATCH)

    def _asked_as(self, kind: str) -> list[str]:
        """The kinds asked for that a drawing of `kind` is: itself, and the Full Single
        Screen one where that is the same picture."""
        twin = next((one for one, same in SAME_PICTURE.items() if same == kind), None)
        return [one for one in (kind, twin) if one in self.asked]

    def _keep(self, drawing: Drawing, files: Mapping[str, str],
              made: dict[str, Path]) -> None:
        for window in drawing.sizes:
            kind = self._kind(drawing, window)
            path = Path(files.get(window) or "")
            if not files.get(window):
                self._fail(kind, said(NOTHING_DRAWN, window=window))
            elif not path.is_file() or not path.stat().st_size:
                self._fail(kind, said(NOT_WRITTEN))
            elif kept := self._turned(kind, path, window):
                for one in self._asked_as(kind):
                    made[one] = kept

    def _turned(self, kind: str, path: Path, window: str) -> Path | None:
        """`path` the way up Playfield Orientation says, made beside it; `path` itself where
        the file needs no turn. The drawn file stays until the turned one is whole, and a
        playfield that cannot be turned is failed, so the library never gets one the wrong
        way up. Only the cabinet view's playfield is turned: the Desktop and Full Single
        Screen pictures are landscape and upright already."""
        if window != adapters.PLAYFIELD or kind not in KINDS[adapters.PLAYFIELD]:
            return path
        drawn = drawn_way_up(self._size(window))
        turn = geometry.restored(drawn, self.chosen.playfield_orientation) if drawn \
            else geometry.NONE
        if turn == geometry.NONE:
            return path
        staged = self.work / TURNED / path.name
        try:
            staged.parent.mkdir(exist_ok=True)
            media_rotate.turn_file(path, staged, turn.ccw, self.ffmpeg)
        except (OSError, SkipError, service_errors.ServiceError) as exc:
            logger.warning("Recording: the %s could not be turned", kind, exc_info=True)
            self._fail(kind, {"key": NOT_TURNED, "params": {}, "detail": why(exc)})
            return None
        if not staged.is_file() or not staged.stat().st_size:
            self._fail(kind, said(NOT_TURNED))
            return None
        return staged

    def _fail(self, kind: str, reason: dict[str, Any]) -> None:
        for one in self._asked_as(kind):
            self.result.failed.append({"kind": one, "reason": reason})

    def run(self) -> Result:
        drawings = self._drawings()
        if not drawings:
            return Result(SKIPPED, reason=said(NOTHING_TO_RECORD))
        shutil.rmtree(self.work, ignore_errors=True)
        made: dict[str, Path] = {}
        try:
            self.work.mkdir(parents=True)
            for drawing in drawings:
                state, files, failed = self._draw(drawing)
                if state == STOPPED:
                    return Result(STOPPED)
                if state == CLOSED:
                    return Result(CLOSED, reason=said(CLOSED_AT_CABINET))
                if state == FAILED:
                    for window in drawing.sizes:
                        self._fail(self._kind(drawing, window), dict(failed or {}))
                    self.result.reason = failed
                    continue
                self._keep(drawing, files, made)
            land(self.target, self.kit, self.result, made)
            if self.result.placed:
                refresh(self.target)
            self.result.state = RECORDED if self.result.placed or self.result.proposed \
                else FAILED
            return self.result
        finally:
            shutil.rmtree(self.work, ignore_errors=True)
