#!/usr/bin/env python3
"""Offline branch race, credential-boundary and real JJ publication regressions."""

import importlib.util
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

from lib.temp import temporary_directory

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


candidate = load("candidate_test", ROOT / "scripts/check-mise-pins.py")
publisher = load("publisher_test", ROOT / "scripts/publish-maintenance-candidate.py")
sys.path.insert(0, str(ROOT / "tests"))
pins_test = load("pins_fixture", ROOT / "tests/test_mise_pins.py")
REPO = "owner/dotfiles"
LOGIN = "maintenance-test[bot]"
RUN = "123"
REAL_JJ = shutil.which("jj")
if REAL_JJ and shutil.which("mise"):
    REAL_JJ = subprocess.run(["mise", "which", "jj"], capture_output=True, text=True).stdout.strip() or REAL_JJ


class Fixture(unittest.TestCase):
    def setUp(self):
        context = temporary_directory()
        self.temp = Path(context.__enter__())
        self.addCleanup(context.__exit__, None, None, None)
        self.source = self.temp / "source"
        self.source.mkdir()
        self.bin = self.temp / "bin"
        self.bin.mkdir()
        config = self.temp / "jj-config.toml"
        config.write_text('[user]\nname = "test"\nemail = "test@users.noreply.github.com"\n')
        self.env = {**os.environ, "HOME": str(self.temp), "XDG_STATE_HOME": str(self.temp / "state"),
                    "XDG_CONFIG_HOME": str(self.temp / "config"), "JJ_CONFIG": str(config),
                    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_AUTHOR_NAME": "test", "GIT_COMMITTER_NAME": "test",
                    "GIT_AUTHOR_EMAIL": "test@users.noreply.github.com", "GIT_COMMITTER_EMAIL": "test@users.noreply.github.com",
                    "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}", "CHEZMOI_AUTOMATIC_UPDATES": "0"}
        environment = patch.dict(os.environ, self.env)
        environment.start()
        self.addCleanup(environment.stop)
        for path, text in {**pins_test.FIXTURE, pins_test.LOCK: pins_test.fixture_lock()}.items():
            destination = self.source / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(text)
        for path in (".gitignore", "scripts/check-public-files.py",
                     "dot_local/bin/executable_dotfiles-push", "dot_local/bin/executable_dotfiles-secret-scan"):
            destination = self.source / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / path, destination)
        self.git("init", "-q", "-b", "main")
        self.git("add", "--", "private_dot_config", ".gitignore", "scripts", "dot_local/bin")
        self.git("commit", "-qm", "test: fixture")
        self.base = self.git("rev-parse", "HEAD").strip()
        self.git("remote", "add", "origin", f"https://github.com/{REPO}.git")
        self.git("update-ref", "refs/remotes/origin/main", self.base)
        self.before = {path: (self.source / path).read_bytes() for path in candidate.PATHS}

    def git(self, *args):
        result = subprocess.run(["git", "-C", str(self.source), *args], env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def after(self):
        files = dict(self.before)
        files[pins_test.WORKSTATION] = files[pins_test.WORKSTATION].replace(b'node = "24.22.1"', b'node = "24.23.0"')
        files[pins_test.LOCK] = files[pins_test.LOCK].replace(b"24.22.1", b"24.23.0")
        return files

    def write_candidate(self, source=None):
        for path, data in self.after().items():
            (Path(source or self.source) / path).write_bytes(data)

    def tool(self, name, body):
        target = self.bin / name
        target.write_text(body)
        target.chmod(0o755)


class PublisherTests(Fixture):
    def pr(self, head=None, number=1):
        return {"number": number, "state": "open", "draft": False, "user": {"login": LOGIN},
                "base": {"ref": "main", "repo": {"full_name": REPO}},
                "head": {"ref": publisher.PREFIX + RUN, "sha": head or self.base, "repo": {"full_name": REPO}}}

    def test_owner_head_and_repository_are_required(self):
        publisher.check_owner(self.pr(), REPO, "main", LOGIN, self.base)
        for mutate in (lambda pr: pr["user"].update(login="person"),
                       lambda pr: pr["head"]["repo"].update(full_name="other/repo"),
                       lambda pr: pr["base"].update(ref="other"),
                       lambda pr: pr["head"].update(ref="human-branch"),
                       lambda pr: pr.update(draft=True),
                       lambda pr: pr["head"].update(sha="2" * 40)):
            pr = self.pr()
            mutate(pr)
            with self.assertRaises(ValueError):
                publisher.check_owner(pr, REPO, "main", LOGIN, self.base)

    def test_one_open_pr_and_pagination_limit(self):
        with patch.object(publisher, "api", return_value=[self.pr(), self.pr(number=2)]), self.assertRaisesRegex(ValueError, "multiple"):
            publisher.open_routine_prs(self.source, REPO)
        with patch.object(publisher, "api", return_value=[self.pr()] * 100), self.assertRaisesRegex(ValueError, "pagination"):
            publisher.open_routine_prs(self.source, REPO)

    def test_moved_base_stops_before_publication(self):
        self.write_candidate()
        with patch.object(publisher, "default_state", return_value=("main", "2" * 40)), patch.object(publisher, "run") as execute:
            with self.assertRaisesRegex(ValueError, "moved"):
                publisher.publish(self.source, REPO, self.base, LOGIN, RUN, "1")
            execute.assert_not_called()

    def test_auto_merge_requires_all_checks_and_freshness(self):
        rules = [{"type": "pull_request"}, {"type": "required_status_checks", "parameters": {
            "strict_required_status_checks_policy": True,
            "required_status_checks": [{"context": name} for name in publisher.REQUIRED_CHECKS]}}]
        with patch.object(publisher, "api", return_value=rules), patch.object(publisher, "run") as merge:
            publisher.request_merge(self.source, REPO, "main", "1", self.base, True)
            self.assertIn("--match-head-commit", merge.call_args.args)
            rules[1]["parameters"]["required_status_checks"].pop()
            with self.assertRaises(ValueError):
                publisher.request_merge(self.source, REPO, "main", "1", self.base, True)
            self.assertEqual(merge.call_count, 1)

    def test_branch_refresh_uses_expected_head_and_no_force_rewrite(self):
        with patch.object(publisher, "default_state", return_value=("main", self.base)), \
             patch.object(publisher, "open_routine_prs", return_value=[self.pr()]), \
             patch.object(publisher, "check_pr_source"), patch.object(publisher.candidate, "git") as git, patch.object(publisher, "api") as api:
            git.side_effect = lambda source, *args: (self.base + "\n").encode() if args[0] == "rev-parse" else \
                (f"https://github.com/{REPO}.git\n".encode() if args[0] == "remote" else (b"2" * 40 + b"\n" if args[0] == "merge-base" else b""))
            result = publisher.publish(self.source, REPO, self.base, LOGIN, RUN, "1", existing="1", expected_head=self.base)
            self.assertEqual(result["mode"], "refresh-requested")
            self.assertEqual(api.call_args.args[2:], ("PUT", {"expected_head_sha": self.base}))
            self.assertFalse(any("push" in call.args or "reset" in call.args for call in git.call_args_list))

    @unittest.skipUnless(REAL_JJ, "jj is required for the real publication transaction")
    def test_real_jj_guarded_push_pr_creation_and_failed_pr_recovery(self):
        self.write_candidate()
        real_jj = REAL_JJ
        trace = self.temp / "trace"
        self.tool("jj", '#!/bin/sh\nif [ "$1" = git ] && [ "$2" = push ]; then printf "push\\n" >> "$PUBLISH_TRACE"; exit 0; fi\nexec ' + shlex.quote(real_jj) + ' "$@"\n')
        self.tool("gitleaks", '#!/bin/sh\nprintf "scan\\n" >> "$PUBLISH_TRACE"\n')
        os.environ["PUBLISH_TRACE"] = str(trace)
        created = []
        saved = {}
        fail_pr = [True]

        def api(source, path, method="GET", body=None, missing=False):
            if path == f"repos/{REPO}":
                return {"default_branch": "main"}
            if path.endswith("git/ref/heads/main"):
                return {"object": {"sha": self.base}}
            if "/pulls?" in path:
                return []
            if path == "users/" + LOGIN:
                return {"login": LOGIN, "type": "Bot", "id": 1234}
            if path.endswith("git/ref/heads/" + publisher.PREFIX + RUN):
                return {"object": {"sha": saved["head"]}} if "head" in saved else None
            if "/commits/" in path:
                email = f"1234+{LOGIN}@users.noreply.github.com"
                return {"author": {"login": LOGIN}, "committer": {"login": LOGIN},
                        "commit": {"author": {"email": email}, "committer": {"email": email}}, "parents": [{"sha": self.base}]}
            if path.endswith("/pulls") and method == "POST":
                saved["head"] = candidate.git(source, "rev-parse", "refs/heads/" + publisher.PREFIX + RUN).decode().strip() if "head" not in saved else saved["head"]
                if fail_pr[0]:
                    fail_pr[0] = False
                    raise ValueError("injected PR creation failure")
                created.append(body)
                return self.pr(saved["head"])
            raise AssertionError((path, method))

        with patch.object(publisher, "api", side_effect=api):
            with self.assertRaisesRegex(ValueError, "injected"):
                publisher.publish(self.source, REPO, self.base, LOGIN, RUN, "1")
            self.assertEqual(trace.read_text().splitlines(), ["scan", "scan", "push"])
            self.assertEqual(self.git("show", "-s", "--format=%ae%x00%ce", saved["head"]).strip().split("\0"),
                             [f"1234+{LOGIN}@users.noreply.github.com"] * 2)
            # A workflow retry has a fresh base checkout and all the old branch objects.
            retry = self.temp / "retry"
            result = subprocess.run(["git", "clone", "--no-hardlinks", "--quiet", "--branch", "main", str(self.source), str(retry)], capture_output=True, env=self.env)
            self.assertEqual(result.returncode, 0, result.stderr)
            candidate.git(retry, "remote", "set-url", "origin", f"https://github.com/{REPO}.git")
            self.write_candidate(retry)
            actual_git = publisher.candidate.git
            def fetch_is_local(source, *args):
                return b"" if args[0] == "fetch" else actual_git(source, *args)
            with patch.object(publisher.candidate, "git", side_effect=fetch_is_local):
                result = publisher.publish(retry, REPO, self.base, LOGIN, RUN, "1")
            self.assertEqual(result["mode"], "created")
            self.assertEqual(len(created), 1)
            self.assertIn("| node | 24.22.1 | 24.23.0 |", created[0]["body"])
            committed = candidate.source_diff(retry, self.base, saved["head"])[1]
            self.assertEqual(committed, self.after())
            self.assertEqual(trace.read_text().count("push"), 1)

    def test_workflow_credential_boundaries_and_trusted_policy(self):
        workflow = (ROOT / ".github/workflows/safe-daily-updates.yml").read_text()
        prepare, publish = workflow.split("\n  publish:", 1)
        self.assertNotIn("APP_PRIVATE_KEY", prepare)
        self.assertNotRegex(workflow, r"(?m)^\s+contents:\s+write$")
        self.assertIn("permission-contents: write", publish)
        self.assertIn("permission-pull-requests: write", publish)
        self.assertLess(publish.index("Rebuild and check the candidate with read permissions"), publish.index("Mint a repository-scoped"))
        self.assertLess(publish.index("check-mise-pins.py"), publish.index("Mint a repository-scoped"))
        self.assertIn("default: false", prepare)
        self.assertIn("AUTO_MERGE: ${{ vars.DOTFILES_MAINTENANCE_AUTOMERGE == 'true' }}", publish)
        policy = (ROOT / ".github/workflows/maintenance-policy.yml").read_text()
        self.assertIn("pull_request_target:", policy)
        self.assertIn("ref: ${{ github.sha }}", policy)
        self.assertIn("--head \"$PR_HEAD\"", policy)
        self.assertIn("statuses: write", policy)
        self.assertNotIn("contents: write", policy)
        self.assertNotIn("secrets.", policy)
        self.assertNotIn("npm", policy)
        self.assertIn("scripts/check-mise-pins.py", policy)
        self.assertNotIn("checkout --", policy)
        # bash -e continues after a failed test before &&, so a guard must use if and exit.
        for text in (workflow, policy):
            self.assertNotRegex(text, r"(?m)^\s*\[[^\n]*\]\s*&&\s*\[[^\n]*\]\s*$")


class ReviewedUpdateTests(unittest.TestCase):
    def test_reviewed_apply_gates_and_receipt(self):
        with temporary_directory() as directory:
            root = Path(directory)
            source, tools = root / "source", root / "bin"
            source.mkdir()
            tools.mkdir()
            (source / ".chezmoidata.toml").write_text("[git]\n")
            lib = root / ".local/lib"
            lib.mkdir(parents=True)
            shutil.copy2(ROOT / "dot_local/private_lib/chezmoi-update-helpers.sh", lib / "chezmoi-update-helpers.sh")
            shutil.copytree(ROOT / "dot_local/private_lib/chezmoi", lib / "chezmoi")
            log = root / "calls"
            scripts = {
                "jj": '''#!/bin/sh
printf 'jj %s\n' "$*" >> "$REVIEW_LOG"
case " $* " in
  *' root '*) printf '%s\n' "$REVIEW_SOURCE" ;;
  *' diff -r @ --summary '*) [ "$REVIEW_DIRTY" != 1 ] || echo 'M local' ;;
  *' conflicts() & @ '*) [ "$REVIEW_CONFLICT" != 1 ] || echo conflict ;;
  *' diff --from trunk() --to @ '*) [ "$REVIEW_LOCAL_STACK" != 1 ] || echo 'M unmerged' ;;
  *' log -r trunk() '*) printf '1111111111111111111111111111111111111111' ;;
esac
exit 0
''',
                "jj-sync-trunk": '#!/bin/sh\necho sync >> "$REVIEW_LOG"\nexit "${REVIEW_SYNC_FAIL:-0}"\n',
                "chezmoi": '''#!/bin/sh
case "$1" in
  data) echo '{"profile":"standard"}' ;;
  *) printf 'apply %s force=%s\n' "$*" "${CHEZMOI_FORCE_UPDATE:-unset}" >> "$REVIEW_LOG"; exit "${REVIEW_APPLY_FAIL:-0}" ;;
esac
''',
                "chezmoi-health-check": '#!/bin/sh\necho health >> "$REVIEW_LOG"\nexit "${REVIEW_HEALTH_FAIL:-0}"\n',
            }
            for name, body in scripts.items():
                path = tools / name
                path.write_text(body)
                path.chmod(0o755)
            env = {**os.environ, "HOME": str(root), "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
                   "CHEZMOI_SOURCE_DIR": str(source), "CHEZMOI_DIR": str(source), "XDG_STATE_HOME": str(root / "state"),
                   "REVIEW_LOG": str(log), "REVIEW_SOURCE": str(source), "REVIEW_DIRTY": "0", "REVIEW_CONFLICT": "0", "REVIEW_LOCAL_STACK": "0"}
            command = ["bash", str(ROOT / "dot_local/bin/executable_czu"), "--reviewed"]
            result = subprocess.run(command, env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            receipt = root / "state/chezmoi-maintenance/last-reviewed-update.json"
            prior = receipt.read_bytes()
            self.assertEqual(json.loads(prior)["revision"], "1" * 40)
            self.assertEqual(receipt.stat().st_mode & 0o777, 0o600)
            self.assertIn("force=unset", log.read_text())
            for changes, forbidden in (({"REVIEW_DIRTY": "1"}, "sync"), ({"REVIEW_SYNC_FAIL": "1"}, "apply"),
                                       ({"REVIEW_CONFLICT": "1"}, "apply"), ({"REVIEW_LOCAL_STACK": "1"}, "apply"),
                                       ({"REVIEW_APPLY_FAIL": "1"}, "health"), ({"REVIEW_HEALTH_FAIL": "1"}, None)):
                log.write_text("")
                result = subprocess.run(command, env={**env, **changes}, capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                if forbidden:
                    self.assertNotIn(forbidden, log.read_text())
                self.assertEqual(receipt.read_bytes(), prior)
            log.write_text("")
            result = subprocess.run([*command, "--dry-run"], env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(log.read_text(), "")


if __name__ == "__main__":
    program = unittest.main(exit=False)
    if not program.result.wasSuccessful():
        sys.exit(1)
    sys.exit(77 if program.result.skipped else 0)
