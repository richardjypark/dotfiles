#!/usr/bin/env python3
"""Reject private paths, personal emails and private references before publication.

Every new file version, path, commit message, author and branch name is checked. The output
gives the rule and the location of a finding, never the text that matched.
"""

import argparse
import base64
import json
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


RULES = (("SSH key file name with a label", key_file_names), ("SSH public key", public_keys),
         ("Link to another repository of the account", other_repositories))


def findings(text):
    return [(label, start, end) for label, rule in RULES for start, end in rule(text)]


def in_name(where, text):
    return [f"{label}: {where}" for label, _, _ in findings(text)]


def in_text(where, text):
    return [f"{label}: {where} line " + str(text.count("\n", 0, start) + 1) for label, start, _ in findings(text)]


def shown(path):
    """Quote a path for the output, with each private part hidden."""
    text, out, at = path.decode(errors="replace"), "", 0
    for _, start, end in sorted(findings(text), key=lambda item: item[1]):
        if end > at:
            out += text[at:max(at, start)] + "[hidden]"
            at = end
    return json.dumps(out + text[at:])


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


def check_files(root, where, files, parents):
    """Check what no parent has, so that a merge of published text passes."""
    paths = set().union(*parents)
    known = {oid for parent in parents for oid in parent.values()}
    failures = []
    for path in files.keys() - paths:
        failures += in_name(f"{where}, path {shown(path)}", path.decode(errors="replace"))
    new = {oid: path for path, oid in files.items() if oid not in known}
    for oid, data in blobs(root, sorted(new)):
        failures += in_text(f"{where}, {shown(new[oid])}", data.decode(errors="replace"))
    return failures


def check_commit(root, commit, files, parents):
    where = f"Commit {commit[:12]}"
    failures = [f"{where} contains a private/ignored path: {shown(path)}" for path in ignored_paths(root, files)]
    details = git(root, "show", "-s", "--format=%ae%x00%ce%x00%an%x00%cn%x00%B", commit).decode(errors="replace").split("\0")
    if len(details) != 5 or not all(NOREPLY.fullmatch(email) for email in details[:2]):
        failures.append(f"{where} needs GitHub no-reply author and committer emails")
    for field, text in zip(("author email", "committer email", "author name", "committer name"), details):
        failures += in_name(f"{where}, {field}", text)
    failures += in_text(f"{where}, message", details[-1])
    return failures + check_files(root, where, files, parents)


def check_tag(root, oid):
    """Check annotated tags and return the object that they point to."""
    failures = []
    while git(root, "cat-file", "-t", oid).strip() == b"tag":
        target, text = git(root, "cat-file", "tag", oid).decode(errors="replace").split("\n", 1)
        failures += in_text(f"Tag {oid[:12]}", text)
        oid = target.split()[1]
    return oid, failures


def outgoing(root, remote, heads):
    if remote not in git(root, "remote").decode().splitlines():
        raise CheckError("Use a configured remote; fetch its references before publication")
    return [*heads, "--not", f"--remotes={remote}"]


def push_records(lines):
    for line in lines:
        fields = line.split()
        if len(fields) != 4 or not OID.fullmatch(fields[1]) or not OID.fullmatch(fields[3]):
            raise CheckError("Invalid Git pre-push record")
        if fields[1].strip("0"):
            yield fields[1], fields[2]


def check(args):
    root = Path(git(args.source, "rev-parse", "--show-toplevel").decode().strip())
    tracked = [path for path in git(root, "ls-files", "--cached", "-z").split(b"\0") if path]
    failures = [f"Tracked private/ignored path: {shown(path)}" for path in ignored_paths(root, tracked)]
    selection = []
    if args.staged:
        bases = [name for name in ("HEAD", "MERGE_HEAD") if git(root, "rev-parse", "-q", "--verify", name, allowed=(0, 1))]
        failures += check_files(root, "Staged change", staged_files(root), [tree_files(root, base) for base in bases])
    elif args.pre_push:
        heads = []
        for oid, reference in push_records(sys.stdin):
            head, found = check_tag(root, oid)
            heads.append(head)
            failures += found + in_name("branch or tag name", reference)
        selection = outgoing(root, args.pre_push, heads) if heads else []
    elif args.remote or args.base:
        if not args.branch:
            raise CheckError("--branch is missing, so the branch name has no check. Run chezmoi apply, or use "
                             "dot_local/bin/executable_dotfiles-push from this checkout")
        failures += in_name("branch name", args.branch)
        head = git(root, "rev-parse", "--verify", f"{args.head}^{{commit}}").decode().strip()
        if args.remote:
            selection = outgoing(root, args.remote, [head])
        else:
            base = git(root, "rev-parse", "--verify", f"{args.base}^{{commit}}").decode().strip()
            selection = [f"{base}..{head}"]
    rows = git(root, "rev-list", "--reverse", "--parents", *selection).decode().splitlines() if selection else []
    trees = {}
    for commit, *parents in map(str.split, rows):
        for revision in {commit, *parents} - trees.keys():
            trees[revision] = tree_files(root, revision)
        failures += check_commit(root, commit, trees[commit], [trees[parent] for parent in parents])
    return sorted(set(failures)), len(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", default=".")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--staged", action="store_true", help="check the staged files against HEAD")
    group.add_argument("--base", help="check commits after this base through --head")
    group.add_argument("--remote", help="check --head commits absent from this remote's local refs")
    group.add_argument("--pre-push", metavar="REMOTE", help="read Git pre-push records from stdin")
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--branch", help="the branch name that the push or pull request makes public")
    args = parser.parse_args()
    try:
        failures, commits = check(args)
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
        print("Change each commit that has the reported text; a later commit does not remove it. "
              "See dotfiles-docs/secrets-management.md.", file=sys.stderr)
        return 1
    print(f"Public-file check passed ({commits} outgoing commits checked).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
