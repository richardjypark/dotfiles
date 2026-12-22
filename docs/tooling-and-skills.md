# Tooling And Skills

## Local Update Commands

Project runtimes, package sets, and the optional Colima path are described in
`docs/developer-platforms.md`. mise selects Node and Elixir/Erlang per project;
uv remains the Python owner.

- `czu`: resolves a validated selected source, repairs/fetches repo-local `trunk()` via `jj-sync-trunk`, rebases the current change, and applies that same source.
- `czuf`: forced selected-source update with externals/tool refresh; it does not run broad package-manager upgrades or bump source pins.
- `czl`: Omarchy/Arch maintenance wrapper with compatible no-argument full maintenance plus `--system-only`, `--plan`, and `--verbose`. Full mode requires a clean current JJ change, atomically bumps pins, and always runs the Arch convergence apply.
- On macOS, uv setup is Homebrew-first during apply/refresh; pinned GitHub artifact install remains fallback when Homebrew is unavailable.
- `czm`: macOS maintenance wrapper with compatible no-argument full maintenance plus `--system-only`, `--plan`, and `--verbose`. Full mode requires a clean current JJ change, preserves greedy-cask upgrades, atomically bumps pins, uses JJ diff output for conditional final apply, and treats final Homebrew cleanup as warning-only housekeeping.
- `czclean`: managed `~/.local/bin/czclean` manual storage cleanup helper. It defaults to dry-run, runs conservative package-manager/temp cleanup with `--yes`, and keeps Claude history, Docker cleanup, Docker volumes, chezmoi download cache deletion, and aggressive pruning behind explicit flags.
- `czvc`: managed `~/.local/bin/czvc` command that checks pinned versions and exits non-zero when API/network errors make the check incomplete.
- `chezmoi-health-check`: managed `~/.local/bin/chezmoi-health-check` command that audits key tools, config files, bootstrap security defaults, and agent configuration safety/routing checks. It exits 1 when a check fails, so `czu --reviewed` then keeps the previous receipt. Warnings do not change the exit status.
- `dotfiles-secret-scan`: managed `~/.local/bin/dotfiles-secret-scan` command that runs redacted gitleaks scans over full Git history, the current worktree, or staged Git changes for hook usage. It installs the pinned gitleaks version into the user cache when gitleaks is missing and Go is available.
- `dotfiles-push`: managed publisher for one explicit JJ bookmark. It checks private source paths, outgoing commit emails, and secrets before pushing. Each clone can use it through a repo-local `jj push` alias; see `docs/secrets-management.md`.
- `chezmoi-rerun-script`: managed `~/.local/bin/chezmoi-rerun-script` command that clears remembered `run_onchange_*` state for a given source script so the next apply reruns it.
- `jj-sync-trunk`: managed `~/.local/bin/jj-sync-trunk` helper, also exposed as `jj trunk-sync`, that detects the current repo's remote default branch and writes a repo-local `trunk()` override when jj's built-in/common trunk resolution is missing or not durable. This keeps dev/main/master projects scalable without hardcoding a global branch in chezmoi jj config.
- Shell previews (`fzf`/`jj-fzf`) resolve `DOTFILES_BAT_CMD` to `bat` first, then `batcat` for Debian/Ubuntu compatibility.
- `private_dot_config/shell/bat.sh` sets conservative defaults when bat is available (`BAT_PAGER=less -RFK`, `BAT_STYLE=numbers,changes`).
- `private_dot_config/shell/alias.sh` resolves `DOTFILES_EZA_CMD` to `eza` first, then `exa`, and remaps `ls`/`ll`/`la`/`lt` in interactive shells.
- `private_dot_config/shell/alias.sh` remaps interactive `diff` to `delta` when installed (`DOTFILES_DELTA_CMD`).
- `private_dot_config/shell/jj-fzf.sh` prefers `delta` for interactive jj diffs, then falls back to bat/plain output.
- `dot_gitconfig.tmpl` configures Git pager and interactive diff filter to prefer `delta` with automatic fallback to `less`/`cat`.

Command definitions live under:

- `dot_local/bin/`
- `private_dot_config/shell/chezmoi.sh`
- `private_dot_config/shell/alias.sh`

## Agent Skills In This Repo

The repo keeps five skills: `jj`, `chezmoi-script-maintainer`, `chezmoi-bootstrap-operator`, `dotfiles-version-refresh`, and `brave-tor-policy-hardening`. Each folder has a `SKILL.md` (frontmatter `name` and `description`, then the instructions) and an optional `references/` folder that the skill loads only when needed. Clients choose a skill from its `name` and `description`; there is no separate routing list. The repo vendors no third-party skills and installs no skill externals or Claude Code plugins.

### Shared Skill Tree (`~/.agents/skills/`)

`private_dot_agents/private_skills/` renders to `~/.agents/skills/`. Each client reads that one tree:

- Pi discovers `~/.agents/skills` directly.
- Antigravity CLI (`agy`) discovers `~/.agents/skills` directly, with `~/.gemini` taking precedence on name collisions.
- `~/.codex/skills` → symlink to `~/.agents/skills`.
- `~/.claude/skills` → symlink to `~/.agents/skills`.
- No client gets a global copy of `AGENTS.md`. Each client reads it from the repo root, so it applies only in this repo. `run_onchange_after_95-remove-home-agent-guides.sh` removes the old `~/AGENTS.md`, `~/CLAUDE.md`, and `~/.codex/AGENTS.md` copies.

This repo also tracks a project-local Claude policy file at `.claude/settings.local.json` (AGENTS.md, Client config). It holds the rules that must not depend on the model. Deny and ask rules win over the broad `Bash(git:*)`, `Bash(jj:*)`, and `Bash(chezmoi:*)` allows (deny, then ask, then allow), and Read deny rules also go to the sandbox, so a test script or dependency cannot read those files either. That holds only for anchored patterns (`**/*.env`, `~/.ssh/id_*`, `//abs/path`, `/project/path`): a bare pattern such as `*.env` binds the Read tool but not the sandbox, and the sandbox ignores `!` exceptions, so it also blocks `.env.example`. `test_read_deny_rules_use_forms_the_sandbox_enforces` checks the form. The PreToolUse hook `.claude/hooks/backup-before-risky.py` bundles the repo to `~/.local/state/dotfiles-backups/` (newest 10 kept, owner-only permissions) before `./tests/all`, `chezmoi apply|update|init` (not with `--dry-run`), and setup scripts. The `chezmoi apply *` ask rule still prompts for a dry run, because no allow rule can override an ask rule. It records uncommitted and untracked files under `refs/dotfiles-backup/working-tree`, and exits 2 to block the command if the bundle fails. To restore it, run `git fetch <bundle> refs/dotfiles-backup/working-tree` in a new repo, then `git checkout FETCH_HEAD`; `git clone` does not copy that ref.

Hooks run outside the sandbox, so a hook may run only files that sandboxed commands cannot change: `.claude/hooks/` and git with its `.git/config`. The sandbox can write `.githooks/`, which this clone's `core.hooksPath` names, so the backup hook runs every git call with `core.hooksPath=/dev/null` and `core.fsmonitor=false`. That rules out a hook that runs `scripts/comment-ratchet.py` after each edit, or that calls `jj` (its repo config is writable from the sandbox). `./tests/all` and CI still run the ratchet. There is no Stop hook for `./tests/all` for the same reason, and because the suite is slow. `autoMode` settings are read only from user or managed settings, not from this file, so `private_dot_claude/modify_private_settings.json` keeps one `autoMode.allow` entry in `~/.claude/settings.json` that lets auto mode run this repo's `./tests/all`; it also keeps the credential-file Read deny rules there, so they hold in every project. A new `autoMode.allow` list starts with `$defaults`, and entries you add yourself stay.

Claude Code sends the name and description of each skill it can start on every request, so skills you never use still cost tokens. `private_dot_claude/modify_private_settings.json` adds a `skillOverrides` entry of `user-invocable-only` to `~/.claude/settings.json` for each skill in its `$managedSkillOverrides` list that the file does not name yet: the skills that sync from claude.ai (`anthropic-skills:*`, such as the widget builders and the morning brief) and bundled skills that this setup does not use. Claude no longer sees them, and `/name` still runs them. To give Claude one of them again, set its entry to `on`; apply keeps a state you set. `claude-api` stays visible because `/doctor prompt-audit` hands off to it. The Claude Code skills docs say that the `/skills` menu saves to `.claude/settings.local.json`, which this repo tracks, so set states in `~/.claude/settings.json` instead. `claude -p /context` lists the skills in the listing and their token cost without a model call.

For a one-off exception to the tracked client config, use a per-run override, such as `codex -c 'projects."/path/to/repo".trust_level="untrusted"'` or `claude --settings /path/to/settings.json --setting-sources user,project,local`.

### Agent Skills Audit

A skill gives instructions to an agent that runs with your permissions, so treat it as code. `agent-skills-audit` checks each skill in `~/.agents/skills`, and in Pi's own `~/.pi/agent/skills`, by its source. It runs no skill code and makes no network call. It does not follow links inside a skill, so a link cannot lead it to a private file such as an SSH key. `chezmoi-health-check` runs it too.

| Source | Failure | Notice |
| --- | --- | --- |
| This repo | Any difference from `private_dot_agents/private_skills/`, which includes a source edit that is not applied yet, and a file that the source no longer has (chezmoi does not remove it) | Skill not installed |
| Omarchy package | Link to another place, or files that your account can write | Broken link |
| Codex (`.system/`), Claude (`synced/`) | A skill whose name is not in the approved list | Content differs from the baseline, or a file that is not part of a skill |
| Private repos | Link outside a configured checkout, or a checkout with local changes | New commit, or a change in the names of the files that Git ignores |
| Anything else | A `SKILL.md`, a loose `.md` file, a link to a folder, or a folder that cannot be read | Other files, and folders without a `SKILL.md`. An empty folder is not reported |

- Exit codes: 0 for no failure, 1 for a failure, and 2 for an incomplete check, such as a file that cannot be read. An error in one skill does not stop the other checks, and a failure wins over an incomplete check. `--accept` also gives 2 when it does not save the baseline.
- To approve a new vendor name, add it to `private_dot_config/private_dotfiles/approved-agent-skills.json` in a pull request. Put the name of a private claude.ai skill in the unmanaged `~/.config/dotfiles/approved-agent-skills.local.json`, which has the same format.
- The baseline is optional. Without it, the audit checks names and sources only, and it does not read vendor files. To accept changed content, run `agent-skills-audit --accept` in a terminal. It lists the new and changed content first (at most 8 files for each skill), and it saves nothing when the check is incomplete. The baseline is `~/.local/state/dotfiles/agent-skills-baseline.json`; if it is damaged, delete it and run the command again. `--accept` does not clear a failure. Agents must not run it.
- The marks `script`, `executable`, `binary`, `node_modules`, `unreadable`, and `link leaves the skill` show what to read first. They do not prove that a file is malware.
- `.trash/` holds skills that were removed from the tree. Claude Code 2.1.354, Codex 0.177.4, and Pi 1.10.0 did not load skills from its subfolders in a test, so these are notices. Claude Code did load `.trash/SKILL.md`, so that file is a failure. Antigravity CLI was not tested.

Limits: the audit finds a bad skill only after the install, so the skill can already have run. A program with your permissions can change the baseline, the local list, or the command. The audit does not cover plugins, Pi packages, skills in `~/.gemini`, or the skill folders of other projects. The sandbox and the credential deny rules stay the main protection.
