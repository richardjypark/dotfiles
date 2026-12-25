#!/usr/bin/env python3
"""Behavior checks for the multi-agent run contract in scripts/agent-run.py."""

import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

from lib.temp import temporary_directory

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/agent-run.py"
GIT_ENV = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
           "GIT_AUTHOR_NAME": "test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
           "GIT_COMMITTER_NAME": "test", "GIT_COMMITTER_EMAIL": "test@example.invalid"}


class AgentRunCase(unittest.TestCase):
    def setUp(self):
        context = temporary_directory()
        self.repo = Path(context.__enter__()).resolve() / "repo"
        self.addCleanup(context.__exit__, None, None, None)
        self.env = {**{key: value for key, value in os.environ.items() if not key.startswith("GIT_")}, **GIT_ENV}
        (self.repo / "tests").mkdir(parents=True)
        self.git("init", "-q")
        self.write(".gitignore", "/.agent-runs/\n")
        self.write("app.txt", "one\n")
        self.write("tests/ok.py", "print('checked')\n")
        self.write("tests/bad.py", "raise SystemExit(3)\n")
        self.write("tests/edits.py", "open('app.txt', 'a').write('more\\n')\n")
        self.commit("base")
        self.git("update-ref", "refs/remotes/origin/master", "HEAD")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], env=self.env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-qm", message)

    def write(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def call(self, *args, expect=0, stdin="", **env):
        result = subprocess.run([sys.executable, str(SCRIPT), *args], cwd=self.repo, env={**self.env, **env},
                                input=stdin, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, expect, result.stdout + result.stderr)
        return result.stdout + result.stderr


class RunContractTest(AgentRunCase):
    def start(self, **changes):
        folder = self.repo / self.call("new", "demo").strip()
        self.run_name = folder.name
        spec = {"objective": "Add a line", "scope": ["app.txt"], "out_of_scope": [], "criteria": {"AC1": "It has two"},
                "checks": ["python3 tests/ok.py"], "max_changed_lines": 50, **changes}
        (folder / "spec.json").write_text(json.dumps(spec))
        self.write("app.txt", "one\ntwo\n")

    def status(self, expect=1):
        return self.call("status", self.run_name, expect=expect)

    def run_id(self, expect=1):
        return self.status(expect=expect).split("id: ", 1)[1].split("\n", 1)[0]

    def check(self, *command, expect=0):
        return self.call("run", self.run_name, "--", *(command or ("python3", "tests/ok.py")), expect=expect)

    def verdict(self, result="pass", expect=0, prompt=True, **changes):
        if prompt:
            self.call("verify", self.run_name)
        value = {"id": self.run_id(),
                 "criteria": {"AC1": {"result": result, "evidence": "app.txt:2"}},
                 "fixes": [] if result == "pass" else ["app.txt:2 is wrong"], "unverified": ["Linux"], **changes}
        return self.call("verdict", self.run_name, stdin=json.dumps(value), expect=expect)

    def test_complete_run_gives_a_packet_that_survives_the_commit(self):
        self.start()
        self.assertIn("no result for `python3 tests/ok.py`", self.status())
        self.check()
        self.assertIn("next: get the verifier prompt", self.status())
        self.verdict()
        self.assertIn("next: print the review packet", self.status(expect=0))
        self.commit("change")
        packet = self.call("packet", self.run_name)
        for text in ("## Review packet", "- `app.txt`", "AC1: It has two (app.txt:2)", "- Linux",
                     "`python3 tests/ok.py`: exit 0", '<!-- agent-run-scope ["app.txt"] -->'):
            self.assertIn(text, packet)

    def test_an_edit_makes_the_results_and_the_verdict_stale(self):
        self.start()
        self.check()
        self.verdict()
        self.write("app.txt", "one\ntwo\nthree\n")
        status = self.status()
        self.assertIn("no result for", status)
        self.assertIn("no verdict on these files", status)
        self.assertNotIn("verifier prompt", status)
        self.assertIn("not ready", self.call("packet", self.run_name, expect=2))

    def test_untracked_file_outside_the_scope_stops_the_packet(self):
        self.start()
        self.write("app.txt.bak", "copy\n")
        self.check()
        self.assertIn("app.txt.bak is outside the scope", self.status())
        self.assertIn("not useful while a check is open", self.call("verify", self.run_name, expect=2))

    def test_file_names_are_compared_exactly(self):
        self.start()
        self.write(" app.txt", "copy\n")
        self.assertIn(" app.txt is outside the scope", self.status().replace("open: ", ""))

    def test_failed_check_and_large_diff_stop_a_pass(self):
        self.start(checks=["python3 tests/bad.py"], max_changed_lines=0)
        self.check("python3", "tests/bad.py", expect=3)
        problems = self.call("verify", self.run_name, expect=2)
        self.assertIn("failed with exit 3", problems)
        self.assertIn("more than max_changed_lines", problems)

    def test_check_that_edits_files_does_not_count(self):
        self.start(checks=["python3 tests/edits.py"])
        self.assertIn("files changed during the check", self.check("python3", "tests/edits.py", expect=2))
        self.assertIn("no result for", self.status())

    def test_only_check_commands_run(self):
        self.start()
        for command in (["chezmoi", "apply"], ["rm", "-rf", "app.txt"], ["bash", "-c", "true"],
                        ["python3", "tests/../app.py"], ["git", "push"], ["chezmoi", "diff", "--no-pager"], ["shellcheck", "/etc/hosts"],
                        ["bash", "-n", "~/.profile"]):
            with self.subTest(command=command):
                self.assertIn("not an approved check form", self.check(*command, expect=2))

    def test_each_verifier_prompt_counts_as_an_attempt(self):
        self.start()
        for attempt in range(1, 4):
            self.write("app.txt", f"one\ntwo {attempt}\n")
            self.check()
            prompt = self.call("verify", self.run_name)
            self.assertEqual(self.call("verify", self.run_name), prompt)
            self.assertIn(f"verifier attempts: {attempt} of 3", self.status())
        self.verdict("fail")
        self.assertIn("next: stop, and give the user", self.status())
        self.write("app.txt", "one\ntwo\n")
        self.check()
        self.assertIn("Stop, and give the user", self.call("verify", self.run_name, expect=2))

    def test_a_verdict_is_final_for_its_files(self):
        self.start()
        self.check()
        self.assertIn("verdict of attempt 1: fail", self.verdict("fail"))
        self.assertIn("verifier: app.txt:2 is wrong", self.status())
        self.assertIn("a verdict cannot change", self.verdict(expect=2, prompt=False))
        self.assertIn("second verifier", self.call("verify", self.run_name, expect=2))
        self.write("app.txt", "one\ntwo\nthree\n")
        self.check()
        self.assertIn("no verifier has a prompt", self.verdict(expect=2, prompt=False))
        self.verdict()
        self.assertIn("pass on attempt 2", self.call("packet", self.run_name))

    def test_verdict_must_be_complete_and_for_this_tree(self):
        self.start()
        self.check()
        proof = {"result": "pass", "evidence": "app.txt:2"}
        for changes, message in (
                ({"id": "0" * 40}, "another contract"), ({"criteria": {}}, "each criterion"),
                ({"criteria": {"AC1": proof, "AC2": proof}}, "each criterion"),
                ({"criteria": {"AC1": {"result": "maybe", "evidence": "x"}}}, "pass or fail"),
                ({"criteria": {"AC1": {"result": "pass", "evidence": " "}}}, "needs evidence"),
                ({"criteria": {"AC1": {"result": "fail", "evidence": "x"}}}, "needs an entry in fixes"),
                ({"criteria": ["AC1"]}, "does not have the form"), ({"unverified": "Linux"}, "one text string"),
                ({"fixes": [{"where": "app.txt:2"}]}, "one text string")):
            with self.subTest(changes=changes):
                self.assertIn(message, self.verdict(expect=2, **changes))
        self.assertIn("does not have the form", self.call("verdict", self.run_name, stdin="pass", expect=2))

    def test_a_contract_edit_makes_the_verdict_stale(self):
        self.start()
        self.check()
        judged = self.run_id()
        self.verdict()
        path = self.repo / ".agent-runs" / self.run_name / "spec.json"
        spec = json.loads(path.read_text())
        path.write_text(json.dumps({**spec, "criteria": {**spec["criteria"], "AC2": "It has three"}}))
        self.assertIn("no verdict on these files and this contract", self.status())
        self.assertIn("no verifier has a prompt", self.verdict(expect=2, prompt=False, id=judged))
        self.assertIn("not ready", self.call("packet", self.run_name, expect=2))

    def test_checks_that_run_at_the_same_time_keep_every_result(self):
        commands = [f"python3 tests/slow{number}.py" for number in range(4)]
        for number in range(4):
            self.write(f"tests/slow{number}.py", "import time; time.sleep(0.5)\n")
        self.start(checks=commands, scope=["app.txt", "tests/"])
        running = [subprocess.Popen([sys.executable, str(SCRIPT), "run", self.run_name, "--", *command.split()],
                                    cwd=self.repo, env=self.env, stdout=subprocess.DEVNULL) for command in commands]
        self.assertEqual([process.wait(timeout=60) for process in running], [0] * 4)
        self.assertNotIn("no result for", self.status())

    def test_a_run_saves_the_diff_and_writes_nothing_in_the_git_folder(self):
        self.start()
        before = sorted((self.repo / ".git").rglob("*"))
        self.check()
        saved = self.call("verify", self.run_name).split("Diff: `", 1)[1].split("`", 1)[0]
        self.verdict()
        self.call("packet", self.run_name)
        self.assertEqual(sorted((self.repo / ".git").rglob("*")), before)
        self.assertIn("+two", (self.repo / saved).read_text())

    def test_verdict_in_a_code_fence_is_accepted(self):
        self.start()
        self.check()
        self.call("verify", self.run_name)
        value = {"id": self.run_id(), "criteria": {"AC1": {"result": "fail", "evidence": "app.txt:2"}},
                 "fixes": ["app.txt:2 is wrong"], "unverified": []}
        fenced = f"```json\n{json.dumps(value, indent=2)}\n```\n"
        self.assertIn("verdict of attempt 1: fail", self.call("verdict", self.run_name, stdin=fenced))

    def test_incomplete_contract_is_refused(self):
        self.start()
        for changes, message in (
                ({"objective": " "}, "objective is empty"), ({"scope": []}, "at least one file"),
                ({"scope": ["/etc/"]}, "repo-relative"), ({"scope": ["../x"]}, "repo-relative"),
                ({"scope": ["./"]}, "repo-relative"), ({"scope": ["*"]}, "repo-relative"),
                ({"criteria": {}}, "criteria must map"), ({"checks": ["chezmoi apply"]}, "not an approved check"),
                ({"checks": []}, "at least one command"), ({"max_changed_lines": "9"}, "must be a number")):
            with self.subTest(changes=changes):
                path = self.repo / ".agent-runs" / self.run_name / "spec.json"
                saved = path.read_text()
                path.write_text(json.dumps({**json.loads(saved), **changes}))
                self.assertIn(message, self.status(expect=2))
                path.write_text(saved)

    def test_new_run_needs_a_clear_and_unused_slug(self):
        self.call("new", "demo")
        self.assertIn("exists", self.call("new", "demo", expect=2))
        self.assertIn("lowercase", self.call("new", "../demo", expect=2))


class PullRequestCheckTest(AgentRunCase):
    def pull(self, body, expect=0):
        event = self.repo.parent / "event.json"
        event.write_text(json.dumps({"pull_request": {"body": body}}))
        return self.call("ci", expect=expect, GITHUB_EVENT_PATH=str(event))

    def setUp(self):
        super().setUp()
        self.write("app.txt", "one\ntwo\n")
        self.write("docs/a b.md", "text\n")
        self.commit("change")

    def test_files_are_compared_with_the_packet_scope(self):
        packet = "## Review packet\r\n\r\n<!-- agent-run-scope {} -->\r\n"
        self.assertIn("All 2 changed files", self.pull(packet.format('["app.txt", "docs/"]')))
        self.assertIn("'docs/a b.md' is outside", self.pull(packet.format('["app.txt"]'), expect=2))

    def test_a_file_name_that_starts_with_a_space_is_outside_the_scope(self):
        self.write(" app.txt", "copy\n")
        self.commit("change")
        self.assertIn("' app.txt' is outside", self.pull('<!-- agent-run-scope ["app.txt"] -->', expect=2))

    def test_pull_request_without_a_packet_passes(self):
        for body in (None, "", "Bump a version"):
            with self.subTest(body=body):
                self.assertIn("no review packet", self.pull(body))

    def test_broken_packet_fails(self):
        marker = '<!-- agent-run-scope ["app.txt", "docs/"] -->'
        for body in ("## Review packet\n", f"{marker}\n{marker}", "<!-- agent-run-scope [docs] -->",
                     "<!-- agent-run-scope [] -->", '<!-- agent-run-scope ["/"] -->'):
            with self.subTest(body=body):
                self.pull(body, expect=2)


if __name__ == "__main__":
    unittest.main()
