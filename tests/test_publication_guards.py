#!/usr/bin/env python3
"""Exercise private-path, private-reference, commit-identity, and pre-publication failure checks."""

import base64
import os
from pathlib import Path
import shutil
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
TEMP_HELPER = ROOT / "tests/lib/temp.sh"
GUARD = ROOT / "scripts/check-public-files.py"
PUBLISH = ROOT / "dot_local/bin/executable_dotfiles-push"
SCANNER = ROOT / "dot_local/bin/executable_dotfiles-secret-scan"
PUBLIC_EMAIL = "test@users.noreply.github.com"
OWNER = "richardjypark"
LABELLED_KEY = "blue_heron" + "_ed25519"
OTHER_REPOSITORY = OWNER + "/blue-heron"


def public_key(kind="ssh-ed25519", size=32):
    fields = [kind.encode(), os.urandom(size)]
    return base64.b64encode(b"".join(len(field).to_bytes(4, "big") + field for field in fields)).decode().rstrip("=")


class Fixture(unittest.TestCase):
    def setUp(self):
        made = subprocess.run(
            ["bash", "-c", '. "$1"; new_test_temp_dir task_dir; printf "%s" "$task_dir"',
             "test-temp", str(TEMP_HELPER)], capture_output=True, text=True, check=True)
        self.temp = Path(made.stdout)
        self.addCleanup(self.remove_temp)
        self.repo = self.temp / "repo"
        self.repo.mkdir()
        self.bin = self.temp / "bin"
        self.bin.mkdir()
        self.env = {**os.environ, "HOME": str(self.temp), "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
                    "GIT_AUTHOR_NAME": "test", "GIT_COMMITTER_NAME": "test",
                    "GIT_AUTHOR_EMAIL": PUBLIC_EMAIL, "GIT_COMMITTER_EMAIL": PUBLIC_EMAIL,
                    "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                    "GUARD_TEST_REPO": str(self.repo), "GUARD_TEST_LOG": str(self.temp / "calls")}
        for path in [".gitignore", "scripts/check-public-files.py", ".githooks/pre-commit",
                     ".githooks/pre-push", "dot_local/bin/executable_dotfiles-secret-scan"]:
            target = self.repo / path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / path, target)
        self.run_ok("git", "init", "-q", "-b", "master")
        self.run_ok("git", "add", ".")
        self.run_ok("git", "commit", "-qm", "test: public base")
        self.base = self.run_ok("git", "rev-parse", "HEAD").stdout.strip()
        self.run_ok("git", "remote", "add", "origin", str(self.temp / "unused-remote"))
        self.run_ok("git", "update-ref", "refs/remotes/origin/master", self.base)
        self.write_tool("gitleaks", '#!/bin/sh\necho scan >> "$GUARD_TEST_LOG"\nexit "${GUARD_SCAN_EXIT:-0}"\n')
        self.write_tool("jj", '''#!/bin/sh
case "$1" in
  root) printf '%s\n' "$GUARD_TEST_REPO" ;;
  status) exit 0 ;;
  git) printf 'push %s\n' "$*" >> "$GUARD_TEST_LOG" ;;
  *) exit 9 ;;
esac
''')

    def remove_temp(self):
        subprocess.run(["bash", "-c", '. "$1"; remove_test_temp_dir "$2"',
                        "test-temp", str(TEMP_HELPER), str(self.temp)], check=True)

    def write_tool(self, name, content):
        path = self.bin / name
        path.write_text(content)
        path.chmod(0o755)

    def run_command(self, *command, input=None, env=None):
        return subprocess.run(command, cwd=self.repo, env=env or self.env, input=input,
                              capture_output=True, text=True, timeout=60)

    def run_ok(self, *command, **kwargs):
        result = self.run_command(*command, **kwargs)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def commit_file(self, name, text="public test fixture\n", *, message="test: fixture", email=PUBLIC_EMAIL, author="test"):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        self.run_ok("git", "add", "-f", "--", name)
        self.run_ok("git", "commit", "-qm", message,
                    env={**self.env, "GIT_AUTHOR_EMAIL": email, "GIT_AUTHOR_NAME": author})

    def guard(self, *args, branch="fix/example", **kwargs):
        return self.run_command("python3", str(GUARD), *(args or ("--remote", "origin", f"--branch={branch}")), **kwargs)

    def assert_blocked(self, result, *expected, hidden=()):
        output = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, output)
        for text in expected:
            self.assertIn(text, output)
        for text in hidden:
            self.assertNotIn(text, output)

    def publish(self, *args, env=None):
        return self.run_command("bash", str(PUBLISH), *args, env=env)

    def calls(self):
        log = self.temp / "calls"
        return log.read_text().splitlines() if log.exists() else []


class PublicationGuards(Fixture):
    def test_ignore_policy_covers_source_names_and_keeps_public_templates(self):
        blocked = [".env", "nested/.env", "private_dot_env", "dot_env.production",
                   "private_dot_ssh/private_id_ed25519", "private_dot_aws/private_credentials",
                   "private_dot_codex/private_auth.json", "private_dot_config/gh/private_hosts.yml",
                   "private_dot_npmrc", "private_dot_git-credentials", "private_dot_zsh_history"]
        allowed = [".claude/settings.local.json", "scripts/bootstrap-private-env.example", "private_dot_codex/private_config.toml.tmpl",
                   "encrypted_private_secrets.toml.age", "private_dot_config/shell/history.sh"]
        for name in blocked + allowed:
            result = self.run_command("git", "check-ignore", "--no-index", "-q", "--", name)
            self.assertEqual(result.returncode, 0 if name in blocked else 1, name)

    def test_forced_private_file_is_rejected_without_printing_content(self):
        name = "private_dot_ssh/private_id_ed25519"
        self.commit_file(name)
        result = self.run_command("python3", str(GUARD))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(name, result.stderr)
        self.assertNotIn("public test fixture", result.stderr)

    def test_intermediate_private_file_still_blocks_after_removal(self):
        name = "private_dot_ssh/private_id_ed25519"
        self.commit_file(name)
        self.run_ok("git", "rm", "-q", "--", name)
        self.run_ok("git", "commit", "-qm", "test: remove fixture")
        self.run_ok("python3", str(GUARD))
        self.assert_blocked(self.guard(), name)

    def test_personal_email_is_rejected_but_not_printed(self):
        personal = "person@example.com"
        self.commit_file("public.txt", email=personal)
        result = self.guard("--base", self.base, "--branch=master")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no-reply", result.stderr)
        self.assertNotIn(personal, result.stderr)

    def test_public_commit_and_push_records_pass(self):
        self.commit_file("public.txt")
        head = self.run_ok("git", "rev-parse", "HEAD").stdout.strip()
        result = self.run_ok("python3", str(GUARD), "--pre-push", "origin",
                             input=f"refs/heads/master {head} refs/heads/master {self.base}\n")
        self.assertIn("1 outgoing commits", result.stdout)
        result = self.run_command("python3", str(GUARD), "--pre-push", "origin", input="invalid\n")
        self.assertNotEqual(result.returncode, 0)

    def test_git_hook_rejects_forced_path_before_scanning(self):
        self.commit_file("private_dot_ssh/private_id_ed25519")
        result = self.run_command("sh", ".githooks/pre-commit")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.temp / "calls").exists())

    def test_scanner_snapshot_uses_tmpdir_and_is_removed(self):
        tmpdir = self.temp / "scan-tmp"
        tmpdir.mkdir()
        self.write_tool("gitleaks", '#!/bin/sh\n[ "$1" = dir ] && echo "$2" >> "$GUARD_TEST_LOG"\nexit 0\n')
        self.run_ok("bash", str(SCANNER), "--worktree", env={**self.env, "TMPDIR": str(tmpdir)})
        scanned = (self.temp / "calls").read_text().strip()
        self.assertTrue(scanned.startswith(f"{tmpdir}/dotfiles-secret-scan."), scanned)
        self.assertEqual(list(tmpdir.iterdir()), [])

    def test_publisher_stops_on_scan_failure(self):
        self.commit_file("public.txt")
        result = self.run_command("bash", str(PUBLISH), "-b", "master",
                                  env={**self.env, "GUARD_SCAN_EXIT": "23"})
        self.assertEqual(result.returncode, 23, result.stdout + result.stderr)
        self.assertNotIn("push ", (self.temp / "calls").read_text())

    def test_publisher_preserves_exact_bookmark_and_dry_run(self):
        self.commit_file("public.txt")
        self.run_ok("bash", str(PUBLISH), "--bookmark", "master", "--remote", "origin", "--dry-run")
        calls = (self.temp / "calls").read_text().splitlines()
        self.assertEqual(calls[:2], ["scan", "scan"])
        self.assertEqual(calls[-1], "push git push --ignore-working-copy --remote origin --bookmark exact:master --dry-run")

    def test_publisher_without_dry_run_works_in_system_bash(self):
        self.commit_file("public.txt")
        self.run_ok("/bin/bash", str(PUBLISH), "--bookmark", "master", "--remote", "origin")
        calls = (self.temp / "calls").read_text().splitlines()
        self.assertEqual(calls[:2], ["scan", "scan"])
        self.assertEqual(calls[-1], "push git push --ignore-working-copy --remote origin --bookmark exact:master")

    def test_publisher_rejects_unscanned_repository_and_broad_push_options(self):
        for args in [[], ["--all"], ["-b", "master", "--repository", str(self.temp)],
                     ["-b", "master", "-b", "another"]]:
            with self.subTest(args=args):
                result = self.run_command("bash", str(PUBLISH), *args)
                self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.temp / "calls").exists())


class PrivateReferences(Fixture):
    """Rules that need no private list: SSH key names, public keys and other repositories."""

    def setUp(self):
        super().setUp()
        self.samples = {"SSH key file name with a label": [
                            LABELLED_KEY, "id_ed25519" + "_work", "id_rsa" + "-work.pub", "~/." + "ssh/blue-heron",
                            "private_dot_" + "ssh/private_work", "Identity" + "File ~/keys/work"],
                        "SSH public key": [public_key(), public_key("ssh-rsa", 275), public_key("sk-ssh-ed25519@openssh.com", 42)],
                        "Link to another repository of the account": [
                            f"https://github.com/{OTHER_REPOSITORY}/issues", f"git@github.com:{OTHER_REPOSITORY}.git",
                            f"{OTHER_REPOSITORY}#12", f"{OWNER}/dotfiles-notes"]}

    def secret_parts(self, sample):
        return [sample, "blue_heron", "blue-heron", "dotfiles-notes"]

    def reset(self):
        self.run_ok("git", "reset", "-q", "--hard", self.base)

    def test_each_sample_is_found_in_content_and_message(self):
        for label, samples in self.samples.items():
            for sample in samples:
                with self.subTest(label=label, number=samples.index(sample)):
                    self.commit_file("notes.txt", f"first line\nsee {sample} here\n")
                    self.assert_blocked(self.guard(), f"{label}: Commit ", '"notes.txt" line 2', hidden=self.secret_parts(sample))
                    self.assert_blocked(self.guard("--base", self.base, "--branch=x"), label, hidden=self.secret_parts(sample))
                    self.reset()
                    self.commit_file("notes.txt", message=f"test: subject\n\nsee {sample} here")
                    self.assert_blocked(self.guard(), label, "message line 3", hidden=self.secret_parts(sample))
                    self.reset()

    def test_paths_authors_and_branch_names_are_checked(self):
        for path in (f"docs/{LABELLED_KEY}.md", f"docs/{OTHER_REPOSITORY}.md"):
            with self.subTest(path=path):
                self.commit_file(path)
                self.assert_blocked(self.guard(), 'path "docs/[hidden]', hidden=self.secret_parts(path))
                self.reset()
        self.commit_file("notes.txt", author=LABELLED_KEY)
        self.assert_blocked(self.guard(), "author name", hidden=self.secret_parts(LABELLED_KEY))
        self.reset()
        self.commit_file("notes.txt")
        for branch in (f"fix/{LABELLED_KEY}", OTHER_REPOSITORY):
            self.assert_blocked(self.guard(branch=branch), "branch name", hidden=self.secret_parts(branch))
        self.assertEqual(self.guard().returncode, 0)

    def test_generic_names_cut_off_keys_and_this_repository_pass(self):
        key = public_key()
        lines = ["~/.ssh/id_ed25519 id_ed25519.pub id_rsa.pub.tmpl id_ed25519_2 ssh_host_ed25519_key example_ed25519",
                 "~/.ssh/config ~/.ssh/config.d/x ~/.ssh/known_hosts ~/.ssh/authorized_keys. .ssh/id_* .ssh/*.pub",
                 "private_dot_ssh/private_id_ed25519.tmpl .ssh/id_${kind} ~/.ssh/<key> ~/.ssh/your-key",
                 "IdentityFile ~/.ssh/id_ed25519 and an IdentityFile made for one host",
                 "ssh-ed25519 ssh-ed25519-cert-v01@openssh.com ecdsa-sha2-nistp256 KEY_TYPE_RSA rsa-sha2-512",
                 f"ssh-ed25519 {key[:40]}... ssh-ed25519 {key[:60]} ssh-ed25519 {key[:-1]}",
                 f"https://github.com/{OWNER}/dotfiles.git git@github.com:{OWNER}/dotfiles {OWNER}/dotfiles#12",
                 f"https://github.com/{OWNER} https://github.com/someone/blue-heron"]
        self.commit_file("notes.txt", "\n".join(lines),
                         message=f"Merge pull request #12 from {OTHER_REPOSITORY}\n\nMerge branch 'master' into fix/x")
        result = self.guard()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_middle_commit_blocks_after_a_later_commit_removes_the_text(self):
        self.commit_file("notes.txt", f"see {LABELLED_KEY}\n")
        first = self.run_ok("git", "rev-parse", "HEAD").stdout[:12]
        self.commit_file("notes.txt", "clean\n")
        self.assert_blocked(self.guard(), f"Commit {first}", hidden=self.secret_parts(LABELLED_KEY))

    def test_rename_without_a_content_change_is_checked(self):
        self.commit_file("notes.txt")
        self.run_ok("git", "update-ref", "refs/remotes/origin/master", "HEAD")
        self.run_ok("git", "mv", "notes.txt", f"{LABELLED_KEY}.txt")
        self.run_ok("git", "commit", "-qm", "test: rename")
        self.assert_blocked(self.guard(), 'path "[hidden].txt"', hidden=self.secret_parts(LABELLED_KEY))

    def test_merge_checks_only_text_that_no_parent_has(self):
        self.commit_file("old.txt", f"see {LABELLED_KEY}\n")
        self.run_ok("git", "update-ref", "refs/remotes/origin/master", "HEAD")
        self.run_ok("git", "checkout", "-q", "-b", "fix/example", self.base)
        self.commit_file("new.txt")
        self.run_ok("git", "merge", "-q", "--no-commit", "origin/master")
        self.assertEqual(self.guard("--staged").returncode, 0)
        self.run_ok("git", "commit", "-qm", "test: merge published text")
        self.assertEqual(self.guard().returncode, 0)
        self.run_ok("git", "checkout", "-q", "-B", "fix/example", "HEAD~1")
        self.run_ok("git", "merge", "-q", "--no-commit", "origin/master")
        (self.repo / "new.txt").write_text(f"see {OTHER_REPOSITORY}\n")
        self.run_ok("git", "commit", "-qam", "test: merge with an extra change")
        self.assert_blocked(self.guard(), '"new.txt" line 1', hidden=self.secret_parts(OTHER_REPOSITORY))

    def test_commit_hook_checks_staged_content_and_paths(self):
        for path, text in (("notes.txt", f"see {LABELLED_KEY}\n"), (f"{LABELLED_KEY}.txt", "clean\n")):
            with self.subTest(path=path):
                (self.repo / path).write_text(text)
                self.run_ok("git", "add", "--", path)
                self.assert_blocked(self.run_command("sh", ".githooks/pre-commit"), "Staged change",
                                    hidden=self.secret_parts(LABELLED_KEY))
                self.assertEqual(self.calls(), [])
                self.reset()
        self.commit_file("notes.txt", f"see {LABELLED_KEY}\n")
        (self.repo / "notes.txt").write_text("clean\n")
        self.run_ok("git", "add", "notes.txt")
        self.run_ok("sh", ".githooks/pre-commit")

    def test_push_records_check_tags_and_reference_names(self):
        self.commit_file("notes.txt")
        head = self.run_ok("git", "rev-parse", "HEAD").stdout.strip()
        zero = "0" * 40
        for record, expected in ((f"refs/heads/x {head} refs/heads/{LABELLED_KEY} {zero}\n", "branch or tag name"),
                                 (f"(delete) {zero} refs/heads/{LABELLED_KEY} {head}\n", "")):
            result = self.guard("--pre-push", "origin", input=record)
            if expected:
                self.assert_blocked(result, expected, hidden=self.secret_parts(LABELLED_KEY))
            else:
                self.assertEqual(result.returncode, 0, result.stderr)
        for text, blocked in ((f"see {LABELLED_KEY}", True), ("clean", False)):
            self.run_ok("git", "tag", "-f", "-a", "v1", "-m", text)
            tag = self.run_ok("git", "rev-parse", "v1").stdout.strip()
            result = self.guard("--pre-push", "origin", input=f"refs/tags/v1 {tag} refs/tags/v1 {zero}\n")
            self.assertEqual(result.returncode, int(blocked), result.stderr)
            self.assertNotIn(LABELLED_KEY, result.stderr)

    def test_publisher_stops_before_the_push(self):
        self.commit_file("notes.txt", f"see {OTHER_REPOSITORY}\n")
        self.assert_blocked(self.publish("--bookmark", "master"), "notes.txt", hidden=self.secret_parts(OTHER_REPOSITORY))
        self.reset()
        self.commit_file("notes.txt")
        self.run_ok("git", "branch", LABELLED_KEY)
        self.assert_blocked(self.publish("--bookmark", LABELLED_KEY), "branch name", hidden=self.secret_parts(LABELLED_KEY))
        self.assertEqual(self.calls(), [])

    def test_remote_and_base_checks_need_the_branch_name(self):
        for args in (("--remote", "origin"), ("--base", self.base)):
            self.assert_blocked(self.guard(*args), "--branch is missing")
        workflow = (ROOT / ".github/workflows/secret-scan.yml").read_text()
        self.assertIn("BRANCH: ${{ github.head_ref || github.ref_name }}", workflow)
        self.assertIn('--base "$base" --branch="$BRANCH"', workflow)

    def test_errors_hide_git_text_and_script_traces(self):
        self.assert_blocked(self.guard("--remote", "origin", "--branch=x", "--head", LABELLED_KEY),
                            "ERROR: Git rev-parse failed", hidden=self.secret_parts(LABELLED_KEY))
        self.write_tool("git", f'#!/bin/sh\necho "{LABELLED_KEY}"\n')
        self.assert_blocked(self.guard("--staged"), "ERROR: ", "did not complete (ValueError)", hidden=[*self.secret_parts(LABELLED_KEY), "Traceback"])


if __name__ == "__main__":
    unittest.main()
