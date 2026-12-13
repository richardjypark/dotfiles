#!/usr/bin/env python3
"""Scan issue, pull request and comment text and recent Actions logs with the repository gitleaks rules.

Git history is scanned elsewhere. This covers text that lives only on GitHub. Output names
rules and GitHub locations only, never the scanned text.
"""

import argparse
import datetime
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
MISSING = (b"(HTTP 404)", b"(HTTP 410)")
MAX_LOG_BYTES = 64 * 1024 * 1024


def gh(*args):
    result = subprocess.run(["gh", "api", "--hostname", "github.com", *args], capture_output=True, check=False)
    if result.returncode:
        if any(marker in result.stderr for marker in MISSING):
            return None
        raise SystemExit(f"gh api {args[-1].split('?')[0]} failed with status {result.returncode}")
    return result.stdout


def api_pages(path):
    data = gh("--paginate", "--slurp", path)
    items = []
    for page in json.loads(data) if data else []:
        items.extend(page.get("workflow_runs", []) if isinstance(page, dict) else page)
    return items


def api_bytes(path):
    return gh(path)


def collect_text(pages, repository, out):
    index = {}

    def write(kind, key, url, *parts):
        path = out / kind / f"{key}.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(part or "" for part in parts))
        index[path.relative_to(out).as_posix()] = url

    for issue in pages(f"repos/{repository}/issues?state=all&per_page=100"):
        write("issues", int(issue["number"]), issue["html_url"], issue.get("title"), issue.get("body"))
    for kind, path in (("issue-comments", "issues/comments"), ("review-comments", "pulls/comments"),
                       ("commit-comments", "comments")):
        for comment in pages(f"repos/{repository}/{path}?per_page=100"):
            write(kind, int(comment["id"]), comment["html_url"], comment.get("body"))
    return index


def collect_logs(pages, fetch, repository, out, since, current_run):
    index, runs = {}, 0
    for run in pages(f"repos/{repository}/actions/runs?per_page=100&created=%3E%3D{since.isoformat()}"):
        if str(run["id"]) == str(current_run) or run.get("status") != "completed":
            continue
        data = fetch(f"repos/{repository}/actions/runs/{int(run['id'])}/logs")
        if not data:
            continue
        runs += 1
        target = out / "logs" / str(int(run["id"]))
        target.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for number, member in enumerate(archive.infolist()):
                if member.is_dir() or member.file_size > MAX_LOG_BYTES:
                    continue
                name = re.sub(r"[^A-Za-z0-9_.-]", "_", member.filename)[-100:]
                path = target / f"{number}-{name}"
                path.write_bytes(archive.read(member))
                index[path.relative_to(out).as_posix()] = run["html_url"]
    return index, runs


def scan(gitleaks, config, out):
    result = subprocess.run(
        [gitleaks, "dir", ".", "--config", str(config), "--redact=100", "--no-banner", "--log-level", "error",
         "--report-format", "json", "--report-path", "-", "--exit-code", "0"],
        cwd=out, capture_output=True, check=False)
    if result.returncode:
        raise SystemExit(f"gitleaks failed with status {result.returncode}")
    return json.loads(result.stdout.decode().strip() or "[]")


def report(findings, index):
    lines = set()
    for finding in findings:
        location = index.get(Path(finding["File"]).as_posix().removeprefix("./"), "an unknown file")
        lines.add(f"{finding['RuleID']}: {location} (line {int(finding['StartLine'])})")
    return sorted(lines)


def run(repository, days, gitleaks, config, out, pages=api_pages, fetch=api_bytes, today=None, current_run=""):
    if not REPOSITORY.fullmatch(repository or ""):
        raise SystemExit("set --repository OWNER/NAME")
    if out.exists() and any(out.iterdir()):
        raise SystemExit("the work directory must be new or empty")
    out.mkdir(parents=True, exist_ok=True)
    since = (today or datetime.date.today()) - datetime.timedelta(days=days)
    index = collect_text(pages, repository, out)
    logs, runs = collect_logs(pages, fetch, repository, out, since, current_run)
    texts = len(index)
    index.update(logs)
    lines = report(scan(gitleaks, config, out), index)
    print(f"Scanned {texts} issue, pull request and comment texts and {len(logs)} log files from {runs} runs since {since}.")
    for line in lines:
        print(f"FINDING {line}")
    print(f"Findings: {len(lines)}.")
    return 1 if lines else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repository", default=os.environ.get("GITHUB_REPOSITORY"))
    parser.add_argument("--days", type=int, default=8)
    parser.add_argument("--gitleaks", default=shutil.which("gitleaks") or "gitleaks")
    parser.add_argument("--config", type=Path, default=ROOT / ".gitleaks.toml")
    parser.add_argument("--work", type=Path, required=True)
    args = parser.parse_args()
    if not shutil.which(args.gitleaks):
        print(f"gitleaks not found: {args.gitleaks}. Install it or pass --gitleaks PATH.", file=sys.stderr)
        return 2
    return run(args.repository, args.days, args.gitleaks, args.config, args.work,
               current_run=os.environ.get("GITHUB_RUN_ID", ""))


if __name__ == "__main__":
    sys.exit(main())
