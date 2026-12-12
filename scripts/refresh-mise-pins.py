#!/usr/bin/env python3
"""Move each managed mise tool to the newest release of its major version that is at least seven days old, then lock the changed tools."""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "private_dot_config/mise"
FILES = ("conf.d/dotfiles.toml", "conf.d/workstation.toml")
VERSION = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")


def numbers(version):
    return tuple(int(part) for part in version.split("."))


def mise(work, *args):
    env = {key: value for key, value in os.environ.items() if not key.startswith("MISE_")}
    env.update(MISE_CONFIG_DIR=str(work), MISE_LOCKFILE_AUTO_PRUNE="true")
    result = subprocess.run(["mise", *args], cwd=work, env=env, capture_output=True, text=True, check=False)
    if result.returncode:
        raise SystemExit(f"mise {' '.join(args)} failed:\n{result.stderr}")
    return result.stdout.strip()


def refresh(config):
    changes = []
    with tempfile.TemporaryDirectory() as temporary:
        work = Path(temporary)
        (work / "conf.d").mkdir()
        for name in (*FILES, "mise.lock"):
            shutil.copyfile(config / name, work / name)
        for name in FILES:
            path = work / name
            text = path.read_text()
            for tool, current in tomllib.loads(text)["tools"].items():
                if not VERSION.fullmatch(current):
                    raise SystemExit(f"{name}: {tool} needs an exact version")
                target = mise(work, "latest", f"{tool}@{current.split('.')[0]}")
                if not VERSION.fullmatch(target) or numbers(target) <= numbers(current):
                    continue
                pattern = re.compile(r'(?m)^("?' + re.escape(tool) + r'"?\s*=\s*")' + re.escape(current) + '"')
                text, count = pattern.subn(lambda match: match[1] + target + '"', text)
                if count != 1:
                    raise SystemExit(f"{name}: cannot find one {tool} line")
                changes.append({"name": tool, "current": current, "target": target})
            path.write_text(text)
        if not changes:
            return changes
        mise(work, "lock", "--global", *(change["name"] for change in changes))
        for name in (*FILES, "mise.lock"):
            shutil.copyfile(work / name, config / name)
    return changes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=CONFIG)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    changes = refresh(args.config)
    if args.report:
        args.report.write_text(json.dumps(changes, indent=2) + "\n")
    for change in changes:
        print(f"{change['name']}: {change['current']} -> {change['target']}")
    if not changes:
        print("Every managed tool is current.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
