#!/usr/bin/env python3
"""The GitHub text scanner collects issue, comment and log text and reports only rules and locations."""

import contextlib
import datetime
import importlib.util
import io
import json
from pathlib import Path
import unittest
import zipfile

from lib.temp import temporary_directory

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("scan_github_text", ROOT / "scripts/scan-github-text.py")
scanner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(scanner)
REPO = "owner/repo"
SECRET = "sk-or" + "-v1-" + "0f" * 32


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
        index, count = scanner.collect_logs(github.pages, github.fetch, REPO, self.out, datetime.date(2026, 12, 5), "2")
        self.assertEqual(count, 1)
        self.assertEqual(set(index.values()), {"https://example.invalid/runs/1"})
        self.assertNotIn(f"repos/{REPO}/actions/runs/2/logs", github.paths)
        self.assertNotIn(f"repos/{REPO}/actions/runs/3/logs", github.paths)
        for name in index:
            self.assertTrue((self.out / name).resolve().is_relative_to(self.out.resolve()), name)
        self.assertFalse((self.temp / "escape.txt").exists())
        self.assertIn("created=%3E%3D2026-12-05", github.paths[0])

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


if __name__ == "__main__":
    unittest.main()
