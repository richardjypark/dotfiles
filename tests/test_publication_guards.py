#!/usr/bin/env python3
"""Exercise private-path, private-name, private-reference, commit-identity, and pre-publication failure checks."""

import base64
import importlib.util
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
NAME_LIST = "# made-up names\n\ngrey-wagtail\nred-owl\n!red-owl-trail\n"
SPEC = importlib.util.spec_from_file_location("check_public_files", GUARD)
guard_module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guard_module)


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
        self.names = self.temp / ".config/dotfiles/private-names.txt"
        self.write_list(NAME_LIST)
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

    def write_list(self, text, mode=0o600):
        self.names.parent.mkdir(parents=True, exist_ok=True)
        self.names.unlink(missing_ok=True)
        self.names.write_bytes(text if isinstance(text, bytes) else text.encode())
        self.names.chmod(mode)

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
        self.assertEqual(guard_module.read_names(NAME_LIST).find(output), [])

    def reset(self):
        self.run_ok("git", "reset", "-q", "--hard", self.base)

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
        self.assertIn('--base "$base" --branch="$BRANCH" --no-name-list', workflow)

    def test_errors_hide_git_text_and_script_traces(self):
        self.assert_blocked(self.guard("--remote", "origin", "--branch=x", "--head", LABELLED_KEY),
                            "ERROR: Git rev-parse failed", hidden=self.secret_parts(LABELLED_KEY))
        self.write_tool("git", f'#!/bin/sh\necho "{LABELLED_KEY}"\n')
        self.assert_blocked(self.guard("--staged"), "ERROR: ", "did not complete (ValueError)", hidden=[*self.secret_parts(LABELLED_KEY), "Traceback"])


class PrivateNames(Fixture):
    """The names are only in a local list. The list here has made-up names in lines 3 and 4."""

    def test_any_case_and_separator_match(self):
        rules = guard_module.read_names(NAME_LIST)
        found = {3: ["grey-wagtail", "Grey_Wagtail", "GREY.WAGTAIL", "grey wagtail", "greywagtail", "myGreyWagtailApp",
                     "grey\u2011wagtail", "grey\u00a0wagtail", "the grey\n    wagtail", "grey - wagtail"],
                 4: ["red-owl", "RED_OWL", "red.owl", "red\nowl", "my_red-owl", "red-owls", "/red_owl/"]}
        for line, texts in found.items():
            for text in texts:
                with self.subTest(text=text):
                    self.assertEqual([label for label, _, _ in rules.find(text)], [f"Private name (list line {line})"])
        escaped = {3: [r"grey\.wagtail\.example", r"grey\_wagtail", r'"the grey\nwagtail"'],
                   4: [r"red\_owl", r"'first\nred-owl\n'", r"\tred owl", r"red\r\nowl"]}
        for line, texts in escaped.items():
            for text in texts:
                with self.subTest(text=text):
                    self.assertEqual([label for label, _, _ in rules.find(text)], [f"Private name (list line {line})"])
        for text in ("redowl", "scared owl", "infrared-owl", "wagtail-grey", "grey", "greyish wagtail", "red-owl-trail", r"\\infrared-owl"):
            with self.subTest(text=text):
                self.assertEqual(rules.find(text), [])

    def test_every_part_of_an_outgoing_commit_is_checked(self):
        cases = {'"notes.txt" line 2': {"name": "notes.txt", "text": "first\nsee Grey_Wagtail\n"},
                 'path "docs/[hidden].md"': {"name": "docs/grey.wagtail.md"},
                 "message line 3": {"name": "notes.txt", "message": "test: subject\n\nfor GreyWagtail"},
                 "author name": {"name": "notes.txt", "author": "Grey Wagtail"},
                 "author email": {"name": "notes.txt", "email": "grey-wagtail@users.noreply.github.com"}}
        for expected, case in cases.items():
            with self.subTest(expected=expected):
                name = case.pop("name")
                self.commit_file(name, **case)
                self.assert_blocked(self.guard(), "Private name (list line 3): Commit ", expected)
                self.assert_blocked(self.publish("--bookmark", "master"), expected)
                self.reset()
        self.commit_file("notes.txt")
        self.run_ok("git", "branch", "fix/red-owl")
        self.assert_blocked(self.publish("--bookmark", "fix/red-owl"), "Private name (list line 4): branch name")
        self.assertEqual(self.calls(), [])

    def test_name_in_a_middle_commit_or_a_tag_is_found(self):
        self.commit_file("notes.txt", "see red_owl\n")
        first = self.run_ok("git", "rev-parse", "HEAD").stdout[:12]
        self.commit_file("notes.txt", "clean\n")
        self.assert_blocked(self.guard(), f"Private name (list line 4): Commit {first}")
        self.reset()
        self.run_ok("git", "tag", "-a", "v1", "-m", "for red-owl")
        tag = self.run_ok("git", "rev-parse", "v1").stdout.strip()
        self.assert_blocked(self.guard("--pre-push", "origin", input=f"refs/tags/v1 {tag} refs/tags/v1 {'0' * 40}\n"),
                            "Private name (list line 4): Tag ")

    def test_commit_hook_checks_names_and_works_without_a_list(self):
        for path, text in (("notes.txt", "see red owl\n"), ("red_owl.txt", "clean\n")):
            (self.repo / path).write_text(text)
            self.run_ok("git", "add", "--", path)
            self.assert_blocked(self.run_command("sh", ".githooks/pre-commit"), "Private name (list line 4): Staged change")
            self.reset()
        self.commit_file("notes.txt", "see red owl\n")
        (self.repo / "notes.txt").write_text("clean\n")
        self.run_ok("git", "add", "notes.txt")
        self.run_ok("sh", ".githooks/pre-commit")
        self.names.unlink()
        self.assertIn("WARNING", self.run_ok("sh", ".githooks/pre-commit").stderr)

    def test_a_missing_or_invalid_list_stops_every_push(self):
        self.commit_file("notes.txt")
        cases = [("", 0o600, "has no names"), ("# note\n\n", 0o600, "has no names"), (NAME_LIST, 0o640, "mode 600"),
                 (b"\xff\xfe\x00", 0o600, "cannot be read"), ("red-owl\nr-2.x\n", 0o600, "line 2: a name needs"),
                 ("\n# note\nred-owl\n!red-owl\n", 0o600, "line 4: an exception must be longer"),
                 ("red-owl\n!marsh tit\n", 0o600, "line 2: an exception must be longer")]
        if os.geteuid():
            cases.append((NAME_LIST, 0o000, "cannot be read"))
        for text, mode, expected in cases:
            with self.subTest(expected=expected, mode=oct(mode)):
                self.write_list(text, mode)
                self.assert_blocked(self.publish("--bookmark", "master"), expected, hidden=["r-2.x", "marsh tit"])
                self.assert_blocked(self.publish("--bookmark", "master", "--no-name-list"), "--no-name-list is only for")
        self.names.unlink()
        self.assert_blocked(self.publish("--bookmark", "master"), "is missing")
        self.assert_blocked(self.guard("--base", self.base, "--branch=x"), "is missing")
        self.names.symlink_to(self.temp / "nowhere")
        self.assert_blocked(self.publish("--bookmark", "master", "--no-name-list"), "--no-name-list is only for")
        self.assertEqual(self.calls(), [])

    def test_flag_permits_one_push_with_the_general_rules(self):
        self.names.unlink()
        self.commit_file("notes.txt", "see red-owl\n")
        result = self.publish("--bookmark", "master", "--no-name-list")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("WARNING: this computer has no private name list", result.stderr)
        self.assertEqual(self.calls()[-1], "push git push --ignore-working-copy --remote origin --bookmark exact:master")
        self.commit_file("notes.txt", f"see {LABELLED_KEY}\n")
        self.assert_blocked(self.publish("--bookmark", "master", "--no-name-list"), "SSH key file name")

    def test_exception_permits_only_its_exact_text(self):
        self.commit_file("notes.txt", "the red-owl-trail map\n")
        self.assertIn("Exceptions used: list lines 5.", self.guard().stdout)
        self.commit_file("notes.txt", "the red-owl-trail map\nRed-Owl-Trail\nthe red-owl\n")
        result = self.guard()
        self.assert_blocked(result, '"notes.txt" line 2', '"notes.txt" line 3')
        self.assertNotIn('"notes.txt" line 1', result.stderr)

    def test_tracked_files_can_be_checked_after_a_change_of_the_list(self):
        self.commit_file("notes.txt", "see marsh tit\n")
        self.run_ok("git", "update-ref", "refs/remotes/origin/master", "HEAD")
        self.run_ok("python3", str(GUARD), "--tracked")
        self.write_list("marsh-tit\n")
        self.assertEqual(self.guard().returncode, 0)
        self.assert_blocked(self.guard("--tracked"), 'Private name (list line 1): Current files, "notes.txt" line 1', hidden=["marsh"])

    def test_no_error_or_status_output_shows_a_name(self):
        self.commit_file("red-owl/private_dot_ssh/private_id_ed25519")
        self.assert_blocked(self.guard(), 'private/ignored path: "[hidden]/private_dot_ssh/private_id_ed25519"')
        self.assert_blocked(self.guard("--remote", "origin", "--branch=x", "--head", "red-owl"), "ERROR: Git rev-parse failed")
        self.assert_blocked(self.guard("--remote", "red-owl", "--branch=x"), "ERROR: Use a configured remote")
        self.reset()
        self.commit_file("notes.txt")
        self.write_tool("jj", """#!/bin/sh
case "$1" in
  root) printf '%s\n' "$GUARD_TEST_REPO" ;;
  status) printf 'Parent commit: red-owl\n' ;;
  git) printf 'push\n' >> "$GUARD_TEST_LOG" ;;
esac
""")
        result = self.publish("--bookmark", "master")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("red-owl", result.stdout + result.stderr)
        self.write_tool("git", '#!/bin/sh\necho "red-owl"\n')
        self.assert_blocked(self.guard("--staged"), "ERROR: the public-file check did not complete (ValueError)", hidden=["Traceback"])


if __name__ == "__main__":
    unittest.main()
