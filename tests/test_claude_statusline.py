#!/usr/bin/env python3
"""Verify the Claude Code status line script and its width-aware layout."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]
TEMP_HELPER = ROOT / "tests/lib/temp.sh"
SCRIPT = ROOT / "private_dot_claude/executable_statusline.sh"
ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
CLAUDE_MARGIN = 4


def strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text)


def base_payload(**rate_limits: dict) -> dict:
    payload = {
        "model": {"display_name": "Opus 5.5"},
        "effort": {"level": "xhigh"},
        "workspace": {"current_dir": "/nonexistent/chezmoi/tests", "project_dir": "/nonexistent/chezmoi"},
        "context_window": {"remaining_percentage": 36.8},
        "rate_limits": {"five_hour": {"used_percentage": 20, "resets_at": int(time.time()) + 3600}},
    }
    if rate_limits:
        payload["rate_limits"] = rate_limits
    return payload


class ClaudeStatuslineTest(unittest.TestCase):
    def make_temp_dir(self) -> Path:
        made = subprocess.run(
            ["bash", "-c", '. "$1"; new_test_temp_dir task_dir; printf "%s" "$task_dir"', "test-temp", str(TEMP_HELPER)],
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
        columns: int | str | None = None,
        shell: str = "bash",
        extra_env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        raw = payload if isinstance(payload, str) else json.dumps(payload)
        env = {**os.environ, "HOSTNAME": "testhost"}
        env.pop("VIRTUAL_ENV", None)
        env.pop("COLUMNS", None)
        if columns is not None:
            env["COLUMNS"] = str(columns)
        if extra_env:
            env.update(extra_env)
        result = subprocess.run(
            [shell, str(SCRIPT)], input=raw, env=env, capture_output=True, text=True, timeout=30
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def shells(self) -> list[str]:
        shells = ["bash"]
        if Path("/bin/bash").is_file():
            shells.append("/bin/bash")
        return shells

    def test_unknown_width_prints_full_single_line_with_colors_and_reset(self) -> None:
        for shell in self.shells():
            for columns in (None, "", "wide", "0", "08", "-5", "999999"):
                with self.subTest(shell=shell, columns=columns):
                    result = self.run_statusline(base_payload(), columns=columns, shell=shell)
                    self.assertRegex(
                        strip_ansi(result.stdout),
                        r"^testhost chezmoi/tests Opus 5\.5·xhigh │ context 36% left │ 5-hour limit 80% left \d\d:\d\d$",
                    )
                    self.assertIn("\033[33m36% left", result.stdout)
                    self.assertIn("\033[32m80% left", result.stdout)

    def test_narrowing_drops_low_priority_segments_then_compacts_then_splits(self) -> None:
        payload = base_payload()
        expected = {
            110: r"^testhost chezmoi/tests Opus 5\.5·xhigh │ context 36% left │ 5-hour limit 80% left \d\d:\d\d$",
            84: r"^chezmoi/tests Opus 5\.5·xhigh │ context 36% left │ 5-hour limit 80% left \d\d:\d\d$",
            76: r"^chezmoi Opus 5\.5·xhigh │ context 36% left │ 5-hour limit 80% left \d\d:\d\d$",
            54: r"^chezmoi Opus 5\.5·xhigh │ ctx 36% │ 5h 80% @\d\d:\d\d$",
            46: r"^chezmoi Opus 5\.5 │ ctx 36% │ 5h 80% @\d\d:\d\d$",
            36: r"^chezmoi/tests Opus 5\.5·xhigh\nctx 36% │ 5h 80% @\d\d:\d\d$",
            24: r"^chezmoi Opus 5\.5\nctx 36% │ 5h 80% @\d\d:\d\d$",
            16: r"^chezmoi\nctx 36% │ 5h 80% @\d\d:\d\d$",
        }
        for columns, pattern in expected.items():
            with self.subTest(columns=columns):
                self.assertRegex(strip_ansi(self.run_statusline(payload, columns=columns).stdout), pattern)

    def test_every_line_fits_inside_claude_margins(self) -> None:
        now = int(time.time())
        cases = (
            base_payload(
                five_hour={"used_percentage": 85, "resets_at": now + 3600},
                seven_day={"used_percentage": 82, "resets_at": now + 300000},
            ),
            base_payload(
                five_hour={"used_percentage": 20, "resets_at": now + 3600},
                seven_day={"used_percentage": 10, "resets_at": now + 400000},
            ),
        )
        for payload in cases:
            payload["fast_mode"] = True
            payload["worktree"] = {"name": "feature-x"}
            for env in (None, {"LC_ALL": "C"}, {"VIRTUAL_ENV": "/srv/venvs/tools"}):
                for columns in range(40, 201, 7):
                    with self.subTest(env=env, columns=columns, rl=payload["rate_limits"]):
                        plain = strip_ansi(self.run_statusline(payload, columns=columns, extra_env=env).stdout)
                        for line in plain.split("\n"):
                            self.assertLessEqual(len(line.replace("⚡", "xx")), columns - CLAUDE_MARGIN, plain)
                        self.assertIn("ctx 36%" if "ctx" in plain else "context 36% left", plain)

    def test_low_limits_show_both_resets_and_drop_weekly_reset_when_ultra_narrow(self) -> None:
        now = int(time.time())
        payload = base_payload(
            five_hour={"used_percentage": 85, "resets_at": now + 3600},
            seven_day={"used_percentage": 82, "resets_at": now + 300000},
        )
        wide = strip_ansi(self.run_statusline(payload).stdout)
        self.assertRegex(
            wide,
            r"│ context 36% left │ 5-hour limit 15% left \d\d:\d\d │ 7-day limit 18% left \S+ \d\d:\d\d$",
        )
        medium = strip_ansi(self.run_statusline(payload, columns=50).stdout)
        self.assertRegex(medium, r"\nctx 36% │ 5h 15% @\d\d:\d\d │ 7d 18% @\S+ \d\d:\d\d$")
        narrow = strip_ansi(self.run_statusline(payload, columns=42).stdout)
        self.assertRegex(narrow, r"\nctx 36% │ 5h 15% @\d\d:\d\d │ 7d 18%$")

        early = strip_ansi(
            self.run_statusline(
                base_payload(seven_day={"used_percentage": 40, "resets_at": now + 560000}), columns=200
            ).stdout
        )
        self.assertRegex(early, r"│ context 36% left │ 7-day limit 60% left \S+ \d\d:\d\d$")
        weekly_low = strip_ansi(
            self.run_statusline(base_payload(seven_day={"used_percentage": 90, "resets_at": now + 300000})).stdout
        )
        self.assertRegex(weekly_low, r"│ 7-day limit 10% left \S+ \d\d:\d\d$")

    def test_underused_weekly_shows_cyan_after_day_one_and_drops_when_narrow(self) -> None:
        now = int(time.time())
        underused = base_payload(
            five_hour={"used_percentage": 20, "resets_at": now + 3600},
            seven_day={"used_percentage": 8, "resets_at": now + 400000},
        )
        result = self.run_statusline(underused)
        plain = strip_ansi(result.stdout)
        self.assertRegex(
            plain,
            r"│ 5-hour limit 80% left \d\d:\d\d │ 7-day limit 92% \S+ \d\d:\d\d$",
        )
        self.assertIn("\033[36m92%\033[0m", result.stdout)

        narrow = strip_ansi(self.run_statusline(underused, columns=40).stdout)
        self.assertNotIn("7d", narrow)
        self.assertIn("5h 80%", narrow)

        day_one = strip_ansi(
            self.run_statusline(
                base_payload(
                    five_hour={"used_percentage": 20, "resets_at": now + 3600},
                    seven_day={"used_percentage": 2, "resets_at": now + 560000},
                )
            ).stdout
        )
        self.assertNotIn("7-day", day_one)

        on_pace = strip_ansi(
            self.run_statusline(
                base_payload(
                    five_hour={"used_percentage": 20, "resets_at": now + 3600},
                    seven_day={"used_percentage": 28, "resets_at": now + 400000},
                )
            ).stdout
        )
        self.assertNotIn("7-day", on_pace)

    def test_cold_cache_shows_recache_tokens_only_when_cold(self) -> None:
        now = int(time.time())
        cache = {"caching_observed": True, "warm": True, "expires_at": now + 3600, "recache_tokens_if_cold": 85400}
        cases = (
            ({}, False),
            ({"expires_at": now - 5}, True),
            ({"warm": False, "expires_at": None}, True),
            ({"warm": False, "caching_observed": False}, False),
            ({"warm": False, "recache_tokens_if_cold": None}, False),
            ({"warm": False, "recache_tokens_if_cold": 900}, False),
        )
        for change, shown in cases:
            with self.subTest(change=change):
                payload = {**base_payload(), "prompt_cache": {**cache, **change}}
                plain = strip_ansi(self.run_statusline(payload).stdout)
                self.assertEqual("│ context 36% left │ cache cold 85k │ 5-hour" in plain, shown, plain)
                self.assertEqual("cold" in plain, shown, plain)

    def test_cold_cache_is_dropped_before_limits_on_narrow_widths(self) -> None:
        now = int(time.time())
        payload = base_payload(
            five_hour={"used_percentage": 85, "resets_at": now + 3600},
            seven_day={"used_percentage": 82, "resets_at": now + 300000},
        )
        payload["prompt_cache"] = {"caching_observed": True, "warm": False, "recache_tokens_if_cold": 85400}
        for shell in self.shells():
            for columns in range(40, 201, 5):
                with self.subTest(shell=shell, columns=columns):
                    plain = strip_ansi(self.run_statusline(payload, columns=columns, shell=shell).stdout)
                    for line in plain.split("\n"):
                        self.assertLessEqual(len(line), columns - CLAUDE_MARGIN, plain)
                    self.assertIn("18%", plain)
                    self.assertEqual("cold 85k" in plain, columns >= 50, plain)

    def test_context_falls_back_to_used_percentage(self) -> None:
        payload = {"context_window": {"used_percentage": 85.2}}
        self.assertEqual(strip_ansi(self.run_statusline(payload).stdout), "testhost │ context 14% left")

    def test_git_branch_outlives_model_on_narrow_widths(self) -> None:
        repo = self.make_temp_dir() / "proj"
        repo.mkdir()
        subprocess.run(["git", "init", "-q", "-b", "trunk", str(repo)], check=True)
        payload = base_payload()
        payload["workspace"] = {"current_dir": str(repo), "project_dir": str(repo)}
        wide = strip_ansi(self.run_statusline(payload).stdout)
        self.assertRegex(
            wide,
            r"^testhost proj \ue0a0 trunk Opus 5\.5·xhigh │ context 36% left │ 5-hour limit 80% left \d\d:\d\d$",
        )
        narrow = strip_ansi(self.run_statusline(payload, columns=20).stdout)
        self.assertRegex(narrow, r"^proj \ue0a0 trunk\nctx 36% │ 5h 80% @\d\d:\d\d$")

    def test_empty_or_invalid_json_prints_host_and_exits_zero(self) -> None:
        for raw in ("", "{invalid", "[]"):
            with self.subTest(raw=raw):
                self.assertEqual(strip_ansi(self.run_statusline(raw).stdout), "testhost")

    def test_non_scalar_json_fields_do_not_execute_commands(self) -> None:
        injected = [1, "echo", "INJECTED"]
        payload = {
            "model": {"display_name": injected},
            "effort": {"level": injected},
            "fast_mode": injected,
            "workspace": {"current_dir": injected, "project_dir": injected},
            "worktree": {"name": injected},
            "context_window": {"remaining_percentage": injected, "used_percentage": injected},
            "rate_limits": {"five_hour": {"used_percentage": 85, "resets_at": injected}, "seven_day": injected},
        }
        for shell in self.shells():
            with self.subTest(shell=shell):
                result = self.run_statusline(payload, shell=shell)
                self.assertNotIn("INJECTED", result.stdout + result.stderr)
                self.assertEqual(strip_ansi(result.stdout), "testhost │ 5-hour limit 15% left")


if __name__ == "__main__":
    unittest.main()
