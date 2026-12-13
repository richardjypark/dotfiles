#!/usr/bin/env python3
"""Check mise pin changes with trusted code; read the candidate only as Git data."""

import argparse
from pathlib import Path
import re
import stat
import subprocess
import sys
import tomllib
import urllib.parse

CONFIG = "private_dot_config/mise/"
PATHS = (CONFIG + "conf.d/dotfiles.toml", CONFIG + "conf.d/workstation.toml", CONFIG + "mise.lock")
PLATFORMS = ("linux-x64", "linux-arm64", "macos-arm64", "macos-x64")
VERSION = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")
CHECKSUM = re.compile(r"sha256:[0-9a-f]{64}")
COMMIT = re.compile(r"[0-9a-f]{40}")
REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def git(source, *args):
    result = subprocess.run(["git", "-C", str(source), *args], capture_output=True, check=False)
    require(result.returncode == 0, "Git source check failed")
    return result.stdout


def reference(source, value):
    require(isinstance(value, str) and COMMIT.fullmatch(value), "an exact commit SHA is required")
    require(git(source, "rev-parse", "--verify", value + "^{commit}").decode().strip() == value, "commit mismatch")
    return value


def committed_file(source, ref, path):
    row = git(source, "ls-tree", "-z", ref, "--", path).decode().rstrip("\0")
    if not row:
        return None
    require(row.startswith("100644 blob ") and row.endswith("\t" + path), "mise pin files must be regular non-executable files")
    return git(source, "show", f"{ref}:{path}")


def working_file(source, path):
    target = Path(source) / path
    if not target.exists() and not target.is_symlink():
        return None
    mode = target.lstat().st_mode
    require(stat.S_ISREG(mode) and not mode & 0o111, "mise pin files must be regular non-executable files")
    return target.read_bytes()


def numbers(version):
    return tuple(int(part) for part in version.split("."))


def parse(files):
    require(all(files[path] is not None for path in PATHS), "the mise config and mise.lock must exist together")
    tools, settings = {}, []
    for path in PATHS[:2]:
        data = tomllib.loads(files[path].decode())
        require(set(data) <= {"settings", "tools"}, f"{path} has an unexpected table")
        settings.append(data.get("settings", {}))
        for name, version in data.get("tools", {}).items():
            require(isinstance(version, str) and VERSION.fullmatch(version), f"{name} needs an exact X.Y.Z version")
            require(name not in tools, f"{name} is configured twice")
            tools[name] = version
    lock = tomllib.loads(files[PATHS[2]].decode())
    require(set(lock) == {"lockfile_version", "tools"}, "mise.lock has an unexpected table")
    require(set(lock["tools"]) == set(tools), "mise.lock and the config name different tools")
    for name, rows in lock["tools"].items():
        require(isinstance(rows, list) and len(rows) == 1 and rows[0].get("version") == tools[name],
                f"{name}: mise.lock does not pin exactly the configured version")
        for platform in PLATFORMS:
            require("platforms." + platform in rows[0], f"{name}: mise.lock has no {platform} checksum")
        for key in platforms(rows[0]):
            row = rows[0][key]
            require(isinstance(row, dict) and CHECKSUM.fullmatch(str(row.get("checksum")))
                    and str(row.get("url")).startswith("https://"), f"{name}: mise.lock {key} needs a sha256 checksum and an https URL")
    return tools, settings, lock


def platforms(entry):
    return sorted(key for key in entry if key.startswith("platforms."))


def host(entry, key):
    return urllib.parse.urlsplit(entry[key]["url"]).hostname


def versioned(value, current, target):
    if isinstance(value, str):
        return value.replace(current, target)
    if isinstance(value, list):
        return [versioned(item, current, target) for item in value]
    return value


def asset_api(old, new):
    return (isinstance(old, str) and isinstance(new, str) and "/" in old and "/" in new
            and new.rsplit("/", 1)[0] == old.rsplit("/", 1)[0] and new.rsplit("/", 1)[1].isdigit())


def same_source(name, old_entry, new_entry, current, target):
    for key in sorted(set(old_entry) | set(new_entry)):
        if not key.startswith("platforms."):
            require(key in old_entry and key in new_entry and new_entry[key] == versioned(old_entry[key], current, target),
                    f"{name}: mise.lock {key} may change only the version")
            continue
        old_row, new_row = old_entry[key], new_entry[key]
        require(set(old_row) <= set(new_row) <= set(old_row) | {"provenance"}, f"{name}: mise.lock {key} changed its fields")
        for field in sorted(new_row):
            if field == "checksum" or (field == "provenance" and field not in old_row):
                continue
            if field == "url_api":
                require(asset_api(old_row[field], new_row[field]), f"{name}: mise.lock {key} url_api must stay in the same release repository")
                continue
            require(new_row[field] == versioned(old_row[field], current, target),
                    f"{name}: mise.lock {key} {field} may change only the version")


def routine_changes(before, after):
    old_tools, old_settings, old_lock = parse(before)
    new_tools, new_settings, new_lock = parse(after)
    require(new_tools.keys() == old_tools.keys() and new_settings == old_settings
            and new_lock["lockfile_version"] == old_lock["lockfile_version"], "a routine update changes only tool versions")
    changes = []
    for name, current in old_tools.items():
        old_entry, new_entry = old_lock["tools"][name][0], new_lock["tools"][name][0]
        target = new_tools[name]
        if target == current:
            require(new_entry == old_entry, f"{name}: mise.lock changed without a version change")
            continue
        require(numbers(target) > numbers(current) and numbers(target)[0] == numbers(current)[0],
                f"{name}: a routine update must move forward within the same major version")
        require(new_entry["backend"] == old_entry["backend"] and platforms(new_entry) == platforms(old_entry)
                and all(host(new_entry, key) == host(old_entry, key) for key in platforms(old_entry)),
                f"{name}: a routine update must keep the backend, the platforms, and the download hosts")
        same_source(name, old_entry, new_entry, current, target)
        changes.append({"name": name, "current": current, "target": target})
    for path in PATHS[:2]:
        expected = before[path].decode()
        for change in changes:
            pattern = re.compile(r'(?m)^("?' + re.escape(change["name"]) + r'"?\s*=\s*")' + re.escape(change["current"]) + '"')
            expected = pattern.sub(lambda match: match[1] + change["target"] + '"', expected)
        require(expected.encode() == after[path], f"{path} has a change outside the tool versions")
    return changes


def source_diff(source, base, head=None, routine=True):
    reference(source, base)
    if head:
        reference(source, head)
    paths = set(git(source, "diff", "--name-only", "-z", base, *([head] if head else [])).decode().rstrip("\0").split("\0")) - {""}
    if not head:
        require(not git(source, "ls-files", "--others", "--exclude-standard", "-z"), "untracked source files prevent publication")
    after = {path: committed_file(source, head, path) if head else working_file(source, path) for path in PATHS}
    if not routine:
        if any(value is not None for value in after.values()):
            parse(after)
        return None, after, []
    require(paths <= set(PATHS), "a routine update changed a path outside the mise pins")
    before = {path: committed_file(source, base, path) for path in PATHS}
    return before, after, routine_changes(before, after)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", default=".")
    parser.add_argument("--base", required=True)
    parser.add_argument("--head")
    parser.add_argument("--routine", action="store_true")
    args = parser.parse_args()
    try:
        _, _, changes = source_diff(args.source, args.base, args.head, args.routine)
        require(changes or not args.routine, "a routine pull request must change at least one tool version")
        for change in changes:
            print(f"{change['name']}: {change['current']} -> {change['target']}")
        print("Dependency policy passed.")
        return 0
    except (OSError, ValueError, KeyError, TypeError, tomllib.TOMLDecodeError) as error:
        print(f"Dependency policy failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
