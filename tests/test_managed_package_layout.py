#!/usr/bin/env python3
"""Regression checks for managed embedded-package source layout."""

from __future__ import annotations

import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]


class ManagedPackageLayoutTest(unittest.TestCase):
    def test_generated_dependencies_remain_unmanaged(self) -> None:
        def lines(name: str) -> set[str]:
            return {line.strip() for line in (REPO_ROOT / name).read_text(encoding="utf-8").splitlines()}

        chezmoi_ignore, git_ignore = lines(".chezmoiignore"), lines(".gitignore")
        for package in ("openrouter-agent", "pi-maintenance-agent", "pi-cli"):
            self.assertIn(f".local/share/{package}", chezmoi_ignore)
            self.assertIn(f"/dot_local/share/{package}/", git_ignore)

    def test_local_editor_os_and_log_artifacts_are_ignored(self) -> None:
        def lines(name: str) -> set[str]:
            return {line.strip() for line in (REPO_ROOT / name).read_text(encoding="utf-8").splitlines()}

        chezmoi_ignore, git_ignore = lines(".chezmoiignore"), lines(".gitignore")
        for pattern in ("*.log", "*.swp", "*.swo", "*~", ".DS_Store"):
            self.assertIn(pattern, git_ignore)
            self.assertIn(pattern, chezmoi_ignore)
            self.assertIn(f"**/{pattern}", chezmoi_ignore)

    def test_retired_shell_scripts_and_caches_are_removed_on_apply(self) -> None:
        remove_lines = {
            line.strip()
            for line in (REPO_ROOT / ".chezmoiremove").read_text(encoding="utf-8").splitlines()
        }
        for path in (
            ".config/shell/jj.sh",
            ".config/shell/spaceship.sh",
            ".config/shell/path_cleanup.sh",
            ".config/shell/zzz_path_cleanup.sh",
            ".config/shell/tmux-ssh-wrapper.sh",
            ".cache/chezmoi-npm-publish-time",
        ):
            self.assertIn(path, remove_lines)


if __name__ == "__main__":
    unittest.main()
