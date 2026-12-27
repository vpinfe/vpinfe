#!/usr/bin/env python3
"""Re-running a build whose only failure is that no Mac turned up. Run by CI from
.github/workflows/retry-no-mac.yml once a Build run has ended, not by the app.

A run is re-run only when every job that failed is either a job that was given
up on before it started (no steps, no runner) or the signing request carrying NO_MAC in its
annotations. Any other failure, or any real failure beside them, is left for a person. A
tag is tried TAG_ATTEMPTS times and the newest Build run of master MASTER_ATTEMPTS times; no
other branch is touched.

Standard library and the `gh` command only. It must not import scripts/mac_signing.py, which
can be removed on its own, so NO_MAC is repeated here and a test keeps the two equal.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from typing import Any

NO_MAC = "no Mac turned up for the signing run"
SIGNING_JOB = "request-mac-signing / request"
TAG_ATTEMPTS = 6
MASTER_ATTEMPTS = 3
POLL = 60
NEW_ATTEMPT_WAIT = 10 * 60


def never_started(job: dict[str, Any]) -> bool:
    return not job.get("steps") and not job.get("runner_name")


def why_retry(jobs: list[dict[str, Any]],
              annotations: Callable[[dict[str, Any]], list[str]]) -> str | None:
    """Why this attempt is worth re-running, or None when a person should look. `annotations`
    gives the messages of one job and is asked only about the signing request."""
    failed = [job for job in jobs if job.get("conclusion") in ("failure", "cancelled")]
    if not failed:
        return None
    reasons: set[str] = set()
    for job in failed:
        if never_started(job):
            reasons.add("a Mac job was given up on before it started")
        elif job.get("name") == SIGNING_JOB and any(NO_MAC in text for text in annotations(job)):
            reasons.add("no Mac turned up for the signing run")
        else:
            return None
    return "; ".join(sorted(reasons))


def attempts_allowed(run: dict[str, Any], is_tag: bool, newest_master_run: int | None) -> int:
    """How many attempts this run may have in all; 0 for a run that is not retried. A master
    run is retried only while no newer Build run of master exists, since a newer one holds its
    commit. A commit that changed only the release notes starts no run, so it does not count."""
    if is_tag:
        return TAG_ATTEMPTS
    if run.get("head_branch") == "master" and run.get("id") == newest_master_run:
        return MASTER_ATTEMPTS
    return 0


class NotFoundError(RuntimeError):
    pass


def gh(path: str, *, method: str = "GET") -> Any:
    """The answer of one GitHub call, tried three times: a watcher that lives for hours must
    not end on one dropped connection. A 404 is an answer and is raised at once."""
    for attempt in range(3):
        done = subprocess.run(["gh", "api", "-X", method, path], capture_output=True, text=True,
                              encoding="utf-8", check=False)
        if done.returncode == 0:
            return json.loads(done.stdout) if done.stdout.strip() else None
        message = f"gh api {method} {path}: {done.stderr.strip()}"
        if "404" in done.stderr:
            raise NotFoundError(message)
        if attempt == 2:
            raise RuntimeError(message)
        time.sleep(20)


def main() -> int:
    repo = os.environ["GITHUB_REPOSITORY"]
    run_id = os.environ["RUN_ID"]
    base = f"repos/{repo}/actions/runs/{run_id}"

    while True:
        run = gh(base)
        if run["status"] != "completed":
            time.sleep(POLL)
            continue
        if run["conclusion"] != "failure":
            print(f"The run ended with {run['conclusion']}: nothing to re-run.")
            return 0

        branch = run["head_branch"] or ""
        is_tag = False
        newest = None
        if branch.startswith("v"):
            try:
                gh(f"repos/{repo}/git/ref/tags/{branch}")
                is_tag = True
            except NotFoundError:
                is_tag = False
        if not is_tag and branch == "master":
            latest = gh(f"repos/{repo}/actions/workflows/{run['workflow_id']}/runs"
                        "?branch=master&event=push&per_page=1")["workflow_runs"]
            newest = latest[0]["id"] if latest else None
        allowed = attempts_allowed(run, is_tag, newest)
        attempt = int(run["run_attempt"])
        if allowed == 0:
            print(f"{branch} at {run['head_sha'][:9]} is not re-run.")
            return 0
        if attempt >= allowed:
            print(f"Attempt {attempt} of {allowed} failed: leaving it for a person.")
            return 0

        jobs = gh(f"{base}/attempts/{attempt}/jobs?per_page=100")["jobs"]

        def annotations(job: dict[str, Any]) -> list[str]:
            found = gh(f"repos/{repo}/check-runs/{job['id']}/annotations?per_page=100") or []
            return [str(one.get("message") or "") for one in found]

        reason = why_retry(jobs, annotations)
        if reason is None:
            print(f"Attempt {attempt} failed for a reason other than a missing Mac.")
            return 0

        print(f"Attempt {attempt} of {allowed}: {reason}. Re-running the failed jobs.")
        gh(f"{base}/rerun-failed-jobs", method="POST")
        waited = 0
        while waited < NEW_ATTEMPT_WAIT:
            time.sleep(15)
            waited += 15
            if int(gh(base)["run_attempt"]) > attempt:
                break
        else:
            print("The re-run did not start.")
            return 1


if __name__ == "__main__":
    sys.exit(main())
