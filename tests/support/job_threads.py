"""Waiting for the threads `jobs.submit` starts, so none finishes into the next test."""

from __future__ import annotations

import threading
import time
import unittest


def wait_for_job_threads(test: unittest.TestCase, seconds: float = 5.0) -> None:
    """Call last in `setUp`: cleanups run in reverse, so the wait then comes after what the
    test releases and before the registry reset and the removal of the folder the jobs write
    to. A job that ends later writes its file and publishes its done event into whichever
    test is running by then."""

    def wait() -> None:
        deadline = time.monotonic() + seconds
        for worker in threading.enumerate():
            if worker.name.startswith("job-") and worker is not threading.current_thread():
                worker.join(max(0.0, deadline - time.monotonic()))

    test.addCleanup(wait)
