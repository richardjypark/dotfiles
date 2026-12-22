# Jujutsu Reference

## Core Concepts

- **Change ID**: Stable identifier (for example `kntqzsqt`) that survives rewrites.
- **Commit ID**: Content hash (for example `5d39e19d`) that changes when amended.
- **Working copy (`@`)**: Always a commit, auto-updated by jj; there is no staging area.
- **`@-`**: Parent of the working copy. `@--` is the grandparent.
- **Bookmarks**: jj's equivalent of git branches; they point at a change ID.

## Daily Flow

- New change: `jj new -m "type: summary"`. Continue an earlier change: `jj edit <change-id>`.
- Inspect: `jj diff`, `jj diff --stat`, `jj show -r <rev>`.
- Reword: `jj describe -m "type: summary"`.
- Move content into the parent: `jj squash` (interactive: `jj squash -i`).
- Split a change without an editor: `jj split -r <rev> -m "type: summary" <paths>`. Those paths become the first change. The rest stays in its child, with the old description.
- Commit and start a new change: `jj commit -m "type: summary"`. The new empty `@` is normal.
- Fetch: `jj git fetch` (`jj fetch` is the quiet alias; `jj sync` fetches all remotes).

## Stacks

Insert a prerequisite change before the current one:

```bash
jj new -B @ -m "refactor: prep work"
# ... do prerequisite work ...
jj next --edit
```

- Build a stack with one `jj new -m "..."` per part; view it with `jj log -r 'stacked'`.
- `jj next --edit` and `jj prev --edit` move to the child or parent change and edit it.

## Workspaces

Use a second workspace when the working copy holds active work that a new task must not touch.

```bash
jj workspace add ../<name> -r @-
# ... work and commit in ../<name>, then move the bookmark ...
jj rebase -s <oldest-local-change> -d <bookmark>   # in the first workspace, to build on the result
jj workspace remove <name>
```

- `-r @-` starts from the parent of the active work. Without `-r`, the workspace starts from the last published commit and leaves out unpushed ones.
- Ignored files, such as dependencies, builds, and `.env`, are not copied. Run the repo's setup when the task needs them.
- `jj workspace remove` keeps the commits but deletes the directory, ignored files included.

## Bookmarks

- `jj bookmark create <name> -r <rev>`, `jj bookmark move --to <rev> <name>`,
  `jj bookmark list --all`, `jj bookmark delete <name>`.
- Remote bookmarks are `<bookmark>@<remote>` (for example `master@origin`), not `origin/master`.
- Do not run `jj git push --all` unless the user asks for that scope.

## Revsets

| Revset | Meaning |
| --- | --- |
| `@`, `@-`, `@--` | Working copy, parent, grandparent |
| `root()` | Root commit |
| `trunk()` | The remote default branch (built-in names or a repo-local override) |
| `bookmarks()` | All bookmarks |
| `mine` | `author(exact:'rich')` (repo alias) |
| `wip` | `description(glob:'wip*')` (repo alias) |
| `stacked` | `trunk()..@` (repo alias) |

The repo aliases live in `private_dot_config/jj/config.toml.tmpl`, which does not override
`trunk()`. When a repo's remote default branch is not found, run `jj trunk-sync` (`jj-sync-trunk`)
to write a repo-local override.

## Conflict Resolution

1. Run `jj status` to find the conflicted files.
2. Edit the files to resolve the conflict markers.
3. Run `jj status` again to confirm.
4. If the repo is still conflicted or the right resolution is unclear, stop and ask before more rewrites.

If the rebase itself was wrong, run `jj undo` at once.

## Recovery

- Undo the last operation: `jj undo` (best right after a mistaken rewrite). Redo: `jj redo`.
- Operation history: `jj op log`. Go back to an operation: `jj op restore <op-id>`.
- jj records every operation until garbage collection.

## Git-to-jj Mapping

| Git | jj | Notes |
| --- | --- | --- |
| `git add` | automatic | No staging area |
| `git commit` | `jj commit` or `jj describe` + `jj new` | |
| `git commit --amend` | `jj squash` | Moves `@` into `@-` |
| `git stash` | `jj new @-` | Start a sibling change; the work stays in its own change |
| `git cherry-pick` | `jj duplicate <rev> --onto @` | |
| `git branch` | `jj bookmark create` | |
| `git merge` | `jj new <a> <b>` | Merge commit with two parents |
