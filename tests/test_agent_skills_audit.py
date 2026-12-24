#!/usr/bin/env python3
"""Behavior tests for dot_local/bin/executable_agent-skills-audit."""

from __future__ import annotations

import contextlib
import io
import datetime
import json
import os
import runpy
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
from temp import temporary_directory  # noqa: E402


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "dot_local/bin/executable_agent-skills-audit"
HEALTH_CHECK = ROOT / "dot_local/bin/executable_chezmoi-health-check"
APPROVED = ROOT / "private_dot_config/private_dotfiles/approved-agent-skills.json"
REPO_SKILLS = ROOT / "private_dot_agents/private_skills"
REX_SKILL = """---
name: rex
description: Use the rex CLI to manage Rex sessions, open tabs, arrange panes, run commands, inspect terminal output, and control connected Rex apps.
metadata:
  rex-stub: "2"
---
<!-- Installed by "rex skill setup". Remove it with "rex skill remove". -->

Run `rex __internal skill` and follow the guide it prints. The guide comes from
the installed Rex CLI, so it describes the commands available in that version.

If the command fails, the installed Rex version predates the guide. Start with
`rex whoami --json`, then use `rex --help` and `rex COMMAND --help`.
"""
AUDIT_MAIN = runpy.run_path(str(SCRIPT))["main"]


class AgentSkillsAuditTest(unittest.TestCase):
    opened: list[str] | None = None

    @classmethod
    def setUpClass(cls) -> None:
        context = temporary_directory()
        cls.root = Path(context.__enter__()).resolve()
        cls.addClassCleanup(context.__exit__, None, None, None)
        sys.addaudithook(cls.record_open)

    @classmethod
    def record_open(cls, event: str, arguments: tuple) -> None:
        if cls.opened is not None and event in ("open", "os.listdir", "os.scandir") \
                and isinstance(arguments[0], (str, bytes, os.PathLike)):
            cls.opened.append(os.path.realpath(os.fsdecode(arguments[0])))

    def setUp(self) -> None:
        self.temp = self.root / self._testMethodName
        self.addCleanup(self.make_writable)
        self.home = self.temp / "home"
        self.source = self.temp / "source"
        self.omarchy = self.temp / "omarchy"
        self.skills = self.home / ".agents/skills"
        self.config = self.home / ".config/dotfiles"
        self.config.mkdir(parents=True)
        self.omarchy.mkdir()
        self.write(self.source / "private_dot_agents/private_skills/jj/SKILL.md", "jj")
        self.write(self.skills / "jj/SKILL.md", "jj")
        self.write(self.skills / ".system/imagegen/SKILL.md", "image")
        self.write(self.skills / ".system/.codex-system-skills.marker", "1")
        self.write(self.skills / "synced/account/pdf/SKILL.md", "pdf")
        self.write(self.skills / "synced/account/manifest.json", "{}")
        self.write(self.skills / "synced/.bucket-account", "")
        self.write(self.config / "approved-agent-skills.json", json.dumps({"claude": ["pdf"], "codex": ["imagegen"]}))
        for client in (".claude", ".codex"):
            (self.home / client).mkdir()
            (self.home / client / "skills").symlink_to(self.skills)
        self.env = {key: value for key, value in os.environ.items() if not key.startswith(("GIT_", "CHEZMOI_"))}
        self.env.update(HOME=str(self.home), CHEZMOI_SOURCE_DIR=str(self.source), GIT_CONFIG_NOSYSTEM="1",
                        GIT_CONFIG_GLOBAL="/dev/null", GIT_AUTHOR_NAME="test", GIT_AUTHOR_EMAIL="test@example.invalid",
                        GIT_COMMITTER_NAME="test", GIT_COMMITTER_EMAIL="test@example.invalid",
                        GIT_CEILING_DIRECTORIES=str(self.temp))
        self.command = [str(SCRIPT), "--omarchy-skills", str(self.omarchy)]

    def make_writable(self) -> None:
        for path in [self.omarchy, *self.omarchy.rglob("*")]:
            path.chmod(0o755)

    def write(self, path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def audit(self, expected: int) -> str:
        output = io.StringIO()
        with mock.patch.dict(os.environ, self.env, clear=True), mock.patch.object(sys, "argv", self.command), \
                contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = AUDIT_MAIN()
        self.assertEqual(code, expected, output.getvalue())
        return output.getvalue()

    def git(self, folder: Path, *arguments: str) -> None:
        subprocess.run(["git", "-C", str(folder), *arguments], env=self.env, check=True, capture_output=True)

    def private_checkout(self) -> Path:
        checkout = self.home / ".local/share/private-skills/mine"
        self.write(checkout / "skills/secret/SKILL.md", "private")
        self.write(self.config / "private-skills.repos", "# comment\n\nexample.invalid:me/mine.git\n")
        self.git(checkout, "init", "-q")
        self.git(checkout, "add", "-A")
        self.git(checkout, "commit", "-qm", "initial")
        (self.skills / "secret").symlink_to(checkout / "skills/secret")
        return checkout

    def test_clean_host_passes_and_writes_nothing(self) -> None:
        before = sorted(self.temp.rglob("*"))
        self.assertIn("3 checked, 0 failure(s), 0 notice(s), 0 incomplete", self.audit(0))
        self.assertEqual(sorted(self.temp.rglob("*")), before)

    def test_command_returns_its_result_as_the_exit_code(self) -> None:
        self.write(self.skills / "loose.md", "x")
        result = subprocess.run([sys.executable, *self.command], env=self.env, capture_output=True, text=True,
                                stdin=subprocess.DEVNULL)
        self.assertEqual((result.returncode, result.stderr), (1, ""))
        self.assertIn("[FAIL] loose.md: unapproved skill file", result.stdout)

    def test_host_without_vendor_skills_passes(self) -> None:
        shutil.rmtree(self.skills / ".system")
        shutil.rmtree(self.skills / "synced")
        self.assertIn("1 checked, 0 failure(s), 0 notice(s)", self.audit(0))

    def test_unknown_skill_fails_and_marks_risky_files(self) -> None:
        self.write(self.skills / "react/SKILL.md", "react")
        self.write(self.skills / "react/node_modules/@tsconfig/strictest/index.js", "run()")
        self.write(self.skills / "react/tool", "\x7fELF")
        (self.skills / "react/tool").chmod(0o755)
        for number in range(9):
            self.write(self.skills / f"react/page{number}.md", "x")
        output = self.audit(1)
        self.assertIn("react: skill has no approved source", output)
        self.assertIn("index.js [node_modules, script]", output)
        self.assertIn("tool [binary, executable]", output)
        self.assertIn("and 4 more", output)

    def test_unknown_link_and_loose_skill_file_fail(self) -> None:
        self.write(self.temp / "elsewhere/SKILL.md", "x")
        (self.skills / "foreign").symlink_to(self.temp / "elsewhere")
        self.write(self.skills / "loose.md", "x")
        output = self.audit(1)
        self.assertIn("foreign: link to an unapproved source", output)
        self.assertIn("loose.md: unapproved skill file", output)

    def test_link_that_leaves_an_unknown_skill_is_marked(self) -> None:
        self.write(self.skills / "react/SKILL.md", "react")
        (self.skills / "react/data").symlink_to(self.temp)
        self.assertIn("data [link leaves the skill]", self.audit(1))

    def test_unknown_folder_with_a_linked_skill_fails(self) -> None:
        self.write(self.temp / "elsewhere/SKILL.md", "x")
        (self.skills / "wrap").mkdir()
        (self.skills / "wrap/linked").symlink_to(self.temp / "elsewhere")
        output = self.audit(1)
        self.assertIn("wrap: skill has no approved source", output)
        self.assertIn("linked [link leaves the skill]", output)

    @unittest.skipIf(os.geteuid() == 0, "root can read every file")
    def test_unreadable_files_do_not_hide_failures(self) -> None:
        self.write(self.skills / "react/SKILL.md", "react")
        (self.skills / "react/SKILL.md").chmod(0)
        (self.skills / "jj/SKILL.md").chmod(0)
        output = self.audit(1)
        self.assertIn("react: skill has no approved source", output)
        self.assertIn("SKILL.md [unreadable]", output)
        self.assertIn("[INCOMPLETE] jj: ", output)
        shutil.rmtree(self.skills / "react")
        self.assertIn("[INCOMPLETE] jj: ", self.audit(2))

    def test_files_of_an_approved_vendor_skill_are_not_read(self) -> None:
        opened = self.opened_by_the_audit(0)
        self.assertIn(str(self.skills / "jj/SKILL.md"), opened)
        self.assertNotIn(str(self.skills / ".system/imagegen/SKILL.md"), opened)

    def opened_by_the_audit(self, expected: int) -> list[str]:
        type(self).opened = opened = []
        try:
            self.audit(expected)
        finally:
            type(self).opened = None
        return opened

    def test_links_do_not_lead_the_audit_to_sensitive_files(self) -> None:
        for name in (".ssh/id_ed25519", ".gnupg/key", ".aws/credentials", ".config/dotfiles/example.env"):
            self.write(self.home / name, "secret")
            for skill in (".system/imagegen", "synced/account/pdf", ".trash/1-2/old", "react", "jj"):
                self.write(self.skills / skill / "SKILL.md", "x")
                link = self.skills / skill / name.replace("/", "-")
                link.symlink_to(self.home / name)
                link.with_name(f"{link.name}-folder").symlink_to((self.home / name).parent)
        opened = self.opened_by_the_audit(1)
        for skill in ("react", "jj"):
            self.assertIn(str(self.skills / skill / "SKILL.md"), opened)
        allowed = tuple(str(path) for path in (self.skills, self.source, self.config / "approved-agent-skills.json"))
        self.assertEqual([path for path in opened if not path.startswith(allowed)], [])

    @unittest.skipIf(os.geteuid() == 0, "root can read every file")
    def test_unknown_folder_that_cannot_be_read_fails(self) -> None:
        locked = self.skills / "leftover/locked"
        locked.mkdir(parents=True)
        self.addCleanup(locked.chmod, 0o700)
        locked.chmod(0)
        self.assertIn("locked [unreadable]", self.audit(1))

    def test_link_loops_are_findings(self) -> None:
        self.write(self.skills / "react/SKILL.md", "react")
        (self.skills / "react/loop").symlink_to("loop")
        link = self.home / ".claude/skills"
        link.unlink()
        link.symlink_to("skills")
        output = self.audit(1)
        self.assertIn("react: skill has no approved source", output)
        self.assertIn("~/.claude/skills is not a link", output)

    def test_names_cannot_write_terminal_codes(self) -> None:
        self.write(self.skills / "evil\x1b[8m/SKILL.md", "x")
        self.write(self.skills / "react/SKILL.md", "react")
        if sys.platform != "darwin":
            with open(os.fsencode(self.skills / "react") + b"/bad\xff.md", "wb"):
                pass
        output = self.audit(1)
        self.assertNotIn("\x1b", output)
        self.assertIn("evil\\x1b[8m: skill has no approved source", output)
        self.assertIn("react: skill has no approved source", output)

    def test_changed_added_and_missing_repo_files_fail(self) -> None:
        skill = self.skills / "jj/SKILL.md"
        skill.write_text("changed", encoding="utf-8")
        self.assertIn("jj: differs from the repo source", self.audit(1))
        skill.write_text("jj", encoding="utf-8")
        self.write(self.skills / "jj/run.sh", "true")
        output = self.audit(1)
        self.assertIn("jj: holds files that are not in the repo source", output)
        self.assertIn("run.sh [script]", output)
        (self.skills / "jj/run.sh").unlink()
        skill.unlink()
        self.assertIn("jj: differs from the repo source", self.audit(1))

    def test_repo_skill_replaced_by_a_link_fails(self) -> None:
        shutil.move(self.skills / "jj", self.temp / "jj")
        (self.skills / "jj").symlink_to(self.temp / "jj")
        self.assertIn("jj: expected a real folder", self.audit(1))

    def test_new_vendor_names_fail(self) -> None:
        self.write(self.skills / ".system/new-codex/SKILL.md", "x")
        self.write(self.skills / "synced/account/new-claude/SKILL.md", "x")
        output = self.audit(1)
        self.assertIn(".system/new-codex: codex skill name is not approved", output)
        self.assertIn("synced/account/new-claude: claude skill name is not approved", output)
        self.assertIn("2 failure(s)", output)

    def test_vendor_working_files_are_not_failures(self) -> None:
        staging = self.skills / "synced/account/.staging"
        (staging / "1-2").mkdir(parents=True)
        self.assertNotIn(".staging", self.audit(0))
        self.write(self.skills / "synced/account/state.db", "x")
        self.write(staging / "1-2/part", "x")
        output = self.audit(0)
        self.assertIn("[NOTICE] synced/account/state.db: unexpected file", output)
        self.assertIn("[NOTICE] synced/account/.staging: folder has no SKILL.md", output)
        self.write(staging / "1-2/SKILL.md", "x")
        self.assertIn("synced/account/.staging: claude skill name is not approved", self.audit(1))

    def test_only_replaced_copies_in_staging_are_a_notice(self) -> None:
        staging = self.skills / "synced/account/.staging"
        self.write(staging / "1/.replaced-1-x/SKILL.md", "old")
        self.assertIn("[NOTICE] synced/account/.staging: holds old copies of replaced skills", self.audit(0))
        for name in ("SKILL.md", "1/SKILL.md", ".replaced-1-x/new/SKILL.md"):
            with self.subTest(name=name):
                self.write(staging / name, "x")
                output = self.audit(1)
                self.assertIn("synced/account/.staging: claude skill name is not approved", output)
                self.assertIn(f"    {name}\n", output)
                (staging / name).unlink()
        (staging / "1/.replaced-link").symlink_to(self.temp)
        self.assertIn("synced/account/.staging: claude skill name is not approved", self.audit(1))

    def test_staging_folder_must_be_a_real_claude_folder(self) -> None:
        self.write(self.temp / "elsewhere/1/SKILL.md", "x")
        (self.skills / "synced/account/.staging").symlink_to(self.temp / "elsewhere")
        self.write(self.skills / ".system/.staging/1/SKILL.md", "x")
        output = self.audit(1)
        self.assertIn("synced/account/.staging: expected a real folder", output)
        self.assertIn(".system/.staging: codex skill name is not approved", output)

    def test_rex_skill_passes_only_with_the_approved_content(self) -> None:
        self.write(self.skills / "rex/SKILL.md", REX_SKILL)
        self.assertIn("4 checked, 0 failure(s), 0 notice(s)", self.audit(0))
        self.write(self.skills / "rex/tool.sh", "run")
        self.assertIn("rex: tool skill differs from the approved copy", self.audit(1))
        (self.skills / "rex/tool.sh").unlink()
        self.write(self.skills / "rex/SKILL.md", REX_SKILL + "changed")
        self.assertIn("rex: tool skill differs from the approved copy", self.audit(1))

    def test_local_list_approves_a_private_name(self) -> None:
        self.write(self.skills / "synced/account/mine/SKILL.md", "x")
        self.write(self.config / "approved-agent-skills.local.json", '{"claude": ["mine"]}')
        self.audit(0)

    def test_links_and_special_files_in_a_repo_skill_fail(self) -> None:
        skill = self.skills / "jj/SKILL.md"
        shutil.move(skill, self.temp / "same.md")
        skill.symlink_to(self.temp / "same.md")
        self.assertIn("jj: differs from the repo source", self.audit(1))
        skill.unlink()
        os.mkfifo(skill)
        self.assertIn("jj: differs from the repo source", self.audit(1))

    def test_vendor_folders_and_trash_must_be_real_folders(self) -> None:
        (self.temp / "elsewhere").mkdir()
        self.write(self.skills / "synced/account/SKILL.md", "x")
        shutil.rmtree(self.skills / ".system")
        for name in (".system", ".trash", "synced/other"):
            (self.skills / name).symlink_to(self.temp / "elsewhere")
        output = self.audit(1)
        for name in (".system", ".trash", "synced/other"):
            self.assertIn(f"[FAIL] {name}: expected a real folder", output)
        self.assertIn("[FAIL] synced/account/SKILL.md: unapproved skill file", output)

    def test_unexpected_and_missing_entries_are_notices(self) -> None:
        self.write(self.skills / "notes.txt", "x")
        self.write(self.skills / ".trash/notes.txt", "x")
        self.write(self.skills / ".trash/1-2/old/SKILL.md", "x")
        shutil.rmtree(self.skills / "jj")
        output = self.audit(0)
        self.assertIn("[NOTICE] notes.txt: unexpected file", output)
        self.assertIn("[NOTICE] .trash/notes.txt: unexpected file", output)
        self.assertIn("[NOTICE] .trash/1-2 (old): retired skill is still on disk", output)
        self.assertIn("[NOTICE] jj: repo skill is not installed", output)
        shutil.rmtree(self.skills)
        self.assertIn(".agents/skills does not exist", self.audit(0))

    def test_hidden_source_folder_is_not_a_repo_skill(self) -> None:
        (self.source / "private_dot_agents/private_skills/.claude/.cc-writes").mkdir(parents=True)
        self.assertNotIn(".claude", self.audit(0))
        self.write(self.skills / ".claude/SKILL.md", "x")
        self.assertIn("[FAIL] .claude: skill has no approved source", self.audit(1))

    def test_skill_file_in_trash_fails(self) -> None:
        self.write(self.skills / ".trash/SKILL.md", "x")
        self.assertIn(".trash/SKILL.md: Claude Code loads this file as a skill", self.audit(1))

    def test_finder_files_are_ignored_but_not_a_folder_with_that_name(self) -> None:
        checkout = self.private_checkout()
        for folder in (self.skills, self.skills / "jj", self.skills / ".system/imagegen", self.skills / "synced",
                       self.source / "private_dot_agents/private_skills/jj", checkout / "skills"):
            self.write(folder / ".DS_Store", "x")
        self.assertIn("0 failure(s), 0 notice(s)", self.audit(0))
        (self.skills / ".DS_Store").unlink()
        self.write(self.skills / ".DS_Store/SKILL.md", "x")
        self.assertIn(".DS_Store: skill has no approved source", self.audit(1))

    def test_pi_folder_is_checked_unless_it_is_the_shared_tree(self) -> None:
        folder = self.home / ".pi/agent/skills"
        self.write(folder / "react/SKILL.md", "react")
        (folder / "gone").symlink_to(self.temp / "gone")
        output = self.audit(1)
        self.assertIn("~/.pi/agent/skills/react: skill has no approved source", output)
        self.assertIn("~/.pi/agent/skills/gone: broken link", output)
        shutil.rmtree(folder)
        folder.symlink_to(self.skills)
        self.assertIn("3 checked, 0 failure(s)", self.audit(0))

    def test_folder_without_a_skill_file_is_a_notice(self) -> None:
        self.write(self.skills / "leftover/references/a.md", "x")
        self.assertIn("leftover: folder has no SKILL.md", self.audit(0))

    @unittest.skipIf(os.geteuid() == 0, "root can write every file")
    def test_omarchy_link_passes_only_when_the_target_is_read_only(self) -> None:
        skill = self.omarchy / "omarchy"
        self.write(skill / "SKILL.md", "x")
        (self.skills / "omarchy").symlink_to(skill)
        self.assertIn("your account can write the Omarchy skill", self.audit(1))
        (skill / "SKILL.md").chmod(0o444)
        skill.chmod(0o555)
        self.audit(0)

    def test_private_checkout_with_local_changes_fails(self) -> None:
        checkout = self.private_checkout()
        for name in ("secret/SKILL.md", "new/SKILL.md"):
            with self.subTest(name=name):
                self.assertIn("0 failure(s), 0 notice(s)", self.audit(0))
                self.write(checkout / "skills" / name, "edited")
                self.assertIn("private checkout has local changes", self.audit(1))
                self.git(checkout, "add", "-A")
                self.git(checkout, "commit", "-qm", "edit")

    def test_private_repo_can_name_its_folder(self) -> None:
        self.private_checkout()
        self.write(self.config / "private-skills.repos",
                   "example.invalid:me/other.git ~/.local/share/private-skills/mine\nexample.invalid:me/gone.git\n")
        output = self.audit(0)
        self.assertIn("private checkout is missing: ", output)
        self.assertIn("private-skills/gone", output)

    def test_private_skill_that_links_inside_its_checkout_passes(self) -> None:
        checkout = self.private_checkout()
        self.write(checkout / "shared/alias/SKILL.md", "x")
        (checkout / "skills/alias").symlink_to("../shared/alias")
        self.git(checkout, "add", "-A")
        self.git(checkout, "commit", "-qm", "alias")
        (self.skills / "alias").symlink_to(checkout / "skills/alias")
        self.assertIn("0 failure(s)", self.audit(0))

    def test_files_that_git_ignores_are_not_local_changes(self) -> None:
        checkout = self.private_checkout()
        self.write(checkout / ".gitignore", "cache/\n")
        self.git(checkout, "add", "-A")
        self.git(checkout, "commit", "-qm", "ignore")
        self.write(checkout / "cache/one", "x")
        self.assertIn("0 failure(s), 0 notice(s)", self.audit(0))

    def test_private_folder_without_git_does_not_hide_failures(self) -> None:
        shutil.rmtree(self.private_checkout() / ".git")
        self.write(self.skills / "react/SKILL.md", "react")
        output = self.audit(1)
        self.assertIn("react: skill has no approved source", output)
        self.assertIn("[INCOMPLETE] private checkout ", output)

    def test_client_folder_that_is_not_the_link_fails(self) -> None:
        link = self.home / ".claude/skills"
        link.unlink()
        link.mkdir()
        self.assertIn("~/.claude/skills is not a link", self.audit(1))

    def test_bad_input_is_incomplete(self) -> None:
        listing = self.config / "approved-agent-skills.json"
        good = listing.read_text(encoding="utf-8")
        for text in ("{", "[]", '{"claude": "pdf"}', '{"other": []}'):
            with self.subTest(text=text):
                listing.write_text(text, encoding="utf-8")
                self.assertIn("[INCOMPLETE]", self.audit(2))
        listing.unlink()
        self.assertIn(f"[INCOMPLETE] cannot read {listing}", self.audit(2))
        listing.write_text(good, encoding="utf-8")
        shutil.rmtree(self.source)
        self.assertIn("cannot find the repo skills", self.audit(2))


class HealthCheckTest(unittest.TestCase):
    TOOLS = ("zsh", "git", "curl", "chezmoi", "mise", "czu", "czuf", "czl", "czm", "czclean", "czvc", "chezmoi-rerun-script")

    def setUp(self) -> None:
        context = temporary_directory()
        temp = Path(context.__enter__()).resolve()
        self.addCleanup(context.__exit__, None, None, None)
        self.home, self.tools = temp / "home", temp / "tools"
        (self.home / ".oh-my-zsh").mkdir(parents=True)
        (self.home / ".zshrc").touch()
        (self.home / ".local").mkdir()
        (self.home / ".local/lib").symlink_to(ROOT / "dot_local/private_lib")
        self.tools.mkdir()
        for name in self.TOOLS:
            self.tool(name, "exit 0")
        self.tool("agent-skills-audit", 'printf "%s\\n" "$AUDIT_OUTPUT"; exit "$AUDIT_STATUS"')

    def tool(self, name: str, body: str) -> None:
        path = self.tools / name
        path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        path.chmod(0o755)

    def health(self, status: int, output: str, first: Path = Path("/nonexistent")) -> subprocess.CompletedProcess:
        env = {"HOME": str(self.home), "PATH": f"{first}:{self.tools}:/usr/bin:/bin", "CHEZMOI_ROLE": "workstation",
               "CHEZMOI_SOURCE_DIR": str(ROOT), "AUDIT_STATUS": str(status), "AUDIT_OUTPUT": output}
        return subprocess.run(["bash", str(HEALTH_CHECK)], env=env, capture_output=True, text=True,
                              stdin=subprocess.DEVNULL)

    def test_each_audit_result_has_a_health_result(self) -> None:
        for status, output, expected in (
            (0, "Agent skills: 3 checked", "[PASS] Agent skills come from approved sources"),
            (0, "[NOTICE] new content", "[WARN] Agent skills audit has notices to review\n[NOTICE] new content"),
            (1, "[FAIL] react", "[FAIL] Agent skills audit found an unapproved or changed skill\n[FAIL] react"),
            (2, "[INCOMPLETE] jj", "[WARN] Agent skills audit is incomplete\n[INCOMPLETE] jj"),
        ):
            with self.subTest(status=status, output=output):
                result = self.health(status, output)
                self.assertIn(expected, result.stdout)
                self.assertEqual(result.returncode, int("[FAIL]" in result.stdout), result.stdout)
                if sys.platform != "darwin":
                    self.assertEqual(result.returncode, int(status == 1), result.stdout)

    def test_missing_audit_command_is_a_warning(self) -> None:
        (self.tools / "agent-skills-audit").unlink()
        self.assertIn("[WARN] agent-skills-audit is not installed", self.health(0, "").stdout)

    def test_private_name_checks_have_a_health_result(self) -> None:
        names = self.home / ".config/dotfiles/private-names.txt"
        scan = self.home / ".local/state/chezmoi-maintenance/github-text-scan.json"
        self.assertIn("[WARN] Private name list is missing", self.health(0, "").stdout)
        for path in (names, scan):
            path.parent.mkdir(parents=True, mode=0o700)
        names.touch(mode=0o600)
        started = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        for findings, expected in ((None, "[WARN] The weekly check of GitHub text"), (0, "[PASS] GitHub text was checked"),
                                   (2, "[WARN] The last check of GitHub text for private names has 2 finding(s)")):
            with self.subTest(findings=findings):
                if findings is not None:
                    scan.write_text(json.dumps({"startedAt": started, "findings": findings}), encoding="utf-8")
                self.assertIn(expected, self.health(0, "").stdout)

    def test_each_shell_must_start_the_gh_that_checks_text(self) -> None:
        checked = self.home / ".local/bin/gh"
        checked.parent.mkdir()
        for first, login, expected in (("gh", "gh", "[WARN]"), ("gh", checked, "[WARN]"),
                                       (checked, "gh", "[WARN]"), (checked, checked, "[PASS]")):
            with self.subTest(first=str(first), login=str(login)):
                self.tool("gh", "exit 0")
                self.tool("zsh", f'[ "$1" != -lc ] || echo "{login if login != "gh" else self.tools / "gh"}"')
                if first == checked:
                    shutil.copy(self.tools / "gh", checked)
                output = self.health(0, "", first=checked.parent).stdout
                message = "gh checks text for this repo" if expected == "[PASS]" else "Some shells start a gh"
                self.assertIn(f"{expected} {message}", output)

    def test_a_clone_that_permits_a_raw_push_is_a_warning(self) -> None:
        origin, blocked = "git@github.com:richardjypark/dotfiles.git", "file:///use-dotfiles-push"
        for url, hooks, address, expected in (
            (origin, ".githooks", blocked, "[PASS] Only dotfiles-push can push"),
            (origin, "", blocked, "[WARN] A raw push"),
            (origin, ".githooks", "", "[WARN] A raw push"),
            ("git@github.com:other/dotfiles.git", "", "", None),
        ):
            with self.subTest(url=url, hooks=hooks, address=address):
                self.tool("git", f"""for name; do :; done
case "$name" in
  remote.origin.url) echo "{url}" ;;
  core.hooksPath) echo "{hooks}" ;;
  remote.origin.pushurl) echo "{address}" ;;
esac""")
                lines = [line for line in self.health(0, "").stdout.splitlines() if "raw push" in line or "can push" in line]
                self.assertEqual([line.startswith(expected or "-") for line in lines], [True] * bool(expected), lines)


class RepoDataTest(unittest.TestCase):
    def test_approved_list_is_sorted_and_unique(self) -> None:
        for names in json.loads(APPROVED.read_text(encoding="utf-8")).values():
            self.assertEqual(names, sorted(set(names)))

    def test_repo_skill_paths_need_no_chezmoi_translation(self) -> None:
        prefixes = (".", "dot_", "private_", "executable_", "exact_", "symlink_", "readonly_", "empty_", "literal_",
                    "encrypted_", "create_", "modify_", "remove_", "run_")
        for path in REPO_SKILLS.rglob("*"):
            if path.is_dir() or path.name == ".DS_Store":
                continue
            with self.subTest(path=path):
                self.assertFalse(any(part.startswith(prefixes) for part in path.relative_to(REPO_SKILLS).parts))
                self.assertNotIn(path.suffix, {".tmpl", ".literal"})
                self.assertFalse(path.stat().st_mode & 0o111, "chezmoi drops this execute bit")


if __name__ == "__main__":
    unittest.main()
