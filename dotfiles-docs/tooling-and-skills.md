# Tooling And Skills

## Local Update Commands

Project runtimes, package sets, and the optional Colima path are described in
`dotfiles-docs/developer-platforms.md`. mise selects Node and Elixir/Erlang per project;
uv remains the Python owner.

- `README.md` describes the update commands `czu`, `czl` and `czm`. `dotfiles-docs/bootstrap-and-flags.md` has the source selection and the sync steps.
- `chezmoi-health-check`: managed `~/.local/bin/chezmoi-health-check` command that reports managed files that differ, missing mise tools, new agent skills, bootstrap security flags, private file permissions, publication guards, and the Brave policy. It exits 1 when a check fails. Warnings do not change the exit status.
- `dotfiles-secret-scan`: managed `~/.local/bin/dotfiles-secret-scan` command that runs redacted gitleaks scans over full Git history, the current worktree, or staged Git changes for hook usage. It installs the pinned gitleaks version into the user cache when gitleaks is missing and Go is available.
- `dotfiles-push`: managed publisher for one explicit JJ bookmark. It checks private source paths, private names and references, outgoing commit emails, and secrets before pushing. In this repo, `jj push` starts it, and a raw push fails; see `dotfiles-docs/secrets-management.md`.
- `gh`: managed wrapper `~/.local/bin/gh` on workstations. It checks the text of a command for this repo before the real `gh` sends it, and starts the real `gh` at once for all other work. See `dotfiles-docs/secrets-management.md`.
- `jj-sync-trunk`: managed `~/.local/bin/jj-sync-trunk` helper, also exposed as `jj trunk-sync`, that detects the current repo's remote default branch and writes a repo-local `trunk()` override when jj's built-in/common trunk resolution is missing or not durable. This keeps dev/main/master projects scalable without hardcoding a global branch in chezmoi jj config.
- `private_dot_config/shell/bat.sh` sets conservative defaults for bat (`BAT_PAGER=less -RFK`, `BAT_STYLE=numbers,changes`).
- `private_dot_config/shell/alias.sh` resolves `DOTFILES_EZA_CMD` to `eza` first, then `exa`, and remaps `ls`/`ll`/`la`/`lt` in interactive shells.
- `private_dot_config/shell/alias.sh` remaps interactive `diff` to `delta` when installed (`DOTFILES_DELTA_CMD`).
- `dot_gitconfig.tmpl` configures Git pager and interactive diff filter to prefer `delta` with automatic fallback to `less`/`cat`.

Command definitions live under:

- `dot_local/bin/`
- `private_dot_config/shell/alias.sh`

## Agent Skills In This Repo

The repo keeps six skills: `jj`, `chezmoi-script-maintainer`, `chezmoi-bootstrap-operator`, `dotfiles-version-refresh`, `dotfiles-multi-agent`, and `brave-tor-policy-hardening`. Each folder has a `SKILL.md` (frontmatter `name` and `description`, then the instructions) and an optional `references/` folder that the skill loads only when needed. Clients choose a skill from its `name` and `description`; there is no separate routing list. The repo vendors no third-party skills and installs no skill externals.

### Shared Skill Tree (`~/.agents/skills/`)

`private_dot_agents/private_skills/` renders to `~/.agents/skills/`. Each client reads that one tree:

- Antigravity CLI (`agy`) discovers `~/.agents/skills` directly, with `~/.gemini` taking precedence on name collisions.
- `~/.codex/skills` → symlink to `~/.agents/skills`.
- No client gets a global copy of `AGENTS.md`. Each client reads it from the repo root, so it applies only in this repo. `run_onchange_after_95-remove-home-agent-guides.sh` removes the old `~/AGENTS.md`, `~/CLAUDE.md`, and `~/.codex/AGENTS.md` copies.

For a one-off exception to the tracked client config, use a per-run override, such as `codex -c 'projects."/path/to/repo".trust_level="untrusted"'`.

### Multi-Agent Runs

The `dotfiles-multi-agent` skill has the workflow: read-only explorers, one lead agent that plans and edits, and a fresh verifier. The agent client is the runtime, so the repo has no orchestrator of its own. The repo owns the parts that must not depend on a model:

- **Contract and evidence.** `scripts/agent-run.py` keeps `spec.json`, `evidence.json`, the logs, the diff and the verdicts in `.agent-runs/<run>/`. It names the exact file content by its Git tree id, so an edit after a check or a verdict makes that result stale. A verdict is for one id of the files and `spec.json`, so a change of the contract makes the verdict stale too. The verifier records its own verdict, and nobody can replace it. It runs only the check forms in `CHECK_FORMS`, and it gives out at most three verifier prompts in one run. A prompt counts as an attempt even if nobody records its verdict.
- **Verifier.** The fresh verifier follows `references/verifier.md` in the skill. The tree id shows whether any file changed after checks ran.
- **Review packet.** `agent-run.py packet` prints the pull request text: files, criteria with proof, checks, and what nobody verified. The `review-packet` workflow fails when the pull request changes a file outside the scope in its packet. It proves the scope only. The required checks prove the tests, and a person can edit the packet.

Each tool has a risk tier, which existing rules enforce:

| Tier | Actions | Enforced by |
| --- | --- | --- |
| Low | Read the repo, search, read CI logs | Read deny rules for credential files |
| Medium | Edit files, run tests | Sandbox, `CHECK_FORMS` |
| High | Push, open or merge a pull request, `chezmoi apply` | A request from the user, `dotfiles-push`, the `gh` wrapper, the `master` rulesets |

No workflow calls a model: that needs an API key in a public repository. All agents use the model of the session. Select a smaller model for a step only after the results show that it is good enough.

### New Agent Skills

A skill gives instructions to an agent that runs with your permissions, so treat it as code. `chezmoi-health-check` runs `chezmoi unmanaged ~/.agents/skills` and warns about each new name. It accepts links into the Omarchy package, `rex`, and the folder that Codex (`.system`) manages. It does not look inside these, and it does not check the content of a skill.

After you read a new skill and approve it, add its name on its own line to `~/.config/dotfiles/known-agent-skills.txt`. This file stays on the computer, because a name can be private.
