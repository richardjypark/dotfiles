#!/usr/bin/env python3
"""Run one test suite with a time limit: suite-limit.py SECONDS GRACE COMMAND...

At the limit, the process group of the suite gets SIGINT, so a Python suite prints the place where
it waited and removes its temporary files. What still runs after GRACE seconds is killed. The exit
status is 124 after the limit, and otherwise the status of the suite. The signal handlers are set
before the suite starts, because a suite would inherit an ignored SIGINT from a background shell.
"""

import os
import signal
import subprocess
import sys


def signal_group(process, number):
    try:
        os.killpg(process.pid, number)
    except (ProcessLookupError, PermissionError):
        pass


def stop(process, grace):
    signal_group(process, signal.SIGINT)
    try:
        process.wait(timeout=grace)
    except subprocess.TimeoutExpired:
        pass
    signal_group(process, signal.SIGKILL)
    process.wait()


def main():
    limit, grace, command = float(sys.argv[1]), float(sys.argv[2]), sys.argv[3:]
    process = None

    def interrupted(number, _frame):
        if process:
            stop(process, grace)
        sys.exit(128 + number)

    signal.signal(signal.SIGINT, interrupted)
    signal.signal(signal.SIGTERM, interrupted)
    process = subprocess.Popen(command, start_new_session=True)
    try:
        status = process.wait(timeout=limit)
    except subprocess.TimeoutExpired:
        stop(process, grace)
        print(f"[TIMEOUT] the suite did not finish in {limit:g} seconds", flush=True)
        return 124
    return status if status >= 0 else 128 - status


if __name__ == "__main__":
    sys.exit(main())
