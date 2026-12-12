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


if __name__ == "__main__":
    unittest.main()
