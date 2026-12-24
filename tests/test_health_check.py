#!/usr/bin/env python3
"""Behavior tests for dot_local/bin/executable_chezmoi-health-check."""

from __future__ import annotations

import datetime
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
from temp import temporary_directory  # noqa: E402


ROOT = Path(__file__).resolve().parents[1]
HEALTH_CHECK = ROOT / "dot_local/bin/executable_chezmoi-health-check"


class HealthCheckTest(unittest.TestCase):
    TOOLS = ("zsh", "git", "curl", "chezmoi", "mise")

    def setUp(self) -> None:
        context = temporary_directory()
        temp = Path(context.__enter__()).resolve()
        self.addCleanup(context.__exit__, None, None, None)
        self.home, self.tools = temp / "home", temp / "tools"
        for name in ("zsh-syntax-highlighting", "zsh-autosuggestions"):
            (self.home / ".oh-my-zsh/custom/plugins" / name).mkdir(parents=True)
        (self.home / ".local").mkdir()
        (self.home / ".local/lib").symlink_to(ROOT / "dot_local/private_lib")
        self.tools.mkdir()
        for name in self.TOOLS:
            self.tool(name, "exit 0")
        self.tool("chezmoi", 'case "$*" in *unmanaged*) printf "%s\\n" "$UNMANAGED" ;; esac')

    def tool(self, name: str, body: str) -> None:
        path = self.tools / name
        path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        path.chmod(0o755)

    def health(self, unmanaged: str = "", first: Path = Path("/nonexistent")) -> subprocess.CompletedProcess:
        env = {"HOME": str(self.home), "PATH": f"{first}:{self.tools}:/usr/bin:/bin", "CHEZMOI_ROLE": "workstation",
               "CHEZMOI_SOURCE_DIR": str(ROOT), "UNMANAGED": unmanaged}
        return subprocess.run(["bash", str(HEALTH_CHECK)], env=env, capture_output=True, text=True,
                              stdin=subprocess.DEVNULL)

    def test_only_new_agent_skills_are_a_warning(self) -> None:
        skills = self.home / ".agents/skills"
        skills.mkdir(parents=True)
        (skills / "omarchy").symlink_to("/usr/share/omarchy/default/agents/skills/omarchy")
        (skills / "omarchy-fake").symlink_to("/tmp/omarchy-fake")
        known = self.home / ".config/dotfiles/known-agent-skills.txt"
        known.parent.mkdir(parents=True, mode=0o700)
        known.write_text("blue-heron\n", encoding="utf-8")
        for names, expected in (
            ((), "[PASS] No new agent skills"),
            ((".system", "synced", "rex", "omarchy", "blue-heron"), "[PASS] No new agent skills"),
            (("rex", "blue", "omarchy-fake", "jj/rex"), "[WARN] New agent skills to review: blue omarchy-fake jj/rex\n"),
        ):
            with self.subTest(names=names):
                self.assertIn(expected, self.health("\n".join(f".agents/skills/{name}" for name in names)).stdout)
        self.tool("chezmoi", "exit 1")
        self.assertIn("[WARN] Cannot list the agent skills", self.health().stdout)

    def test_changed_files_warn_and_missing_parts_fail(self) -> None:
        self.assertIn("[PASS] Managed files match the source", self.health().stdout)
        self.tool("chezmoi", 'case "$*" in *status*) echo " M .zshrc" ;; esac')
        self.assertIn("[WARN] Managed files differ from the source; run chezmoi diff\n M .zshrc\n", self.health().stdout)
        self.tool("chezmoi", "exit 1")
        self.assertIn("[WARN] chezmoi status failed", self.health().stdout)
        shutil.rmtree(self.home / ".oh-my-zsh")
        result = self.health()
        self.assertEqual(result.returncode, 1)
        self.assertIn(".oh-my-zsh is missing", result.stdout)

    def test_private_name_checks_have_a_health_result(self) -> None:
        names = self.home / ".config/dotfiles/private-names.txt"
        scan = self.home / ".local/state/chezmoi-maintenance/github-text-scan.json"
        self.assertIn("[WARN] Private name list is missing", self.health().stdout)
        for path in (names, scan):
            path.parent.mkdir(parents=True, mode=0o700)
        names.touch(mode=0o600)
        started = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        for findings, expected in ((None, "[WARN] The weekly check of GitHub text"), (0, "[PASS] GitHub text was checked"),
                                   (2, "[WARN] The last check of GitHub text for private names has 2 finding(s)")):
            with self.subTest(findings=findings):
                if findings is not None:
                    scan.write_text(json.dumps({"startedAt": started, "findings": findings}), encoding="utf-8")
                self.assertIn(expected, self.health().stdout)

    def test_each_shell_must_start_the_gh_that_checks_text(self) -> None:
        checked = self.home / ".local/bin/gh"
        checked.parent.mkdir()
        for first, login, expected in (("gh", "gh", "[WARN]"), ("gh", checked, "[WARN]"),
                                       (checked, "gh", "[WARN]"), (checked, checked, "[PASS]")):
            with self.subTest(first=str(first), login=str(login)):
                self.tool("gh", "exit 0")
                self.tool("zsh", f'[ "$1" != -lc ] || echo "{login if login != "gh" else self.tools / "gh"}"')
                if first == checked:
                    shutil.copy(self.tools / "gh", checked)
                output = self.health(first=checked.parent).stdout
                message = "gh checks text for this repo" if expected == "[PASS]" else "Some shells start a gh"
                self.assertIn(f"{expected} {message}", output)

    def test_a_clone_that_permits_a_raw_push_is_a_warning(self) -> None:
        origin, blocked = "git@github.com:richardjypark/dotfiles.git", "file:///use-dotfiles-push"
        for url, hooks, address, expected in (
            (origin, ".githooks", blocked, "[PASS] Only dotfiles-push can push"),
            (origin, "", blocked, "[WARN] A raw push"),
            (origin, ".githooks", "", "[WARN] A raw push"),
            ("git@github.com:other/dotfiles.git", "", "", None),
        ):
            with self.subTest(url=url, hooks=hooks, address=address):
                self.tool("git", f"""for name; do :; done
case "$name" in
  remote.origin.url) echo "{url}" ;;
  core.hooksPath) echo "{hooks}" ;;
  remote.origin.pushurl) echo "{address}" ;;
esac""")
                lines = [line for line in self.health().stdout.splitlines() if "raw push" in line or "can push" in line]
                self.assertEqual([line.startswith(expected or "-") for line in lines], [True] * bool(expected), lines)


if __name__ == "__main__":
    unittest.main()
