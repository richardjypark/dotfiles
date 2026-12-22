#!/usr/bin/env python3
"""Behavior tests for dot_local/bin/executable_agent-skills-audit."""

from __future__ import annotations

import json
import os
import pty
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
from temp import temporary_directory  # noqa: E402


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "dot_local/bin/executable_agent-skills-audit"
APPROVED = ROOT / "private_dot_config/private_dotfiles/approved-agent-skills.json"
REPO_SKILLS = ROOT / "private_dot_agents/private_skills"


class AgentSkillsAuditTest(unittest.TestCase):
    def setUp(self) -> None:
        context = temporary_directory()
        self.temp = Path(context.__enter__()).resolve()
        self.addCleanup(context.__exit__, None, None, None)
        self.addCleanup(self.make_writable)
        self.home = self.temp / "home"
        self.source = self.temp / "source"
        self.omarchy = self.temp / "omarchy"
        self.skills = self.home / ".agents/skills"
        self.config = self.home / ".config/dotfiles"
        self.baseline = self.home / ".local/state/dotfiles/agent-skills-baseline.json"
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
                        GIT_COMMITTER_NAME="test", GIT_COMMITTER_EMAIL="test@example.invalid")
        self.command = [sys.executable, str(SCRIPT), "--omarchy-skills", str(self.omarchy)]

    def make_writable(self) -> None:
        for path in [self.omarchy, *self.omarchy.rglob("*")]:
            path.chmod(0o755)

    def write(self, path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def audit(self, expected: int, *arguments: str) -> str:
        result = subprocess.run([*self.command, *arguments], env=self.env, capture_output=True, text=True,
                                stdin=subprocess.DEVNULL)
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, expected, output)
        self.assertNotIn("Traceback", output)
        return output

    def accept(self, answer: str = "yes") -> int:
        parent, child = pty.openpty()
        try:
            os.write(parent, f"{answer}\n".encode())
            process = subprocess.run([*self.command, "--accept"], env=self.env, stdin=child, stdout=child,
                                     stderr=child, timeout=30)
            return process.returncode
        finally:
            os.close(child)
            os.close(parent)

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

    def test_missing_baseline_is_a_notice_and_writes_nothing(self) -> None:
        self.assertIn("no baseline", self.audit(0))
        self.assertFalse(self.baseline.exists())

    def test_accepted_host_is_clean(self) -> None:
        self.assertEqual(self.accept(), 0)
        self.assertIn("0 failure(s), 0 notice(s)", self.audit(0))
        self.assertEqual(self.baseline.stat().st_mode & 0o777, 0o600)

    def test_unknown_skill_fails_and_marks_risky_files(self) -> None:
        self.write(self.skills / "react/SKILL.md", "react")
        self.write(self.skills / "react/node_modules/@tsconfig/strictest/index.js", "run()")
        output = self.audit(1)
        self.assertIn("react: skill has no approved source", output)
        self.assertIn("index.js [node_modules, script]", output)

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

    def test_changed_added_and_missing_repo_files_fail(self) -> None:
        skill = self.skills / "jj/SKILL.md"
        skill.write_text("changed", encoding="utf-8")
        self.assertIn("jj: differs from the repo source", self.audit(1))
        skill.write_text("jj", encoding="utf-8")
        self.write(self.skills / "jj/run.sh", "true")
        self.assertIn("run.sh [script]", self.audit(1))
        (self.skills / "jj/run.sh").unlink()
        skill.unlink()
        self.assertIn("jj: differs from the repo source", self.audit(1))

    def test_repo_skill_replaced_by_a_link_fails(self) -> None:
        shutil.move(self.skills / "jj", self.temp / "jj")
        (self.skills / "jj").symlink_to(self.temp / "jj")
        self.assertIn("jj: expected a real folder", self.audit(1))

    def test_new_vendor_names_fail_and_accept_does_not_clear_them(self) -> None:
        self.write(self.skills / ".system/new-codex/SKILL.md", "x")
        self.write(self.skills / "synced/account/new-claude/SKILL.md", "x")
        output = self.audit(1)
        self.assertIn(".system/new-codex: codex skill name is not approved", output)
        self.assertIn("synced/account/new-claude: claude skill name is not approved", output)
        self.assertEqual(self.accept(), 1)
        self.assertIn("2 failure(s)", self.audit(1))

    def test_local_list_approves_a_private_name(self) -> None:
        self.write(self.skills / "synced/account/mine/SKILL.md", "x")
        self.write(self.config / "approved-agent-skills.local.json", '{"claude": ["mine"]}')
        self.audit(0)

    def test_vendor_update_is_a_notice_that_names_the_file(self) -> None:
        self.accept()
        self.write(self.skills / ".system/imagegen/scripts/new.py", "x")
        output = self.audit(0)
        self.assertIn(".system/imagegen changed since the baseline", output)
        self.assertIn("scripts/new.py [script]", output)
        self.accept()
        self.assertIn("0 notice(s)", self.audit(0))

    def test_new_retired_skill_is_a_notice(self) -> None:
        self.accept()
        self.write(self.skills / ".trash/1-2/old/SKILL.md", "x")
        self.assertIn(".trash/1-2 (old) is not in the baseline", self.audit(0))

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

    def test_private_checkout_reports_commits_and_local_changes(self) -> None:
        checkout = self.private_checkout()
        self.accept()
        self.assertIn("0 notice(s)", self.audit(0))
        self.write(checkout / "skills/secret/SKILL.md", "edited")
        self.assertIn("private checkout has local changes", self.audit(1))
        self.git(checkout, "commit", "-qam", "edit")
        self.assertIn("private checkout moved from", self.audit(0))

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
        listing.write_text(good, encoding="utf-8")
        self.write(self.baseline, '{"skills": []}')
        self.assertIn("[INCOMPLETE]", self.audit(2))
        self.baseline.unlink()
        shutil.rmtree(self.source)
        self.assertIn("cannot find the repo skills", self.audit(2))

    def test_accept_needs_a_terminal_and_a_yes(self) -> None:
        self.assertIn("--accept needs a terminal", self.audit(2, "--accept"))
        self.assertEqual(self.accept("no"), 2)
        self.assertFalse(self.baseline.exists())


class RepoDataTest(unittest.TestCase):
    def test_approved_list_is_sorted_and_unique(self) -> None:
        for names in json.loads(APPROVED.read_text(encoding="utf-8")).values():
            self.assertEqual(names, sorted(set(names)))

    def test_repo_skill_paths_need_no_chezmoi_translation(self) -> None:
        prefixes = ("dot_", "private_", "executable_", "exact_", "symlink_", "readonly_", "empty_", "literal_",
                    "encrypted_", "create_", "modify_", "remove_", "run_")
        for path in REPO_SKILLS.rglob("*"):
            with self.subTest(path=path):
                self.assertFalse(path.name.startswith(prefixes) or path.suffix in {".tmpl", ".literal"})


if __name__ == "__main__":
    unittest.main()
