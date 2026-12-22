---
name: jj
description: "Use Jujutsu (jj) for Git-backed version control: status and history, commits, rebases, recovery, bookmarks, and safe publishing. Trigger for commit, history, rebase, recovery, bookmark, push, or other jj operations in a jj-backed repo."
---

# Jujutsu Workflow

Load `references/jj-reference.md` for history shaping, workspaces, conflicts, recovery, and revsets.

## Workflow

1. Start with `jj status`. For history or publishing tasks, also run `jj log -r '::@' --limit 12` and `jj diff --summary`. Run full `jj diff` only when you need the content.
2. Commit with a conventional message. The committed change is then `@-`, and jj creates a new empty `@`. Do not run `jj abandon`, `jj edit`, or `jj squash` only to remove that empty `@`.
3. Move a bookmark with `jj bookmark move --to @- <bookmark>`. Confirm the bookmark and remote with `jj bookmark list --all` first.
4. Publish: when the repo's `AGENTS.md` names a publish command or flow, use it. Otherwise run `jj git push --remote <remote> -b <bookmark>`.
5. Verify with `jj log -r '<bookmark>@<remote>' --no-graph` and `jj status`. Remote bookmark syntax is `master@origin`, not `origin/master` or `@origin`.
6. After every history-changing command, check `jj log` and `jj status`. If a rewrite goes wrong, run `jj undo` at once. If you already moved on, use the recovery section in `references/jj-reference.md` before you try another rewrite.
7. Do not run mutating or dependent commands in parallel. Put dependent commands in one ordered shell command.
8. `jj fetch` is a quiet alias; run `jj git fetch` when you need diagnostics.

## Stop and ask

- The bookmark, remote, or push target is unclear.
- The operation would rewrite, abandon, restore, or publish someone else's work.
- The request needs `jj restore --to` / `--from`, or reverts files you did not author, without explicit written instruction.
- The user wants local history reset to a remote branch: confirm that local-only work may be discarded before any `jj abandon`.
- It is unclear whether the user wants inspection only or a history change.
