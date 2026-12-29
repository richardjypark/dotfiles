#!/usr/bin/env python3
"""Scan text that lives only on GitHub: issues, pull requests, comments and recent Actions logs.

The weekly job on GitHub uses the repository gitleaks rules, and the general publication rules
for new text of the owner and the bots. With --private-names, a computer that has the private
name list checks each new text, branch name and commit. Output names rules and GitHub locations
only, never the scanned text.
"""

import argparse
import concurrent.futures
import datetime
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("check_public_files", ROOT / "scripts/check-public-files.py")
guard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guard)
REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
START = "2026-12-24T00:00:00Z"
TIME = "%Y-%m-%dT%H:%M:%SZ"
SCAN_DAYS, OLD_DAYS = 6, 8
MISSING = (b"(HTTP 404)", b"(HTTP 410)")
MAX_LOG_BYTES = 64 * 1024 * 1024
DOWNLOADS = 6
MAX_LISTED_RUNS = 1000
RETRY_SECONDS = (5, 20, 60)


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
    for seconds in RETRY_SECONDS:
        try:
            return gh(path)
        except SystemExit:
            time.sleep(seconds)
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


def runs_since(pages, repository, since, today):
    """List the runs of each day apart, because GitHub gives at most 1000 runs for one filter."""
    runs = {}
    for offset in range((today - since).days + 1):
        day = since + datetime.timedelta(days=offset)
        created = f"%3E%3D{day}" if day == today else str(day)
        listed = pages(f"repos/{repository}/actions/runs?per_page=100&created={created}")
        if len(listed) >= MAX_LISTED_RUNS:
            raise SystemExit(f"GitHub lists too many runs for {day}; the scan would not be complete")
        runs.update((run["id"], run) for run in listed)
    return list(runs.values())


def collect_logs(pages, fetch, repository, out, since, current_run, today):
    """Save the logs of each completed run. A run with the conclusion "skipped" ran no job, so it has no text."""
    def save(run):
        data = fetch(f"repos/{repository}/actions/runs/{int(run['id'])}/logs")
        if not data:
            return None
        files = {}
        target = out / "logs" / str(int(run["id"]))
        target.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for number, member in enumerate(archive.infolist()):
                if member.is_dir() or member.file_size > MAX_LOG_BYTES:
                    continue
                name = re.sub(r"[^A-Za-z0-9_.-]", "_", member.filename)[-100:]
                path = target / f"{number}-{name}"
                path.write_bytes(archive.read(member))
                files[path.relative_to(out).as_posix()] = run["html_url"]
        return files

    wanted = [run for run in runs_since(pages, repository, since, today)
              if str(run["id"]) != str(current_run) and run.get("status") == "completed" and run.get("conclusion") != "skipped"]
    pool = concurrent.futures.ThreadPoolExecutor(DOWNLOADS)
    try:
        saved = [files for files in pool.map(save, wanted) if files is not None]
    finally:
        pool.shutdown(cancel_futures=True)
    return {name: url for files in saved for name, url in files.items()}, len(saved)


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


def changes(pages, repository, since, own_only=False):
    """Return [place, text] for each new text and branch name, and the Git reference of each new head.

    Text from before START stays as it is, so an old pull request with a new comment gives only the comment.
    """
    base, texts, heads = f"repos/{repository}", [], {}

    def is_new(item):
        created, user = item.get("created_at") or item.get("submitted_at") or "", item.get("user") or {}
        own = user.get("login") == guard.OWNER or user.get("type") == "Bot"
        return created >= START and (item.get("updated_at") or created) >= since and (own or not own_only)

    def add(place, text):
        texts.append([place, text or ""])

    for branch in pages(f"{base}/branches?per_page=100"):
        add("branch name on GitHub", branch["name"])
        heads[branch["commit"]["sha"]] = f"refs/heads/{branch['name']}"
    for issue in filter(is_new, pages(f"{base}/issues?state=all&per_page=100&since={since}")):
        add(f"title of {issue['html_url']}", issue.get("title"))
        add(f"text of {issue['html_url']}", issue.get("body"))
    for path in (f"issues/comments?since={since}&", f"pulls/comments?since={since}&", "comments?"):
        for comment in filter(is_new, pages(f"{base}/{path}per_page=100")):
            add(comment["html_url"], comment.get("body"))
    for pull in pages(f"{base}/pulls?state=all&sort=updated&direction=desc&per_page=100"):
        if (pull.get("updated_at") or "") >= since:
            for review in filter(is_new, pages(f"{base}/pulls/{int(pull['number'])}/reviews?per_page=100")):
                add(review["html_url"], review.get("body"))
            if is_new(pull):
                add(f"branch name of {pull['html_url']}", pull["head"]["ref"])
                heads[pull["head"]["sha"]] = f"refs/pull/{int(pull['number'])}/head"
    return texts, heads


def missing(root, commits):
    data = "".join(f"{commit}\n" for commit in commits).encode()
    rows = guard.git(root, "cat-file", "--batch-check", data=data).decode().splitlines() if data else []
    return {row.split()[0] for row in rows if row.endswith(" missing")}


def check_new_commits(rules, root, heads, checked):
    """Check the commits of these heads that the last scan did not check. Fetch what this clone does not have."""
    absent = missing(root, heads)
    if absent:
        guard.git(root, "fetch", "--quiet", "--no-tags", "--refmap=", "--no-write-fetch-head", "--no-auto-maintenance",
                  "origin", *sorted(heads[commit] for commit in absent))
        if missing(root, heads):
            raise guard.CheckError("a new commit on GitHub changed during the scan; run it again")
    known = sorted(set(checked) - missing(root, checked))
    return guard.check_commits(rules, root, [*sorted(heads), *(["--not", *known] if known else [f"--since={START}"])])


def state_file():
    state = Path(os.environ.get("XDG_STATE_HOME") or "~/.local/state").expanduser()
    return state / "chezmoi-maintenance/github-text-scan.json"


def last_scan(path, now):
    """Return the saved result and its age in days, or an empty result when no complete scan exists."""
    try:
        last = json.loads(path.read_text(encoding="utf-8"))
        return last, (now - datetime.datetime.strptime(last["startedAt"], TIME)).days
    except (OSError, ValueError, KeyError, TypeError):
        return {}, None


def scan_private_names(rules, root, path, now, pages=api_pages):
    last, _ = last_scan(path, now)
    since = START
    if last:
        started = datetime.datetime.strptime(last["startedAt"], TIME) - datetime.timedelta(hours=1)
        since = max(START, started.strftime(TIME))
    texts, heads = changes(pages, f"{guard.OWNER}/{guard.REPOSITORY}", since)
    found, commits = check_new_commits(rules, root, heads, last.get("heads", []))
    lines = sorted(set(guard.check_texts(rules, texts) + found))
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(f"{path.name}.{os.getpid()}")
    temporary.write_text(json.dumps({"startedAt": now.strftime(TIME), "heads": sorted(heads), "findings": len(lines)}) + "\n")
    temporary.replace(path)
    print(f"Checked {len(texts)} texts and names and {commits} commits on GitHub since {since}.")
    for line in lines:
        print(f"FINDING {line}")
    return 1 if lines else 0


def status(path, now):
    last, days = last_scan(path, now)
    if not last:
        print("The weekly check of GitHub text for private names did not run on this computer yet; czm and czl start it")
    elif last["findings"]:
        print(f"The last check of GitHub text for private names has {last['findings']} finding(s); see dotfiles-docs/secrets-management.md")
    elif days > OLD_DAYS:
        print(f"The last check of GitHub text for private names is {days} days old; czm and czl start it")
    else:
        print(f"GitHub text was checked for private names {days} day(s) ago")
        return 0
    return 1


def run(repository, days, gitleaks, config, out, pages=api_pages, fetch=api_bytes, today=None, current_run=""):
    if not REPOSITORY.fullmatch(repository or ""):
        raise SystemExit("set --repository OWNER/NAME")
    if out.exists() and any(out.iterdir()):
        raise SystemExit("the work directory must be new or empty")
    out.mkdir(parents=True, exist_ok=True)
    today = today or datetime.datetime.now(datetime.timezone.utc).date()
    since = today - datetime.timedelta(days=days)
    index = collect_text(pages, repository, out)
    logs, runs = collect_logs(pages, fetch, repository, out, since, current_run, today)
    texts = len(index)
    index.update(logs)
    new, _ = changes(pages, repository, f"{since}T00:00:00Z", own_only=True)
    lines = report(scan(gitleaks, config, out), index) + sorted(set(guard.check_texts(guard.Rules(), new)))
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
    parser.add_argument("--work", type=Path, help="a new folder for the text that gitleaks reads")
    local = parser.add_mutually_exclusive_group()
    local.add_argument("--private-names", action="store_true", help="check new text, branch names and commits with the list of this computer")
    local.add_argument("--status", action="store_true", help="show the age and the result of the last --private-names scan")
    parser.add_argument("--weekly", action="store_true", help=f"with --private-names: do nothing when the last scan is less than {SCAN_DAYS} days old")
    args = parser.parse_args()
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    if args.status:
        return status(state_file(), now)
    if args.private_names:
        days = last_scan(state_file(), now)[1]
        if args.weekly and days is not None and days < SCAN_DAYS:
            return 0
        try:
            rules = guard.load_rules(needs_list=False)
            if not rules.names:
                raise guard.CheckError("this computer has no private name list, so GitHub text was not checked")
            return scan_private_names(rules, ROOT, state_file(), now)
        except guard.CheckError as error:
            print(f"ERROR: {error}", file=sys.stderr)
        except Exception as error:
            print(f"ERROR: the check of GitHub text did not complete ({type(error).__name__})", file=sys.stderr)
        return 2
    if not args.work:
        parser.error("--work is required without --private-names")
    if not shutil.which(args.gitleaks):
        print(f"gitleaks not found: {args.gitleaks}. Install it or pass --gitleaks PATH.", file=sys.stderr)
        return 2
    return run(args.repository, args.days, args.gitleaks, args.config, args.work,
               current_run=os.environ.get("GITHUB_RUN_ID", ""))


if __name__ == "__main__":
    sys.exit(main())
