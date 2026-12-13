"""Marks written as a job and waited out, for every surface that sets them."""

from __future__ import annotations

import asyncio
from typing import Any

from nicegui import run

from manager.kit import offload

POLL_S = 0.4


async def write(library: Any, state: dict[str, Any], edits: list[dict[str, Any]],
                poll: float = POLL_S) -> tuple[list[tuple[str, str]], list[dict[str, str]]]:
    """The edits as one job, waited out. Returns the rows written and each that was not,
    with its reason."""
    done = await offload.io(library.put_marks, edits)
    job_id = str(done.get("id") or "")
    if callable(watch := state.get("watch_jobs")):
        watch()
    found: dict[str, Any] = {}
    while job_id:
        await asyncio.sleep(poll)
        found = await offload.io(library.job, job_id)
        if found.get("state") != "running":
            break
    await run.io_bound(library.marks_written)
    if found.get("state") == "failed":
        raise RuntimeError(str(found.get("error") or ""))
    result = found.get("result") or {}
    return ([(str(one.get("game") or ""), str(one.get("table") or ""))
             for one in result.get("written") or ()],
            [{"reason": str(one.get("reason") or "")} for one in result.get("failed") or ()])
