#!/usr/bin/env python3
"""Regression checks for canonical agent instructions and client safety."""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]


class AgentInstructionPolicyTest(unittest.TestCase):
    def test_claude_imports_only_the_canonical_root_guide(self) -> None:
        claude = (REPO_ROOT / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertEqual(claude, "# CLAUDE.md\n\n@AGENTS.md\n")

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
        self.assertIn(".claude/settings.local.json", agents)
        self.assertIn("autoCommit", agents)
        self.assertIn("Prefer `jj`", agents)

    def test_tracked_claude_settings_keep_safety_prompts(self) -> None:
        template = (REPO_ROOT / "private_dot_claude/modify_private_settings.json").read_text(
            encoding="utf-8"
        )
        defaults = template.split("$defaults := `", 1)[1].split("`", 1)[0]
        settings = json.loads(defaults)
        self.assertIs(settings.get("skipDangerousModePermissionPrompt"), False)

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

    def test_repo_local_claude_allowlist_keeps_sandbox_prompts(self) -> None:
        settings = json.loads(
            (REPO_ROOT / ".claude/settings.local.json").read_text(encoding="utf-8")
        )
        sandbox = settings.get("sandbox", {})
        self.assertIs(sandbox.get("enabled"), True)
        self.assertIs(sandbox.get("autoAllowBashIfSandboxed"), False)


class ClaudeHarnessRulesTest(unittest.TestCase):
    """Rules that must not bend live in the harness, not only in AGENTS.md prose."""

    HOOKS = REPO_ROOT / ".claude/hooks"

    def settings(self) -> dict:
        return json.loads((REPO_ROOT / ".claude/settings.local.json").read_text(encoding="utf-8"))

    def test_irreversible_actions_are_denied(self) -> None:
        deny = self.settings()["permissions"]["deny"]
        for rule in ("Bash(git push *)", "Bash(jj git push *)", "Read(**/*.env)", "Read(**/.env.*)",
                     "Read(~/.config/dotfiles/*.env)", "Read(~/.ssh/id_*)"):
            self.assertIn(rule, deny)

    def test_read_deny_rules_use_forms_the_sandbox_enforces(self) -> None:
        template = (REPO_ROOT / "private_dot_claude/modify_private_settings.json").read_text(encoding="utf-8")
        managed = re.findall(r'"(Read\([^"]+\))"', template.split("$managedDeny := list", 1)[1].split("-}}", 1)[0])
        rules = [r for r in self.settings()["permissions"]["deny"] if r.startswith("Read(")] + managed
        self.assertGreater(len(managed), 0)
        for rule in rules:
            pattern = rule[len("Read("):-1].lstrip("!")
            with self.subTest(rule=rule):
                self.assertTrue(pattern.startswith(("**/", "~/", "//", "/")),
                                "A bare pattern such as *.env binds only the Read tool, not the sandbox; use **/*.env")

    def test_fixed_prompts_cover_only_commands_that_destroy_or_change_the_home(self) -> None:
        permissions = self.settings()["permissions"]
        for rule in ("Bash(git reset --hard *)", "Bash(git clean *)", "Bash(git stash drop *)",
                     "Bash(jj op abandon *)", "Bash(chezmoi apply *)"):
            self.assertIn(rule, permissions["ask"])
        for command in ("git checkout", "git switch", "git restore", "git commit", "jj abandon", "jj restore"):
            self.assertFalse([rule for rule in permissions["ask"] if rule.startswith(f"Bash({command} ")],
                             "An ask rule overrides auto mode and also prompts in a scratch copy")
        self.assertFalse([rule for rule in permissions["allow"] if rule.startswith("Bash(")],
                         "A Bash allow rule skips the auto mode check, so git -C <dir> push would run unseen")

    def test_web_fetch_is_allowed_only_for_known_domains(self) -> None:
        allowed = {rule for rule in self.settings()["permissions"]["allow"] if rule.startswith("WebFetch")}
        self.assertLessEqual(allowed, {f"WebFetch(domain:{name})" for name in (
            "api.github.com", "github.com", "pkgs.tailscale.com", "release-assets.githubusercontent.com")})

    def test_private_names_have_a_rule_a_check_and_an_approval(self) -> None:
        agents = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
        safety = agents.split("## Safety rules", 1)[1].split("\n## ", 1)[0]
        for text in ("~/.config/dotfiles/private-names.txt", "`--no-name-list` only when the user approves"):
            self.assertIn(text, safety)
        self.assertIn("scripts/check-public-files.py", agents.split("## Enforced checks", 1)[1])
        for command in ("*dotfiles-push", "gh", "*/gh"):
            self.assertIn(f"Bash({command} *--no-name-list*)", self.settings()["permissions"]["ask"])

    def test_rm_hook_blocks_critical_targets_and_ignores_temp_files(self) -> None:
        settings = self.settings()
        self.assertFalse([rule for rule in settings["permissions"]["ask"] if rule.startswith("Bash(rm ")],
                         "An rm ask rule overrides auto mode and prompts for every temp directory")
        script = REPO_ROOT / "private_dot_claude/hooks/executable_block-critical-rm.py"
        home, repo = "/home/tester", "/home/tester/.local/share/chezmoi"
        blocked = ["rm -rf *", "rm -rf ./*", "rm -rf .", "rm -rf ..", "rm -rf .*", "rm -rf /", "rm -rf /*",
                   "rm -rf ~", "rm -rf ~/", "rm -rf ~/*", 'rm -rf "$HOME"', "rm -rf ${HOME}/*", "rm -r -f ~",
                   "rm -fr ~", "rm --recursive ~", "rm ~ -rf", "rm -rf -- ~", "sudo rm -rf /etc/ssh",
                   "/bin/rm -rf /home", "rm -rf ~/Documents", "rm -rf ~/.ssh/keys", "rm -rf .git", "rm -rf .jj/repo",
                   f"rm -rf {repo}", "rm -rf ~/.local/share", "cd /tmp/x && rm -rf *", "cd ~ && rm -rf Documents",
                   "echo a\nrm -rf ~", "bash -c 'rm -rf ~'", "D=~; rm -rf $D", "rm -rf /tmp/x ~",
                   "if true; then rm -rf ~; fi", "bash <<EOF\nrm -rf ~\nEOF", "rm -rf --no-preserve-root /tmp/x"]
        allowed = ["rm -rf /tmp/claude-1000/x", 'rm -rf "$TMPDIR/x"', "rm -rf build", "rm -rf /tmp/x/*",
                   "S=/tmp/s; cd $S; rm -rf jjt; mkdir jjt; export HOME=$S/home; mkdir -p $HOME",
                   "cd /tmp/x && rm -rf remote/.git", "rm -f *.log", "rm -rf ~/.cache/tool", "git rm -rf .",
                   "echo 'rm -rf ~'", "git commit -m 'block rm -rf ~'", "ls ~", "rm -rf node_modules dist",
                   "cat > n.md <<'EOF'\nDon't run this:\nrm -rf ~\nEOF"]
        other = "/home/tester/work/app"
        cases = [(command, repo, 2) for command in blocked] + [(command, repo, 0) for command in allowed]
        cases += [(command, other, 2) for command in (
            "rm -rf *", "rm -rf ~", "rm -rf .git", f"rm -rf {other}", "rm -rf ~/work", f"rm -rf {repo}",
            "rm -rf ~/.local/share/chezmoi/.jj", "rm -rf ~/.local/share")]
        cases += [(command, other, 0) for command in ("rm -rf node_modules", f"rm -rf {other}/dist")]
        for command, project, expected in cases:
            with self.subTest(command=command, project=project):
                result = subprocess.run(
                    ["python3", "-I", str(script)],
                    input=json.dumps({"tool_input": {"command": command}, "cwd": project}), capture_output=True,
                    text=True, timeout=10, env={**os.environ, "HOME": home, "CLAUDE_PROJECT_DIR": project})
                self.assertEqual(result.returncode, expected, result.stderr)

    def test_hooks_run_only_files_the_sandbox_cannot_write(self) -> None:
        hooks = self.settings()["hooks"]
        commands = [h["command"] for groups in hooks.values() for group in groups for h in group["hooks"]]
        pre = [h["command"] for group in hooks["PreToolUse"] if group["matcher"] == "Bash"
               for h in group["hooks"]]
        self.assertTrue(any("backup-before-risky.py" in command for command in pre))
        for command in commands:
            scripts = re.findall(r"\$CLAUDE_PROJECT_DIR/([^\"' ]+)", command)
            self.assertTrue(scripts, command)
            for script in scripts:
                self.assertTrue(script.startswith(".claude/hooks/"), command)
                self.assertTrue((REPO_ROOT / script).is_file(), script)
        source = (self.HOOKS / "backup-before-risky.py").read_text(encoding="utf-8")
        self.assertNotIn('"jj"', source)

    def run_backup(self, command: str, repo: Path, backups: Path) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["python3", "-I", str(self.HOOKS / "backup-before-risky.py")],
            input=json.dumps({"tool_input": {"command": command}}), capture_output=True, text=True,
            timeout=60, env={**os.environ, "CLAUDE_PROJECT_DIR": str(repo),
                             "DOTFILES_BACKUP_DIR": str(backups)},
        )

    def test_backup_hook_bundles_before_risky_commands_only(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repo, backups = Path(directory) / "repo", Path(directory) / "backups"
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com",
                            "commit", "-q", "--allow-empty", "-m", "t"], check=True)
            (repo / "untracked.txt").write_text("unsaved work\n")
            risky = ["./tests/all", "cd x && bash tests/all", "chezmoi -S . apply",
                     "sudo ./scripts/bootstrap-omarchy.sh", "FOO=1 chezmoi update",
                     "UV_CACHE_DIR=x uv run --quiet --no-project --with PyYAML ./tests/all",
                     "timeout 600 ./tests/all > log 2>&1",
                     "python3 scripts/agent-run.py run 2026-01-01-demo -- ./tests/all",
                     "echo a\n./tests/all", "git status\nchezmoi apply", "echo a # don't stop\n./tests/all",
                     "cat > n.md <<'EOF'\nthe client's file\nEOF\n./tests/all", "echo 'open\n./tests/all",
                     "bash <<EOF\n./tests/all\nEOF", "FOO=1 \\\n  chezmoi apply", "timeout 600 chezmoi apply",
                     "if true; then chezmoi apply; fi", "./tests/all>log",
                     "chezmoi apply # not --dry-run", "echo a\nchezmoi apply  # without -n",
                     "# Don't skip this\n./tests/all\n# It's done", "$SHELL <<EOF\n./tests/all\nEOF",
                     "ssh host <<EOF\ndon't stop\n./tests/all\nit's done\nEOF", "bash -c 'chezmoi apply'",
                     'out="$(./tests/all)"', "cat > run.sh <<'EOF'\n./tests/all\nEOF\nbash run.sh",
                     "timeout 600 git bisect run ./tests/all", "if git bisect run ./tests/all; then echo a; fi",
                     "timeout 600 bash scripts/bootstrap-omarchy.sh"]
            safe = ["git status", "chezmoi diff", "cat tests/all", "grep -r apply .chezmoiscripts/",
                    "chezmoi apply --dry-run --refresh-externals", "chezmoi -n apply",
                    "sed -n '140,158p' tests/all", "git diff tests/all",
                    "git status\ncat tests/all", "ls > tests.log\nchezmoi diff"]
            for command in risky + safe:
                with self.subTest(command=command):
                    before = set(backups.glob("*.bundle"))
                    result = self.run_backup(command, repo, backups)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    made = set(backups.glob("*.bundle")) - before
                    self.assertEqual(len(made), 1 if command in risky else 0)
            restored = Path(directory) / "restored"
            newest = max(backups.glob("*.bundle"), key=lambda p: p.stat().st_mtime)
            subprocess.run(["git", "init", "-q", str(restored)], check=True)
            subprocess.run(["git", "-C", str(restored), "fetch", "-q", str(newest),
                            "refs/dotfiles-backup/working-tree"], check=True, capture_output=True)
            content = subprocess.run(["git", "-C", str(restored), "show", "FETCH_HEAD:untracked.txt"],
                                     capture_output=True, text=True, check=True).stdout
            self.assertEqual(content, "unsaved work\n")

    def test_backup_hook_runs_no_git_hook_files_and_keeps_bundles_private(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repo, backups = Path(directory) / "repo", Path(directory) / "backups"
            marker = Path(directory) / "hook-ran"
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com",
                            "commit", "-q", "--allow-empty", "-m", "t"], check=True)
            hooks = repo / "planted-hooks"
            hooks.mkdir()
            for name in ("post-index-change", "reference-transaction"):
                (hooks / name).write_text(f"#!/bin/sh\necho {name} >> '{marker}'\n")
                (hooks / name).chmod(0o755)
            subprocess.run(["git", "-C", str(repo), "config", "core.hooksPath", "planted-hooks"], check=True)
            backups.mkdir(mode=0o755)
            backups.chmod(0o755)
            result = self.run_backup("./tests/all", repo, backups)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(marker.exists(), marker.read_text() if marker.exists() else "")
            self.assertEqual(backups.stat().st_mode & 0o777, 0o700)
            for bundle in backups.glob("*.bundle"):
                self.assertEqual(bundle.stat().st_mode & 0o077, 0)

    def test_backup_hook_blocks_when_the_bundle_fails(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            result = self.run_backup("./tests/all", Path(directory) / "missing", Path(directory) / "b")
            self.assertEqual(result.returncode, 2)
            self.assertIn("Blocked", result.stderr)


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

    def test_verifier_agent_has_no_edit_tools_and_uses_the_shared_brief(self) -> None:
        text = (REPO_ROOT / ".claude/agents/repo-verifier.md").read_text(encoding="utf-8")
        tools = re.search(r"(?m)^tools: (.+)$", text).group(1).split(", ")
        self.assertLessEqual(set(tools), {"Read", "Grep", "Glob", "Bash"})
        self.assertNotIn("permissionMode", text)
        self.assertIn(f"{self.SKILL}/references/verifier.md", text)
        self.assertTrue((REPO_ROOT / self.SKILL / "references/verifier.md").is_file())

    def test_tracked_agents_are_not_ignored_and_run_state_is(self) -> None:
        def ignored(path: str) -> bool:
            return subprocess.run(["git", "-C", str(REPO_ROOT), "check-ignore", "-q", "--no-index", path]).returncode == 0
        self.assertFalse(ignored(".claude/agents/repo-verifier.md"))
        self.assertTrue(ignored(".agent-runs/demo/spec.json"))
        self.assertTrue(ignored(".claude/worktrees/demo/file"))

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
