#!/usr/bin/env python3
"""Rerun the jobs of a workflow run that failed because GitHub had no hosted runner for them."""

import argparse
import json
import subprocess

RUNNER_FAULTS = (
    "was not acquired by Runner",
    "lost communication with the server",
    "The runner has received a shutdown signal",
)
FAILED = {"failure", "cancelled"}
PULL_REQUEST_EVENTS = {"pull_request", "pull_request_target"}
MAX_ATTEMPT = 2
NEWEST_COMMIT_ONLY = ".github/workflows/macos-arm64.yml"


def gh(path, method="GET"):
    result = subprocess.run(["gh", "api", "--hostname", "github.com", "--method", method, path],
                            capture_output=True, text=True, check=False)
    if result.returncode:
        raise SystemExit(f"gh api {method} {path} failed: {result.stderr.strip()}")
    return json.loads(result.stdout or "null")


def runner_fault(annotations):
    return any(fault in (note.get("message") or "") for note in annotations for fault in RUNNER_FAULTS)


def blocked_reason(run, pull, tip):
    if run["status"] != "completed":
        return "the run has not completed"
    if run["conclusion"] not in FAILED:
        return f"the run concluded {run['conclusion']}"
    if run["run_attempt"] > MAX_ATTEMPT:
        return f"attempt {run['run_attempt']} is past the automatic rerun limit of {MAX_ATTEMPT}"
    if run["event"] in PULL_REQUEST_EVENTS:
        if pull is None:
            return "the run has no single pull request in this repository"
        if pull["state"] != "open":
            return f"pull request #{pull['number']} is {pull['state']}"
        if pull["head"]["sha"] != run["head_sha"]:
            return f"pull request #{pull['number']} has a newer head"
    if tip and tip != run["head_sha"]:
        return "the default branch has a newer commit, and a rerun would cancel its run"
    return None


def decide(run, pull, jobs, annotations_for, tip=None):
    reason = blocked_reason(run, pull, tip)
    if reason:
        return {"action": "skip", "reason": reason, "jobs": []}
    faulty = [job for job in jobs if job["conclusion"] in FAILED and runner_fault(annotations_for(job["id"]))]
    names = [job["name"] for job in faulty]
    if not faulty:
        return {"action": "skip", "reason": "no failed job shows a hosted runner fault", "jobs": []}
    if len(faulty) == 1:
        return {"action": "rerun-job", "path": f"actions/jobs/{faulty[0]['id']}/rerun", "jobs": names}
    return {"action": "rerun-failed-jobs", "path": f"actions/runs/{run['id']}/rerun-failed-jobs", "jobs": names}


def report(run_id, result, applied):
    if result["action"] == "skip":
        return f"Run {run_id}: no rerun ({result['reason']})."
    verb = "Reran" if applied else "Would rerun"
    return f"Run {run_id}: {verb} {', '.join(result['jobs'])} ({result['action']})."


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--run-id", required=True, type=int)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--summary")
    args = parser.parse_args()
    base = f"repos/{args.repository}"
    run = gh(f"{base}/actions/runs/{args.run_id}")
    numbers = [pull["number"] for pull in run.get("pull_requests") or []]
    pull = gh(f"{base}/pulls/{numbers[0]}") if run["event"] in PULL_REQUEST_EVENTS and len(numbers) == 1 else None
    tip = None
    if run["path"].split("@")[0] == NEWEST_COMMIT_ONLY:
        tip = gh(f"{base}/commits/{gh(base)['default_branch']}")["sha"]
    jobs = gh(f"{base}/actions/runs/{args.run_id}/attempts/{run['run_attempt']}/jobs?per_page=100")["jobs"]
    result = decide(run, pull, jobs, lambda job_id: gh(f"{base}/check-runs/{job_id}/annotations?per_page=100"), tip)
    applied = args.apply and result["action"] != "skip"
    if applied:
        gh(f"{base}/{result['path']}", method="POST")
    line = report(args.run_id, result, applied)
    print(line)
    if args.summary:
        with open(args.summary, "a", encoding="utf-8") as summary:
            summary.write(line + "\n")


if __name__ == "__main__":
    main()
