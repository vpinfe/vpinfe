"""One table recorded by the app that plays it, which draws each of its windows itself."""

from __future__ import annotations

import logging
import shutil
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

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
from common.host import launch, launch_state
from common.i18n import t

from . import adapters, pipeline, settings
from .session import (
    CLOSE_TIMEOUT,
    CLOSED,
    CLOSED_AT_CABINET,
    FAILED,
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
        before it finished, or `STOPPED`), the files it wrote by window, and why it
        failed."""
        files: dict[str, str] = {}
        said_failed: list[str] = []
        finished = threading.Event()
        raised: list[BaseException] = []

        def heard(line: str) -> None:
            event = self.hears(line)
            if event is None:
                return
            if event.kind == DRAW_DONE:
                files.update(event.files)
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
        return (RECORDED, files, None) if files else (CLOSED, {}, None)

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
            else:
                for one in self._asked_as(kind):
                    made[one] = path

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
