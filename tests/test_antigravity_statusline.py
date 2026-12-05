#!/usr/bin/env python3
"""Verify the Antigravity CLI status line script and its chezmoi target layout."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
TEMP_HELPER = ROOT / "tests/lib/temp.sh"
SOURCE_REL = "dot_gemini/antigravity-cli/executable_statusline.sh"
SCRIPT = ROOT / SOURCE_REL
ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
BRANCH_GLYPH = "\ue0a0"


def strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text)


class AntigravityStatuslineTest(unittest.TestCase):
    def make_temp_dir(self) -> Path:
        made = subprocess.run(
            [
                "bash",
                "-c",
                '. "$1"; new_test_temp_dir task_dir; printf "%s" "$task_dir"',
                "test-temp",
                str(TEMP_HELPER),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        temp_dir = Path(made.stdout)
        self.addCleanup(self.remove_temp_dir, temp_dir)
        return temp_dir

    def remove_temp_dir(self, path: Path) -> None:
        subprocess.run(
            ["bash", "-c", '. "$1"; remove_test_temp_dir "$2"', "test-temp", str(TEMP_HELPER), str(path)],
            check=True,
        )

    def run_statusline(
        self,
        payload: dict | str,
        *,
        shell: str = "bash",
        extra_env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        raw = payload if isinstance(payload, str) else json.dumps(payload)
        env = {**os.environ, "HOSTNAME": "testhost"}
        env.pop("VIRTUAL_ENV", None)
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            [shell, str(SCRIPT)],
            input=raw,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def test_chezmoi_renders_executable_target_and_preserves_gemini_dir_mode(self) -> None:
        temp_dir = self.make_temp_dir()
        source = temp_dir / "source"
        source_file = source / SOURCE_REL
        source_file.parent.mkdir(parents=True)
        source_file.write_bytes(SCRIPT.read_bytes())
        home = temp_dir / "home"
        gemini_dir = home / ".gemini"
        gemini_dir.mkdir(parents=True)
        gemini_dir.chmod(0o755)
        config = temp_dir / "config.toml"
        config.write_text("[data]\n", encoding="utf-8")
        command = [
            "chezmoi",
            "--source",
            str(source),
            "--destination",
            str(home),
            "--config",
            str(config),
            "--persistent-state",
            str(temp_dir / "state"),
        ]
        env = {**os.environ, "HOME": str(home)}
        subprocess.run(command + ["apply", "--no-tty"], env=env, check=True, capture_output=True, text=True)
        target = home / ".gemini/antigravity-cli/statusline.sh"
        self.assertTrue(target.is_file())
        self.assertEqual(target.stat().st_mode & 0o111, 0o111)
        self.assertEqual(gemini_dir.stat().st_mode & 0o777, 0o755)
        status = subprocess.run(command + ["status"], env=env, check=True, capture_output=True, text=True).stdout
        self.assertEqual(status, "")

    def test_full_payload_formats_layout_colors_and_strips_duplicate_effort(self) -> None:
        payload = {
            "model": {
                "id": "Gemini 4 Neon (XHigh)",
                "display_name": "Gemini 4 Neon (XHigh)",
                "effort": "xhigh",
            },
            "workspace": {
                "project_dir": "/nonexistent/chezmoi",
                "current_dir": "/nonexistent/chezmoi",
            },
            "vcs": {"type": "git", "branch": "master", "dirty": True},
            "context_window": {"remaining_percentage": 36.8, "used_percentage": 63.2},
            "quota": {
                "gemini-5h": {"remaining_fraction": 0.809, "reset_in_seconds": 7200},
                "gemini-weekly": {"remaining_fraction": 0.92, "reset_in_seconds": 400000},
            },
        }
        shells = ["bash"]
        if Path("/bin/bash").is_file():
            shells.append("/bin/bash")
        for shell in shells:
            with self.subTest(shell=shell):
                result = self.run_statusline(payload, shell=shell)
                self.assertEqual(result.returncode, 0, result.stderr)
                plain = strip_ansi(result.stdout)
                self.assertEqual(
                    plain,
                    f"testhost chezmoi {BRANCH_GLYPH} master* Gemini 4 Neon·xhigh"
                    " │ context 36% left │ 5-hour limit 80% left",
                )
                self.assertIn(f"\033[33m{BRANCH_GLYPH} master*", result.stdout)
                self.assertIn("\033[33m36% left", result.stdout)
                self.assertIn("\033[32m80% left", result.stdout)

    def test_low_quotas_show_reset_time_and_seven_day_warning(self) -> None:
        payload = {
            "model": {"display_name": "Opus 5.5", "effort": "xhigh"},
            "workspace": {"project_dir": "/nonexistent/app", "current_dir": "/nonexistent/app"},
            "context_window": {"used_percentage": 85.2},
            "quota": {
                "claude-5h": {"remaining_fraction": 0.15, "reset_in_seconds": 3600},
                "claude-weekly": {"remaining_fraction": 0.18, "reset_in_seconds": 200000},
            },
        }
        result = self.run_statusline(payload)
        self.assertEqual(result.returncode, 0, result.stderr)
        plain = strip_ansi(result.stdout)
        self.assertRegex(
            plain,
            r"^testhost app Opus 5\.5·xhigh │ context 14% left │ 5-hour limit 15% left resets \d\d:\d\d │ 7-day limit 18% left$",
        )
        self.assertIn("\033[31m14% left", result.stdout)
        self.assertIn("\033[31m15% left", result.stdout)
        self.assertIn("\033[31m18% left", result.stdout)

    def test_weekly_only_quota_stays_weekly_even_near_reset(self) -> None:
        payload = {
            "model": {"display_name": "Gemini 4 Argon (Medium)", "effort": "medium"},
            "workspace": {"project_dir": "/nonexistent/proj", "current_dir": "/nonexistent/proj"},
            "context_window": {"remaining_percentage": 85.76},
            "quota": {
                "gemini-weekly": {"remaining_fraction": 0.9378, "reset_in_seconds": 3600},
            },
        }
        result = self.run_statusline(payload)
        self.assertEqual(result.returncode, 0, result.stderr)
        plain = strip_ansi(result.stdout)
        self.assertEqual(
            plain,
            "testhost proj Gemini 4 Argon·medium │ context 85% left │ weekly limit 93% left",
        )

    def test_model_family_selects_matching_quota_and_skips_disabled_buckets(self) -> None:
        payload = {
            "model": {"display_name": "Claude Opus 5.5", "effort": "high"},
            "workspace": {"project_dir": "/nonexistent/repo", "current_dir": "/nonexistent/repo"},
            "quota": {
                "gemini-5h": {"remaining_fraction": 0.99, "reset_in_seconds": 7200},
                "claude-5h": {"remaining_fraction": 0.45, "reset_in_seconds": 7200},
            },
        }
        result = self.run_statusline(payload)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("5-hour limit 45% left", strip_ansi(result.stdout))

        payload["quota"]["claude-5h"]["disabled"] = True
        payload["quota"]["claude-weekly"] = {"remaining_fraction": 0.70, "reset_in_seconds": 300000}
        result = self.run_statusline(payload)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("weekly limit 70% left", strip_ansi(result.stdout))
        self.assertNotIn("5-hour limit", strip_ansi(result.stdout))

    def test_unrecognized_quota_bucket_uses_bucket_name(self) -> None:
        payload = {
            "model": {"display_name": "Custom Model"},
            "workspace": {"project_dir": "/nonexistent/repo", "current_dir": "/nonexistent/repo"},
            "quota": {"custom-pool": {"remaining_fraction": 0.65}},
        }
        result = self.run_statusline(payload)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            strip_ansi(result.stdout),
            "testhost repo Custom Model │ custom-pool 65% left",
        )

    def test_git_repo_subdir_clean_and_dirty_states(self) -> None:
        temp_dir = self.make_temp_dir()
        repo = temp_dir / "demo"
        subdir = repo / "nested/pkg"
        subdir.mkdir(parents=True)
        git_env = {
            **os.environ,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_AUTHOR_NAME": "test",
            "GIT_COMMITTER_NAME": "test",
            "GIT_AUTHOR_EMAIL": "test@users.noreply.github.com",
            "GIT_COMMITTER_EMAIL": "test@users.noreply.github.com",
        }
        subprocess.run(["git", "init", "-q", "-b", "master", str(repo)], env=git_env, check=True)
        tracked = repo / "file.txt"
        tracked.write_text("clean\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "file.txt"], env=git_env, check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-qm", "init"], env=git_env, check=True)

        payload = {
            "workspace": {"project_dir": str(repo), "current_dir": str(subdir)},
            "model": {"display_name": "Gemini 4 Neon", "effort": "high"},
        }
        clean = self.run_statusline(payload, extra_env={"VIRTUAL_ENV": "/opt/venvs/app-env"})
        self.assertEqual(clean.returncode, 0, clean.stderr)
        self.assertEqual(
            strip_ansi(clean.stdout),
            f"testhost demo/nested/pkg {BRANCH_GLYPH} master venv:app-env Gemini 4 Neon·high",
        )
        self.assertIn(f"\033[32m{BRANCH_GLYPH} master\033[0m", clean.stdout)

        tracked.write_text("dirty\n", encoding="utf-8")
        dirty = self.run_statusline(payload)
        self.assertEqual(dirty.returncode, 0, dirty.stderr)
        self.assertIn(f"\033[33m{BRANCH_GLYPH} master*\033[0m", dirty.stdout)

    def test_empty_or_invalid_json_exits_zero(self) -> None:
        for raw in ("", "{invalid"):
            with self.subTest(raw=raw):
                result = self.run_statusline(raw)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(strip_ansi(result.stdout), "testhost")

    def test_non_scalar_json_fields_do_not_execute_commands(self) -> None:
        payload = {
            "model": {
                "id": [1, "echo", "INJECTED"],
                "display_name": [1, "echo", "INJECTED"],
                "effort": [1, "echo", "INJECTED"],
            },
            "workspace": {
                "project_dir": [1, "echo", "INJECTED"],
                "current_dir": [1, "echo", "INJECTED"],
            },
            "cwd": [1, "echo", "INJECTED"],
            "vcs": {
                "branch": [1, "echo", "INJECTED"],
                "dirty": [1, "echo", "INJECTED"],
            },
            "quota": {
                "gemini-5h": {"remaining_fraction": 0.8, "reset_in_seconds": [1, "echo", "INJECTED"]},
            },
        }
        shells = ["bash"]
        if Path("/bin/bash").is_file():
            shells.append("/bin/bash")
        for shell in shells:
            with self.subTest(shell=shell):
                result = self.run_statusline(payload, shell=shell)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn("INJECTED", result.stdout)
                self.assertNotIn("INJECTED", result.stderr)
                self.assertEqual(strip_ansi(result.stdout), "testhost │ 5-hour limit 80% left")


if __name__ == "__main__":
    unittest.main()
