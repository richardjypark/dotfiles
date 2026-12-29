#!/usr/bin/env python3
"""The GitHub text scanner reports only rules and locations, also for the private names of a local list."""

import contextlib
import datetime
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock
import zipfile

from lib.temp import temporary_directory

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("scan_github_text", ROOT / "scripts/scan-github-text.py")
scanner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(scanner)
REPO = "owner/repo"
SECRET = "sk-or" + "-v1-" + "0f" * 32
SCRIPT = ROOT / "scripts/scan-github-text.py"
PUBLIC = "richardjypark/dotfiles"
PAGE = f"https://github.com/{PUBLIC}"
OLD, NEW = "2026-12-20T10:00:00Z", "2026-12-25T10:00:00Z"
NAMES = "grey-wagtail\nred-owl\n"


def zipped(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    return buffer.getvalue()


class FakeGitHub:
    def __init__(self, runs=(), logs=None):
        self.runs, self.logs, self.paths = list(runs), logs or {}, []

    def pages(self, path):
        self.paths.append(path)
        if "/issues?" in path:
            return [{"number": 7, "html_url": f"https://github.com/{REPO}/issues/7", "title": "Leak", "body": f"key={SECRET}"},
                    {"number": 8, "html_url": f"https://github.com/{REPO}/pull/8", "title": "Empty", "body": None}]
        if "/issues/comments?" in path:
            return [{"id": 31, "html_url": f"https://github.com/{REPO}/issues/7#issuecomment-31", "body": "ok"}]
        if "/actions/runs?" in path:
            return self.runs
        return []

    def fetch(self, path):
        self.paths.append(path)
        return self.logs.get(path)


class ScanGitHubTextTest(unittest.TestCase):
    def setUp(self):
        context = temporary_directory()
        self.temp = Path(context.__enter__())
        self.addCleanup(context.__exit__, None, None, None)
        self.out = self.temp / "work"

    def fake_gitleaks(self, findings):
        path = self.temp / "gitleaks"
        path.write_text("#!/bin/sh\ncat <<'EOF'\n" + json.dumps(findings) + "\nEOF\n")
        path.chmod(0o755)
        return str(path)

    def test_text_items_map_to_their_github_pages(self):
        self.out.mkdir()
        index = scanner.collect_text(FakeGitHub().pages, REPO, self.out)
        self.assertEqual(index["issues/7.txt"], f"https://github.com/{REPO}/issues/7")
        self.assertEqual(index["issue-comments/31.txt"], f"https://github.com/{REPO}/issues/7#issuecomment-31")
        self.assertEqual((self.out / "issues/8.txt").read_text(), "Empty\n")
        self.assertIn(SECRET, (self.out / "issues/7.txt").read_text())

    def test_logs_skip_this_run_running_runs_and_missing_logs(self):
        runs = [{"id": 1, "status": "completed", "html_url": "https://example.invalid/runs/1"},
                {"id": 2, "status": "completed", "html_url": "https://example.invalid/runs/2"},
                {"id": 3, "status": "in_progress", "html_url": "https://example.invalid/runs/3"},
                {"id": 4, "status": "completed", "html_url": "https://example.invalid/runs/4"}]
        logs = {f"repos/{REPO}/actions/runs/1/logs": zipped({"build/1_step.txt": "hello", "../../escape.txt": "x"})}
        github = FakeGitHub(runs, logs)
        self.out.mkdir()
        index, count = scanner.collect_logs(github.pages, github.fetch, REPO, self.out, datetime.date(2026, 12, 5), "2",
                                            datetime.date(2026, 12, 7))
        self.assertEqual(count, 1)
        self.assertEqual(set(index.values()), {"https://example.invalid/runs/1"})
        self.assertNotIn(f"repos/{REPO}/actions/runs/2/logs", github.paths)
        self.assertNotIn(f"repos/{REPO}/actions/runs/3/logs", github.paths)
        for name in index:
            self.assertTrue((self.out / name).resolve().is_relative_to(self.out.resolve()), name)
        self.assertFalse((self.temp / "escape.txt").exists())
        self.assertEqual([path.split("created=")[1] for path in github.paths[:3]], ["2026-12-05", "2026-12-06", "%3E%3D2026-12-07"])
        self.assertEqual(github.paths.count(f"repos/{REPO}/actions/runs/1/logs"), 1)

    def test_skipped_runs_are_not_downloaded_and_every_other_run_is(self):
        runs = [{"id": number, "status": "completed", "conclusion": "skipped" if number % 3 == 0 else "failure",
                 "html_url": f"https://example.invalid/runs/{number}"} for number in range(1, 41)]
        logs = {f"repos/{REPO}/actions/runs/{run['id']}/logs": zipped({"a.txt": str(run["id"])}) for run in runs}
        github = FakeGitHub(runs, logs)
        self.out.mkdir()
        index, count = scanner.collect_logs(github.pages, github.fetch, REPO, self.out, datetime.date(2026, 12, 5), "",
                                            datetime.date(2026, 12, 5))
        wanted = {run["html_url"] for run in runs if run["conclusion"] != "skipped"}
        self.assertEqual((count, set(index.values()), len(github.paths)), (len(wanted), wanted, len(wanted) + 1))
        for name, url in index.items():
            self.assertEqual((self.out / name).read_text(), url.rsplit("/", 1)[1])

    def test_a_day_with_too_many_runs_stops_the_scan(self):
        github = FakeGitHub([{"id": number, "status": "completed", "conclusion": "skipped"} for number in range(1000)])
        with self.assertRaisesRegex(SystemExit, "would not be complete"):
            scanner.collect_logs(github.pages, github.fetch, REPO, self.out, datetime.date(2026, 12, 5), "", datetime.date(2026, 12, 5))

    def test_a_refused_download_is_tried_again_and_then_stops_the_scan(self):
        refused = subprocess.CompletedProcess([], 1, b"", b"gh: API rate limit exceeded (HTTP 403)")
        passed = subprocess.CompletedProcess([], 0, zipped({"a.txt": "x"}), b"")
        runs = [{"id": 1, "status": "completed", "conclusion": "success", "html_url": "https://example.invalid/runs/1"}]
        for answers, complete in (([refused, passed], True), ([refused] * 4, False)):
            out = self.temp / f"work-{complete}"
            with mock.patch.object(scanner.subprocess, "run", side_effect=answers) as calls, \
                    mock.patch.object(scanner.time, "sleep"), contextlib.redirect_stdout(io.StringIO()):
                collect = lambda: scanner.collect_logs(FakeGitHub(runs).pages, scanner.api_bytes, REPO, out,
                                                       datetime.date(2026, 12, 5), "", datetime.date(2026, 12, 5))
                if complete:
                    self.assertEqual(collect()[1], 1)
                else:
                    self.assertRaisesRegex(SystemExit, "failed with status 1", collect)
            self.assertEqual(calls.call_count, len(answers))

    def test_report_names_rules_and_locations_only(self):
        findings = [{"RuleID": "openrouter-api-key", "File": "./issues/7.txt", "StartLine": 1, "Secret": SECRET, "Match": SECRET},
                    {"RuleID": "openrouter-api-key", "File": "issues/7.txt", "StartLine": 1, "Secret": SECRET},
                    {"RuleID": "private-key", "File": "other.txt", "StartLine": 3}]
        lines = scanner.report(findings, {"issues/7.txt": "https://github.com/owner/repo/issues/7"})
        self.assertEqual(lines, ["openrouter-api-key: https://github.com/owner/repo/issues/7 (line 1)",
                                 "private-key: an unknown file (line 3)"])
        self.assertNotIn(SECRET, "\n".join(lines))

    def test_run_fails_on_a_finding_and_prints_no_text(self):
        gitleaks = self.fake_gitleaks([{"RuleID": "openrouter-api-key", "File": "issues/7.txt", "StartLine": 1, "Secret": "REDACTED"}])
        github = FakeGitHub()
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            status = scanner.run(REPO, 8, gitleaks, ROOT / ".gitleaks.toml", self.out, github.pages, github.fetch,
                                 today=datetime.date(2026, 12, 13))
        self.assertEqual(status, 1)
        self.assertIn("FINDING openrouter-api-key: https://github.com/owner/repo/issues/7 (line 1)", output.getvalue())
        self.assertIn("since 2026-12-05", output.getvalue())
        self.assertNotIn(SECRET, output.getvalue())

    def test_run_passes_without_findings(self):
        github = FakeGitHub()
        with contextlib.redirect_stdout(io.StringIO()) as output:
            status = scanner.run(REPO, 8, self.fake_gitleaks([]), ROOT / ".gitleaks.toml", self.out, github.pages, github.fetch)
        self.assertEqual(status, 0)
        self.assertIn("Findings: 0.", output.getvalue())

    def test_run_refuses_a_used_work_directory_and_a_bad_repository(self):
        self.out.mkdir()
        (self.out / "old.txt").write_text("x")
        github = FakeGitHub()
        with self.assertRaisesRegex(SystemExit, "new or empty"):
            scanner.run(REPO, 8, self.fake_gitleaks([]), ROOT / ".gitleaks.toml", self.out, github.pages, github.fetch)
        with self.assertRaisesRegex(SystemExit, "OWNER/NAME"):
            scanner.run("not a repo", 8, self.fake_gitleaks([]), ROOT / ".gitleaks.toml", self.temp / "new", github.pages, github.fetch)


class PrivateNameScanTest(unittest.TestCase):
    """With --private-names, a computer with the list checks new text, branch names and commits."""

    def setUp(self):
        context = temporary_directory()
        self.temp = Path(context.__enter__())
        self.addCleanup(context.__exit__, None, None, None)
        self.state = self.temp / "state/chezmoi-maintenance/github-text-scan.json"
        self.rules = scanner.guard.read_names(NAMES)
        self.env = {**os.environ, "HOME": str(self.temp), "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
        self.remote, self.work, self.clone = (self.temp / name for name in ("remote", "work", "clone"))
        self.git(self.temp, "init", "-q", "--bare", "-b", "master", str(self.remote))
        self.git(self.temp, "init", "-q", "-b", "master", str(self.work))
        self.base = self.commit("see red-owl", "master", date=OLD)
        self.git(self.temp, "clone", "-q", str(self.remote), str(self.clone))
        self.answers = {"branches": [self.branch("master", self.base)]}

    def git(self, folder, *args, **env):
        return subprocess.run(["git", "-C", str(folder), *args], env={**self.env, **env}, check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, text, reference, date=NEW, message="test: fixture"):
        """Push one commit from another computer, so that the clone does not have it."""
        (self.work / "notes.txt").write_text(text + "\n")
        self.git(self.work, "add", "notes.txt")
        identity = {f"GIT_{role}_{part}": value for role in ("AUTHOR", "COMMITTER") for part, value in
                    (("NAME", "test"), ("EMAIL", "test@users.noreply.github.com"), ("DATE", date))}
        self.git(self.work, "commit", "-q", "--allow-empty", "-m", message, **identity)
        self.git(self.work, "push", "-q", str(self.remote), f"HEAD:refs/{'' if reference.startswith('pull/') else 'heads/'}{reference}")
        return self.git(self.work, "rev-parse", "HEAD")

    def branch(self, name, commit):
        return {"name": name, "commit": {"sha": commit}}

    def item(self, page, created=NEW, updated=None, login="richardjypark", kind="User", **fields):
        return {"html_url": f"{PAGE}/{page}", "created_at": created, "updated_at": updated or created,
                "user": {"login": login, "type": kind}, "title": "", "body": "", **fields}

    def pull(self, number, reference="fix/example", commit=None, **fields):
        return self.item(f"pull/{number}", number=number, head={"ref": reference, "sha": commit or self.base}, **fields)

    def pages(self, path):
        self.assertTrue(path.startswith(f"repos/{PUBLIC}/"), path)
        self.paths.append(path)
        return self.answers.get(path[len(f"repos/{PUBLIC}/"):].split("?")[0], [])

    def scan(self, now="2026-12-26T12:00:00Z"):
        self.paths = []
        with contextlib.redirect_stdout(io.StringIO()) as output:
            status = scanner.scan_private_names(self.rules, self.clone, self.state,
                                                scanner.datetime.datetime.strptime(now, scanner.TIME), self.pages)
        findings = [line for line in output.getvalue().splitlines() if line.startswith("FINDING ")]
        self.assertEqual(self.rules.find(output.getvalue()), [])
        self.assertEqual((status, json.loads(self.state.read_text())["findings"]), (int(bool(findings)), len(findings)))
        return findings

    def test_a_name_is_found_in_each_place(self):
        page = f"{PAGE}/pull/7"
        cases = {f"title of {page} line 1": ("issues", self.pull(7, title="fix: red owl")),
                 f"text of {page} line 2": ("issues", self.pull(7, body="first\nfor Red_Owl")),
                 f"{PAGE}/issues/7#issuecomment-31 line 1": ("issues/comments", self.item("issues/7#issuecomment-31", body="red-owl")),
                 f"{PAGE}/pull/7#discussion_r5 line 1": ("pulls/comments", self.item("pull/7#discussion_r5", body="red-owl")),
                 f"{PAGE}/commit/1#comment-4 line 1": ("comments", self.item("commit/1#comment-4", body="red-owl")),
                 f"branch name of {page} line 1": ("pulls", self.pull(7, reference="fix/red-owl")),
                 "branch name on GitHub line 1": ("branches", self.branch("red_owl", self.base))}
        for place, (path, item) in cases.items():
            with self.subTest(place=place):
                before = self.answers.get(path, [])
                self.answers[path] = [*before, item]
                self.state.unlink(missing_ok=True)
                self.assertEqual(self.scan(), [f"FINDING Private name (list line 2): {place}"])
                self.answers[path] = before
        review = {**self.item("pull/7#pullrequestreview-9", body="GreyWagtail"), "submitted_at": NEW}
        del review["created_at"], review["updated_at"]
        self.answers.update({"pulls": [self.pull(7, created=OLD, updated=NEW)], "pulls/7/reviews": [review]})
        self.state.unlink()
        self.assertEqual(self.scan(), [f"FINDING Private name (list line 1): {PAGE}/pull/7#pullrequestreview-9 line 1"])

    def test_text_and_commits_from_before_the_start_are_ignored(self):
        old = self.pull(3, created=OLD, updated=NEW, title="red-owl", body="red-owl", reference="fix/red-owl")
        self.answers.update({"issues": [old], "pulls": [old], "issues/comments": [self.item("x", created=OLD, body="red-owl")]})
        self.assertEqual(self.scan(), [])
        self.answers["issues/comments"].append(self.item("pull/3#issuecomment-8", body="red-owl"))
        self.state.unlink()
        self.assertEqual(self.scan(), [f"FINDING Private name (list line 2): {PAGE}/pull/3#issuecomment-8 line 1"])

    def test_new_commits_of_branches_and_closed_pull_requests_are_fetched_and_checked_once(self):
        closed = self.commit("clean", "pull/5/head", message="test: for red-owl")
        self.git(self.work, "reset", "-q", "--hard", self.base)
        first = self.commit("now grey-wagtail", "fix/example")
        second = self.commit("clean", "fix/example")
        self.answers["branches"].append(self.branch("fix/example", second))
        self.answers["pulls"] = [self.pull(5, commit=closed)]
        self.assertEqual(self.scan(), [f'FINDING Private name (list line 1): Commit {first[:12]}, "notes.txt" line 1',
                                       f"FINDING Private name (list line 2): Commit {closed[:12]}, message line 1"])
        self.assertEqual(self.git(self.clone, "for-each-ref", "refs/remotes/origin/fix", "refs/pull"), "")
        self.assertEqual(self.scan(), [])
        late = self.commit("red-owl again", "fix/example", date=OLD)
        self.answers["branches"][-1] = self.branch("fix/example", late)
        self.assertEqual(self.scan(), [f'FINDING Private name (list line 2): Commit {late[:12]}, "notes.txt" line 1'])

    def test_a_clone_without_the_last_checked_commits_starts_again(self):
        self.state.parent.mkdir(parents=True)
        self.state.write_text(json.dumps({"startedAt": NEW, "heads": ["1" * 40], "findings": 0}))
        commit = self.commit("see red-owl again", "master")
        self.answers["branches"] = [self.branch("master", commit)]
        self.assertEqual(self.scan(), [f'FINDING Private name (list line 2): Commit {commit[:12]}, "notes.txt" line 1'])

    def test_a_second_scan_reads_only_what_changed_after_the_first(self):
        self.answers["issues"] = [self.item("issues/9", created="2026-12-26T09:00:00Z", title="red-owl")]
        self.assertEqual(len(self.scan("2026-12-26T12:00:00Z")), 1)
        self.assertIn(f"since={scanner.START}", self.paths[1])
        self.assertEqual(self.scan("2027-01-02T12:00:00Z"), [])
        self.assertIn("since=2026-12-26T11:00:00Z", self.paths[1])

    def test_a_scan_that_does_not_complete_keeps_the_last_result(self):
        self.scan()
        before = self.state.read_text()
        self.answers["branches"] = [self.branch("fix/gone", "1" * 40)]
        with self.assertRaisesRegex(scanner.guard.CheckError, "Git fetch failed"):
            self.scan("2027-01-02T12:00:00Z")
        self.commit("clean", "fix/moved")
        self.answers["branches"] = [self.branch("fix/moved", "1" * 40)]
        with self.assertRaisesRegex(scanner.guard.CheckError, "changed during the scan"):
            self.scan("2027-01-02T12:00:00Z")
        self.assertEqual(self.state.read_text(), before)

    def test_status_reports_age_and_findings(self):
        now = scanner.datetime.datetime(2027, 1, 4, 12)
        for text, expected in ((None, "did not run"), ("not JSON", "did not run"),
                               ({"startedAt": "2026-12-26T12:00:00Z", "findings": 0}, "9 days old"),
                               ({"startedAt": "2026-12-28T12:00:00Z", "findings": 2}, "2 finding(s)"),
                               ({"startedAt": "2026-12-27T12:00:00Z", "findings": 0}, None)):
            with self.subTest(expected=expected):
                self.state.parent.mkdir(parents=True, exist_ok=True)
                self.state.unlink(missing_ok=True)
                if text:
                    self.state.write_text(text if isinstance(text, str) else json.dumps(text))
                with contextlib.redirect_stdout(io.StringIO()) as output:
                    result = scanner.status(self.state, now)
                self.assertEqual(result, int(bool(expected)), output.getvalue())
                self.assertIn(expected or "was checked", output.getvalue())

    def command(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, timeout=60,
                              env={**self.env, "XDG_STATE_HOME": str(self.temp / "state"),
                                   "PATH": f"{self.temp / 'bin'}{os.pathsep}{os.environ['PATH']}"})

    def test_the_command_needs_the_list_and_runs_once_a_week(self):
        gh = self.temp / "bin/gh"
        gh.parent.mkdir()
        gh.write_text(f'#!/bin/sh\necho call >> "{self.temp}/calls"\necho "for red-owl" >&2\nexit 9\n')
        gh.chmod(0o755)
        result = self.command("--private-names")
        self.assertEqual((result.returncode, (self.temp / "calls").exists()), (2, False))
        self.assertIn("no private name list", result.stderr)
        names = self.temp / ".config/dotfiles/private-names.txt"
        names.parent.mkdir(parents=True)
        names.write_text(NAMES)
        names.chmod(0o600)
        self.state.parent.mkdir(parents=True)
        for days, calls in ((5, 0), (6, 1)):
            started = scanner.datetime.datetime.now(scanner.datetime.timezone.utc) - scanner.datetime.timedelta(days=days, minutes=5)
            self.state.write_text(json.dumps({"startedAt": started.strftime(scanner.TIME), "heads": [], "findings": 0}))
            result = self.command("--private-names", "--weekly")
            done = (self.temp / "calls").read_text().count("call") if (self.temp / "calls").exists() else 0
            self.assertEqual((bool(result.returncode), done), (bool(calls), calls), result.stderr)
            self.assertNotIn("red-owl", result.stdout + result.stderr)
        gh.write_text("#!/bin/sh\necho red-owl\n")
        result = self.command("--private-names")
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertEqual(result.stderr, "ERROR: the check of GitHub text did not complete (JSONDecodeError)\n")

    def test_the_weekly_job_checks_general_rules_for_the_owner_and_the_bots(self):
        label = "blue_heron" + "_ed25519"
        self.answers["issues"] = [self.item("issues/1", title=f"see {label}"), self.item("issues/2", title=f"see {label}", login="other"),
                                  self.item("issues/3", body=label, login="helper[bot]", kind="Bot"), self.item("issues/4", title="red-owl")]
        for issue in self.answers["issues"]:
            issue["number"] = int(issue["html_url"].rsplit("/", 1)[1])
        gitleaks = self.temp / "gitleaks"
        gitleaks.write_text("#!/bin/sh\necho '[]'\n")
        gitleaks.chmod(0o755)
        self.paths = []
        with contextlib.redirect_stdout(io.StringIO()) as output:
            status = scanner.run(PUBLIC, 8, str(gitleaks), ROOT / ".gitleaks.toml", self.temp / "text", self.pages, lambda path: None,
                                 today=scanner.datetime.date(2026, 12, 30))
        self.assertEqual(status, 1)
        self.assertEqual([line for line in output.getvalue().splitlines() if line.startswith("FINDING ")], [
            f"FINDING SSH key file name with a label: text of {PAGE}/issues/3 line 1",
            f"FINDING SSH key file name with a label: title of {PAGE}/issues/1 line 1"])
        self.assertNotIn(label, output.getvalue())


if __name__ == "__main__":
    unittest.main()
