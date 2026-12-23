#!/usr/bin/env python3
"""Reject private paths, personal emails, private names and private references before publication.

Every new file version, path, commit message, author and branch name is checked. The output
gives the rule and the location of a finding, never the text that matched. The private names
are only in a local list, which is not in this repository.
"""

import argparse
import base64
import json
import os
from pathlib import Path
import re
import subprocess
import sys


OWNER, REPOSITORY = "richardjypark", "dotfiles"
NOREPLY = re.compile(r"(?:[^\s@]+@users\.noreply\.github\.com|noreply@github\.com)", re.I)
OID = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
KEY_KIND = r"(?:rsa|dsa|ecdsa|ed25519)(?:_sk)?"
KEY_FILE = re.compile(
    r"(?:(?:\.|dot_)ssh/|(?i:identityfile)[\s=\"']+[^\s\"']*/)([\w.*-]+)"
    rf"|(?<![^\W_])(id_{KEY_KIND}[-_.][^\W_][\w-]*)"
    rf"|(?<![\w.-])([\w.-]*_{KEY_KIND}(?:_key|_\d+)?)(?![\w-])")
KEY_PREFIX = re.compile(r"^(?:(?:private|encrypted|readonly|empty|executable|create|modify|remove|symlink|literal)_)+")
KEY_SUFFIX = re.compile(r"(?:\.(?:pub|tmpl|age|asc|gpg|old|bak))+$")
GENERIC_KEY_FILE = re.compile(
    rf"(?:(?:id|ssh_host|example|my|your)_)?{KEY_KIND}(?:_key|_\d+|-cert)?"
    r"|id|keys?|(?:example|my|your)[-_]key|config(?:\.d)?|known_hosts2?|authorized_keys2?"
    r"|allowed_signers|environment|rc|sockets", re.I)
PUBLIC_KEY = re.compile(r"(?<![\w+/])AAAA[A-Za-z0-9+/]{40,}")
PUBLIC_KEY_TYPE = re.compile(rb"(?:sk-)?(?:ssh-(?:rsa|dss|ed25519)|ecdsa-sha2-nistp\d+)(?:@openssh\.com)?")
OTHER_REPOSITORY = re.compile(rf"(?<![\w-]){OWNER}/(?!{REPOSITORY}(?:\.git)?(?![\w-]))[\w.-]+", re.I)
MERGED_BRANCH = re.compile(r"pull request #\d+ from $")
NAMES_FILE = "~/.config/dotfiles/private-names.txt"
SEPARATOR = r"(?:\\?[-_.\s\u00ad\u200b-\u200d\u2010-\u2015\u2060\u2212\ufeff]|\\[nrt])"
SHORTEST_NAME, LONG_NAME = 4, 8
MAX_LINES = 50


class CheckError(ValueError):
    """A reason to stop that is safe to print."""


def git(root, *args, data=None, allowed=(0,)):
    result = subprocess.run(["git", "-C", str(root), *args], input=data, capture_output=True)
    if result.returncode not in allowed:
        raise CheckError(f"Git {args[0]} failed; the public-file check did not complete")
    return result.stdout


def key_file_names(text):
    for match in KEY_FILE.finditer(text):
        name = KEY_SUFFIX.sub("", match[match.lastindex].replace("*", "").rstrip("._-"))
        name = KEY_PREFIX.sub("", name).lstrip("._-")
        if name and not GENERIC_KEY_FILE.fullmatch(name):
            yield match.span(match.lastindex)


def is_public_key(text):
    """Say whether the text decodes to complete key fields; a cut-off example does not."""
    if len(text) % 4 == 1:
        return False
    data = base64.b64decode(text + "=" * (-len(text) % 4))
    fields = []
    while len(data) >= 4:
        length = int.from_bytes(data[:4], "big")
        if length > len(data) - 4:
            return False
        fields.append(data[4:4 + length])
        data = data[4 + length:]
    return not data and len(fields) >= 2 and PUBLIC_KEY_TYPE.fullmatch(fields[0]) is not None


def public_keys(text):
    return (match.span() for match in PUBLIC_KEY.finditer(text) if is_public_key(match[0]))


def other_repositories(text):
    for match in OTHER_REPOSITORY.finditer(text):
        if not MERGED_BRANCH.search(text, max(0, match.start() - 40), match.start()):
            yield match.span()


GENERAL_RULES = (("SSH key file name with a label", key_file_names), ("SSH public key", public_keys),
                 ("Link to another repository of the account", other_repositories))


def letters(text):
    return sum(map(str.isalnum, text))


def name_pattern(name):
    """Accept any separators between the words, also escaped ones such as \\n in source code.

    A short name needs a separator, and must start a word.
    """
    words = [re.escape(word) for word in re.split(f"{SEPARATOR}+", name) if word]
    if letters(name) < LONG_NAME:
        return re.compile(r"(?:(?<![^\W_])|(?<=\\[nrt]))" + f"{SEPARATOR}+".join(words), re.I)
    return re.compile(f"{SEPARATOR}*".join(words), re.I)


class Rules:
    """The general rules and the private names. A finding has a label and a span, never the text."""

    def __init__(self, names=(), exceptions=()):
        self.names, self.exceptions, self.used = names, exceptions, set()

    def find(self, text):
        found = [(label, start, end) for label, rule in GENERAL_RULES for start, end in rule(text)]
        return found + [(f"Private name (list line {line})", *match.span()) for line, pattern in self.names
                        for match in pattern.finditer(text) if not self.excepted(text, *match.span())]

    def excepted(self, text, start, end):
        lines = {line for line, exact in self.exceptions
                 if text.find(exact, max(0, end - len(exact)), start + len(exact)) >= 0}
        self.used |= lines
        return bool(lines)

    def in_name(self, where, text):
        return [f"{label}: {where}" for label, _, _ in self.find(text)]

    def in_text(self, where, text):
        return [f"{label}: {where} line " + str(text.count("\n", 0, start) + 1) for label, start, _ in self.find(text)]

    def hide(self, text):
        """Replace each private part of a text for the output."""
        out, at = "", 0
        for _, start, end in sorted(self.find(text), key=lambda item: item[1]):
            if end > at:
                out += text[at:max(at, start)] + "[hidden]"
                at = end
        return out + text[at:]

    def shown(self, path):
        return json.dumps(self.hide(path.decode(errors="replace")))


def read_names(text):
    """Parse the list: a name on each line, "!" before an exact exception, "#" before a note."""
    names, exceptions = [], []
    for line, entry in enumerate(map(str.strip, text.split("\n")), 1):
        if entry.startswith("!"):
            exceptions.append((line, entry[1:].strip()))
        elif entry and not entry.startswith("#"):
            if letters(entry) < SHORTEST_NAME:
                raise CheckError(f"{NAMES_FILE} line {line}: a name needs {SHORTEST_NAME} or more letters and digits")
            names.append((line, name_pattern(entry)))
    if not names:
        raise CheckError(f"{NAMES_FILE} has no names")
    for line, exact in exceptions:
        matches = [pattern.search(exact) for _, pattern in names]
        if not any(match and match.span() != (0, len(exact)) for match in matches):
            raise CheckError(f"{NAMES_FILE} line {line}: an exception must be longer than the listed name that it contains")
    return Rules(names, exceptions)


def load_rules(without_list=False, needs_list=True):
    path = Path(NAMES_FILE).expanduser()
    try:
        path.lstat()
    except FileNotFoundError:
        if needs_list and not without_list:
            raise CheckError(f"the private name list {NAMES_FILE} is missing, so nothing was checked. Create it, or copy "
                             "it from another computer (dotfiles-docs/secrets-management.md). Use --no-name-list for "
                             "one run only when the user approves it") from None
        return Rules()
    if without_list:
        raise CheckError(f"--no-name-list is only for a computer that does not have {NAMES_FILE}")
    try:
        mode, text = path.stat().st_mode, path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        raise CheckError(f"{NAMES_FILE} cannot be read") from None
    if mode & 0o077:
        raise CheckError(f"{NAMES_FILE} must have mode 600")
    return read_names(text)


def ignored_paths(root, paths):
    paths = sorted(set(paths))
    if not paths:
        return []
    result = git(root, "check-ignore", "--no-index", "-z", "--stdin",
                 data=b"\0".join(paths) + b"\0", allowed=(0, 1))
    return [path for path in result.split(b"\0") if path]


def tree_files(root, revision):
    rows = (row.split(b"\t", 1) for row in git(root, "ls-tree", "-r", "-z", revision).split(b"\0") if row)
    return {path: details.split()[2] for details, path in rows if details.split()[1] == b"blob"}


def staged_files(root):
    rows = (row.split(b"\t", 1) for row in git(root, "ls-files", "--stage", "-z").split(b"\0") if row)
    return {path: details.split()[1] for details, path in rows if not details.startswith(b"160000")}


def blobs(root, oids):
    data, at = git(root, "cat-file", "--batch", data=b"\n".join(oids) + b"\n") if oids else b"", 0
    for oid in oids:
        end = data.index(b"\n", at)
        header = data[at:end].split()
        if len(header) != 3 or header[0] != oid:
            raise CheckError("Git cat-file did not return a new file; the public-file check did not complete")
        at = end + 1 + int(header[2])
        yield oid, data[end + 1:at]
        at += 1


def check_files(rules, root, where, files, parents):
    """Check what no parent has, so that a merge of published text passes."""
    paths = set().union(*parents)
    known = {oid for parent in parents for oid in parent.values()}
    failures = []
    for path in files.keys() - paths:
        failures += rules.in_name(f"{where}, path {rules.shown(path)}", path.decode(errors="replace"))
    new = {oid: path for path, oid in files.items() if oid not in known}
    for oid, data in blobs(root, sorted(new)):
        failures += rules.in_text(f"{where}, {rules.shown(new[oid])}", data.decode(errors="replace"))
    return failures


def check_commit(rules, root, commit, files, parents):
    where = f"Commit {commit[:12]}"
    failures = [f"{where} contains a private/ignored path: {rules.shown(path)}" for path in ignored_paths(root, files)]
    details = git(root, "show", "-s", "--format=%ae%x00%ce%x00%an%x00%cn%x00%B", commit).decode(errors="replace").split("\0")
    if len(details) != 5 or not all(NOREPLY.fullmatch(email) for email in details[:2]):
        failures.append(f"{where} needs GitHub no-reply author and committer emails")
    for field, text in zip(("author email", "committer email", "author name", "committer name"), details):
        failures += rules.in_name(f"{where}, {field}", text)
    failures += rules.in_text(f"{where}, message", details[-1])
    return failures + check_files(rules, root, where, files, parents)


def check_tag(rules, root, oid):
    """Check annotated tags and return the object that they point to."""
    failures = []
    while git(root, "cat-file", "-t", oid).strip() == b"tag":
        target, text = git(root, "cat-file", "tag", oid).decode(errors="replace").split("\n", 1)
        failures += rules.in_text(f"Tag {oid[:12]}", text)
        oid = target.split()[1]
    return oid, failures


def outgoing(root, remote, heads):
    if remote not in git(root, "remote").decode().splitlines():
        raise CheckError("Use a configured remote; fetch its references before publication")
    return [*heads, "--not", f"--remotes={remote}"]


def check_commits(rules, root, selection):
    """Check each commit that these rev-list arguments select."""
    rows = git(root, "rev-list", "--reverse", "--parents", *selection).decode().splitlines()
    trees, failures = {}, []
    for commit, *parents in map(str.split, rows):
        for revision in {commit, *parents} - trees.keys():
            trees[revision] = tree_files(root, revision)
        failures += check_commit(rules, root, commit, trees[commit], [trees[parent] for parent in parents])
    return failures, len(rows)


def check_texts(rules, items):
    return [failure for where, text in items for failure in rules.in_text(rules.hide(where), text)]


def push_records(lines):
    for line in lines:
        fields = line.split()
        if len(fields) != 4 or not OID.fullmatch(fields[1]) or not OID.fullmatch(fields[3]):
            raise CheckError("Invalid Git pre-push record")
        if fields[1].strip("0"):
            yield fields[1], fields[2]


def check(args, rules):
    root = Path(git(args.source, "rev-parse", "--show-toplevel").decode().strip())
    tracked = [path for path in git(root, "ls-files", "--cached", "-z").split(b"\0") if path]
    failures = [f"Tracked private/ignored path: {rules.shown(path)}" for path in ignored_paths(root, tracked)]
    selection = []
    if args.tracked:
        failures += check_files(rules, root, "Current files", staged_files(root), [])
    elif args.staged:
        bases = [name for name in ("HEAD", "MERGE_HEAD") if git(root, "rev-parse", "-q", "--verify", name, allowed=(0, 1))]
        failures += check_files(rules, root, "Staged change", staged_files(root), [tree_files(root, base) for base in bases])
    elif args.pre_push:
        heads = []
        for oid, reference in push_records(sys.stdin):
            head, found = check_tag(rules, root, oid)
            heads.append(head)
            failures += found + rules.in_name("branch or tag name", reference)
        selection = outgoing(root, args.pre_push, heads) if heads else []
    elif args.remote or args.base:
        if not args.branch:
            raise CheckError("--branch is missing, so the branch name has no check. Run chezmoi apply, or use "
                             "dot_local/bin/executable_dotfiles-push from this checkout")
        failures += rules.in_name("branch name", args.branch)
        head = git(root, "rev-parse", "--verify", f"{args.head}^{{commit}}").decode().strip()
        if args.remote:
            selection = outgoing(root, args.remote, [head])
        else:
            base = git(root, "rev-parse", "--verify", f"{args.base}^{{commit}}").decode().strip()
            selection = [f"{base}..{head}"]
    found, count = check_commits(rules, root, selection) if selection else ([], 0)
    return sorted(set(failures + found)), f"{count} outgoing commits"


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", default=".")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--tracked", action="store_true", help="check all tracked files, for example after a change of the name list")
    group.add_argument("--staged", action="store_true", help="check the staged files against HEAD")
    group.add_argument("--base", help="check commits after this base through --head")
    group.add_argument("--remote", help="check --head commits absent from this remote's local refs")
    group.add_argument("--pre-push", metavar="REMOTE", help="read Git pre-push records from stdin")
    group.add_argument("--texts", action="store_true", help="read a JSON list of [place, text] pairs from stdin, such as pull request text")
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--branch", help="the branch name that the push or pull request makes public")
    parser.add_argument("--no-name-list", action="store_true", help="run only the general rules on a computer without the private name list")
    args = parser.parse_args()
    needs_list = bool(args.tracked or args.base or args.remote or args.pre_push or args.texts)
    try:
        rules = load_rules(args.no_name_list, needs_list)
        if not rules.names and (needs_list or args.staged):
            print("WARNING: this computer has no private name list, so only the general rules run.", file=sys.stderr)
        if args.texts:
            items = json.load(sys.stdin)
            failures, checked = check_texts(rules, items), f"{len(items)} texts"
        else:
            failures, checked = check(args, rules)
    except CheckError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    except Exception as error:
        print(f"ERROR: the public-file check did not complete ({type(error).__name__})", file=sys.stderr)
        return 1
    if failures:
        print("\n".join(failures[:MAX_LINES]), file=sys.stderr)
        if len(failures) > MAX_LINES:
            print(f"... and {len(failures) - MAX_LINES} more", file=sys.stderr)
        advice = "" if args.texts else "Change each commit that has the reported text; a later commit does not remove it. "
        print(f"{advice}See dotfiles-docs/secrets-management.md.", file=sys.stderr)
        return 1
    used = f" Exceptions used: list lines {', '.join(map(str, sorted(rules.used)))}." if rules.used else ""
    print(f"Public-file check passed ({checked} checked).{used}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
