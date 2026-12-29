#!/usr/bin/env python3
"""A suite that hangs is stopped with its partial log, and tests/all runs every publication guard class."""

import ast
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
LIMIT = ROOT / "tests/lib/suite-limit.py"
RUNNER = (ROOT / "tests/all").read_text()


def command(limit, grace, code):
    return [sys.executable, str(LIMIT), str(limit), str(grace), sys.executable, "-c", code]


def run(limit, grace, code):
    return subprocess.run(command(limit, grace, code), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)


def is_alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


class SuiteLimitTest(unittest.TestCase):
    def assert_gone(self, pid):
        for _ in range(100):
            if not is_alive(pid):
                return
            time.sleep(0.05)
        self.fail(f"process {pid} still runs")

    def test_the_status_and_output_of_a_suite_pass_through(self):
        for status in (0, 1, 77):
            result = run(30, 1, f"print('done'); raise SystemExit({status})")
            self.assertEqual((result.returncode, result.stdout), (status, "done\n"))

    def test_a_suite_that_hangs_shows_its_partial_log_and_where_it_waited(self):
        result = run(2, 10, "import time\nprint('partial', flush=True)\ntime.sleep(300)")
        self.assertEqual(result.returncode, 124, result.stdout)
        for text in ("partial\n", "KeyboardInterrupt", "[TIMEOUT] the suite did not finish in 2 seconds"):
            self.assertIn(text, result.stdout)

    def test_a_runner_in_the_background_still_interrupts_the_suite(self):
        code = "import signal, sys; print(signal.getsignal(signal.SIGINT) is signal.default_int_handler)"
        result = subprocess.run(command(30, 1, code), capture_output=True, text=True, timeout=60,
                                preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_IGN))
        self.assertEqual(result.stdout, "True\n", result.stderr)

    def test_a_suite_that_ignores_the_interrupt_is_killed_with_its_children(self):
        child = "import signal, time; signal.signal(signal.SIGINT, signal.SIG_IGN); time.sleep(300)"
        code = ("import signal, subprocess, sys, time\nsignal.signal(signal.SIGINT, signal.SIG_IGN)\n"
                f"print(subprocess.Popen([sys.executable, '-c', {child!r}]).pid, flush=True)\ntime.sleep(300)")
        result = run(2, 0.5, code)
        self.assertEqual(result.returncode, 124, result.stdout)
        self.assert_gone(int(result.stdout.split()[0]))

    def test_an_interrupt_of_the_runner_stops_the_suite(self):
        code = "import os, time; print(os.getpid(), flush=True); time.sleep(300)"
        with subprocess.Popen(command(300, 5, code), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) as process:
            pid = int(process.stdout.readline())
            process.send_signal(signal.SIGINT)
            self.assertEqual(process.wait(timeout=30), 130)
        self.assert_gone(pid)


class RunnerTest(unittest.TestCase):
    def test_every_suite_has_the_time_limit(self):
        self.assertIn('python3 "$REPO_ROOT/tests/lib/suite-limit.py" "$TESTS_SUITE_SECONDS" 10 "$@" >', RUNNER)

    def test_every_publication_guard_class_runs(self):
        tree = ast.parse((ROOT / "tests/test_publication_guards.py").read_text())
        classes = [node.name for node in tree.body if isinstance(node, ast.ClassDef)
                   and any(isinstance(item, ast.FunctionDef) and item.name.startswith("test") for item in node.body)]
        listed = re.search(r"(?m)^for group in ([\w ]+); do\n    run_suite \"publication guards: \$group\" "
                           r"python3 \"\$REPO_ROOT/tests/test_publication_guards\.py\" \"\$group\"\ndone$", RUNNER)
        self.assertIsNotNone(listed)
        self.assertEqual(sorted(listed[1].split()), sorted(classes))


if __name__ == "__main__":
    unittest.main()
