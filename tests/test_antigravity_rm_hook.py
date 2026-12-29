#!/usr/bin/env python3
"""Verify the Antigravity CLI hook that blocks recursive rm of critical targets, and its hooks.json entry."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
TEMP_HELPER = ROOT / "tests/lib/temp.sh"
SCRIPT_REL = "dot_gemini/antigravity-cli/hooks/executable_block-critical-rm.py"
SANDBOX_SCRIPT_REL = "dot_gemini/antigravity-cli/hooks/executable_sandbox-first.py"
HOOKS_REL = "dot_gemini/config/modify_hooks.json"
SANDBOX_MANAGED = {"PreToolUse": [{"matcher": "run_command", "hooks": [
    {"type": "command", "command": "python3 -I ~/.gemini/antigravity-cli/hooks/sandbox-first.py", "timeout": 10}]}]}
RM_MANAGED = {"PreToolUse": [{"matcher": "run_command", "hooks": [
    {"type": "command", "command": "python3 -I ~/.gemini/antigravity-cli/hooks/block-critical-rm.py", "timeout": 10}]}]}


class AntigravityRmHookTest(unittest.TestCase):
    def setUp(self) -> None:
        made = subprocess.run(
            ["bash", "-c", '. "$1"; new_test_temp_dir task_dir; printf "%s" "$task_dir"', "test-temp",
             str(TEMP_HELPER)], capture_output=True, text=True, check=True)
        self.temp = Path(made.stdout)
        self.addCleanup(subprocess.run, ["bash", "-c", '. "$1"; remove_test_temp_dir "$2"', "test-temp",
                                         str(TEMP_HELPER), str(self.temp)], check=True)

    def run_raw(self, text: str, home: str = "/home/tester") -> dict:
        result = subprocess.run(
            [sys.executable, "-I", str(ROOT / SCRIPT_REL)], input=text, capture_output=True, text=True, timeout=10,
            check=True, env={**os.environ, "HOME": home})
        return json.loads(result.stdout)

    def run_hook(
        self,
        command: str,
        *,
        cwd: str = "/home/tester/.local/share/chezmoi",
        workspaces: list[str] | None = None,
        bypass: object = False,
        home: str = "/home/tester",
    ) -> dict:
        args: dict[str, object] = {"CommandLine": command}
        if bypass is not None:
            args["BypassSandbox"] = bypass
        payload: dict[str, object] = {
            "toolCall": {"name": "run_command", "args": args},
            "cwd": cwd,
        }
        if workspaces is not None:
            payload["workspacePaths"] = workspaces
        return self.run_raw(json.dumps(payload), home=home)

    def test_critical_recursive_rm_targets_are_denied(self) -> None:
        home = "/home/tester"
        repo = f"{home}/.local/share/chezmoi"
        other = f"{home}/work/app"
        extra = f"{home}/work/shared"
        blocked = [
            "rm -rf *", "rm -rf ./*", "rm -rf .", "rm -rf ..", "rm -rf .*", "rm -rf /", "rm -rf /*",
            "rm -rf ~", "rm -rf ~/", "rm -rf ~/*", 'rm -rf "$HOME"', "rm -rf ${HOME}/*", "rm -r -f ~",
            "rm -fr ~", "rm --recursive ~", "rm ~ -rf", "rm -rf -- ~", "sudo rm -rf /etc/ssh",
            "/bin/rm -rf /home", "env rm -rf ~", "rm -rf ~/Documents", "rm -rf ~/.ssh/keys",
            "rm -rf ~/.gnupg/private-keys-v1.d", "rm -rf .git", "rm -rf .jj/repo", f"rm -rf {repo}",
            "rm -rf ~/.local/share", "cd /tmp/x && rm -rf *", "cd ~ && rm -rf Documents",
            "echo a\nrm -rf ~", "bash -c 'rm -rf ~'", "D=~; rm -rf $D", "rm -rf /tmp/x ~",
            "if true; then rm -rf ~; fi", "bash <<EOF\nrm -rf ~\nEOF", "echo $(rm -rf ~)",
            "rm -rf --no-preserve-root /tmp/x", "rm -rf /opt/homebrew", "rm -rf /var/lib/pacman",
            "rm -rf /var/log/journal", "rm -rf /var/db/receipts", "rm -rf /private/etc/ssh",
            "rm -rf /private/var/db/x",
        ]
        for command in blocked:
            with self.subTest(command=command, cwd=repo):
                output = self.run_hook(command, cwd=repo, workspaces=[repo], home=home)
                self.assertEqual(output.get("decision"), "deny", output)
                self.assertIn("Blocked:", output.get("reason", ""))
                self.assertEqual(set(output), {"decision", "reason"})

        multi_blocked = (
            "rm -rf *", "rm -rf ~", "rm -rf .git", f"rm -rf {other}", f"rm -rf {extra}",
            f"rm -rf {extra}/.git", f"rm -rf {extra}/.jj/repo", "rm -rf ~/work", f"rm -rf {repo}",
            "rm -rf ~/.local/share/chezmoi/.jj", "rm -rf ~/.local/share",
        )
        for command in multi_blocked:
            with self.subTest(command=command, cwd=other):
                output = self.run_hook(command, cwd=other, workspaces=[other, extra], home=home)
                self.assertEqual(output.get("decision"), "deny", output)

    def test_blocks_with_or_without_bypass_sandbox(self) -> None:
        for bypass in (True, False, None):
            with self.subTest(bypass=bypass):
                output = self.run_hook("rm -rf ~", bypass=bypass)
                self.assertEqual(output.get("decision"), "deny", output)

    def test_safe_commands_return_empty_object(self) -> None:
        home = "/home/tester"
        repo = f"{home}/.local/share/chezmoi"
        other = f"{home}/work/app"
        extra = f"{home}/work/shared"
        allowed = [
            "rm -rf /tmp/agy-1000/x", 'rm -rf "$TMPDIR/x"', "rm -rf build", "rm -rf /tmp/x/*",
            "S=/tmp/s; cd $S; rm -rf jjt; mkdir jjt; export HOME=$S/home; mkdir -p $HOME",
            "cd /tmp/x && rm -rf remote/.git", "rm -f *.log", "rm ~/single.txt", "rm -rf ~/.cache/tool",
            "git rm -rf .", "echo 'rm -rf ~'", "git commit -m 'block rm -rf ~'", "ls ~",
            "rm -rf node_modules dist", "cat > n.md <<'EOF'\nDon't run this:\nrm -rf ~\nEOF",
            "rm -rf /var/folders/ab/c1d2/T/tmp.x", "rm -rf /var/tmp/build-1", "rm -rf /private/var/folders/ab/T/x",
        ]
        for command in allowed:
            with self.subTest(command=command, cwd=repo):
                self.assertEqual(self.run_hook(command, cwd=repo, workspaces=[repo], home=home), {})

        for command in ("rm -rf node_modules", f"rm -rf {other}/dist", f"rm -rf {extra}/build"):
            with self.subTest(command=command, cwd=other):
                self.assertEqual(self.run_hook(command, cwd=other, workspaces=[other, extra], home=home), {})

    def test_bad_input_returns_empty_object_with_exit_zero(self) -> None:
        for text in (
            "", "{", "[]", "{}", '{"toolCall": null}', '{"toolCall": {"args": null}}',
            '{"toolCall": {"args": {"CommandLine": 123}}}',
        ):
            with self.subTest(text=text):
                self.assertEqual(self.run_raw(text), {})

    def apply(self, live: str | None) -> tuple[subprocess.CompletedProcess[str], Path, list[str], dict[str, str]]:
        source, home, config = self.temp / "source", self.temp / "home", self.temp / "config.toml"
        for name in (SCRIPT_REL, SANDBOX_SCRIPT_REL, HOOKS_REL):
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

    def test_chezmoi_installs_hook_and_keeps_it_enabled(self) -> None:
        user = {"PostToolUse": [{"matcher": "*", "hooks": [{"command": "./lint.sh"}]}]}
        both = {"block-critical-rm": RM_MANAGED, "sandbox-first": SANDBOX_MANAGED}
        for live, expected in (
            (None, both),
            ("", both),
            (json.dumps({"lint": user}), {"lint": user, **both}),
            (json.dumps({
                "sandbox-first": {"enabled": False, "PreToolUse": []},
                "block-critical-rm": {"enabled": False, "PreToolUse": []},
            }), {
                "sandbox-first": {**SANDBOX_MANAGED, "enabled": False},
                "block-critical-rm": RM_MANAGED,
            }),
        ):
            with self.subTest(live=live):
                result, target, command, env = self.apply(live)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(target.read_text()), expected)
                status = subprocess.run(command + ["status"], env=env, check=True, capture_output=True, text=True)
                self.assertEqual(status.stdout, "")
        script = self.temp / "home/.gemini/antigravity-cli/hooks/block-critical-rm.py"
        self.assertEqual(script.stat().st_mode & 0o111, 0o111)


if __name__ == "__main__":
    unittest.main()
