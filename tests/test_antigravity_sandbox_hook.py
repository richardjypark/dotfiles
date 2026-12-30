#!/usr/bin/env python3
"""Verify the Antigravity CLI hook that runs basic read commands in the sandbox, and its hooks.json entry."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
TEMP_HELPER = ROOT / "tests/lib/temp.sh"
SCRIPT_REL = "dot_gemini/antigravity-cli/hooks/executable_sandbox-first.py"
HOOKS_REL = "dot_gemini/config/modify_hooks.json"
MANAGED = {"PreToolUse": [{"matcher": "run_command", "hooks": [
    {"type": "command", "command": "python3 -I ~/.gemini/antigravity-cli/hooks/sandbox-first.py", "timeout": 10}]}]}
RM_MANAGED = {"PreToolUse": [{"matcher": "run_command", "hooks": [
    {"type": "command", "command": "python3 -I ~/.gemini/antigravity-cli/hooks/block-critical-rm.py", "timeout": 10}]}]}
SANDBOXED = (
    "ls -la", "sed -n 115,150p src/app.py", "grep -rn 'a|b' src | head -20", "cat a.txt && wc -l b.txt",
    "cd src; ls 2>/dev/null", "rg todo 2>&1 | sort | uniq -c", "find . -name '*.py' -type f", "echo done",
    "git status --short", "git --no-pager log --oneline -5", "git -C ../app diff --stat", "ls\npwd",
    "grep x f >/dev/null || echo none", "sed -n '1,5p' \\\n  a.txt",
)
REVIEWED = (
    "", "rm -rf build", "ls && rm a.txt", "ls\nrm a.txt", "ls & rm a.txt", "echo x > a.txt", "echo x >> a.txt",
    "cat <<'EOF'\nx\nEOF", "cat < a.txt", "echo $(rm a.txt)", 'echo "`rm a.txt`"', "diff <(rm a) <(rm b)",
    "(rm a.txt)", "find . -delete", "find . -exec rm {} +", "sed -i s/a/b/ a.txt", "sed -ni p a.txt",
    "sed --in-place=.bak s/a/b/ a.txt", "sort -o a.txt a.txt", "git push", "git -C ../app push origin main",
    "git commit -m x", "git -c core.pager=x log", "git diff --output=a.txt", "git", "PATH=. ls", "env ls",
    "cat a.txt | sh", "cat a.txt | xargs rm", "curl https://example.com", "ls 'unclosed", "ls > /dev/null.txt",
    "jj --no-pager status", "./ls",
)


class AntigravitySandboxHookTest(unittest.TestCase):
    def setUp(self) -> None:
        made = subprocess.run(
            ["bash", "-c", '. "$1"; new_test_temp_dir task_dir; printf "%s" "$task_dir"', "test-temp",
             str(TEMP_HELPER)], capture_output=True, text=True, check=True)
        self.temp = Path(made.stdout)
        self.addCleanup(subprocess.run, ["bash", "-c", '. "$1"; remove_test_temp_dir "$2"', "test-temp",
                                         str(TEMP_HELPER), str(self.temp)], check=True)
        self.cache = self.temp / "cache"

    def run_raw(self, text: str, cache: Path | None = None) -> dict:
        result = subprocess.run(
            [sys.executable, "-I", str(ROOT / SCRIPT_REL)], input=text, capture_output=True, text=True, timeout=10,
            check=True, env={**os.environ, "HOME": str(self.temp), "XDG_CACHE_HOME": str(cache or self.cache)})
        return json.loads(result.stdout)

    def run_hook(self, command: str, conversation: str = "one", bypass: object = True, **options) -> dict:
        return self.run_raw(json.dumps({
            "toolCall": {"name": "run_command", "args": {"CommandLine": command, "BypassSandbox": bypass}},
            "conversationId": conversation, "cwd": "/work"}), **options)

    def assert_sandboxed(self, output: dict) -> None:
        self.assertEqual(output["decision"], "allow")
        self.assertEqual(output["overwrite"], {"BypassSandbox": False})
        self.assertNotIn("permissionOverrides", output)

    def test_basic_read_commands_stay_in_the_sandbox(self) -> None:
        for command in SANDBOXED:
            with self.subTest(command=command):
                self.assert_sandboxed(self.run_hook(command))

    def test_other_commands_get_the_normal_review(self) -> None:
        for command in REVIEWED:
            with self.subTest(command=command):
                self.assertEqual(self.run_hook(command), {})

    def test_command_already_in_the_sandbox_is_unchanged(self) -> None:
        for bypass in (False, None, "true"):
            with self.subTest(bypass=bypass):
                self.assertEqual(self.run_hook("ls", bypass=bypass), {})

    def test_retry_gets_the_normal_review(self) -> None:
        self.assert_sandboxed(self.run_hook("ls"))
        self.assertEqual(self.run_hook("ls"), {})
        self.assert_sandboxed(self.run_hook("ls", conversation="two"))
        for marker in (self.cache / "agy-sandbox-first").iterdir():
            os.utime(marker, (0, 0))
        self.assert_sandboxed(self.run_hook("ls", conversation="two"))
        self.assertEqual(len(list((self.cache / "agy-sandbox-first").iterdir())), 1)

    def test_bad_input_or_cache_gets_the_normal_review(self) -> None:
        for text in ("", "{", "[]", "{}", '{"toolCall": null}', '{"toolCall": {"args": null}}'):
            with self.subTest(text=text):
                self.assertEqual(self.run_raw(text), {})
        blocked = self.temp / "file"
        blocked.write_text("")
        self.assertEqual(self.run_hook("ls", cache=blocked), {})

    def apply(self, live: str | None) -> tuple[subprocess.CompletedProcess[str], Path, list[str], dict[str, str]]:
        source, home, config = self.temp / "source", self.temp / "home", self.temp / "config.toml"
        for name in (SCRIPT_REL, HOOKS_REL):
            (source / name).parent.mkdir(parents=True, exist_ok=True)
            (source / name).write_bytes((ROOT / name).read_bytes())
        target = home / ".gemini/config/hooks.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.unlink(missing_ok=True)
        if live is not None:
            target.write_text(live)
        config.write_text("umask = 0o022\n[data]\n")
        command = ["chezmoi", "--source", str(source), "--destination", str(home), "--config", str(config),
                   "--persistent-state", str(self.temp / "state")]
        env = {**os.environ, "HOME": str(home)}
        result = subprocess.run(command + ["apply", "--no-tty", "--force"], env=env, capture_output=True, text=True)
        return result, target, command, env

    def test_chezmoi_keeps_the_hook_and_the_user_hooks(self) -> None:
        user = {"PostToolUse": [{"matcher": "*", "hooks": [{"command": "./lint.sh"}]}]}
        for live, expected in (
            (None, {"block-critical-rm": RM_MANAGED, "sandbox-first": MANAGED}),
            ("", {"block-critical-rm": RM_MANAGED, "sandbox-first": MANAGED}),
            (json.dumps({"lint": user}), {"lint": user, "block-critical-rm": RM_MANAGED, "sandbox-first": MANAGED}),
            (json.dumps({"sandbox-first": {"enabled": False, "PreToolUse": []}}),
             {"block-critical-rm": RM_MANAGED, "sandbox-first": {**MANAGED, "enabled": False}}),
        ):
            with self.subTest(live=live):
                result, target, command, env = self.apply(live)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(target.read_text()), expected)
                status = subprocess.run(command + ["status"], env=env, check=True, capture_output=True, text=True)
                self.assertEqual(status.stdout, "")
        script = self.temp / "home/.gemini/antigravity-cli/hooks/sandbox-first.py"
        self.assertEqual(script.stat().st_mode & 0o111, 0o111)

    def test_chezmoi_keeps_matching_or_invalid_files_unchanged(self) -> None:
        matching = json.dumps({"block-critical-rm": RM_MANAGED, "sandbox-first": MANAGED}, indent=7)
        result, target, _, _ = self.apply(matching)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(target.read_text(), matching)
        for broken in ("{invalid", "[]", "null"):
            with self.subTest(broken=broken):
                result, target, _, _ = self.apply(broken)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(target.read_text(), broken)


if __name__ == "__main__":
    unittest.main()
