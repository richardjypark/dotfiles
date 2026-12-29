#!/usr/bin/env python3
"""Check which failed workflow jobs get an automatic rerun after a hosted runner fault."""

import contextlib
import importlib.util
import io
from pathlib import Path
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("rerun", ROOT / "scripts/rerun-runner-failures.py")
rerun = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(rerun)
WORKFLOW = ROOT / ".github/workflows/rerun-runner-failures.yml"
HEAD = "a" * 40
NOT_ACQUIRED = "The job was not acquired by Runner of type hosted even after multiple attempts"
SUPERSEDED = "Canceling since a higher priority waiting request for repository-validation-pr-162 exists"


def run(**changes):
    value = {"id": 7, "event": "pull_request", "status": "completed", "conclusion": "failure",
             "run_attempt": 1, "head_sha": HEAD}
    value.update(changes)
    return value


def pull(**changes):
    value = {"number": 162, "state": "open", "head": {"sha": HEAD}}
    value.update(changes)
    return value


def job(job_id, name, conclusion):
    return {"id": job_id, "name": name, "conclusion": conclusion}


def notes(by_job):
    def annotations_for(job_id):
        return [{"message": message} for message in by_job.get(job_id, [])]
    return annotations_for


class DecideTest(unittest.TestCase):
    def test_reruns_the_single_job_that_got_no_runner(self):
        jobs = [job(1, "validation (ubuntu-24.04)", "success"), job(2, "validation (macos-26)", "cancelled")]
        result = rerun.decide(run(), pull(), jobs, notes({2: [NOT_ACQUIRED]}))
        self.assertEqual(result["action"], "rerun-job")
        self.assertEqual(result["path"], "actions/jobs/2/rerun")
        self.assertEqual(result["jobs"], ["validation (macos-26)"])

    def test_reruns_the_failed_jobs_when_more_than_one_got_no_runner(self):
        jobs = [job(1, "a", "cancelled"), job(2, "b", "failure")]
        result = rerun.decide(run(), pull(), jobs, notes({1: [NOT_ACQUIRED], 2: ["lost communication with the server"]}))
        self.assertEqual(result["action"], "rerun-failed-jobs")
        self.assertEqual(result["path"], "actions/runs/7/rerun-failed-jobs")

    def test_leaves_a_real_test_failure_alone(self):
        jobs = [job(1, "validation (macos-26)", "failure")]
        result = rerun.decide(run(), pull(), jobs, notes({1: ["Process completed with exit code 1."]}))
        self.assertEqual(result["action"], "skip")

    def test_leaves_a_run_that_a_newer_push_cancelled_alone(self):
        jobs = [job(1, "validation (macos-26)", "cancelled")]
        result = rerun.decide(run(conclusion="cancelled"), pull(), jobs, notes({1: [SUPERSEDED]}))
        self.assertEqual(result["action"], "skip")

    def test_skips_when_the_pull_request_head_moved(self):
        result = rerun.decide(run(), pull(head={"sha": "b" * 40}), [job(1, "x", "cancelled")],
                              notes({1: [NOT_ACQUIRED]}))
        self.assertEqual(result["reason"], "pull request #162 has a newer head")

    def test_checks_the_pull_request_head_for_a_pull_request_target_run(self):
        result = rerun.decide(run(event="pull_request_target"), pull(head={"sha": "b" * 40}),
                              [job(1, "x", "cancelled")], notes({1: [NOT_ACQUIRED]}))
        self.assertEqual(result["reason"], "pull request #162 has a newer head")

    def test_skips_a_closed_pull_request(self):
        result = rerun.decide(run(), pull(state="closed"), [], notes({}))
        self.assertEqual(result["reason"], "pull request #162 is closed")

    def test_skips_a_pull_request_run_without_a_known_pull_request(self):
        result = rerun.decide(run(), None, [], notes({}))
        self.assertEqual(result["action"], "skip")

    def test_stops_after_the_attempt_limit(self):
        result = rerun.decide(run(run_attempt=rerun.MAX_ATTEMPT + 1), pull(), [job(1, "x", "cancelled")],
                              notes({1: [NOT_ACQUIRED]}))
        self.assertIn("past the automatic rerun limit", result["reason"])

    def test_skips_successful_and_running_runs(self):
        self.assertEqual(rerun.decide(run(conclusion="success"), pull(), [], notes({}))["action"], "skip")
        self.assertEqual(rerun.decide(run(status="in_progress"), pull(), [], notes({}))["action"], "skip")

    def test_reruns_a_push_run_without_a_pull_request(self):
        result = rerun.decide(run(event="push"), None, [job(1, "x", "cancelled")], notes({1: [NOT_ACQUIRED]}))
        self.assertEqual(result["action"], "rerun-job")

    def test_skips_an_older_commit_when_only_the_newest_one_is_tested(self):
        jobs, found = [job(1, "x", "cancelled")], notes({1: [NOT_ACQUIRED]})
        result = rerun.decide(run(event="push"), None, jobs, found, "b" * 40)
        self.assertEqual((result["action"], "newer commit" in result["reason"]), ("skip", True))
        self.assertEqual(rerun.decide(run(event="push"), None, jobs, found, HEAD)["action"], "rerun-job")

    def test_reads_the_newest_commit_only_for_the_apple_silicon_workflow(self):
        self.assertTrue((ROOT / rerun.NEWEST_COMMIT_ONLY).is_file())
        for path, action in ((rerun.NEWEST_COMMIT_ONLY, "no rerun"), (".github/workflows/secret-scan.yml", "Would rerun x")):
            answers = {"repos/o/r/actions/runs/7": run(event="push", path=path), "repos/o/r": {"default_branch": "master"},
                       "repos/o/r/commits/master": {"sha": "b" * 40},
                       "repos/o/r/actions/runs/7/attempts/1/jobs?per_page=100": {"jobs": [job(1, "x", "cancelled")]},
                       "repos/o/r/check-runs/1/annotations?per_page=100": [{"message": NOT_ACQUIRED}]}
            output = io.StringIO()
            with mock.patch.object(rerun, "gh", answers.__getitem__), contextlib.redirect_stdout(output), \
                    mock.patch("sys.argv", ["rerun", "--repository", "o/r", "--run-id", "7"]):
                rerun.main()
            self.assertIn(action, output.getvalue())

    def test_reads_annotations_only_for_failed_jobs(self):
        asked = []

        def annotations_for(job_id):
            asked.append(job_id)
            return []
        rerun.decide(run(), pull(), [job(1, "x", "success"), job(2, "y", "failure")], annotations_for)
        self.assertEqual(asked, [2])


class ReportTest(unittest.TestCase):
    def test_report_says_whether_it_applied(self):
        result = {"action": "rerun-job", "jobs": ["validation (macos-26)"]}
        self.assertEqual(rerun.report(7, result, False), "Run 7: Would rerun validation (macos-26) (rerun-job).")
        self.assertEqual(rerun.report(7, result, True), "Run 7: Reran validation (macos-26) (rerun-job).")


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        self.text = WORKFLOW.read_text()

    def test_watches_the_required_checks_and_the_apple_silicon_run(self):
        for name in ("repository-validation", "secret-scan", "maintenance-policy", "macos-arm64"):
            self.assertIn(name, self.text)
            self.assertIn(f"name: {name}\n", (ROOT / f".github/workflows/{name}.yml").read_text())

    def test_only_a_workflow_run_event_applies_the_rerun(self):
        self.assertIn("APPLY: ${{ github.event_name == 'workflow_run' }}", self.text)

    def test_checks_out_only_the_trusted_default_branch(self):
        self.assertIn("ref: ${{ github.sha }}", self.text)
        self.assertIn("persist-credentials: false", self.text)
        self.assertNotIn("head_sha", self.text)
        self.assertNotIn("head_branch", self.text)


if __name__ == "__main__":
    unittest.main()
