"""The report a finished job kept, drawn in the job's panel and on a page of its own."""

from __future__ import annotations

from typing import Any

from common.i18n import t
from manager.kit import panel, report_groups, wizard

# Where each kind's result labels live in its catalog; a kind not named reads its keys as written.
UNDER = {"library_importer.import": "setup"}

# Rows of a list drawn before it says how many more there are: a library of thousands that
# all failed must not draw a label each.
SHOWN = 200


def draw(body: Any, job: dict) -> None:
    """The report of `job` in `body`."""
    wizard.report(body, job, UNDER.get(str(job.get("kind") or ""), ""), limit=SHOWN)


def in_its_own_tab(job_id: str) -> None:
    """The report's own address, with the opener kept: a link in it finds the Manager's
    window by name only from a tab that has one."""
    panel.link_out(t("manager.report.own_tab"), to=report_groups.report_address(job_id),
                   hint=t("manager.report.own_tab.hint"), opener=True)()
