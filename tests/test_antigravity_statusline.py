#!/usr/bin/env python3
"""Verify the Antigravity CLI status line, title script, and chezmoi target layout."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
TEMP_HELPER = ROOT / "tests/lib/temp.sh"
SOURCE_REL = "dot_gemini/antigravity-cli/executable_statusline.sh"
TITLE_REL = "dot_gemini/antigravity-cli/executable_title.sh"
SETTINGS_REL = "dot_gemini/antigravity-cli/modify_private_settings.json"
SCRIPT = ROOT / SOURCE_REL
TITLE_SCRIPT = ROOT / TITLE_REL
SETTINGS_TEMPLATE = ROOT / SETTINGS_REL
ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
AGY_MANAGED_DENY = [
    "read_file(~/.config/gh/hosts.yml)",
    "read_file(~/.git-credentials)",
    "read_file(~/.aws/credentials)",
    "read_file(~/.codex/auth.json)",
    "read_file(~/.claude/.credentials.json)",
    "command(sudo)",
    "command(su)",
    "command(dd)",
    "command(mkfs)",
    r"command(regex:mkfs\..+)",
    "command(wipefs)",
    "command(shred)",
    "command(fdisk)",
    "command(sfdisk)",
    "command(parted)",
    "command(gdisk)",
    "command(diskutil eraseDisk)",
    "command(diskutil eraseVolume)",
    "command(diskutil partitionDisk)",
    "command(git reset --hard)",
    "command(git clean)",
    "command(git push --force)",
    "command(git push -f)",
    r"command(regex:git push (--force|-f|\+).*)",
    r"command(regex:git push \S+ (--force|-f|\+).*)",
    r"command(regex:git push \S+ \S+ (--force|-f|\+).*)",
]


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

    def shells(self) -> list[str]:
        shells = ["bash"]
        if Path("/bin/bash").is_file():
            shells.append("/bin/bash")
        return shells

    def run_script(
        self,
        script: Path,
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
            [shell, str(script)],
            input=raw,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def run_statusline(
        self,
        payload: dict | str,
        *,
        shell: str = "bash",
        extra_env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        return self.run_script(SCRIPT, payload, shell=shell, extra_env=extra_env)

    def run_title(
        self,
        payload: dict | str,
        *,
        shell: str = "bash",
        extra_env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        return self.run_script(TITLE_SCRIPT, payload, shell=shell, extra_env=extra_env)

    def test_chezmoi_renders_targets_and_preserves_gemini_dir_mode(self) -> None:
        temp_dir = self.make_temp_dir()
        source = temp_dir / "source"
        for rel, src in (
            (SOURCE_REL, SCRIPT),
            (TITLE_REL, TITLE_SCRIPT),
            (SETTINGS_REL, SETTINGS_TEMPLATE),
        ):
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
        title_target = home / ".gemini/antigravity-cli/title.sh"
        settings_target = home / ".gemini/antigravity-cli/settings.json"
        self.assertTrue(target.is_file())
        self.assertEqual(target.stat().st_mode & 0o111, 0o111)
        self.assertTrue(title_target.is_file())
        self.assertEqual(title_target.stat().st_mode & 0o111, 0o111)
        self.assertTrue(settings_target.is_file())
        self.assertEqual(settings_target.stat().st_mode & 0o777, 0o600)
        self.assertEqual(
            json.loads(settings_target.read_text(encoding="utf-8")),
            {
                "permissions": {"deny": AGY_MANAGED_DENY},
                "statusLine": {
                    "type": "command",
                    "command": "~/.gemini/antigravity-cli/statusline.sh",
                    "stack_with_default": True,
                },
                "title": {
                    "type": "command",
                    "command": "~/.gemini/antigravity-cli/title.sh",
                },
            },
        )
        self.assertEqual(gemini_dir.stat().st_mode & 0o777, 0o755)
        status = subprocess.run(command + ["status"], env=env, check=True, capture_output=True, text=True).stdout
        self.assertEqual(status, "")

    def test_full_payload_shows_always_on_reset_and_hides_on_pace_weekly(self) -> None:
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
                "gemini-weekly": {"remaining_fraction": 0.72, "reset_in_seconds": 400000},
            },
        }
        for shell in self.shells():
            with self.subTest(shell=shell):
                result = self.run_statusline(payload, shell=shell)
                self.assertEqual(result.returncode, 0, result.stderr)
                plain = strip_ansi(result.stdout)
                self.assertRegex(plain, r"^context 36% left │ 5h 80% left \d\d:\d\d$")
                self.assertIn("\033[33m36% left", result.stdout)
                self.assertIn("\033[32m80% left", result.stdout)

    def test_underused_weekly_shows_cyan_notice_after_day_one_only(self) -> None:
        underused = {
            "model": {"display_name": "Gemini 4 Neon"},
            "context_window": {"remaining_percentage": 70},
            "quota": {
                "gemini-5h": {"remaining_fraction": 0.85, "reset_in_seconds": 7200},
                "gemini-weekly": {"remaining_fraction": 0.92, "reset_in_seconds": 400000},
            },
        }
        result = self.run_statusline(underused)
        self.assertEqual(result.returncode, 0, result.stderr)
        plain = strip_ansi(result.stdout)
        self.assertRegex(
            plain,
            r"^context 70% left │ 5h 85% left \d\d:\d\d │ 7d 92% \S+ \d\d:\d\d$",
        )
        self.assertIn("\033[36m92%\033[0m", result.stdout)

        day_one = {
            "model": {"display_name": "Gemini 4 Neon"},
            "quota": {
                "gemini-5h": {"remaining_fraction": 0.85, "reset_in_seconds": 7200},
                "gemini-weekly": {"remaining_fraction": 0.99, "reset_in_seconds": 560000},
            },
        }
        early = strip_ansi(self.run_statusline(day_one).stdout)
        self.assertNotIn("7d", early)
        self.assertNotIn("underused", early)

    def test_reset_time_iso_timestamp_is_preferred_and_epoch_zero_is_ignored(self) -> None:
        future_utc = (datetime.now(timezone.utc) + timedelta(hours=2)).replace(microsecond=0)
        local_hhmm = future_utc.astimezone().strftime("%H:%M")
        iso_payload = {
            "model": {"display_name": "Gemini 4 Neon"},
            "quota": {
                "gemini-5h": {
                    "remaining_fraction": 0.80,
                    "reset_time": future_utc.strftime("%Y-%m-%dT%H:%M:%S.250Z"),
                    "reset_in_seconds": 60,
                },
            },
        }
        result = self.run_statusline(iso_payload)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(strip_ansi(result.stdout), f"5h 80% left {local_hhmm}")

        unstarted = {
            "model": {"display_name": "Claude Opus 5.5"},
            "quota": {
                "3p-5h": {
                    "remaining_fraction": 1.0,
                    "reset_time": "1970-01-01T00:00:00Z",
                    "reset_in_seconds": 0,
                },
            },
        }
        self.assertEqual(strip_ansi(self.run_statusline(unstarted).stdout), "5h 100% left")

    def test_right_aligns_and_compacts_across_terminal_widths(self) -> None:
        base = {
            "model": {"display_name": "Gemini 4 Neon"},
            "context_window": {"remaining_percentage": 36.8},
            "quota": {
                "gemini-5h": {"remaining_fraction": 0.809, "reset_in_seconds": 7200},
                "gemini-weekly": {"remaining_fraction": 0.92, "reset_in_seconds": 400000},
            },
        }
        for env in (None, {"LC_ALL": "C"}):
            with self.subTest(env=env):
                wide = self.run_statusline({**base, "terminal_width": 130}, extra_env=env)
                self.assertEqual(wide.returncode, 0, wide.stderr)
                plain_wide = strip_ansi(wide.stdout)
                self.assertEqual(len(plain_wide), 128)
                self.assertRegex(
                    plain_wide.lstrip(" "),
                    r"^context 36% left │ 5h 80% left \d\d:\d\d │ 7d 92% \S+ \d\d:\d\d$",
                )

                medium = self.run_statusline({**base, "terminal_width": 52}, extra_env=env)
                self.assertEqual(medium.returncode, 0, medium.stderr)
                plain_medium = strip_ansi(medium.stdout)
                self.assertEqual(len(plain_medium), 50)
                self.assertRegex(
                    plain_medium.lstrip(" "),
                    r"^ctx 36% │ 5h 80% @\d\d:\d\d │ 7d 92% @\S+ \d\d:\d\d$",
                )

                narrow = self.run_statusline({**base, "terminal_width": 34}, extra_env=env)
                self.assertEqual(narrow.returncode, 0, narrow.stderr)
                plain_narrow = strip_ansi(narrow.stdout)
                self.assertEqual(len(plain_narrow), 32)
                self.assertRegex(plain_narrow.lstrip(" "), r"^ctx 36% │ 5h 80% @\d\d:\d\d$")

        for width in (0, -10, 999999, "wide", None):
            with self.subTest(width=width):
                result = self.run_statusline({**base, "terminal_width": width})
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse(strip_ansi(result.stdout).startswith(" "))
                self.assertIn("context 36% left", strip_ansi(result.stdout))

    def test_single_metric_has_no_leading_separator(self) -> None:
        ctx_only = self.run_statusline({"context_window": {"remaining_percentage": 72.4}})
        self.assertEqual(ctx_only.returncode, 0, ctx_only.stderr)
        self.assertEqual(strip_ansi(ctx_only.stdout), "context 72% left")

        quota_only = self.run_statusline(
            {"quota": {"gemini-5h": {"remaining_fraction": 0.809, "reset_in_seconds": 7200}}}
        )
        self.assertEqual(quota_only.returncode, 0, quota_only.stderr)
        self.assertRegex(strip_ansi(quota_only.stdout), r"^5h 80% left \d\d:\d\d$")

    def test_low_quotas_show_both_reset_times_and_drop_weekly_reset_when_ultra_narrow(self) -> None:
        payload = {
            "model": {"display_name": "Opus 5.5", "effort": "xhigh"},
            "context_window": {"used_percentage": 85.2},
            "quota": {
                "3p-5h": {"remaining_fraction": 0.15, "reset_in_seconds": 3600},
                "3p-weekly": {"remaining_fraction": 0.18, "reset_in_seconds": 200000},
            },
            "terminal_width": 120,
        }
        result = self.run_statusline(payload)
        self.assertEqual(result.returncode, 0, result.stderr)
        plain = strip_ansi(result.stdout)
        self.assertEqual(len(plain), 118)
        self.assertRegex(
            plain.lstrip(" "),
            r"^context 14% left │ 5h 15% left \d\d:\d\d │ 7d 18% left \S+ \d\d:\d\d$",
        )
        self.assertIn("\033[31m14% left", result.stdout)
        self.assertIn("\033[31m15% left", result.stdout)
        self.assertIn("\033[31m18% left", result.stdout)

        compact = strip_ansi(self.run_statusline({**payload, "terminal_width": 38}).stdout)
        self.assertEqual(len(compact), 36)
        self.assertRegex(compact.lstrip(" "), r"^ctx 14% │ 5h 15% @\d\d:\d\d │ 7d 18%$")

    def test_weekly_only_quota_stays_weekly_and_flags_underused(self) -> None:
        early = {
            "model": {"display_name": "Gemini 4 Argon (Medium)", "effort": "medium"},
            "context_window": {"remaining_percentage": 85.76},
            "quota": {
                "gemini-weekly": {"remaining_fraction": 0.9378, "reset_in_seconds": 560000},
            },
        }
        result = self.run_statusline(early)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(
            strip_ansi(result.stdout),
            r"^context 85% left │ 7d 93% left \S+ \d\d:\d\d$",
        )

        near_reset = {
            "model": {"display_name": "Gemini 4 Argon (Medium)", "effort": "medium"},
            "context_window": {"remaining_percentage": 85.76},
            "quota": {
                "gemini-weekly": {"remaining_fraction": 0.9378, "reset_in_seconds": 3600},
            },
        }
        underused = self.run_statusline(near_reset)
        self.assertEqual(underused.returncode, 0, underused.stderr)
        self.assertRegex(
            strip_ansi(underused.stdout),
            r"^context 85% left │ 7d 93% \d\d:\d\d$",
        )
        self.assertIn("\033[36m93%\033[0m", underused.stdout)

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
            r"^7d 12% left \S+ \d\d:\d\d$",
        )

    def test_model_family_matches_3p_and_gemini_short_names_and_orchestrator(self) -> None:
        quotas = {
            "3p-5h": {"remaining_fraction": 0.45, "reset_in_seconds": 7200},
            "gemini-5h": {"remaining_fraction": 0.91, "reset_in_seconds": 7200},
        }
        cases = (
            ({"id": "opaque-id", "display_name": "Claude Opus 5.5"}, "45% left"),
            ({"id": "gpt-6", "display_name": "GPT 6"}, "45% left"),
            ({"id": "orchestrator-opus", "display_name": "Orchestrator (Opus 5.5)"}, "45% left"),
            ({"id": "orchestrator-neon", "display_name": "Orchestrator (Neon)"}, "91% left"),
            ({"id": "neon-xhigh", "display_name": "Neon (XHigh)"}, "91% left"),
            ({"id": "helium-high", "display_name": "Helium"}, "91% left"),
        )
        for model, expected in cases:
            with self.subTest(model=model):
                plain = strip_ansi(self.run_statusline({"model": model, "quota": quotas}).stdout)
                self.assertIn(f"5h {expected}", plain)

    def test_prefers_exact_family_and_skips_disabled_buckets(self) -> None:
        payload = {
            "model": {"id": "opaque-model-id", "display_name": "Claude Opus 5.5", "effort": "high"},
            "quota": {
                "gemini-5h": {"remaining_fraction": 0.99, "reset_in_seconds": 7200},
                "claude-5h": {"remaining_fraction": 0.45, "reset_in_seconds": 7200},
            },
        }
        result = self.run_statusline(payload)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(strip_ansi(result.stdout), r"^5h 45% left \d\d:\d\d$")

        payload["quota"]["claude-5h"]["disabled"] = True
        payload["quota"]["claude-weekly"] = {"remaining_fraction": 0.70, "reset_in_seconds": 560000}
        result = self.run_statusline(payload)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(strip_ansi(result.stdout), r"^7d 70% left \S+ \d\d:\d\d$")

    def test_remaining_amount_bucket_formats_count(self) -> None:
        payload = {
            "model": {"display_name": "Gemini 4 Neon"},
            "quota": {
                "gemini-5h": {"remaining_amount": 42, "reset_in_seconds": 3600},
            },
        }
        result = self.run_statusline(payload)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(strip_ansi(result.stdout), r"^5h 42 left \d\d:\d\d$")
        self.assertIn("\033[32m42 left", result.stdout)

        exhausted = self.run_statusline(
            {"quota": {"gemini-5h": {"remaining_amount": 0, "reset_in_seconds": 3600}}}
        )
        self.assertIn("\033[31m0 left", exhausted.stdout)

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
                "gemini-5h": {
                    "remaining_fraction": 0.8,
                    "reset_time": [1, "echo", "INJECTED"],
                    "reset_in_seconds": [1, "echo", "INJECTED"],
                },
            },
        }
        for shell in self.shells():
            with self.subTest(shell=shell):
                result = self.run_statusline(payload, shell=shell)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn("INJECTED", result.stdout)
                self.assertNotIn("INJECTED", result.stderr)
                self.assertEqual(strip_ansi(result.stdout), "5h 80% left")

    def test_title_formats_states_approvals_sanitizes_and_clips(self) -> None:
        cases = (
            (
                {
                    "agent_state": "idle",
                    "workspace": {"project_dir": "/work/chezmoi"},
                    "conversation_title": "Review status bar",
                },
                "agy chezmoi · Review status bar\n",
            ),
            (
                {
                    "agent_state": "working",
                    "workspace": {"project_dir": "/work/chezmoi"},
                    "conversation_title": "Run tests",
                },
                "[~] chezmoi · Run tests\n",
            ),
            (
                {
                    "agent_state": "thinking",
                    "tool_confirmation_pending": True,
                    "workspace": {"current_dir": "/work/chezmoi"},
                    "conversation_title": "Apply settings",
                },
                "[!] chezmoi · Apply settings\n",
            ),
            (
                {
                    "agent_state": "working",
                    "subagents": [{"name": "helper", "status": "waiting"}],
                    "cwd": "/work/chezmoi",
                },
                "[!] chezmoi\n",
            ),
            (
                {
                    "agent_state": "idle",
                    "workspace": {"project_dir": "/work/chezmoi"},
                    "conversation_title": "A\x1b]0;pwn\x07\nvery long title that should be clipped cleanly right here",
                },
                "agy chezmoi · A ]0;pwn very long title that should...\n",
            ),
        )
        for shell in self.shells():
            for payload, expected in cases:
                with self.subTest(shell=shell, expected=expected):
                    result = self.run_title(payload, shell=shell)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout, expected)
                    self.assertNotIn("\x1b", result.stdout)

        for raw in ("", "{invalid", json.dumps({"agent_state": "idle"})):
            with self.subTest(raw=raw):
                result = self.run_title(raw)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, "")

    def test_title_non_scalar_json_does_not_execute_commands(self) -> None:
        payload = {
            "agent_state": [1, "echo", "INJECTED"],
            "tool_confirmation_pending": [1, "echo", "INJECTED"],
            "conversation_title": [1, "echo", "INJECTED"],
            "workspace": {"project_dir": [1, "echo", "INJECTED"]},
            "cwd": "/work/demo",
            "subagents": [1, "echo", "INJECTED"],
        }
        for shell in self.shells():
            with self.subTest(shell=shell):
                result = self.run_title(payload, shell=shell)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn("INJECTED", result.stdout + result.stderr)
                self.assertEqual(result.stdout, "agy demo\n")


if __name__ == "__main__":
    unittest.main()
