"""Protects: (d) a release waits for a person, or goes out with a real failure re-run over.

A build is re-run by itself only when every failed job is one GitHub gave up on before it
got a machine, or the signing request that says no Mac turned up. A real failure is left
alone, and a pull request never builds a Mac.
"""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path
from types import ModuleType
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"


def _load(name: str, relative: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    assert spec is not None and spec.loader is not None, f"{relative} is gone"
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


retry = _load("rerun_when_no_mac", "scripts/rerun_when_no_mac.py")
signing = _load("mac_signing", "scripts/mac_signing.py")

NEVER = {"id": 1, "name": "build (macos-latest)", "conclusion": "cancelled", "steps": [],
         "runner_name": ""}
REQUEST = {"id": 2, "name": retry.SIGNING_JOB, "conclusion": "failure",
           "steps": [{"name": "Request signing"}], "runner_name": "GitHub Actions 3"}
REAL = {"id": 3, "name": "build (windows-latest)", "conclusion": "failure",
        "steps": [{"name": "Build"}], "runner_name": "GitHub Actions 4"}
GREEN = {"id": 4, "name": "build (ubuntu-24.04)", "conclusion": "success",
         "steps": [{"name": "Build"}], "runner_name": "GitHub Actions 5"}


def _said(*messages: str) -> Any:
    return lambda job: list(messages)


class WhyRetryTests(unittest.TestCase):
    def test_a_job_given_up_on_before_it_started_is_retried(self) -> None:
        self.assertIsNotNone(retry.why_retry([GREEN, NEVER], _said()))

    def test_a_real_failure_beside_it_is_left_for_a_person(self) -> None:
        self.assertIsNone(retry.why_retry([GREEN, NEVER, REAL], _said()))

    def test_a_signing_request_that_names_no_mac_is_retried(self) -> None:
        self.assertIsNotNone(retry.why_retry([GREEN, REQUEST], _said(f"{retry.NO_MAC} (x)")))

    def test_a_signing_request_rejected_for_another_reason_is_left_alone(self) -> None:
        self.assertIsNone(retry.why_retry(
            [GREEN, REQUEST], _said("the signing run ended with failure")))

    def test_a_signing_job_that_started_then_was_cancelled_is_not_no_mac(self) -> None:
        ran = {"name": "sign", "conclusion": "cancelled", "runner_name": "GitHub Actions 7",
               "steps": [{"name": "Sign"}]}
        never = {"name": "other", "conclusion": "cancelled", "steps": [], "runner_name": ""}

        self.assertFalse(signing._no_mac_turned_up([ran, never]))

    def test_a_run_with_nothing_failed_is_not_retried(self) -> None:
        self.assertIsNone(retry.why_retry([GREEN], _said()))

    def test_only_a_tag_and_the_newest_master_run_are_retried(self) -> None:
        run = {"head_branch": "master", "id": 7}
        self.assertEqual(retry.attempts_allowed(run, False, 7), retry.MASTER_ATTEMPTS)
        self.assertEqual(retry.attempts_allowed(run, False, 8), 0)
        self.assertEqual(retry.attempts_allowed({"head_branch": "feature/x", "id": 7}, False, 7), 0)
        self.assertEqual(retry.attempts_allowed({"head_branch": "v3.3.0"}, True, None),
                         retry.TAG_ATTEMPTS)

    def test_the_signing_script_says_what_the_retry_looks_for(self) -> None:
        self.assertEqual(retry.NO_MAC, signing.NO_MAC)
        self.assertEqual(retry.SIGNING_JOB, "request-mac-signing / request")


class WorkflowTests(unittest.TestCase):
    def test_a_pull_request_builds_and_tests_no_mac(self) -> None:
        for name in ("build.yml", "tests.yml"):
            with self.subTest(workflow=name):
                text = (WORKFLOWS / name).read_text(encoding="utf-8")
                self.assertIn("github.event_name == 'pull_request'", text)

    def test_the_retry_never_checks_out_a_pull_request_or_keeps_credentials(self) -> None:
        text = (WORKFLOWS / "retry-no-mac.yml").read_text(encoding="utf-8")

        self.assertIn("workflow_run:", text)
        self.assertIn("persist-credentials: false", text)
        self.assertNotIn("head_sha", text)
        self.assertNotIn("pull_request", text.replace("a pull request", ""))

    def test_collect_expects_the_request_id_the_request_job_made(self) -> None:
        text = (WORKFLOWS / "mac-signing.yml").read_text(encoding="utf-8")

        self.assertIn("EXPECT_REQUEST_ID: ${{ needs.request.outputs.request_id }}", text)
        self.assertIn("request_id: ${{ github.run_id }}-${{ github.run_attempt }}", text)

    def test_master_builds_check_the_zips_on_every_platform_that_holds_one(self) -> None:
        text = (WORKFLOWS / "build.yml").read_text(encoding="utf-8")

        self.assertEqual(text.count("python scripts/check_release_zips.py check-"), 2)
        self.assertIn("runner.os != 'macOS' && github.event_name == 'push'", text)


if __name__ == "__main__":
    unittest.main()
