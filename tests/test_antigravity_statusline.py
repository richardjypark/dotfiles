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
SETTINGS_REL = "dot_gemini/antigravity-cli/modify_private_settings.json"
SCRIPT = ROOT / SOURCE_REL
SETTINGS_TEMPLATE = ROOT / SETTINGS_REL
ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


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

    def test_chezmoi_renders_targets_and_preserves_gemini_dir_mode(self) -> None:
        temp_dir = self.make_temp_dir()
        source = temp_dir / "source"
        for rel, src in ((SOURCE_REL, SCRIPT), (SETTINGS_REL, SETTINGS_TEMPLATE)):
            dest = source / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(src.read_bytes())
        home = temp_dir / "home"
        gemini_dir = home / ".gemini"
        gemini_dir.mkdir(parents=True)
        gemini_dir.chmod(0o755)
        config = temp_dir / "config.toml"
        config.write_text("umask = 0o022\n[data]\n", encoding="utf-8")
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
        settings_target = home / ".gemini/antigravity-cli/settings.json"
        self.assertTrue(target.is_file())
        self.assertEqual(target.stat().st_mode & 0o111, 0o111)
        self.assertTrue(settings_target.is_file())
        self.assertEqual(settings_target.stat().st_mode & 0o777, 0o600)
        self.assertEqual(
            json.loads(settings_target.read_text(encoding="utf-8")),
            {
                "statusLine": {
                    "type": "command",
                    "command": "~/.gemini/antigravity-cli/statusline.sh",
                    "stack_with_default": True,
                }
            },
        )
        self.assertEqual(gemini_dir.stat().st_mode & 0o777, 0o755)
        status = subprocess.run(command + ["status"], env=env, check=True, capture_output=True, text=True).stdout
        self.assertEqual(status, "")

    def test_full_payload_formats_only_context_and_quota_with_colors(self) -> None:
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
                self.assertEqual(plain, "context 36% left │ 5-hour limit 80% left")
                self.assertIn("\033[33m36% left", result.stdout)
                self.assertIn("\033[32m80% left", result.stdout)

    def test_right_aligns_with_terminal_width_and_falls_back_on_narrow_or_bad_widths(self) -> None:
        base = {
            "model": {"display_name": "Gemini 4 Neon"},
            "context_window": {"remaining_percentage": 36.8},
            "quota": {"gemini-5h": {"remaining_fraction": 0.809, "reset_in_seconds": 7200}},
        }
        expected_text = "context 36% left │ 5-hour limit 80% left"
        for env in (None, {"LC_ALL": "C"}):
            with self.subTest(env=env):
                result = self.run_statusline({**base, "terminal_width": 100}, extra_env=env)
                self.assertEqual(result.returncode, 0, result.stderr)
                plain = strip_ansi(result.stdout)
                self.assertEqual(plain, (" " * (100 - 2 - len(expected_text))) + expected_text)
                self.assertEqual(len(plain), 98)

        for width in (40, 42, 0, -10, 999999, "wide", None):
            with self.subTest(width=width):
                result = self.run_statusline({**base, "terminal_width": width})
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(strip_ansi(result.stdout), expected_text)

    def test_single_metric_has_no_leading_separator(self) -> None:
        ctx_only = self.run_statusline({"context_window": {"remaining_percentage": 72.4}})
        self.assertEqual(ctx_only.returncode, 0, ctx_only.stderr)
        self.assertEqual(strip_ansi(ctx_only.stdout), "context 72% left")

        quota_only = self.run_statusline(
            {"quota": {"gemini-5h": {"remaining_fraction": 0.809, "reset_in_seconds": 7200}}}
        )
        self.assertEqual(quota_only.returncode, 0, quota_only.stderr)
        self.assertEqual(strip_ansi(quota_only.stdout), "5-hour limit 80% left")

    def test_low_quotas_show_reset_time_and_seven_day_warning_with_alignment(self) -> None:
        payload = {
            "model": {"display_name": "Opus 5.5", "effort": "xhigh"},
            "context_window": {"used_percentage": 85.2},
            "quota": {
                "claude-5h": {"remaining_fraction": 0.15, "reset_in_seconds": 3600},
                "claude-weekly": {"remaining_fraction": 0.18, "reset_in_seconds": 200000},
            },
            "terminal_width": 120,
        }
        result = self.run_statusline(payload)
        self.assertEqual(result.returncode, 0, result.stderr)
        plain = strip_ansi(result.stdout)
        self.assertEqual(len(plain), 118)
        self.assertRegex(
            plain.lstrip(" "),
            r"^context 14% left │ 5-hour limit 15% left resets \d\d:\d\d │ 7-day limit 18% left$",
        )
        self.assertIn("\033[31m14% left", result.stdout)
        self.assertIn("\033[31m15% left", result.stdout)
        self.assertIn("\033[31m18% left", result.stdout)

    def test_weekly_only_quota_stays_weekly_even_near_reset(self) -> None:
        payload = {
            "model": {"display_name": "Gemini 4 Argon (Medium)", "effort": "medium"},
            "context_window": {"remaining_percentage": 85.76},
            "quota": {
                "gemini-weekly": {"remaining_fraction": 0.9378, "reset_in_seconds": 3600},
            },
        }
        result = self.run_statusline(payload)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(strip_ansi(result.stdout), "context 85% left │ weekly limit 93% left")

        low_weekly = self.run_statusline(
            {
                "quota": {
                    "gemini-weekly": {"remaining_fraction": 0.12, "reset_in_seconds": 100000},
                },
            }
        )
        self.assertEqual(low_weekly.returncode, 0, low_weekly.stderr)
        self.assertRegex(
            strip_ansi(low_weekly.stdout),
            r"^weekly limit 12% left resets \S+ \d\d:\d\d$",
        )

    def test_model_family_selects_matching_quota_and_skips_disabled_buckets(self) -> None:
        payload = {
            "model": {"id": "opaque-model-id", "display_name": "Claude Opus 5.5", "effort": "high"},
            "quota": {
                "gemini-5h": {"remaining_fraction": 0.99, "reset_in_seconds": 7200},
                "claude-5h": {"remaining_fraction": 0.45, "reset_in_seconds": 7200},
            },
        }
        result = self.run_statusline(payload)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(strip_ansi(result.stdout), "5-hour limit 45% left")

        payload["quota"]["claude-5h"]["disabled"] = True
        payload["quota"]["claude-weekly"] = {"remaining_fraction": 0.70, "reset_in_seconds": 300000}
        result = self.run_statusline(payload)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(strip_ansi(result.stdout), "weekly limit 70% left")

    def test_unrecognized_quota_bucket_uses_bucket_name(self) -> None:
        payload = {
            "model": {"display_name": "Custom Model"},
            "quota": {"custom-pool": {"remaining_fraction": 0.65}},
        }
        result = self.run_statusline(payload)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(strip_ansi(result.stdout), "custom-pool 65% left")

    def test_empty_invalid_or_metricless_json_prints_nothing_and_exits_zero(self) -> None:
        for raw in ("", "{invalid", json.dumps({"model": {"display_name": "Gemini 4 Neon"}})):
            with self.subTest(raw=raw):
                result = self.run_statusline(raw)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, "")

    def test_non_scalar_json_fields_do_not_execute_commands(self) -> None:
        payload = {
            "model": {
                "id": [1, "echo", "INJECTED"],
                "display_name": [1, "echo", "INJECTED"],
                "effort": [1, "echo", "INJECTED"],
            },
            "context_window": {
                "remaining_percentage": [1, "echo", "INJECTED"],
                "used_percentage": [1, "echo", "INJECTED"],
            },
            "terminal_width": [1, "echo", "INJECTED"],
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
                self.assertEqual(strip_ansi(result.stdout), "5-hour limit 80% left")


if __name__ == "__main__":
    unittest.main()
