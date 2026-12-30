#!/usr/bin/env python3
"""PreToolUse hook for Antigravity CLI: block a recursive rm of critical targets.

A permission rule cannot block only critical targets without prompting on safe temp directories.
This hook parses the command text instead. It blocks bare globs and dot paths, the root, system
directories, the home directory and its top-level entries, key directories, and the active
workspaces and dotfiles repo with their history.

Because user PreToolUse hooks in Antigravity fail open on errors, this script always exits 0 and
prints strict protojson: {"decision": "deny", "reason": "..."} to block, or {} otherwise.
It reads command text, so it is a backstop alongside the terminal sandbox and permissions.deny.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from pathlib import Path

SEPARATORS = ";&|()\n`"
KEYWORDS = {"{", "}", "!", "if", "then", "else", "elif", "do", "while", "until", "time"}
TEXT_ONLY = {"echo", "printf", "grep", "rg", "git", "jj", "man", "which", "type"}
SHELLS = {"bash", "sh", "zsh", "dash", "eval", "su"}
SYSTEM = ("/bin", "/boot", "/dev", "/etc", "/lib", "/lib64", "/opt", "/proc", "/sbin", "/sys", "/usr",
          "/var/db", "/var/lib", "/var/log", "/Library", "/System", "/private/etc", "/private/var/db")
HEREDOC = re.compile(r"^(?P<head>[^\n]*<<-?\s*(['\"]?)(?P<tag>\w+)\2[^\n]*\n)(?P<body>.*?)^\t*(?P=tag)[ \t]*$",
                     re.MULTILINE | re.DOTALL)
SHELL_WORD = re.compile(r"\b(bash|sh|zsh|dash)\b")
ASSIGNMENT = re.compile(r"^([A-Za-z_]\w*)=(.*)$", re.DOTALL)
VARIABLE = re.compile(r"\$(?:\{(\w+)(?::?[?-][^}]*)?\}|(\w+))")


def drop_heredoc_text(command: str) -> str:
    return HEREDOC.sub(lambda m: m[0] if SHELL_WORD.search(m["head"]) else m["head"], command)


def segments(command: str) -> list[list[str]]:
    command = drop_heredoc_text(command.replace("\\\n", " "))
    lexer = shlex.shlex(command, posix=True, punctuation_chars=SEPARATORS)
    lexer.whitespace, lexer.whitespace_split, lexer.commenters = " \t\r", True, ""
    result: list[list[str]] = [[]]
    try:
        for token in lexer:
            if token and set(token) <= set(SEPARATORS):
                result.append([])
            else:
                result[-1].append(token)
    except ValueError:
        result = [[word.strip("'\"") for word in part.split()] for part in re.split(r"[;&|()\n`]", command)]
    return [words for words in result if words]


class Checker:
    def __init__(self, cwd: str, workspaces: list[str] | tuple[str, ...]) -> None:
        self.home = os.path.normpath(Path.home())
        normalized_cwd = os.path.normpath(cwd)
        candidates = [os.path.normpath(path) for path in workspaces if isinstance(path, str) and path]
        if not candidates:
            candidates = [normalized_cwd]
        candidates.append(f"{self.home}/.local/share/chezmoi")
        self.repos = tuple(dict.fromkeys(candidates))
        self.cwd: str | None = normalized_cwd
        self.variables: dict[str, str | None] = {}

    def resolve(self, word: str) -> str | None:
        unknown = False

        def value(match: re.Match) -> str:
            nonlocal unknown
            name = match[1] or match[2]
            found = {"HOME": self.home, "PWD": self.cwd}.get(name, self.variables.get(name))
            unknown = unknown or found is None
            return found or ""

        if word == "~" or word.startswith("~/"):
            word = self.home + word[1:]
        word = VARIABLE.sub(value, word)
        if unknown or "$" in word:
            return None
        if not word.startswith("/"):
            if self.cwd is None:
                return None
            word = f"{self.cwd}/{word}"
        return os.path.normpath("/" + word.lstrip("/"))

    def critical(self, target: str) -> bool:
        parts = [part for part in target.split("/") if part]
        if not target.startswith("/") and all(re.fullmatch(r"[*.?]+", part) for part in parts):
            return bool(parts)
        if not target.startswith(("/", "~", "$")) and parts[:1] and parts[0] in (".git", ".jj"):
            if self.cwd is None or self.cwd in self.repos:
                return True
        while parts and "*" in parts[-1] and re.fullmatch(r"[*.?]+", parts[-1]):
            target = target.rstrip("/").rpartition("/")[0] or "/"
            parts.pop()
        path = self.resolve(target)
        if path is None:
            return False
        below = path.rstrip("/") + "/"
        if any(root == path or root.startswith(below) for root in (self.home, *self.repos)):
            return True
        if os.path.dirname(path) in ("/", self.home):
            return True
        history = [f"{repo}/{name}" for repo in self.repos for name in (".git", ".jj")]
        trees = (*SYSTEM, f"{self.home}/.ssh", f"{self.home}/.gnupg", *history)
        return any(path.startswith(tree + "/") or path == tree for tree in trees)

    def rm_target(self, arguments: list[str]) -> str | None:
        flags, targets, options = [], [], True
        for word in arguments:
            if options and word == "--":
                options = False
            elif options and word.startswith("-") and word != "-":
                flags.append(word)
            else:
                targets.append(word)
        if "--no-preserve-root" in flags:
            return "--no-preserve-root"
        recursive = any(flag == "--recursive" or re.fullmatch(r"-\w*[rR]\w*", flag) for flag in flags)
        return next((t for t in targets if self.critical(t)), None) if recursive else None

    def check(self, command: str) -> str | None:
        for words in segments(command):
            while words and (words[0] in KEYWORDS or words[0] == "export" or ASSIGNMENT.match(words[0])):
                assignment = ASSIGNMENT.match(words[0])
                if assignment:
                    self.variables[assignment[1]] = self.resolve(assignment[2]) if assignment[2] else ""
                words = words[1:]
            if not words or words[0] in TEXT_ONLY:
                continue
            if words[0] == "cd":
                places = [word for word in words[1:] if word not in ("--", "-P", "-L")]
                self.cwd = self.resolve(places[0]) if places and places[0] != "-" else None if places else self.home
                continue
            names = [os.path.basename(word) for word in words]
            if SHELLS & set(names):
                for word in words:
                    if any(mark in word for mark in (" ", "\n")):
                        found = self.check(word)
                        if found:
                            return found
            if "rm" in names:
                found = self.rm_target(words[names.index("rm") + 1:])
                if found:
                    return found
        return None


def decide(event: object) -> dict:
    if not isinstance(event, dict):
        return {}
    tool_call = event.get("toolCall")
    if not isinstance(tool_call, dict):
        return {}
    arguments = tool_call.get("args")
    if not isinstance(arguments, dict):
        return {}
    command = arguments.get("CommandLine")
    if not isinstance(command, str) or not command.strip():
        return {}
    raw_cwd = event.get("cwd")
    cwd = raw_cwd if isinstance(raw_cwd, str) and raw_cwd else os.getcwd()
    raw_workspaces = event.get("workspacePaths")
    workspaces = raw_workspaces if isinstance(raw_workspaces, list) else []
    target = Checker(cwd, workspaces).check(command)
    if target is None:
        return {}
    return {
        "decision": "deny",
        "reason": (
            f"Blocked: recursive rm of a critical or too broad target ({target}). "
            "Name the exact directory to delete. If the user wants this deletion, "
            "ask the user to run it. Do not use another method."
        ),
    }


def main() -> int:
    try:
        result = decide(json.load(sys.stdin))
    except (AttributeError, OSError, ValueError) as error:
        print(f"block-critical-rm: {error}", file=sys.stderr)
        result = {}
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
