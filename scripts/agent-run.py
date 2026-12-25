#!/usr/bin/env python3
"""Hold one multi-agent run to its contract: scope, evidence, verdicts and the attempt limit.

  agent-run.py new SLUG                 create .agent-runs/<date>-SLUG/spec.json to fill in
  agent-run.py status RUN               print each open problem and the next step; exit 1 if there is a problem
  agent-run.py run RUN -- COMMAND...    run one check and record its result for the current tree
  agent-run.py verify RUN               print the prompt for a new verifier, and count the attempt
  agent-run.py verdict RUN < JSON       record the verdict; the verifier runs this
  agent-run.py packet RUN               print the review packet when no problem is open
  agent-run.py ci                       check a pull request against the scope in its packet

A tree id names the exact content of all files that Git does not ignore. A result or a verdict
counts only for the tree it was made on, so an edit after the verdict makes the verdict stale.
The run id is the tree id and a hash of spec.json. The verifier gets it and must give it back, so a
verdict counts only for the files and the contract that it judged. Git objects for the tree go to a
temporary folder: chezmoi fails when files in .git disappear while it reads the source folder.
"""

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

RUNS = ".agent-runs"
BASE = "refs/remotes/origin/master"
MAX_ATTEMPTS = 3
MAX_CHANGED_LINES = 800
TAIL_LINES = 20
BRIEF = "private_dot_agents/private_skills/dotfiles-multi-agent/references/verifier.md"
NO_VERDICT = "no verdict on these files and this contract"
HEADING = "## Review packet"
MARKER = re.compile(r"<!-- agent-run-scope (\[[^\n]*\]) -->")
FENCE = re.compile(r"\A\s*```(?:json)?\n|\n```\s*\Z")
SCOPE_ENTRY = re.compile(r"[A-Za-z0-9._+@/-]+")
CHECK_FORMS = (
    r"(\./)?tests/\S+",
    r"(python3|bash) (\./)?tests/\S+",
    r"(bash|zsh) -n [\w.]\S*",
    r"python3 scripts/comment-ratchet\.py --check",
    r"chezmoi diff",
    r"shellcheck [\w.]\S*",
    r"actionlint",
)


class RunError(ValueError):
    """A reason to stop, with the step that corrects it."""


def git(*args, env=None):
    result = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", *args],
                            capture_output=True, text=True, errors="replace", env=env)
    if result.returncode:
        raise RunError(f"git {args[0]} failed: {result.stderr.strip()}")
    return result.stdout.rstrip("\n")


def object_store(directory):
    objects = Path(directory) / "objects"
    objects.mkdir()
    return {**os.environ, "GIT_INDEX_FILE": str(Path(directory) / "index"), "GIT_OBJECT_DIRECTORY": str(objects),
            "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(Path(git("rev-parse", "--git-path", "objects")).resolve())}


def changed_files(*revisions, env=None):
    names = git("diff", "--name-only", "--no-renames", "-z", *revisions, env=env)
    return sorted(name for name in names.split("\0") if name)


def changed_lines(*revisions, env=None):
    rows = [row.split("\t") for row in git("diff", "--numstat", "--no-renames", *revisions, env=env).splitlines()]
    return sum(int(count) for row in rows for count in row[:2] if count.isdigit())


def scope_problems(scope):
    if not isinstance(scope, list) or not scope:
        return ["scope must be a list with at least one file or folder"]
    return [f"scope entry {entry!r} must be a repo-relative file, or a folder that ends with /"
            for entry in scope
            if not isinstance(entry, str) or not SCOPE_ENTRY.fullmatch(entry) or entry.startswith("/")
            or {"", ".", ".."} & set(entry.removesuffix("/").split("/"))]


def outside_scope(files, scope):
    return [name for name in files
            if not any(name.startswith(entry) if entry.endswith("/") else name == entry for entry in scope)]


def is_check(command):
    return ".." not in command and any(re.fullmatch(form, command) for form in CHECK_FORMS)


def spec_problems(spec):
    problems = []
    if not isinstance(spec, dict):
        return ["spec.json must be a JSON object"]
    if not str(spec.get("objective") or "").strip():
        problems.append("objective is empty")
    problems += scope_problems(spec.get("scope"))
    criteria = spec.get("criteria")
    if not isinstance(criteria, dict) or not criteria or not all(
            isinstance(text, str) and text.strip() for text in criteria.values()):
        problems.append('criteria must map an id to a text that can be tested, such as {"AC1": "..."}')
    checks = spec.get("checks")
    if not isinstance(checks, list) or not checks:
        problems.append("checks must be a list with at least one command")
    else:
        problems += [f"check {command!r} is not an approved check form" for command in checks
                     if not isinstance(command, str) or not is_check(command)]
    if type(spec.get("max_changed_lines")) is not int:
        problems.append("max_changed_lines must be a number")
    return problems


def read_json(path, fallback=None):
    if not path.exists() and fallback is not None:
        return fallback
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise RunError(f"cannot read {path}: {error}") from error


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


class Run:
    def __init__(self, root, name, directory):
        self.root = root
        self.env = object_store(directory)
        self.folder = root / RUNS / Path(name).name
        self.spec = read_json(self.folder / "spec.json")
        problems = spec_problems(self.spec)
        if problems:
            raise RunError("correct spec.json first:\n- " + "\n- ".join(problems))
        self.evidence = read_json(self.folder / "evidence.json", [])
        self.attempts = read_json(self.folder / "attempts.json", [])
        self.tree = self.current_tree()
        self.id = f"{self.tree}-{hashlib.sha256(json.dumps(self.spec, sort_keys=True).encode()).hexdigest()[:12]}"
        self.base = git("merge-base", BASE, "HEAD")

    def current_tree(self):
        git("add", "--all", env=self.env)
        return git("write-tree", env=self.env)

    def save_diff(self):
        path = self.folder / f"{self.tree[:12]}.diff"
        path.write_text(git("diff", self.base, self.tree, env=self.env) + "\n", encoding="utf-8")
        return path.relative_to(self.root)

    def attempt(self):
        return next((attempt for attempt in self.attempts if attempt["id"] == self.id), None)

    def save_attempts(self):
        write_json(self.folder / "attempts.json", self.attempts)

    def result_of(self, command):
        return next((entry for entry in reversed(self.evidence)
                     if entry["command"] == command and entry["tree"] == self.tree), None)

    def scope_state(self):
        problems = []
        files = changed_files(self.base, self.tree, env=self.env)
        if not files:
            problems.append("no file is changed")
        problems += [f"{name} is outside the scope" for name in outside_scope(files, self.spec["scope"])]
        lines = changed_lines(self.base, self.tree, env=self.env)
        if lines > self.spec["max_changed_lines"]:
            problems.append(f"{lines} changed lines are more than max_changed_lines; split the change")
        return problems

    def check_state(self):
        problems = []
        for command in self.spec["checks"]:
            entry = self.result_of(command)
            if entry is None:
                problems.append(f"no result for `{command}` on this tree")
            elif entry["exit"]:
                problems.append(f"`{command}` failed with exit {entry['exit']}")
        return problems

    def problems(self):
        problems = self.scope_state() + self.check_state()
        verdict = (self.attempt() or {}).get("verdict")
        if verdict is None:
            problems.append(NO_VERDICT)
        elif verdict["result"] != "pass":
            problems += [f"verifier: {fix}" for fix in verdict["fixes"]]
        return problems


def new_run(root, slug):
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", slug):
        raise RunError("the slug must be lowercase words joined by hyphens")
    folder = root / RUNS / f"{time.strftime('%Y-%m-%d')}-{slug}"
    if folder.exists():
        raise RunError(f"{folder.name} exists; use it or choose another slug")
    folder.mkdir(parents=True)
    write_json(folder / "spec.json", {"objective": "", "scope": [], "out_of_scope": [], "criteria": {},
                                      "checks": ["./tests/all"], "max_changed_lines": MAX_CHANGED_LINES})
    print(folder.relative_to(root))
    return 0


def show_status(run):
    problems = run.problems()
    print(f"id: {run.id}\nverifier attempts: {len(run.attempts)} of {MAX_ATTEMPTS}")
    print("\n".join(f"open: {problem}" for problem in problems) or "ready")
    if problems == [NO_VERDICT]:
        print("next: get the verifier prompt with `agent-run.py verify`")
    elif problems and len(run.attempts) >= MAX_ATTEMPTS:
        print("next: stop, and give the user the open failures")
    elif problems:
        print("next: correct the open items, then record each check with `agent-run.py run`")
    else:
        print("next: print the review packet with `agent-run.py packet`")
    return 1 if problems else 0


def start_attempt(run):
    blocked = run.scope_state() + run.check_state()
    if blocked:
        raise RunError("a verifier is not useful while a check is open:\n- " + "\n- ".join(blocked))
    attempt = run.attempt()
    if attempt is None:
        if len(run.attempts) >= MAX_ATTEMPTS:
            raise RunError(f"{MAX_ATTEMPTS} attempts did not pass. Stop, and give the user the open failures")
        run.attempts.append({"id": run.id, "verdict": None})
        run.save_attempts()
    elif attempt["verdict"]:
        raise RunError("this id has a verdict. A second verifier for the same files and contract is not permitted")
    print(f"Follow `{BRIEF}`. Run: `{run.folder.name}`. Id: `{run.id}`. Base: `{run.base}`. Diff: `{run.save_diff()}`.")
    return 0


def add_evidence(run, entry):
    path = run.folder / "evidence.json"
    with (run.folder / "evidence.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        write_json(path, [*read_json(path, []), entry])


def run_check(run, words):
    command = " ".join(words)
    if not is_check(command):
        raise RunError(f"{command!r} is not an approved check form. See CHECK_FORMS in scripts/agent-run.py")
    logs = run.folder / "logs"
    logs.mkdir(exist_ok=True)
    log = logs / f"{time.time_ns()}-{os.getpid()}.log"
    started = time.monotonic()
    with log.open("w", encoding="utf-8") as output:
        try:
            status = subprocess.run(words, cwd=run.root, stdin=subprocess.DEVNULL, stdout=output,
                                    stderr=subprocess.STDOUT).returncode
        except OSError as error:
            raise RunError(f"cannot start {command!r}: {error}") from error
    tail = log.read_text(encoding="utf-8", errors="replace").splitlines()[-TAIL_LINES:]
    same = run.current_tree() == run.tree
    add_evidence(run, {"command": command, "exit": status, "tree": run.tree if same else None,
                       "seconds": round(time.monotonic() - started), "log": str(log.relative_to(run.root)),
                       "tail": tail})
    print("\n".join(tail))
    print(f"exit {status}, full log: {log.relative_to(run.root)}")
    if not same:
        raise RunError("files changed during the check, so its result does not count. Run it again")
    return status


def record_verdict(run, text):
    attempt = run.attempt()
    if attempt is None:
        raise RunError("no verifier has a prompt for these files and this contract. Did a file change?")
    if attempt["verdict"]:
        raise RunError("this id has a verdict, and a verdict cannot change")
    try:
        verdict = json.loads(FENCE.sub("", text))
        criteria = verdict["criteria"]
        results = {name: entry["result"] for name, entry in criteria.items()}
        proven = all(str(entry["evidence"]).strip() for entry in criteria.values())
        fixes, unverified = verdict["fixes"], verdict["unverified"]
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise RunError(f"the verdict does not have the form in the verifier brief: {error!r}") from error
    if verdict.get("id") != run.id:
        raise RunError(f"the verdict is for other files or another contract. The current id is {run.id}")
    if set(results) != set(run.spec["criteria"]) or not set(results.values()) <= {"pass", "fail"}:
        raise RunError("the verdict must give pass or fail for each criterion in spec.json, and no other")
    if not proven:
        raise RunError("each criterion needs evidence: a path and line, or a check result")
    if not all(isinstance(items, list) and all(isinstance(item, str) for item in items)
               for items in (fixes, unverified)):
        raise RunError("each entry in fixes and unverified must be one text string, not an object")
    result = "fail" if fixes or "fail" in results.values() else "pass"
    if result == "fail" and not fixes:
        raise RunError("a failed criterion needs an entry in fixes")
    attempt["verdict"] = {"result": result, "criteria": criteria, "fixes": fixes, "unverified": unverified}
    run.save_attempts()
    print(f"verdict of attempt {len(run.attempts)}: {result}")
    return 0


def show_packet(run):
    problems = run.problems()
    if problems:
        raise RunError("the run is not ready:\n- " + "\n- ".join(problems))
    spec, verdict = run.spec, run.attempt()["verdict"]
    files = changed_files(run.base, run.tree, env=run.env)
    lines = [HEADING, "", spec["objective"].strip(), "",
             f"**Changed:** {len(files)} files, {changed_lines(run.base, run.tree, env=run.env)} lines", ""]
    lines += [f"- `{name}`" for name in files]
    lines += ["", "**Acceptance criteria**", ""]
    lines += [f"- {name}: {text} ({verdict['criteria'][name]['evidence']})"
              for name, text in spec["criteria"].items()]
    lines += ["", "**Checks**", ""]
    lines += [f"- `{command}`: exit 0 in {run.result_of(command)['seconds']} s" for command in spec["checks"]]
    lines += ["", "**Not verified**", ""]
    lines += [f"- {item}" for item in verdict["unverified"]] or ["- Nothing reported"]
    lines += ["", f"Verdict: pass on attempt {len(run.attempts)}. Tree `{run.tree[:12]}`.", "",
              f"<!-- agent-run-scope {json.dumps(spec['scope'])} -->"]
    print("\n".join(lines))
    return 0


def check_pull_request(event_path):
    body = (read_json(Path(event_path)).get("pull_request") or {}).get("body") or ""
    markers = MARKER.findall(body)
    if not markers and HEADING not in body:
        print("This pull request has no review packet. There is nothing to check.")
        return 0
    if len(markers) != 1:
        raise RunError("the review packet must have one agent-run-scope line. Paste the packet again")
    try:
        scope = json.loads(markers[0])
    except ValueError as error:
        raise RunError("the agent-run-scope line is not valid JSON. Paste the packet again") from error
    problems = scope_problems(scope)
    if not problems:
        files = changed_files("HEAD^1", "HEAD")
        problems = [f"{name!r} is outside the scope in the review packet" for name in outside_scope(files, scope)]
    if problems:
        raise RunError("\n- ".join(["the pull request does not agree with its review packet:", *problems]))
    print(f"All {len(files)} changed files are in the scope of the review packet.")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("new").add_argument("slug")
    for name in ("status", "verify", "verdict", "packet"):
        commands.add_parser(name).add_argument("run")
    check = commands.add_parser("run")
    check.add_argument("run")
    check.add_argument("command", nargs="+")
    commands.add_parser("ci")
    options = parser.parse_args()
    try:
        if options.action == "ci":
            return check_pull_request(os.environ["GITHUB_EVENT_PATH"])
        root = Path(git("rev-parse", "--show-toplevel"))
        os.chdir(root)
        if options.action == "new":
            return new_run(root, options.slug)
        with tempfile.TemporaryDirectory() as directory:
            run = Run(root, options.run, directory)
            if options.action == "run":
                return run_check(run, options.command)
            if options.action == "verdict":
                return record_verdict(run, sys.stdin.read())
            return {"status": show_status, "verify": start_attempt, "packet": show_packet}[options.action](run)
    except RunError as error:
        print(f"agent-run: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
