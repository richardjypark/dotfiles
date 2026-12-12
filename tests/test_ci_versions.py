#!/usr/bin/env python3
"""Keep CI Go on the repository's pin and every job on one mise-action release."""

from pathlib import Path
import re
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]


def workflow_values(key):
    return sorted((path.name, value) for path in (ROOT / ".github/workflows").glob("*.yml")
                  for value in re.findall(rf"(?m)^\s+{key}:\s*'?([^'\s#]+)'?", path.read_text()))


class CiVersionTest(unittest.TestCase):
    def test_workflows_use_the_pinned_go_minor_line(self):
        pinned = tomllib.loads((ROOT / ".chezmoidata.toml").read_text())["pinned"]["go"]["version"]
        minor = re.fullmatch(r"go(\d+\.\d+)\.\d+", pinned).group(1)
        values = workflow_values("go-version")
        self.assertTrue(values)
        self.assertEqual({value for _, value in values}, {minor}, values)

    def test_workflows_share_one_mise_action_commit(self):
        uses = [line.strip() for path in (ROOT / ".github/workflows").glob("*.yml")
                for line in path.read_text().splitlines() if "jdx/mise-action@" in line]
        self.assertGreaterEqual(len(uses), 3)
        self.assertEqual(len(set(uses)), 1, uses)
        self.assertRegex(uses[0], r"jdx/mise-action@[0-9a-f]{40} # v\d")


if __name__ == "__main__":
    unittest.main()
