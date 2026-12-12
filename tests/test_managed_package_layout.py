#!/usr/bin/env python3
"""Regression checks for managed embedded-package source layout."""

from __future__ import annotations

import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]


class ManagedPackageLayoutTest(unittest.TestCase):
    def test_generated_dependencies_remain_unmanaged(self) -> None:
        ignore_lines = {
            line.strip()
            for line in (REPO_ROOT / ".chezmoiignore")
            .read_text(encoding="utf-8")
            .splitlines()
        }
        self.assertIn(".local/share/pi-cli/node_modules", ignore_lines)
        self.assertIn(".local/share/openrouter-agent", ignore_lines)
        self.assertIn(".local/share/pi-maintenance-agent", ignore_lines)


if __name__ == "__main__":
    unittest.main()
