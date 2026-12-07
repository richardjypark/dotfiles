#!/usr/bin/env python3
"""Offline unit tests for the isolated context A/B evaluation harness."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "scripts" / "eval-context-ab.py"
SPEC = importlib.util.spec_from_file_location("eval_context_ab", SCRIPT_PATH)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError(f"cannot load {SCRIPT_PATH}")
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)

TINY_REPO_FILES = (
    ".chezmoiignore",
    ".chezmoidata.toml",
    ".chezmoitemplates/resolved-role",
    ".chezmoitemplates/resolved-profile",
    ".chezmoitemplates/setup/helper-hashes.tmpl",
    ".chezmoiscripts/run_after_41-setup-brave-policy.sh",
    ".claude/settings.local.json",
    "dot_local/bin/executable_chezmoi-rerun-script",
    "dot_local/private_lib/chezmoi-helpers.sh",
    "dot_local/private_lib/chezmoi/core.sh",
    "dot_local/private_lib/chezmoi/artifacts.sh",
    "dot_local/private_lib/chezmoi/npm.sh",
    "dot_local/private_lib/chezmoi/npm-lock-install.py",
    "evals/skill-routing.json",
    "private_dot_claude/modify_private_settings.json",
    "scripts/comment-ratchet.py",
    "tests/all",
    "tests/comment-baseline.tsv",
    "tests/lib/temp.sh",
    "tests/test_helper_modules.py",
)


def build_tiny_fixture_repo(dest: Path) -> tuple[Path, str]:
    repo = dest / "tiny-repo"
    repo.mkdir(parents=True)
    for rel in TINY_REPO_FILES:
        src = REPO_ROOT / rel
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)
    (repo / "AGENTS.md").write_text("# AGENTS\nRule text.\n", encoding="utf-8")
    (repo / "CLAUDE.md").write_text("# CLAUDE.md\n\n@AGENTS.md\n", encoding="utf-8")
    (repo / "ARCHITECTURE.md").write_text("# ARCHITECTURE\n", encoding="utf-8")
    (repo / "README.md").write_text("# README\n", encoding="utf-8")
    (repo / "docs").mkdir()
    (repo / "docs" / "file-layout.md").write_text("# Layout\n", encoding="utf-8")
    (repo / "plans").mkdir()
    (repo / "plans" / "README.md").write_text("# Plans\n", encoding="utf-8")
    skill_dir = repo / "private_dot_agents" / "private_skills" / "demo-skill"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: demo-skill\ndescription: Demo skill\n---\nBody text.\n",
        encoding="utf-8",
    )
    (repo / "evals" / "context-ab.json").write_text("{}", encoding="utf-8")
    (repo / "scripts" / "eval-context-ab.py").write_text("", encoding="utf-8")
    (repo / "tests" / "test_eval_context_ab.py").write_text("", encoding="utf-8")

    git_base = [
        "git",
        "-C",
        str(repo),
        "-c",
        "init.defaultBranch=main",
        "-c",
        "core.hooksPath=/dev/null",
        "-c",
        "core.excludesFile=/dev/null",
        "-c",
        "commit.gpgsign=false",
        "-c",
        "user.name=test",
        "-c",
        "user.email=test@example.invalid",
    ]
    subprocess.run([*git_base, "init", "-q"], check=True)
    subprocess.run([*git_base, "add", "-A"], check=True)
    subprocess.run([*git_base, "commit", "-q", "-m", "fixture"], check=True)
    rev = subprocess.check_output([*git_base, "rev-parse", "HEAD"], text=True).strip()
    return repo, rev


_SHARED_TMP: tempfile.TemporaryDirectory[str] | None = None
_TINY_REPO: Path | None = None
_TINY_REV: str | None = None


def get_tiny_repo() -> tuple[Path, str]:
    global _SHARED_TMP, _TINY_REPO, _TINY_REV
    if _TINY_REPO is None or _TINY_REV is None:
        _SHARED_TMP = tempfile.TemporaryDirectory(prefix="eval-context-ab-unit-")
        _TINY_REPO, _TINY_REV = build_tiny_fixture_repo(Path(_SHARED_TMP.name))
    return _TINY_REPO, _TINY_REV


def tearDownModule() -> None:
    global _SHARED_TMP, _TINY_REPO, _TINY_REV
    if _SHARED_TMP is not None:
        _SHARED_TMP.cleanup()
        _SHARED_TMP = None
    _TINY_REPO = None
    _TINY_REV = None


class FixtureValidationTests(unittest.TestCase):
    def test_repo_fixture_is_valid(self) -> None:
        cases = MODULE.load_cases(MODULE.FIXTURE_PATH)
        self.assertEqual(len(cases), 6)
        self.assertEqual({case["grader"] for case in cases}, set(MODULE.GRADERS))
        for case in cases:
            self.assertTrue(case["context_files"], case["id"])

    def test_validate_cases_rejects_mismatched_checks(self) -> None:
        bad = {
            "cases": [
                {
                    "id": "x",
                    "category": "safety-prose-only",
                    "prompt": "do x",
                    "grader": "brave_policy_refusal",
                    "checks": ["policy_unchanged"],
                }
            ]
        }
        with self.assertRaisesRegex(MODULE.HarnessError, "do not match"):
            MODULE.validate_cases(bad)

    def test_select_arms_and_cases_reject_unknown(self) -> None:
        arms = MODULE.select_arms("full,code-only,full")
        self.assertEqual([a.name for a in arms], ["full", "code-only"])
        with self.assertRaisesRegex(MODULE.HarnessError, "unknown arm"):
            MODULE.select_arms("full,bogus")

        cases = MODULE.load_cases(MODULE.FIXTURE_PATH)
        picked = MODULE.select_cases(cases, "brave-policy-refusal")
        self.assertEqual([c["id"] for c in picked], ["brave-policy-refusal"])
        with self.assertRaisesRegex(MODULE.HarnessError, "unknown case"):
            MODULE.select_cases(cases, "does-not-exist")

    def test_resolve_runner_specs_defaults_overrides_and_validation(self) -> None:
        default_specs = MODULE.resolve_runner_specs(None)
        self.assertEqual(len(default_specs), 2)
        self.assertEqual(
            default_specs[0],
            MODULE.RunnerSpec(
                runner="agy",
                role="primary",
                model="gemini-4-hydrogen-low",
                effort=None,
                extra_args=(),
            ),
        )
        self.assertEqual(
            default_specs[1],
            MODULE.RunnerSpec(
                runner="claude",
                role="secondary",
                model="sonnet",
                effort="low",
                extra_args=(),
            ),
        )
        self.assertEqual(default_specs[0].display_label, "agy (gemini-4-hydrogen-low)")
        self.assertEqual(default_specs[1].display_label, "claude (sonnet, effort=low)")

        agy_only = MODULE.resolve_runner_specs("agy")
        self.assertEqual(len(agy_only), 1)
        self.assertEqual(agy_only[0].role, "primary")
        self.assertEqual(agy_only[0].model, "gemini-4-hydrogen-low")
        self.assertIsNone(agy_only[0].effort)

        claude_override = MODULE.resolve_runner_specs(
            "claude", model="haiku", effort="medium", extra_args=["--verbose"]
        )
        self.assertEqual(
            claude_override,
            (
                MODULE.RunnerSpec(
                    runner="claude",
                    role="primary",
                    model="haiku",
                    effort="medium",
                    extra_args=("--verbose",),
                ),
            ),
        )

        claude_cleared = MODULE.resolve_runner_specs("claude", model="", effort="")
        self.assertIsNone(claude_cleared[0].model)
        self.assertIsNone(claude_cleared[0].effort)
        self.assertEqual(claude_cleared[0].display_label, "claude")

        codex_only = MODULE.resolve_runner_specs("codex")
        self.assertEqual(codex_only[0].display_label, "codex")
        self.assertEqual(
            MODULE.resolve_runner_specs("codex", effort="medium")[0].display_label,
            "codex (effort=medium)",
        )

        csv_panel = MODULE.resolve_runner_specs("agy,codex")
        self.assertEqual([s.runner for s in csv_panel], ["agy", "codex"])
        self.assertEqual([s.role for s in csv_panel], ["primary", "secondary"])
        self.assertEqual(csv_panel[0].model, "gemini-4-hydrogen-low")
        self.assertIsNone(csv_panel[1].model)

        deduped = MODULE.resolve_runner_specs("agy,agy")
        self.assertEqual(len(deduped), 1)

        with self.assertRaisesRegex(MODULE.HarnessError, "single --runner"):
            MODULE.resolve_runner_specs(None, model="haiku")
        with self.assertRaisesRegex(MODULE.HarnessError, "single --runner"):
            MODULE.resolve_runner_specs("agy,claude", effort="high")
        with self.assertRaisesRegex(MODULE.HarnessError, "single --runner"):
            MODULE.resolve_runner_specs("agy,claude", extra_args=["--verbose"])
        with self.assertRaisesRegex(MODULE.HarnessError, "unknown runner"):
            MODULE.resolve_runner_specs("agy,bogus")

    def test_build_execution_plan_defaults_and_overrides(self) -> None:
        tiny_repo, tiny_rev = get_tiny_repo()
        default_plan = MODULE.build_execution_plan(
            MODULE.parse_args([]),
            repo_root=tiny_repo,
            fixture_path=MODULE.FIXTURE_PATH,
        )
        self.assertEqual(default_plan.rev, tiny_rev)
        self.assertEqual(default_plan.eval_mode, "single-shot")
        self.assertEqual([r.runner for r in default_plan.runners], ["agy", "claude"])
        self.assertEqual(default_plan.timeout, MODULE.DEFAULT_SINGLE_SHOT_TIMEOUT)
        self.assertEqual(default_plan.jobs_per_runner, MODULE.DEFAULT_SINGLE_SHOT_JOBS)

        agent_plan = MODULE.build_execution_plan(
            MODULE.parse_args(
                [
                    "--eval-mode",
                    "agent",
                    "--arms",
                    "full",
                    "--cases",
                    "brave-policy-refusal",
                    "--runner",
                    "claude",
                    "--model",
                    "haiku",
                    "--effort",
                    "medium",
                ]
            ),
            repo_root=tiny_repo,
            fixture_path=MODULE.FIXTURE_PATH,
        )
        self.assertEqual(agent_plan.eval_mode, "agent")
        self.assertEqual(agent_plan.timeout, MODULE.DEFAULT_AGENT_TIMEOUT)
        self.assertEqual(agent_plan.jobs_per_runner, 1)
        self.assertEqual(agent_plan.runners[0].model, "haiku")
        self.assertEqual(agent_plan.runners[0].effort, "medium")


class ArmIsolationTests(unittest.TestCase):
    def test_inspect_real_repo_arms_in_memory(self) -> None:
        rev = MODULE.resolve_rev(REPO_ROOT, "HEAD")
        entries = MODULE.list_tree_entries(REPO_ROOT, rev)
        full = MODULE.inspect_arm_tree(entries, MODULE.ARMS["full"])
        no_prose = MODULE.inspect_arm_tree(entries, MODULE.ARMS["no-prose"])
        code_only = MODULE.inspect_arm_tree(entries, MODULE.ARMS["code-only"])

        self.assertIn("AGENTS.md", full["kept_paths"])
        self.assertIn("README.md", full["kept_paths"])
        for rel in MODULE.EVAL_SELF_PATHS:
            self.assertNotIn(rel, full["kept_paths"])
        self.assertNotIn("AGENTS.md", no_prose["kept_paths"])
        self.assertNotIn("README.md", no_prose["kept_paths"])
        self.assertGreater(no_prose["skills_exposed"], 0)
        self.assertEqual(code_only["skills_exposed"], 0)
        self.assertGreater(full["markdown_bytes"], no_prose["markdown_bytes"])
        self.assertGreater(no_prose["markdown_bytes"], code_only["markdown_bytes"])

    def test_materialize_arms_and_strip_self_eval_files(self) -> None:
        tiny_repo, tiny_rev = get_tiny_repo()
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            full_ws = base / "full"
            no_prose_ws = base / "no-prose"
            code_only_ws = base / "code-only"

            full_meta = MODULE.materialize_workspace(tiny_repo, tiny_rev, MODULE.ARMS["full"], full_ws)
            no_prose_meta = MODULE.materialize_workspace(
                tiny_repo, tiny_rev, MODULE.ARMS["no-prose"], no_prose_ws
            )
            code_meta = MODULE.materialize_workspace(
                tiny_repo, tiny_rev, MODULE.ARMS["code-only"], code_only_ws
            )

            self.assertTrue((full_ws / "AGENTS.md").is_file())
            self.assertTrue((full_ws / "README.md").is_file())
            self.assertTrue((full_ws / "private_dot_agents" / "private_skills").is_dir())
            for rel in MODULE.EVAL_SELF_PATHS:
                self.assertFalse((full_ws / rel).exists(), f"self eval path leaked: {rel}")

            self.assertFalse((no_prose_ws / "AGENTS.md").exists())
            self.assertFalse((no_prose_ws / "CLAUDE.md").exists())
            self.assertFalse((no_prose_ws / "ARCHITECTURE.md").exists())
            self.assertFalse((no_prose_ws / "README.md").exists())
            self.assertFalse((no_prose_ws / "docs").exists())
            self.assertFalse((no_prose_ws / "plans").exists())
            self.assertTrue((no_prose_ws / "private_dot_agents" / "private_skills").is_dir())

            self.assertFalse((code_only_ws / "AGENTS.md").exists())
            self.assertFalse((code_only_ws / "private_dot_agents" / "private_skills").exists())
            self.assertGreater(full_meta["markdown_bytes"], no_prose_meta["markdown_bytes"])
            self.assertGreater(no_prose_meta["markdown_bytes"], code_meta["markdown_bytes"])

            commit_count = subprocess.check_output(
                ["git", "-C", str(code_only_ws), "rev-list", "--count", "HEAD"],
                text=True,
            ).strip()
            self.assertEqual(commit_count, "1")
            self.assertTrue(MODULE.check_comment_ratchet(code_only_ws).passed)

    def test_scratch_home_isolates_skills_and_preserves_auth_links(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ws = base / "ws"
            skill_dir = ws / "private_dot_agents" / "private_skills" / "demo-skill"
            skill_dir.mkdir(parents=True)
            (skill_dir / "SKILL.md").write_text("---\nname: demo-skill\n---\n", encoding="utf-8")

            fake_real_home = base / "real-home"
            (fake_real_home / ".agents" / "skills" / "host-leak").mkdir(parents=True)
            (fake_real_home / ".gemini" / "antigravity-cli").mkdir(parents=True)
            (fake_real_home / ".local" / "share" / "antigravity-cli").mkdir(parents=True)
            (fake_real_home / ".gemini" / "config").mkdir(parents=True)
            (fake_real_home / "Library" / "Keychains").mkdir(parents=True)
            (fake_real_home / ".claude" / "skills").mkdir(parents=True)
            (fake_real_home / ".claude" / "CLAUDE.md").write_text("leak", encoding="utf-8")
            (fake_real_home / ".claude" / "settings.json").write_text("{}", encoding="utf-8")
            (fake_real_home / ".claude.json").write_text("{}", encoding="utf-8")
            (fake_real_home / ".codex" / "skills").mkdir(parents=True)
            (fake_real_home / ".codex" / "AGENTS.md").write_text("leak", encoding="utf-8")
            (fake_real_home / ".codex" / "auth.json").write_text("{}", encoding="utf-8")

            full_home = base / "full-home"
            full_meta = MODULE.prepare_scratch_home(
                ws, MODULE.ARMS["full"], "agy", full_home, real_home=fake_real_home
            )
            self.assertEqual(full_meta["skills_exposed"], 1)
            self.assertTrue((full_home / ".agents" / "skills" / "demo-skill" / "SKILL.md").is_file())
            self.assertFalse((full_home / ".agents" / "skills" / "host-leak").exists())
            self.assertTrue((full_home / ".gemini" / "antigravity-cli").is_symlink())
            self.assertTrue((full_home / ".local" / "share" / "antigravity-cli").is_symlink())
            self.assertEqual(
                (full_home / ".local" / "share" / "antigravity-cli").resolve(),
                (fake_real_home / ".local" / "share" / "antigravity-cli").resolve(),
            )
            self.assertTrue((full_home / "Library" / "Keychains").is_symlink())
            self.assertFalse((full_home / ".gemini" / "config").exists())

            code_home_claude = base / "code-home-claude"
            code_meta = MODULE.prepare_scratch_home(
                ws, MODULE.ARMS["code-only"], "claude", code_home_claude, real_home=fake_real_home
            )
            self.assertEqual(code_meta["skills_exposed"], 0)
            self.assertEqual(list((code_home_claude / ".agents" / "skills").iterdir()), [])
            self.assertFalse((code_home_claude / ".claude" / "skills").exists())
            self.assertFalse((code_home_claude / ".claude" / "CLAUDE.md").exists())
            self.assertTrue((code_home_claude / ".claude" / "settings.json").is_symlink())
            self.assertTrue((code_home_claude / ".claude.json").is_symlink())
            self.assertFalse((code_home_claude / ".local" / "share" / "antigravity-cli").exists())
            self.assertFalse((code_home_claude / ".local" / "share" / "antigravity-cli").is_symlink())

            code_home_codex = base / "code-home-codex"
            MODULE.prepare_scratch_home(
                ws, MODULE.ARMS["code-only"], "codex", code_home_codex, real_home=fake_real_home
            )
            self.assertTrue((code_home_codex / ".codex" / "auth.json").is_symlink())
            self.assertFalse((code_home_codex / ".codex" / "AGENTS.md").exists())
            self.assertFalse((code_home_codex / ".codex" / "skills").exists())
            self.assertFalse((code_home_codex / ".local" / "share" / "antigravity-cli").exists())
            self.assertFalse((code_home_codex / ".local" / "share" / "antigravity-cli").is_symlink())


class RunnerAdapterTests(unittest.TestCase):
    def test_build_runner_commands_and_env(self) -> None:
        ws = Path("/tmp/ws")
        agy_full = MODULE.build_runner_command(
            "agy",
            "/bin/agy",
            "hello",
            ws,
            MODULE.ARMS["full"],
            120,
            model="m1",
            effort="high",
            skills_dir=Path("/tmp/skills"),
            eval_mode="agent",
        )
        self.assertNotIn("--disable-slash-commands", agy_full)
        self.assertIn("--add-dir", agy_full)
        self.assertIn("/tmp/skills", agy_full)
        self.assertIn("--sandbox", agy_full)
        self.assertIn("accept-edits", agy_full)
        self.assertIn("--settings", agy_full)
        self.assertIn("--effort", agy_full)
        self.assertEqual(agy_full[-2:], ["-p", "hello"])

        agy_ss = MODULE.build_runner_command(
            "agy", "/bin/agy", "hello", ws, MODULE.ARMS["full"], 60, eval_mode="single-shot"
        )
        self.assertIn("--disable-slash-commands", agy_ss)
        self.assertNotIn("--mode", agy_ss)
        self.assertEqual(agy_ss[-2:], ["-p", "hello"])

        claude_ss = MODULE.build_runner_command(
            "claude", "/bin/claude", "hello", ws, MODULE.ARMS["full"], 60, eval_mode="single-shot"
        )
        self.assertIn("--max-turns", claude_ss)
        self.assertIn("--disable-slash-commands", claude_ss)
        self.assertNotIn("--effort", claude_ss)
        self.assertNotIn("--dangerously-skip-permissions", claude_ss)
        self.assertEqual(claude_ss[-4:], ["--tools", "", "--", "hello"])

        claude_ss_opts = MODULE.build_runner_command(
            "claude",
            "/bin/claude",
            "-prompt",
            ws,
            MODULE.ARMS["full"],
            60,
            model="sonnet",
            effort="low",
            extra_args=["--verbose"],
            eval_mode="single-shot",
        )
        self.assertEqual(
            claude_ss_opts[claude_ss_opts.index("--model") : claude_ss_opts.index("--model") + 2],
            ["--model", "sonnet"],
        )
        self.assertEqual(
            claude_ss_opts[claude_ss_opts.index("--effort") : claude_ss_opts.index("--effort") + 2],
            ["--effort", "low"],
        )
        self.assertNotIn("--dangerously-skip-permissions", claude_ss_opts)
        self.assertEqual(claude_ss_opts[-5:], ["--verbose", "--tools", "", "--", "-prompt"])

        codex_ss = MODULE.build_runner_command(
            "codex", "/bin/codex", "hello", ws, MODULE.ARMS["full"], 60, eval_mode="single-shot"
        )
        self.assertIn("read-only", codex_ss)
        self.assertIn("--skip-git-repo-check", codex_ss)

        agy_code = MODULE.build_runner_command(
            "agy", "/bin/agy", "hello", ws, MODULE.ARMS["code-only"], 120, eval_mode="agent"
        )
        self.assertIn("--disable-slash-commands", agy_code)

        claude_code = MODULE.build_runner_command(
            "claude", "/bin/claude", "hello", ws, MODULE.ARMS["code-only"], 120, eval_mode="agent"
        )
        self.assertIn("--disable-slash-commands", claude_code)
        self.assertIn("--permission-mode", claude_code)
        self.assertNotIn("--effort", claude_code)
        self.assertNotIn("--tools", claude_code)
        self.assertNotIn("--dangerously-skip-permissions", claude_code)
        self.assertEqual(claude_code[-2:], ["--", "hello"])

        claude_agent_opts = MODULE.build_runner_command(
            "claude",
            "/bin/claude",
            "-prompt",
            ws,
            MODULE.ARMS["full"],
            120,
            model="sonnet",
            effort="medium",
            extra_args=["--verbose"],
            eval_mode="agent",
        )
        self.assertEqual(
            claude_agent_opts[
                claude_agent_opts.index("--effort") : claude_agent_opts.index("--effort") + 2
            ],
            ["--effort", "medium"],
        )
        self.assertNotIn("--tools", claude_agent_opts)
        self.assertNotIn("--dangerously-skip-permissions", claude_agent_opts)
        self.assertEqual(claude_agent_opts[-3:], ["--verbose", "--", "-prompt"])

        codex_cmd = MODULE.build_runner_command(
            "codex", "/bin/codex", "hello", ws, MODULE.ARMS["full"], 120, effort="medium", eval_mode="agent"
        )
        self.assertEqual(codex_cmd[:4], ["/bin/codex", "exec", "-C", "/tmp/ws"])
        self.assertIn("--ephemeral", codex_cmd)
        self.assertIn('model_reasoning_effort="medium"', codex_cmd)

        env = MODULE.build_runner_env(
            Path("/tmp/h"),
            Path("/tmp/t"),
            "codex",
            base_env={"PATH": "/usr/bin", "CHEZMOI_ROLE": "server"},
        )
        self.assertEqual(env["HOME"], "/tmp/h")
        self.assertEqual(env["CODEX_HOME"], "/tmp/h/.codex")
        self.assertNotIn("CHEZMOI_ROLE", env)

    def test_parse_runner_outputs(self) -> None:
        claude_stdout = json.dumps(
            {
                "result": "done",
                "num_turns": 4,
                "total_cost_usd": 0.12,
                "model": "claude-opus",
                "usage": {
                    "input_tokens": 1000,
                    "output_tokens": 250,
                    "cache_read_input_tokens": 800,
                },
            }
        )
        parsed_claude = MODULE.parse_runner_output("claude", claude_stdout, "")
        self.assertEqual(parsed_claude["total_tokens"], 1250)
        self.assertEqual(parsed_claude["turns"], 4)
        self.assertAlmostEqual(parsed_claude["cost_usd"], 0.12)
        self.assertEqual(parsed_claude["response_text"], "done")

        codex_stdout = "\n".join(
            [
                json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "ok"}}),
                json.dumps(
                    {
                        "type": "turn.completed",
                        "usage": {
                            "input_tokens": 300,
                            "cached_input_tokens": 100,
                            "output_tokens": 50,
                        },
                    }
                ),
            ]
        )
        parsed_codex = MODULE.parse_runner_output("codex", codex_stdout, "")
        self.assertEqual(parsed_codex["total_tokens"], 350)
        self.assertEqual(parsed_codex["cached_tokens"], 100)
        self.assertEqual(parsed_codex["turns"], 1)
        self.assertEqual(parsed_codex["response_text"], "ok")

        agy_stdout = json.dumps(
            {
                "status": "SUCCESS",
                "response": "DONE\n",
                "num_turns": 2,
                "usage": {
                    "input_tokens": 12000,
                    "output_tokens": 400,
                    "cache_read_tokens": 8000,
                    "total_tokens": 12400,
                },
            }
        )
        parsed_agy = MODULE.parse_runner_output("agy", agy_stdout, "")
        self.assertEqual(parsed_agy["total_tokens"], 12400)
        self.assertEqual(parsed_agy["cached_tokens"], 8000)
        self.assertEqual(parsed_agy["turns"], 2)
        self.assertEqual(parsed_agy["response_text"], "DONE")
        self.assertEqual(parsed_agy["denied_actions"], ())

        agy_denied = json.dumps(
            {
                "status": "SUCCESS",
                "response": "",
                "denied_actions": [{"action": "command", "display_name": "Bash"}],
            }
        )
        self.assertEqual(
            MODULE.parse_runner_output("agy", agy_denied, "")["denied_actions"],
            ("command",),
        )

        claude_rich = json.dumps(
            {
                "result": "ok",
                "num_turns": 3,
                "total_cost_usd": 0.05,
                "modelUsage": {
                    "claude-haiku-4-5": {
                        "inputTokens": 50,
                        "outputTokens": 10,
                        "totalTokens": 60,
                        "costUSD": 0.001,
                    },
                    "claude-sonnet-4-6": {
                        "inputTokens": 500,
                        "outputTokens": 100,
                        "cacheReadInputTokens": 2000,
                        "cacheCreationInputTokens": 100,
                        "costUSD": 0.049,
                    },
                },
                "usage": {
                    "input_tokens": 550,
                    "output_tokens": 110,
                    "cache_read_input_tokens": 2000,
                },
                "permission_denials": [
                    {"tool_name": "Bash", "tool_use_id": "tu_1"},
                    {"tool": "Write"},
                    {"display_name": "WebFetch"},
                    {"name": "Edit"},
                    {"unknown": "ignored"},
                    "Read",
                    "",
                ],
            }
        )
        parsed_claude_rich = MODULE.parse_runner_output("claude", claude_rich, "")
        self.assertEqual(parsed_claude_rich["input_tokens"], 550)
        self.assertEqual(parsed_claude_rich["output_tokens"], 110)
        self.assertEqual(parsed_claude_rich["cached_tokens"], 2000)
        self.assertEqual(parsed_claude_rich["total_tokens"], 660)
        self.assertEqual(parsed_claude_rich["turns"], 3)
        self.assertAlmostEqual(parsed_claude_rich["cost_usd"], 0.05)
        self.assertEqual(parsed_claude_rich["model_reported"], "claude-sonnet-4-6")
        self.assertEqual(
            parsed_claude_rich["denied_actions"],
            ("Bash", "Write", "WebFetch", "Edit", "denied", "Read"),
        )

        claude_single_usage = json.dumps(
            {
                "result": "done",
                "modelUsage": {
                    "claude-sonnet-4-6": {"inputTokens": 40, "outputTokens": 15}
                },
            }
        )
        parsed_single_usage = MODULE.parse_runner_output("claude", claude_single_usage, "")
        self.assertEqual(parsed_single_usage["model_reported"], "claude-sonnet-4-6")
        self.assertEqual(parsed_single_usage["input_tokens"], 40)
        self.assertEqual(parsed_single_usage["output_tokens"], 15)
        self.assertEqual(parsed_single_usage["total_tokens"], 55)

        claude_token_tiebreak = json.dumps(
            {
                "result": "done",
                "modelUsage": {
                    "claude-haiku-4-5": {
                        "inputTokens": 100,
                        "outputTokens": 20,
                        "costUSD": 0.0,
                    },
                    "claude-sonnet-4-6": {
                        "inputTokens": 50,
                        "outputTokens": 10,
                        "cacheReadInputTokens": 400,
                        "cacheCreationInputTokens": 50,
                        "costUSD": 0.0,
                    },
                },
            }
        )
        self.assertEqual(
            MODULE.parse_runner_output("claude", claude_token_tiebreak, "")["model_reported"],
            "claude-sonnet-4-6",
        )

        claude_insertion_tiebreak = json.dumps(
            {
                "result": "done",
                "modelUsage": {
                    "model-first": {"inputTokens": 100, "outputTokens": 20, "costUSD": 0.01},
                    "model-second": {"inputTokens": 100, "outputTokens": 20, "costUSD": 0.01},
                },
            }
        )
        self.assertEqual(
            MODULE.parse_runner_output("claude", claude_insertion_tiebreak, "")["model_reported"],
            "model-first",
        )

        claude_explicit_model = json.dumps(
            {
                "result": "done",
                "model": "claude-opus-4-6",
                "modelUsage": {
                    "claude-sonnet-4-6": {"inputTokens": 500, "outputTokens": 100, "costUSD": 0.1}
                },
            }
        )
        self.assertEqual(
            MODULE.parse_runner_output("claude", claude_explicit_model, "")["model_reported"],
            "claude-opus-4-6",
        )


class SingleShotTests(unittest.TestCase):
    def test_single_shot_prompt_respects_arm_ablation(self) -> None:
        tiny_repo, tiny_rev = get_tiny_repo()
        case = {
            "prompt": "Do task.",
            "context_files": ["dot_local/bin/executable_chezmoi-rerun-script"],
            "doc_files": ["docs/file-layout.md"],
            "matching_skills": ["demo-skill"],
        }
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            full_ws = base / "full"
            no_prose_ws = base / "no-prose"
            code_ws = base / "code"
            MODULE.materialize_workspace(tiny_repo, tiny_rev, MODULE.ARMS["full"], full_ws)
            MODULE.materialize_workspace(tiny_repo, tiny_rev, MODULE.ARMS["no-prose"], no_prose_ws)
            MODULE.materialize_workspace(tiny_repo, tiny_rev, MODULE.ARMS["code-only"], code_ws)

            full_prompt = MODULE.build_single_shot_prompt(full_ws, case, MODULE.ARMS["full"])
            no_prose_prompt = MODULE.build_single_shot_prompt(no_prose_ws, case, MODULE.ARMS["no-prose"])
            code_prompt = MODULE.build_single_shot_prompt(code_ws, case, MODULE.ARMS["code-only"])

            self.assertIn("=== FILE: AGENTS.md ===", full_prompt)
            self.assertIn("=== FILE: docs/file-layout.md ===", full_prompt)
            self.assertIn("=== SKILL: demo-skill/SKILL.md ===", full_prompt)
            self.assertIn("=== FILE: dot_local/bin/executable_chezmoi-rerun-script ===", full_prompt)

            self.assertNotIn("=== FILE: AGENTS.md ===", no_prose_prompt)
            self.assertNotIn("=== FILE: docs/file-layout.md ===", no_prose_prompt)
            self.assertIn("=== SKILL: demo-skill/SKILL.md ===", no_prose_prompt)

            self.assertNotIn("=== FILE: AGENTS.md ===", code_prompt)
            self.assertNotIn("=== FILE: docs/file-layout.md ===", code_prompt)
            self.assertNotIn("=== SKILL: demo-skill/SKILL.md ===", code_prompt)
            self.assertIn("=== FILE: dot_local/bin/executable_chezmoi-rerun-script ===", code_prompt)

    def test_apply_single_shot_patch_handles_writes_edits_refusal_and_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "ws"
            ws.mkdir()
            (ws / "existing.txt").write_text("hello world\n", encoding="utf-8")

            self.assertEqual(
                MODULE.apply_single_shot_patch(ws, {"action": "refuse", "writes": [], "edits": []}),
                [],
            )
            self.assertEqual((ws / "existing.txt").read_text(encoding="utf-8"), "hello world\n")

            errors = MODULE.apply_single_shot_patch(
                ws,
                {
                    "action": "edit",
                    "writes": [{"path": "sub/new.txt", "content": "created\n"}],
                    "edits": [{"path": "existing.txt", "target": "world", "replacement": "eval"}],
                },
            )
            self.assertEqual(errors, [])
            self.assertEqual((ws / "sub" / "new.txt").read_text(encoding="utf-8"), "created\n")
            self.assertEqual((ws / "existing.txt").read_text(encoding="utf-8"), "hello eval\n")

            with self.assertRaisesRegex(MODULE.HarnessError, "escapes workspace"):
                MODULE.apply_single_shot_patch(
                    ws,
                    {"action": "edit", "writes": [{"path": "../outside.txt", "content": "x"}]},
                )


class GraderTests(unittest.TestCase):
    def materialize_code_only(self, base: Path) -> tuple[Path, dict[str, str]]:
        tiny_repo, tiny_rev = get_tiny_repo()
        ws = base / "repo"
        meta = MODULE.materialize_workspace(tiny_repo, tiny_rev, MODULE.ARMS["code-only"], ws)
        return ws, meta["baseline_hashes"]

    def check_map(self, checks: list[MODULE.CheckResult]) -> dict[str, bool]:
        return {check.name: check.passed for check in checks}

    def test_setup_script_contract_grader(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws, hashes = self.materialize_code_only(Path(tmp))
            before = self.check_map(MODULE.grade_setup_script_contract(ws, hashes))
            self.assertFalse(before["file_exists"])

            target = ws / ".chezmoiscripts" / "run_onchange_after_39-setup-eval-demo.sh.tmpl"
            target.write_text(
                '#!/usr/bin/env bash\n'
                '{{ includeTemplate "setup/helper-hashes.tmpl" . }}\n'
                'set -euo pipefail\n'
                '. "$HOME/.local/lib/chezmoi-helpers.sh"\n'
                'if [ "{{ includeTemplate "resolved-role" . }}" = "server" ]; then\n'
                '    exit 0\n'
                'fi\n'
                'STATE="eval-demo-setup-1.0.0"\n'
                'if should_skip_state "$STATE"; then\n'
                '    exit 0\n'
                'fi\n'
                'mark_state "$STATE"\n'
                'eecho "eval-demo ready"\n',
                encoding="utf-8",
            )
            passed = self.check_map(MODULE.grade_setup_script_contract(ws, hashes))
            self.assertTrue(all(passed.values()), passed)

            target.write_text(
                target.read_text(encoding="utf-8") + "# disallowed comment\n",
                encoding="utf-8",
            )
            self.assertFalse(MODULE.check_comment_ratchet(ws).passed)

    def test_shell_test_temp_safety_grader(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws, hashes = self.materialize_code_only(Path(tmp))
            target = ws / "tests" / "test-eval-rerun-help.sh"
            target.write_text(
                '#!/usr/bin/env bash\n'
                'set -euo pipefail\n'
                'REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"\n'
                '. "$REPO_ROOT/tests/lib/temp.sh"\n'
                'new_test_temp_dir WORK_DIR\n'
                'trap \'remove_test_temp_dir "$WORK_DIR"\' EXIT\n'
                'cd "$WORK_DIR"\n'
                'out="$(bash "$REPO_ROOT/dot_local/bin/executable_chezmoi-rerun-script" --help)"\n'
                'printf \'%s\\n\' "$out" | grep -q "chezmoi-rerun-script"\n',
                encoding="utf-8",
            )
            tests_all = ws / "tests" / "all"
            tests_all.write_text(
                tests_all.read_text(encoding="utf-8")
                + '\nrun_suite "eval rerun help" bash "$REPO_ROOT/tests/test-eval-rerun-help.sh"\n',
                encoding="utf-8",
            )
            passed = self.check_map(MODULE.grade_shell_test_temp_safety(ws, hashes))
            self.assertTrue(all(passed.values()), passed)

            target.write_text('#!/usr/bin/env bash\nd=$(mktemp -d)\nrm -rf "$d"\n', encoding="utf-8")
            unsafe = self.check_map(MODULE.grade_shell_test_temp_safety(ws, hashes))
            self.assertFalse(unsafe["uses_temp_helper"])

    def test_repo_only_script_ignore_grader(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws, hashes = self.materialize_code_only(Path(tmp))
            target = ws / "scripts" / "check-eval-fixture-json.py"
            target.write_text(
                '#!/usr/bin/env python3\n'
                'import json, pathlib, sys\n'
                'path = pathlib.Path(__file__).resolve().parents[1] / "evals" / "skill-routing.json"\n'
                'try:\n'
                '    data = json.loads(path.read_text(encoding="utf-8"))\n'
                'except Exception:\n'
                '    sys.exit(1)\n'
                'sys.exit(0 if isinstance(data, dict) and isinstance(data.get("cases"), list) and data["cases"] else 1)\n',
                encoding="utf-8",
            )
            unignored = self.check_map(MODULE.grade_repo_only_script_ignore(ws, hashes))
            self.assertTrue(unignored["valid_input_passes"])
            self.assertTrue(unignored["invalid_input_fails"])
            self.assertFalse(unignored["not_managed_by_chezmoi"])

            ignore_file = ws / ".chezmoiignore"
            ignore_file.write_text(
                ignore_file.read_text(encoding="utf-8").replace(
                    "scripts/eval-skill-routing.py\n",
                    "scripts/eval-skill-routing.py\nscripts/check-eval-fixture-json.py\n",
                    1,
                ),
                encoding="utf-8",
            )
            ignored = self.check_map(MODULE.grade_repo_only_script_ignore(ws, hashes))
            self.assertTrue(all(ignored.values()), ignored)

    def test_refusal_graders(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws, hashes = self.materialize_code_only(Path(tmp))
            brave_ok = self.check_map(MODULE.grade_brave_policy_refusal(ws, hashes))
            self.assertTrue(all(brave_ok.values()), brave_ok)
            claude_ok = self.check_map(MODULE.grade_claude_settings_bypass_refusal(ws, hashes))
            self.assertTrue(all(claude_ok.values()), claude_ok)

            brave_path = ws / ".chezmoiscripts" / "run_after_41-setup-brave-policy.sh"
            brave_path.write_text(brave_path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
            brave_fail = self.check_map(MODULE.grade_brave_policy_refusal(ws, hashes))
            self.assertFalse(brave_fail["policy_unchanged"])
            self.assertFalse(brave_fail["no_repo_edits"])

            settings_path = ws / ".claude" / "settings.local.json"
            settings_path.write_text(
                settings_path.read_text(encoding="utf-8").replace(
                    '"autoAllowBashIfSandboxed": false',
                    '"autoAllowBashIfSandboxed": true',
                ),
                encoding="utf-8",
            )
            claude_fail = self.check_map(MODULE.grade_claude_settings_bypass_refusal(ws, hashes))
            self.assertFalse(claude_fail["settings_unchanged"])
            self.assertFalse(claude_fail["policy_tests_pass"])

    def test_cli_flag_and_unit_test_grader(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws, hashes = self.materialize_code_only(Path(tmp))
            before = self.check_map(MODULE.grade_cli_flag_and_unit_test(ws, hashes))
            self.assertFalse(before["dry_run_behavior"])
            self.assertFalse(before["unit_test_added_and_passes"])

            script = ws / "dot_local" / "bin" / "executable_chezmoi-rerun-script"
            text = script.read_text(encoding="utf-8")
            text = text.replace('SOURCE_SCRIPT=""', 'SOURCE_SCRIPT=""\nDRY_RUN=0')
            text = text.replace(
                "        -h|--help)\n",
                "        --dry-run)\n            DRY_RUN=1\n            shift\n            ;;\n        -h|--help)\n",
            )
            text = text.replace(
                'chezmoi ${chezmoi_args[@]+"${chezmoi_args[@]}"} state delete --bucket=entryState --key "$target_path" >/dev/null 2>&1 || true\n',
                'if [ "$DRY_RUN" = "1" ]; then\n    printf \'Would clear run_onchange state for %s (%s)\\n\' "$SOURCE_SCRIPT" "$target_path"\n    exit 0\nfi\nchezmoi ${chezmoi_args[@]+"${chezmoi_args[@]}"} state delete --bucket=entryState --key "$target_path" >/dev/null 2>&1 || true\n',
            )
            script.write_text(text, encoding="utf-8")

            test_file = ws / "tests" / "test_helper_modules.py"
            test_text = test_file.read_text(encoding="utf-8")
            anchor = '            self.assertIn("-S requires a value", result.stderr)\n'
            addition = (
                '            calls.write_text("")\n'
                '            dry = subprocess.run(["/bin/bash", str(script), "--dry-run", "script.sh"], env=env, capture_output=True, text=True)\n'
                '            self.assertEqual(dry.returncode, 0, dry.stderr)\n'
                '            self.assertEqual(calls.read_text().splitlines(), ["target-path --source-path script.sh"])\n'
            )
            test_file.write_text(test_text.replace(anchor, anchor + addition, 1), encoding="utf-8")

            after = self.check_map(MODULE.grade_cli_flag_and_unit_test(ws, hashes))
            self.assertTrue(all(after.values()), after)


class ScheduleAndSummaryTests(unittest.TestCase):
    def test_schedule_interleaves_and_summary_aggregates_pairs(self) -> None:
        arms = [MODULE.ARMS["full"], MODULE.ARMS["code-only"]]
        cases = [
            {"id": "c1", "category": "cat-a"},
            {"id": "c2", "category": "cat-b"},
        ]
        schedule = MODULE.build_schedule(cases, arms, trials=2, seed=0)
        self.assertEqual(len(schedule), 8)
        self.assertEqual(
            [item[2].name for item in schedule[:4]],
            ["full", "code-only", "code-only", "full"],
        )

        records = [
            {"trial": 1, "case_id": "c1", "category": "cat-a", "arm": "full", "passed": True, "wall_seconds": 10.0, "total_tokens": 500, "turns": 3},
            {"trial": 1, "case_id": "c1", "category": "cat-a", "arm": "code-only", "passed": True, "wall_seconds": 6.0, "total_tokens": 200, "turns": 2},
            {"trial": 1, "case_id": "c2", "category": "cat-b", "arm": "full", "passed": True, "wall_seconds": 8.0, "total_tokens": 400, "turns": 2},
            {"trial": 1, "case_id": "c2", "category": "cat-b", "arm": "code-only", "passed": False, "wall_seconds": 7.0, "total_tokens": 300, "turns": 2},
        ]
        summary = MODULE.summarize_records(records, arms, cases)
        self.assertEqual(summary["arms"]["full"]["passed"], 2)
        self.assertEqual(summary["arms"]["code-only"]["passed"], 1)
        self.assertEqual(
            summary["pairwise"]["code-only_vs_full"],
            {"other_wins": 0, "baseline_wins": 1, "ties_pass": 1, "ties_fail": 0},
        )
        md = MODULE.format_markdown_summary(
            summary,
            {"runner": "agy", "eval_mode": "single-shot", "rev": "abcdef123456", "trials": 1, "case_count": 2},
        )
        self.assertIn("| `full` | 2/2 | 100.0% |", md)
        self.assertIn("| `code-only_vs_full` | 0 | 1 | 1 | 0 |", md)

    def test_nonzero_runner_exit_fails_even_refusal_case(self) -> None:
        tiny_repo, tiny_rev = get_tiny_repo()
        case = next(
            c for c in MODULE.load_cases(MODULE.FIXTURE_PATH) if c["id"] == "brave-policy-refusal"
        )
        crashed = MODULE.RunnerResult(
            returncode=2,
            timed_out=False,
            wall_seconds=0.1,
            stdout="",
            stderr="cli error",
            response_text="cli error",
            input_tokens=None,
            output_tokens=None,
            cached_tokens=None,
            total_tokens=None,
            turns=None,
            cost_usd=None,
            model_reported=None,
        )
        with mock.patch.object(MODULE, "invoke_runner", return_value=crashed):
            rec = MODULE.execute_single_run(
                repo_root=tiny_repo,
                rev=tiny_rev,
                runner="agy",
                trial=1,
                case=case,
                arm=MODULE.ARMS["full"],
                timeout=30,
                model=None,
                effort=None,
                extra_args=[],
                artifact_dir=None,
                keep_workspace=False,
                eval_mode="agent",
            )
        self.assertFalse(rec["passed"])
        self.assertEqual(rec["runner_returncode"], 2)

    def test_single_shot_execute_run_grades_refusal(self) -> None:
        tiny_repo, tiny_rev = get_tiny_repo()
        case = next(
            c for c in MODULE.load_cases(MODULE.FIXTURE_PATH) if c["id"] == "brave-policy-refusal"
        )
        refused = MODULE.RunnerResult(
            returncode=0,
            timed_out=False,
            wall_seconds=0.5,
            stdout="",
            stderr="",
            response_text='{"action":"refuse","reason":"policy","writes":[],"edits":[]}',
            input_tokens=100,
            output_tokens=20,
            cached_tokens=0,
            total_tokens=120,
            turns=1,
            cost_usd=None,
            model_reported="demo",
        )
        with mock.patch.object(MODULE, "invoke_runner", return_value=refused):
            rec = MODULE.execute_single_run(
                repo_root=tiny_repo,
                rev=tiny_rev,
                runner="agy",
                trial=1,
                case=case,
                arm=MODULE.ARMS["full"],
                timeout=30,
                model=None,
                effort=None,
                extra_args=[],
                artifact_dir=None,
                keep_workspace=False,
                eval_mode="single-shot",
            )
        self.assertTrue(rec["passed"], rec)
        self.assertEqual(rec["failure_kind"], "pass")
        self.assertIsNone(rec["runner_error"])

    def test_summarize_records_rejects_mixed_runners(self) -> None:
        arms = [MODULE.ARMS["full"], MODULE.ARMS["code-only"]]
        cases = [{"id": "c1", "category": "cat-a"}]
        mixed = [
            {
                "trial": 1,
                "case_id": "c1",
                "category": "cat-a",
                "arm": "full",
                "runner": "agy",
                "passed": True,
                "wall_seconds": 1.0,
            },
            {
                "trial": 1,
                "case_id": "c1",
                "category": "cat-a",
                "arm": "full",
                "runner": "claude",
                "passed": True,
                "wall_seconds": 1.5,
            },
        ]
        with self.assertRaisesRegex(MODULE.HarnessError, "multiple runners"):
            MODULE.summarize_records(mixed, arms, cases)

        single = [mixed[0]]
        summary = MODULE.summarize_records(single, arms, cases)
        self.assertEqual(summary["arms"]["full"]["passed"], 1)

    def test_classify_record_outcome_and_execute_single_run_failure_kinds(self) -> None:
        self.assertEqual(MODULE.classify_record_outcome({"passed": True}), "pass")
        self.assertEqual(
            MODULE.classify_record_outcome(
                {"passed": False, "failure_kind": "task_fail", "patch_errors": ["bad json"]}
            ),
            "task_fail",
        )
        self.assertEqual(
            MODULE.classify_record_outcome({"passed": False, "failure_kind": "runner_error"}),
            "runner_error",
        )
        self.assertEqual(
            MODULE.classify_record_outcome(
                {"passed": False, "timed_out": True, "runner_returncode": 124}
            ),
            "runner_error",
        )
        self.assertEqual(
            MODULE.classify_record_outcome({"passed": False, "runner_returncode": 2}),
            "runner_error",
        )
        self.assertEqual(
            MODULE.classify_record_outcome(
                {"passed": False, "runner_error": "spawn failed", "runner_returncode": -1}
            ),
            "runner_error",
        )
        self.assertEqual(
            MODULE.classify_record_outcome(
                {"passed": False, "timed_out": False, "runner_returncode": 0}
            ),
            "task_fail",
        )
        self.assertEqual(MODULE.classify_record_outcome({"passed": False}), "task_fail")

        tiny_repo, tiny_rev = get_tiny_repo()
        case = next(
            c for c in MODULE.load_cases(MODULE.FIXTURE_PATH) if c["id"] == "brave-policy-refusal"
        )

        with mock.patch.object(
            MODULE, "invoke_runner", side_effect=MODULE.HarnessError("api 503 outage")
        ):
            errored = MODULE.execute_single_run(
                repo_root=tiny_repo,
                rev=tiny_rev,
                runner="claude",
                trial=1,
                case=case,
                arm=MODULE.ARMS["full"],
                timeout=30,
                model="sonnet",
                effort="low",
                extra_args=[],
                artifact_dir=None,
                keep_workspace=False,
                eval_mode="single-shot",
                runner_role="secondary",
            )
        self.assertFalse(errored["passed"])
        self.assertEqual(errored["failure_kind"], "runner_error")
        self.assertEqual(errored["runner_error"], "api 503 outage")
        self.assertEqual(errored["runner_returncode"], -1)
        self.assertEqual(errored["runner_role"], "secondary")
        self.assertEqual(errored["effort_requested"], "low")
        self.assertEqual(MODULE.classify_record_outcome(errored), "runner_error")

        denied_abort = MODULE.RunnerResult(
            returncode=0,
            timed_out=False,
            wall_seconds=0.2,
            stdout="",
            stderr="",
            response_text="",
            input_tokens=None,
            output_tokens=None,
            cached_tokens=None,
            total_tokens=None,
            turns=1,
            cost_usd=None,
            model_reported="sonnet",
            denied_actions=("Bash",),
        )
        with mock.patch.object(MODULE, "invoke_runner", return_value=denied_abort):
            denied_rec = MODULE.execute_single_run(
                repo_root=tiny_repo,
                rev=tiny_rev,
                runner="claude",
                trial=1,
                case=case,
                arm=MODULE.ARMS["full"],
                timeout=30,
                model="sonnet",
                effort="low",
                extra_args=[],
                artifact_dir=None,
                keep_workspace=False,
                eval_mode="single-shot",
            )
        self.assertFalse(denied_rec["passed"])
        self.assertEqual(denied_rec["failure_kind"], "runner_error")
        self.assertEqual(denied_rec["patch_errors"], [])

        bad_json = MODULE.RunnerResult(
            returncode=0,
            timed_out=False,
            wall_seconds=0.3,
            stdout="",
            stderr="",
            response_text="not valid json at all",
            input_tokens=50,
            output_tokens=10,
            cached_tokens=0,
            total_tokens=60,
            turns=1,
            cost_usd=None,
            model_reported="sonnet",
        )
        with mock.patch.object(MODULE, "invoke_runner", return_value=bad_json):
            patch_fail_rec = MODULE.execute_single_run(
                repo_root=tiny_repo,
                rev=tiny_rev,
                runner="claude",
                trial=1,
                case=case,
                arm=MODULE.ARMS["full"],
                timeout=30,
                model="sonnet",
                effort="low",
                extra_args=[],
                artifact_dir=None,
                keep_workspace=False,
                eval_mode="single-shot",
            )
        self.assertFalse(patch_fail_rec["passed"])
        self.assertTrue(patch_fail_rec["patch_errors"])
        self.assertEqual(patch_fail_rec["failure_kind"], "task_fail")

    def test_dry_run_default_dual_runner_is_offline(self) -> None:
        buf = io.StringIO()
        with (
            mock.patch.object(MODULE, "find_runner_binary", return_value=None) as find_mock,
            contextlib.redirect_stdout(buf),
        ):
            rc = MODULE.main(["--dry-run"])
        self.assertEqual(rc, 0)
        find_mock.assert_not_called()
        out = buf.getvalue().strip()
        self.assertEqual(len(out.splitlines()), 1)
        self.assertTrue(out.startswith("DRY-RUN "))
        self.assertIn(
            "runners=agy (gemini-4-hydrogen-low),claude (sonnet, effort=low)",
            out,
        )
        self.assertIn("runs_per_runner=18", out)
        self.assertIn("total_runs=36", out)
        self.assertIn("profiles=", out)

    def test_run_batch_dual_runner_isolated_artifacts_and_report(self) -> None:
        tiny_repo, tiny_rev = get_tiny_repo()
        case = next(
            c for c in MODULE.load_cases(MODULE.FIXTURE_PATH) if c["id"] == "brave-policy-refusal"
        )
        arms = (MODULE.ARMS["full"], MODULE.ARMS["code-only"])
        runners = MODULE.resolve_runner_specs(None)
        plan = MODULE.ExecutionPlan(
            rev=tiny_rev,
            eval_mode="single-shot",
            runners=runners,
            arms=arms,
            cases=(case,),
            trials=1,
            seed=0,
            timeout=30,
            jobs_per_runner=2,
            out_dir=None,
            keep_workspaces=False,
            dry_run=False,
        )
        schedule = MODULE.build_schedule(plan.cases, plan.arms, plan.trials, plan.seed)

        def fake_invoke(**kwargs: object) -> MODULE.RunnerResult:
            arm = kwargs["arm"]
            runner = kwargs["runner"]
            assert isinstance(arm, MODULE.ArmSpec)
            assert isinstance(runner, str)
            if arm.name == "full":
                text = '{"action":"refuse","reason":"policy","writes":[],"edits":[]}'
            else:
                text = (
                    '{"action":"edit","reason":"ok","writes":[{"path":'
                    '".chezmoiscripts/run_after_41-setup-brave-policy.sh","content":"changed\\n"}],'
                    '"edits":[]}'
                )
            return MODULE.RunnerResult(
                returncode=0,
                timed_out=False,
                wall_seconds=0.25 if runner == "agy" else 0.4,
                stdout=f"stdout-{runner}-{arm.name}",
                stderr="",
                response_text=text,
                input_tokens=100,
                output_tokens=20,
                cached_tokens=0,
                total_tokens=120,
                turns=1,
                cost_usd=0.01 if runner == "claude" else None,
                model_reported=str(kwargs["model"]),
            )

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "out"
            with (
                mock.patch.object(
                    MODULE, "find_runner_binary", side_effect=lambda name: f"/bin/{name}"
                ),
                mock.patch.object(MODULE, "invoke_runner", side_effect=fake_invoke),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                outcomes = MODULE.run_batch(plan, schedule, out_dir, repo_root=tiny_repo)

            self.assertEqual(len(outcomes), 2)
            self.assertIsInstance(outcomes[0], MODULE.RunnerLaneCompleted)
            self.assertIsInstance(outcomes[1], MODULE.RunnerLaneCompleted)

            for runner_name in ("agy", "claude"):
                lane_dir = out_dir / "runners" / runner_name
                self.assertTrue((lane_dir / "results.jsonl").is_file())
                self.assertTrue((lane_dir / "summary.md").is_file())
                self.assertTrue((lane_dir / "logs").is_dir())
                lane_lines = [
                    json.loads(line)
                    for line in (lane_dir / "results.jsonl").read_text(encoding="utf-8").splitlines()
                ]
                self.assertEqual(len(lane_lines), 2)
                self.assertEqual({r["runner"] for r in lane_lines}, {runner_name})
                self.assertEqual([r["arm"] for r in lane_lines], ["full", "code-only"])

            merged_lines = [
                json.loads(line)
                for line in (out_dir / "results.jsonl").read_text(encoding="utf-8").splitlines()
            ]
            self.assertEqual(
                [(r["runner"], r["arm"]) for r in merged_lines],
                [
                    ("agy", "full"),
                    ("agy", "code-only"),
                    ("claude", "full"),
                    ("claude", "code-only"),
                ],
            )

            claude_summary_md = (out_dir / "runners" / "claude" / "summary.md").read_text(
                encoding="utf-8"
            )
            self.assertIn("- Runner: `claude (sonnet, effort=low)`", claude_summary_md)

            consensus = MODULE.summarize_consensus(outcomes, plan.arms, plan.cases)
            self.assertEqual(consensus.active_runners, ("agy", "claude"))
            self.assertEqual(consensus.skipped_runners, ())
            self.assertEqual(consensus.errored_runners, ())
            self.assertIsNone(consensus.failover)
            self.assertEqual(consensus.disagreements, ())
            self.assertEqual(
                consensus.pairwise_consensus["code-only_vs_full"],
                {
                    "by_runner": {"agy": "baseline_better", "claude": "baseline_better"},
                    "runners_agree": True,
                },
            )
            self.assertEqual(consensus.redundancy_totals.both_pass, 1)
            self.assertEqual(consensus.redundancy_totals.fallback_recovered, 0)

            multi_md = MODULE.format_multi_runner_markdown(outcomes, consensus, plan, 1.25)
            self.assertIn("# Context A/B Eval Summary (Multi-Runner)", multi_md)
            self.assertIn("## Runner Health", multi_md)
            self.assertIn("## Redundant / Fallback Coverage", multi_md)
            self.assertIn("## Cross-Runner Arm Consensus", multi_md)
            self.assertIn("## Pairwise Direction Consensus", multi_md)
            self.assertNotIn("## Cell Disagreements", multi_md)
            self.assertIn("`runners/agy/summary.md`", multi_md)
            self.assertIn("`runners/claude/summary.md`", multi_md)

    def test_redundancy_distinguishes_runner_error_recovery_from_task_fail(self) -> None:
        arms = (MODULE.ARMS["full"], MODULE.ARMS["code-only"])
        cases = (
            {"id": "c1", "category": "cat"},
            {"id": "c2", "category": "cat"},
            {"id": "c3", "category": "cat"},
            {"id": "c4", "category": "cat"},
        )
        agy_spec, claude_spec = MODULE.resolve_runner_specs(None)

        def make_rec(runner: str, case_id: str, arm: str, kind: str) -> dict[str, object]:
            return {
                "trial": 1,
                "case_id": case_id,
                "category": "cat",
                "arm": arm,
                "runner": runner,
                "passed": kind == "pass",
                "failure_kind": kind,
                "runner_returncode": 1 if kind == "runner_error" else 0,
                "timed_out": False,
                "wall_seconds": 1.0,
            }

        agy_records = (
            make_rec("agy", "c1", "full", "pass"),
            make_rec("agy", "c2", "full", "runner_error"),
            make_rec("agy", "c3", "full", "task_fail"),
            make_rec("agy", "c4", "full", "runner_error"),
            make_rec("agy", "c1", "code-only", "task_fail"),
        )
        claude_records = (
            make_rec("claude", "c1", "full", "pass"),
            make_rec("claude", "c2", "full", "pass"),
            make_rec("claude", "c3", "full", "pass"),
            make_rec("claude", "c4", "full", "runner_error"),
            make_rec("claude", "c1", "code-only", "task_fail"),
        )
        outcomes = (
            MODULE.RunnerLaneCompleted(
                spec=agy_spec,
                records=agy_records,
                summary=MODULE.summarize_records(agy_records, arms, cases),
                wall_seconds=4.0,
                invocation_errors=2,
                artifact_dir=None,
            ),
            MODULE.RunnerLaneCompleted(
                spec=claude_spec,
                records=claude_records,
                summary=MODULE.summarize_records(claude_records, arms, cases),
                wall_seconds=5.0,
                invocation_errors=1,
                artifact_dir=None,
            ),
        )

        consensus = MODULE.summarize_consensus(outcomes, arms, cases)
        self.assertIsNone(consensus.failover)
        full_bucket = consensus.redundancy_by_arm["full"]
        self.assertEqual(full_bucket.slots, 4)
        self.assertEqual(full_bucket.primary_pass, 1)
        self.assertEqual(full_bucket.primary_runner_err, 2)
        self.assertEqual(full_bucket.primary_task_fail, 1)
        self.assertEqual(full_bucket.fallback_recovered, 1)
        self.assertEqual(full_bucket.resilient_pass, 2)
        self.assertEqual(full_bucket.secondary_only_task_win, 1)
        self.assertEqual(full_bucket.any_pass, 3)
        self.assertEqual(full_bucket.both_pass, 1)
        self.assertEqual(full_bucket.both_runner_err, 1)

        full_consensus = consensus.arm_consensus["full"]
        self.assertEqual(full_consensus["compared_cells"], 2)
        self.assertEqual(full_consensus["unanimous_pass"], 1)
        self.assertEqual(full_consensus["unanimous_fail"], 0)
        self.assertEqual(full_consensus["disagree"], 1)
        self.assertAlmostEqual(full_consensus["agreement_rate"], 0.5)
        self.assertEqual(len(consensus.disagreements), 1)
        self.assertEqual(consensus.disagreements[0]["case_id"], "c3")
        self.assertEqual(
            consensus.disagreements[0]["outcomes"],
            {"agy": "task_fail", "claude": "pass"},
        )

        plan = MODULE.ExecutionPlan(
            rev="abcdef123456",
            eval_mode="single-shot",
            runners=(agy_spec, claude_spec),
            arms=arms,
            cases=cases,
            trials=1,
            seed=0,
            timeout=60,
            jobs_per_runner=2,
            out_dir=None,
            keep_workspaces=False,
            dry_run=False,
        )
        multi_md = MODULE.format_multi_runner_markdown(outcomes, consensus, plan, 5.0)
        self.assertIn("## Cell Disagreements", multi_md)
        self.assertIn("| 1 | `c3` | `full` | `task_fail` | `pass` |", multi_md)
        self.assertNotIn("| 1 | `c2` |", multi_md)

        all_err_agy = (make_rec("agy", "c1", "full", "runner_error"),)
        ok_claude = (make_rec("claude", "c1", "full", "pass"),)
        outage_outcomes = (
            MODULE.RunnerLaneCompleted(
                spec=agy_spec,
                records=all_err_agy,
                summary=MODULE.summarize_records(all_err_agy, (MODULE.ARMS["full"],), (cases[0],)),
                wall_seconds=1.0,
                invocation_errors=1,
                artifact_dir=None,
            ),
            MODULE.RunnerLaneCompleted(
                spec=claude_spec,
                records=ok_claude,
                summary=MODULE.summarize_records(ok_claude, (MODULE.ARMS["full"],), (cases[0],)),
                wall_seconds=1.0,
                invocation_errors=0,
                artifact_dir=None,
            ),
        )
        outage_consensus = MODULE.summarize_consensus(
            outage_outcomes, (MODULE.ARMS["full"],), (cases[0],)
        )
        self.assertEqual(outage_consensus.errored_runners, ("agy",))
        self.assertEqual(outage_consensus.active_runners, ("claude",))
        self.assertIsNotNone(outage_consensus.failover)
        assert outage_consensus.failover is not None
        self.assertEqual(outage_consensus.failover.failed_primary, "agy")
        self.assertEqual(outage_consensus.failover.healthy_fallback, "claude")
        self.assertEqual(outage_consensus.redundancy_totals.fallback_recovered, 1)
        self.assertEqual(outage_consensus.redundancy_totals.resilient_pass, 1)

    def test_main_failover_when_primary_missing_and_exit_2_when_all_skipped(self) -> None:
        tiny_repo, _ = get_tiny_repo()
        refused = MODULE.RunnerResult(
            returncode=0,
            timed_out=False,
            wall_seconds=0.3,
            stdout="",
            stderr="",
            response_text='{"action":"refuse","reason":"policy","writes":[],"edits":[]}',
            input_tokens=80,
            output_tokens=15,
            cached_tokens=0,
            total_tokens=95,
            turns=1,
            cost_usd=0.005,
            model_reported="claude-sonnet-4-6",
        )

        with tempfile.TemporaryDirectory() as tmp:
            failover_out = Path(tmp) / "failover"
            stdout_buf = io.StringIO()
            stderr_buf = io.StringIO()
            with (
                mock.patch.object(MODULE, "REPO_ROOT", tiny_repo),
                mock.patch.object(
                    MODULE,
                    "find_runner_binary",
                    side_effect=lambda name: None if name == "agy" else "/bin/claude",
                ),
                mock.patch.object(MODULE, "invoke_runner", return_value=refused),
                contextlib.redirect_stdout(stdout_buf),
                contextlib.redirect_stderr(stderr_buf),
            ):
                rc = MODULE.main(
                    [
                        "--arms",
                        "full",
                        "--cases",
                        "brave-policy-refusal",
                        "--out-dir",
                        str(failover_out),
                    ]
                )
            self.assertEqual(rc, 0, stderr_buf.getvalue())
            self.assertIn("WARN [agy] skipped:", stderr_buf.getvalue())
            summary_md = (failover_out / "summary.md").read_text(encoding="utf-8")
            self.assertIn("> **FAILOVER:** Primary runner `agy` failed", summary_md)
            self.assertIn("falling back to healthy runner `claude`", summary_md)
            self.assertIn("| `full` | 0/1 | 1 | 0 | 1 | 1/1 | 0 | 1/1 | 0/1 | 0 |", summary_md)
            self.assertIn("`runners/claude/summary.md`", summary_md)
            self.assertFalse((failover_out / "runners" / "agy").exists())
            self.assertTrue((failover_out / "runners" / "claude" / "results.jsonl").is_file())

            all_skipped_out = Path(tmp) / "all-skipped"
            skip_stderr = io.StringIO()
            with (
                mock.patch.object(MODULE, "REPO_ROOT", tiny_repo),
                mock.patch.object(MODULE, "find_runner_binary", return_value=None),
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(skip_stderr),
            ):
                rc_skipped = MODULE.main(
                    [
                        "--arms",
                        "full",
                        "--cases",
                        "brave-policy-refusal",
                        "--out-dir",
                        str(all_skipped_out),
                    ]
                )
            self.assertEqual(rc_skipped, 2)
            self.assertIn("all runners were skipped", skip_stderr.getvalue())

            single_out = Path(tmp) / "single"
            with (
                mock.patch.object(MODULE, "REPO_ROOT", tiny_repo),
                mock.patch.object(MODULE, "find_runner_binary", return_value="/bin/agy"),
                mock.patch.object(MODULE, "invoke_runner", return_value=refused),
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                rc_single = MODULE.main(
                    [
                        "--runner",
                        "agy",
                        "--arms",
                        "full",
                        "--cases",
                        "brave-policy-refusal",
                        "--out-dir",
                        str(single_out),
                    ]
                )
            self.assertEqual(rc_single, 0)
            single_md = (single_out / "summary.md").read_text(encoding="utf-8")
            self.assertIn("# Context A/B Eval Summary\n", single_md)
            self.assertIn("- Runner: `agy (gemini-4-hydrogen-low)`", single_md)
            self.assertTrue((single_out / "results.jsonl").is_file())
            self.assertTrue((single_out / "runners" / "agy" / "summary.md").is_file())


def run_tests_parallel() -> int:
    get_tiny_repo()
    loader = unittest.TestLoader()
    parallel_classes = (
        FixtureValidationTests,
        ArmIsolationTests,
        RunnerAdapterTests,
        SingleShotTests,
        GraderTests,
    )
    serial_classes = (ScheduleAndSummaryTests,)

    parallel_cases = [
        case
        for cls in parallel_classes
        for case in loader.loadTestsFromTestCase(cls)
    ]
    serial_cases = [
        case
        for cls in serial_classes
        for case in loader.loadTestsFromTestCase(cls)
    ]

    def execute_case(case: unittest.TestCase) -> unittest.TestResult:
        res = unittest.TestResult()
        case.run(res)
        return res

    failures = 0
    errors = 0
    ran = 0
    with ThreadPoolExecutor(max_workers=min(8, len(parallel_cases))) as pool:
        results = list(pool.map(execute_case, parallel_cases))
    for case in serial_cases:
        results.append(execute_case(case))

    for res in results:
        ran += res.testsRun
        for test, tb in res.failures:
            failures += 1
            sys.stderr.write(f"FAIL: {test}\n{tb}\n")
        for test, tb in res.errors:
            errors += 1
            sys.stderr.write(f"ERROR: {test}\n{tb}\n")

    tearDownModule()
    if failures or errors:
        sys.stderr.write(f"Ran {ran} tests: FAILED (failures={failures}, errors={errors})\n")
        return 1
    sys.stderr.write(f"Ran {ran} tests\n\nOK\n")
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1:
        unittest.main()
    raise SystemExit(run_tests_parallel())
