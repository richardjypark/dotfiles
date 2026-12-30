#!/usr/bin/env python3
"""Regression checks for canonical agent instructions and client safety."""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]


class AgentInstructionPolicyTest(unittest.TestCase):
    def test_guide_is_not_rendered_into_home(self) -> None:
        # A copy in ~ loads in every project under the home directory.
        targets = subprocess.check_output(
            ["chezmoi", "--source", str(REPO_ROOT), "managed", "--path-style=relative",
             "--exclude=externals,scripts,remove"], text=True, timeout=60,
        ).splitlines()
        self.assertNotIn(".codex/AGENTS.md", targets)
        self.assertEqual([target for target in targets if not target.startswith(".")], [])

    def test_cleanup_removes_only_dotfiles_guide_copies(self) -> None:
        script = REPO_ROOT / ".chezmoiscripts/run_onchange_after_95-remove-home-agent-guides.sh"
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            (home / ".codex").mkdir()
            (home / "AGENTS.md").write_text(
                "# AGENTS.md\n\nAgent operating guide for this chezmoi dotfiles repository.\n")
            (home / "CLAUDE.md").write_text("# CLAUDE.md\n\n@AGENTS.md\n")
            user_guide = "# AGENTS.md\n\nMy own rules for every project.\n"
            (home / ".codex/AGENTS.md").write_text(user_guide)
            result = subprocess.run(["bash", str(script)], env={**os.environ, "HOME": str(home)},
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse((home / "AGENTS.md").exists())
            self.assertFalse((home / "CLAUDE.md").exists())
            self.assertEqual((home / ".codex/AGENTS.md").read_text(), user_guide)
            self.assertIn("Kept", result.stderr)

    def test_shared_guide_keeps_client_permission_policy(self) -> None:
        agents = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("permission-prompt bypasses", agents)
        self.assertIn("autoCommit", agents)
        self.assertIn("Prefer `jj`", agents)

    def test_private_names_have_a_rule_and_a_check(self) -> None:
        agents = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
        safety = agents.split("## Safety rules", 1)[1].split("\n## ", 1)[0]
        for text in ("~/.config/dotfiles/private-names.txt", "`--no-name-list` only when the user approves"):
            self.assertIn(text, safety)
        self.assertIn("scripts/check-public-files.py", agents.split("## Enforced checks", 1)[1])

    def test_tracked_antigravity_settings_strip_bypass_presets_and_blanket_allows(self) -> None:
        template = (REPO_ROOT / "dot_gemini/antigravity-cli/modify_private_settings.json").read_text(
            encoding="utf-8"
        )
        for token in (
            '"always-proceed"',
            '"turbo"',
            '"command(*)"',
            '"unsandboxed(*)"',
            '"read_file(~/.git-credentials)"',
            '"command(sudo)"',
            '"command(dd)"',
            '"command(mkfs)"',
            '"command(regex:mkfs\\\\..+)"',
            '"command(git reset --hard)"',
            '"command(git clean)"',
            '"command(git push --force)"',
            '"command(git push -f)"',
            r'"command(regex:git push (--force|-f|\\+).*)"',
            r'"command(regex:git push \\S+ (--force|-f|\\+).*)"',
            r'"command(regex:git push \\S+ \\S+ (--force|-f|\\+).*)"',
        ):
            self.assertIn(token, template)
        hooks = (REPO_ROOT / "dot_gemini/config/modify_hooks.json").read_text(encoding="utf-8")
        self.assertIn("block-critical-rm.py", hooks)


class ClientNeutralSkillTextTest(unittest.TestCase):
    """Every agent client loads the shared skill tree."""

    # Tool names that exist in only one client. Write "load the `<name>` skill"
    # or describe the action instead.
    CLIENT_ONLY = re.compile(r"\b(Skill tool|AskUserQuestion|TodoWrite|Task tool|ExitPlanMode)\b")

    def test_shared_skills_name_no_client_only_tools(self) -> None:
        root = REPO_ROOT / "private_dot_agents/private_skills"
        hits = [
            f"{path.relative_to(REPO_ROOT)}:{number}: {match.group(1)}"
            for path in sorted(root.rglob("*.md"))
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
            for match in [self.CLIENT_ONLY.search(line)] if match
        ]
        self.assertEqual(hits, [], "Use client-neutral wording, such as: load the `jj` skill.")


class MultiAgentWorkflowTest(unittest.TestCase):
    """The workflow text, the verifier agent and the script must agree."""

    SKILL = "private_dot_agents/private_skills/dotfiles-multi-agent"

    def test_shared_verifier_brief_exists_and_run_state_is_ignored(self) -> None:
        self.assertTrue((REPO_ROOT / self.SKILL / "references/verifier.md").is_file())
        result = subprocess.run(["git", "-C", str(REPO_ROOT), "check-ignore", "-q", "--no-index",
                                 ".agent-runs/demo/spec.json"])
        self.assertEqual(result.returncode, 0)

    def test_skill_names_only_real_script_actions(self) -> None:
        text = (REPO_ROOT / self.SKILL / "SKILL.md").read_text(encoding="utf-8")
        used = set(re.findall(r"scripts/agent-run\.py ([a-z]+)", text))
        self.assertEqual(used, {"new", "run", "status", "verify", "verdict", "packet"})

    def test_guide_and_skill_give_the_same_packet_command(self) -> None:
        publishing = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8").split("## Publishing", 1)[1].split("\n## ", 1)[0]
        skill = (REPO_ROOT / self.SKILL / "SKILL.md").read_text(encoding="utf-8")
        for text in (publishing, skill):
            self.assertIn('--title "<title>" --body-file <file>', text)

    def test_guide_sends_planned_changes_to_the_skill(self) -> None:
        planning = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8").split("## Planning", 1)[1].split("\n## ", 1)[0]
        self.assertIn("`dotfiles-multi-agent`", planning)


class SkillCatalogTest(unittest.TestCase):
    """Clients skip a skill whose frontmatter they cannot read, so a broken one fails quietly."""

    def test_each_skill_names_its_folder_and_has_a_one_line_description(self) -> None:
        paths = sorted((REPO_ROOT / "private_dot_agents/private_skills").glob("*/SKILL.md"))
        self.assertTrue(paths)
        for path in paths:
            with self.subTest(skill=path.parent.name):
                lines = path.read_text(encoding="utf-8").splitlines()
                self.assertEqual(lines[0], "---")
                self.assertIn("---", lines[1:], "unclosed frontmatter")
                fields = dict(line.split(": ", 1) for line in lines[1:lines.index("---", 1)]
                              if ": " in line and line[:1].strip())
                self.assertEqual(fields.get("name"), path.parent.name)
                description = fields.get("description", "").strip().strip('"')
                self.assertTrue(description, "empty description")
                self.assertNotIn(description, {">", "|", ">-", "|-"}, "multiline description")


if __name__ == "__main__":
    unittest.main()
