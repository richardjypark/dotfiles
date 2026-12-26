#!/usr/bin/env python3
"""PreToolUse hook for Antigravity CLI: run basic read commands in the sandbox, without a prompt.

Auto mode runs sandboxed commands freely, but sends each command that asks to leave the sandbox to
a Gemini safety review. When that review fails, for example because the Gemini quota is used up,
agy asks the user, even for `sed -n 1,20p file`. For a command made only of basic readers, this
hook sets BypassSandbox back to false, so no review is necessary.

It approves nothing outside the sandbox. If the same command comes again within RETRY_SECONDS, the
sandbox probably blocked it, so it goes to the normal review. Each other command does also.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import sys
import time
from pathlib import Path

RETRY_SECONDS = 120
OPERATORS = ";&|()<>\n"
READERS = {"[", "basename", "cat", "cd", "cmp", "column", "cut", "date", "df", "diff", "dirname", "du", "echo",
           "egrep", "fgrep", "file", "find", "grep", "head", "jq", "ls", "nl", "printf", "pwd", "readlink",
           "realpath", "rg", "sed", "sort", "stat", "tail", "test", "tr", "tree", "true", "uniq", "wc", "which"}
GIT_READERS = {"blame", "cat-file", "describe", "diff", "grep", "log", "ls-files", "ls-tree", "rev-parse",
               "shortlog", "show", "status"}
WRITE_FLAGS = {
    "find": re.compile(r"-(delete|exec|execdir|ok|okdir|fls|fprint0?|fprintf)$"),
    "sed": re.compile(r"-[a-zA-Z]*i|--in-place"),
    "sort": re.compile(r"-[a-zA-Z]*o|--output"),
    "tree": re.compile(r"-o"),
    "git": re.compile(r"--output"),
}
HARMLESS_REDIRECT = re.compile(r"2>&1|(?:[12&])?>\s*/dev/null(?![\w./-])")
REASON = ("Basic read command: it runs in the sandbox, without a review. If the sandbox blocks it, send the same "
          "command again with BypassSandbox to get the normal review.")


def segments(command: str) -> list[list[str]] | None:
    if "$(" in command or "`" in command:
        return None
    command = HARMLESS_REDIRECT.sub(" ", command.replace("\\\n", " "))
    lexer = shlex.shlex(command, posix=True, punctuation_chars=OPERATORS)
    lexer.whitespace, lexer.whitespace_split, lexer.commenters = " \t\r", True, ""
    result: list[list[str]] = [[]]
    try:
        for token in lexer:
            if not token or not set(token) <= set(OPERATORS):
                result[-1].append(token)
            elif set(token) & set("()<>"):
                return None
            else:
                result.append([])
    except ValueError:
        return None
    return [words for words in result if words]


def reads_only(words: list[str]) -> bool:
    name, arguments = words[0], words[1:]
    if name in WRITE_FLAGS and any(WRITE_FLAGS[name].match(word) for word in arguments):
        return False
    if name == "git":
        while arguments and arguments[0] in ("--no-pager", "-C"):
            arguments = arguments[2 if arguments[0] == "-C" else 1:]
        return bool(arguments) and arguments[0] in GIT_READERS
    return name in READERS


def first_attempt(key: str) -> bool:
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "agy-sandbox-first"
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    oldest = time.time() - RETRY_SECONDS
    for marker in cache.iterdir():
        if marker.stat().st_mtime < oldest:
            marker.unlink(missing_ok=True)
    marker = cache / hashlib.sha256(key.encode()).hexdigest()
    if marker.exists():
        marker.unlink(missing_ok=True)
        return False
    marker.touch(mode=0o600)
    return True


def decide(event: dict) -> dict:
    arguments = event.get("toolCall", {}).get("args", {})
    command = arguments.get("CommandLine")
    if arguments.get("BypassSandbox") is not True or not isinstance(command, str):
        return {}
    parts = segments(command)
    if not parts or not all(reads_only(words) for words in parts):
        return {}
    if not first_attempt(json.dumps([event.get("conversationId"), event.get("cwd"), command])):
        return {}
    return {"decision": "allow", "reason": REASON, "overwrite": {"BypassSandbox": False}}


def main() -> int:
    try:
        result = decide(json.load(sys.stdin))
    except (AttributeError, OSError, ValueError) as error:
        print(f"sandbox-first: {error}", file=sys.stderr)
        result = {}
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
