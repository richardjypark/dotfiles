---
name: jj
description: "Use Jujutsu (jj) for Git-backed version control: status and history, commits, rebases, recovery, bookmarks, and safe publishing. Trigger for commit, history, rebase, recovery, bookmark, push, or other jj operations in a jj-backed repo."
---

# Jujutsu Workflow

Work locally by default. Delegate only complex history shaping, recovery, or unclear sync: use the `jj` subagent when the client has one, or run `jj-fast-agent` from bash (heredoc for long task text; overrides in `docs/tooling-and-skills.md`). When you edit this skill, the jj Pi agent, the JJFast command, or their wrappers, do not delegate to them.

Load `references/jj-reference.md` for history shaping, conflicts, recovery, revsets, and the `jji` / `jjbi` / `jjfi` helpers.

## Workflow

1. Start with `jj status`. For history or publishing tasks, also run `jj log -r '::@' --limit 12` and `jj diff --summary`. Run full `jj diff` only when you need the content.
2. Commit with a conventional message. The committed change is then `@-`, and jj creates a new empty `@`. Do not run `jj abandon`, `jj edit`, or `jj squash` only to remove that empty `@`.
3. Move a bookmark with `jj bookmark move --to @- <bookmark>`. Confirm the bookmark and remote with `jj bookmark list --all` first.
4. Publish:
   - **This dotfiles repo:** run `dotfiles-push --bookmark <bookmark> --remote <remote>`. It checks private paths, commit emails, and secrets. The `jj push` alias runs it only when the clone has the repo-local alias (`jj config list --repo`); otherwise it is raw `jj git push`, which skips these checks because jj does not run Git hooks.
   - **This dotfiles repo, `master`:** GitHub refuses direct pushes. Run `jj bookmark create <name> -r @-`, publish it with `dotfiles-push`, then run `gh pr create --base master --head <name> --fill` and `gh pr merge <name> --auto --merge --delete-branch`. If `gh pr merge` says "not mergeable" just after a push, run it again once. After the merge, run `jj git fetch` and `jj rebase -r @ -d master`. Never bypass the `master` rulesets.
   - **Other repos:** run `jj git push --remote <remote> -b <bookmark>`.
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
