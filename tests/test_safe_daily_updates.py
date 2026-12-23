#!/usr/bin/env python3
"""Offline checks for the daily mise update workflow."""

from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]


class DailyUpdates(unittest.TestCase):
    def test_workflow_reports_daily_unless_publication_is_opted_in(self):
        workflow = (ROOT / ".github/workflows/safe-daily-updates.yml").read_text()
        self.assertRegex(workflow, r"(?m)^on:\n  schedule:\n    - cron: '23 8 \* \* \*'\n  workflow_dispatch:$")
        self.assertEqual(workflow.count("cron:"), 1)
        self.assertIn("default: false", workflow)
        self.assertIn("(inputs.publish || vars.DOTFILES_MAINTENANCE_PUBLISH == 'true')", workflow)
        self.assertNotRegex(workflow, r"(?m)^\s+contents:\s+write$")
        self.assertNotRegex(workflow, r"(?m)^\s+pull-requests:\s+write$")
        self.assertNotIn("sudo", workflow)
        self.assertIn("if: github.ref == format('refs/heads/{0}', github.event.repository.default_branch)", workflow)
        self.assertIn("ref: ${{ github.sha }}", workflow)
        self.assertIn("environment: dotfiles-maintenance", workflow)
        self.assertNotIn("jdx/mise-action", workflow)
        self.assertEqual(workflow.count("python3 scripts/install-ci-binary.py mise"), 2)
        self.assertEqual(workflow.count("python3 scripts/check-mise-pins.py --base \"$GITHUB_SHA\" --routine"), 2)

    def test_mise_config_keeps_the_seven_day_gate(self):
        config = (ROOT / "private_dot_config/mise/conf.d/dotfiles.toml").read_text()
        self.assertIn('minimum_release_age = "7d"', config)
        self.assertIn("lockfile_auto_prune = false", config)


if __name__ == "__main__":
    program = unittest.main(exit=False)
    if not program.result.wasSuccessful():
        sys.exit(1)
    sys.exit(77 if program.result.skipped else 0)
