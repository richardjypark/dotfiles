#!/usr/bin/env python3
"""Offline checks for the daily mise update workflow and the retired Pi timer."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

from lib.temp import temporary_directory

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

    def test_timer_guard_repeats(self):
        script = ROOT / ".chezmoiscripts/run_after_38-setup-pi-maintenance-agent.sh.tmpl"
        with temporary_directory() as directory:
            home = Path(directory)
            helper = home / ".local/lib/chezmoi-helpers.sh"
            helper.parent.mkdir(parents=True)
            helper.write_text('eecho() { echo "$*" >&2; }\n')
            (home / ".config/dotfiles").mkdir(parents=True)
            (home / ".config/dotfiles/pi-maintenance-agent.enabled").touch()
            stub = home / "systemctl"
            log = home / "calls"
            stub.write_text(f'#!{sys.executable}\n' + '''
import os, sys
from pathlib import Path
args = sys.argv[1:]
with open(os.environ["CALL_LOG"], "a") as stream:
    stream.write(" ".join(args) + "\\n")
if "show" in args:
    print(os.environ.get("TEST_LOAD_STATE", "loaded"))
elif "disable" in args and os.environ.get("TEST_DISABLE_FAIL"):
    sys.exit(1)
elif "stop" in args and os.environ.get("TEST_STOP_FAIL"):
    sys.exit(1)
elif "is-active" in args:
    print(os.environ.get("TEST_ACTIVE_STATE", "inactive"))
    sys.exit(3)
elif "is-enabled" in args:
    print("disabled")
    sys.exit(1)
''')
            stub.chmod(0o755)
            env = {**os.environ, "HOME": str(home), "PATH": f"{home}:{os.environ['PATH']}", "CALL_LOG": str(log)}
            for _ in range(2):
                subprocess.run(["bash", str(script)], env=env, check=True)
            self.assertEqual(log.read_text().count("--user disable --now pi-maintenance-agent.timer"), 2)
            self.assertNotIn("--user enable ", log.read_text())
            for changes, success in (({"TEST_LOAD_STATE": "not-found"}, True),
                                     ({"TEST_DISABLE_FAIL": "1"}, False),
                                     ({"TEST_STOP_FAIL": "1"}, False),
                                     ({"TEST_ACTIVE_STATE": "active"}, False)):
                with self.subTest(changes=changes):
                    result = subprocess.run(["bash", str(script)], env={**env, **changes}, capture_output=True)
                    self.assertEqual(result.returncode == 0, success)
            calls = log.read_text()
            no_systemd = {**env, "PATH": str(home / "missing-bin")}
            subprocess.run([shutil.which("bash"), str(script)], env=no_systemd, check=True)
            self.assertEqual(log.read_text(), calls)


if __name__ == "__main__":
    program = unittest.main(exit=False)
    if not program.result.wasSuccessful():
        sys.exit(1)
    sys.exit(77 if program.result.skipped else 0)
