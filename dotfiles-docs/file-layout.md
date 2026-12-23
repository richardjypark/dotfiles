# Chezmoi Source and Target Layout

This repository uses its root as the chezmoi source directory. It does not use
`.chezmoiroot`.

The map below was checked with chezmoi 2.72.1 by using:

```bash
chezmoi source-path
chezmoi managed
chezmoi target-path <source-path>
```

`.chezmoiignore` is the final authority for current host and profile exclusions.
A path can have a valid target path and still be ignored.

## Name Translation

Chezmoi encodes target properties in source names:

- `dot_foo` becomes `.foo`.
- `private_foo` becomes `foo` with private owner-only permissions.
- `executable_foo` becomes executable `foo`.
- A final `.tmpl` suffix is removed after chezmoi renders the Go template.
- Files named `run_before_*`, `run_after_*`, or `run_onchange_*` under
  `.chezmoiscripts/` are apply-time scripts. Chezmoi schedules them according
  to the prefix; they do not become managed target files.

See the official [chezmoi special-files reference](https://www.chezmoi.io/reference/special-files/)
for the complete naming and execution rules.

## Representative Source-to-Target Map

| Source path | Target or role | Current classification |
| --- | --- | --- |
| `AGENTS.md`, `CLAUDE.md` | Source-only (ignored target) | Agent guide for this repo; clients read it from the repo root |
| `ARCHITECTURE.md` | `~/ARCHITECTURE.md` | Managed architecture context |
| `dotfiles-docs/architecture-and-performance.md` | `~/dotfiles-docs/architecture-and-performance.md` | Managed documentation |
| `dotfiles-docs/file-layout.md` | `~/dotfiles-docs/file-layout.md` | Managed documentation |
| `plans/README.md` | `~/plans/README.md` | Managed planning guide |
| `dot_zshrc.tmpl` | `~/.zshrc` | Managed rendered shell config |
| `dot_tmux.conf` | `~/.tmux.conf` | Managed tmux config |
| `private_dot_config/rex/init.lua` | `~/.config/rex/init.lua` | Rex tab, session, and pane shortcuts; macOS workstation only |
| `private_dot_config/shell/alias.sh` | `~/.config/shell/alias.sh` | Managed private shell config |
| `private_dot_config/mise/modify_config.toml` | `~/.config/mise/config.toml` | Merges managed global runtime defaults; keeps other tools |
| `dot_local/bin/executable_czu` | `~/.local/bin/czu` | Managed executable |
| `dot_local/bin/executable_dotfiles-update` | `~/.local/bin/dotfiles-update` | Interactive Omarchy and reviewed dotfiles update |
| `dot_local/bin/executable_dotfiles-update-check` | `~/.local/bin/dotfiles-update-check` | Read-only background update report |
| `dot_local/bin/executable_brew-cask-audit` | `~/.local/bin/brew-cask-audit` | macOS workstation update-triggered Homebrew cask signature, plist, and socket audit |
| `dot_local/bin/executable_agent-skills-audit` | `~/.local/bin/agent-skills-audit` | Read-only report of agent skills without an approved source |
| `private_dot_config/private_dotfiles/approved-agent-skills.json` | `~/.config/dotfiles/approved-agent-skills.json` | Approved Claude and Codex skill names; private names go in the unmanaged `approved-agent-skills.local.json` |
| `private_dot_config/systemd/user/dotfiles-update-check.{service,timer}` | `~/.config/systemd/user/` | Linux Omarchy workstation check units |
| `.chezmoiscripts/run_onchange_after_92-setup-update-check.sh.tmpl` | Executed during apply; no managed file target | Enables the workstation check timer |
| `dot_local/bin/executable_quickshell-log-prune` | `~/.local/bin/quickshell-log-prune` | Removes logs of stopped Quickshell instances from the runtime directory |
| `private_dot_config/systemd/user/quickshell-log-prune.{service,timer}` | `~/.config/systemd/user/` | Linux Omarchy workstation hourly prune units |
| `.chezmoiscripts/run_onchange_after_94-setup-quickshell-log-prune.sh.tmpl` | Executed during apply; no managed file target | Enables the workstation prune timer |
| `private_Library/LaunchAgents/com.dotfiles.czclean.plist.tmpl` | `~/Library/LaunchAgents/com.dotfiles.czclean.plist` | macOS workstation weekly `czclean --yes` LaunchAgent |
| `private_dot_config/systemd/user/dotfiles-storage-cleanup.{service,timer}` | `~/.config/systemd/user/` | Linux workstation weekly `czclean --yes` timer units |
| `.chezmoiscripts/run_onchange_after_96-setup-storage-cleanup.sh.tmpl` | Executed during apply; no managed file target | Enables or disables the weekly storage cleanup agent/timer by OS and role |
| `dot_local/bin/executable_r2-alert-agent` | `~/.local/bin/r2-alert-agent` | Production alert poller: fixed repairs, delayed triage notes, model call log in `~/.local/state/r2-alert-agent/calls.jsonl`; opt-in marker `~/.config/dotfiles/r2-alert-agent.enabled`, Omarchy only |
| `private_dot_config/r2-alert-agent/{config.json,system-prompt.txt}` | `~/.config/r2-alert-agent/` | Poller settings and model prompt; host values stay in the unmanaged `local.json`, secrets in the unmanaged `credentials.env` (0600) |
| `private_dot_config/systemd/user/r2-alert-agent.{service,timer}` | `~/.config/systemd/user/` | 120 s oneshot poll units |
| `.chezmoiscripts/run_onchange_after_93-setup-r2-alert-agent.sh.tmpl` | Executed during apply; no managed file target | Enables the poll timer only while the opt-in marker exists |
| `dot_local/private_lib/chezmoi-helpers.sh` | `~/.local/lib/chezmoi-helpers.sh` | Managed shared script library |
| `dot_local/private_lib/chezmoi/{core,artifacts}.sh` | `~/.local/lib/chezmoi/` | Managed helper modules |
| `.chezmoitemplates/setup/helper-hashes.tmpl` | Source-only rendering input | Helper change detection for run-onchange scripts |
| `.chezmoitemplates/resolved-role`, `.chezmoitemplates/resolved-profile` | Source-only rendering inputs | Shared role and profile selection |
| `.chezmoiscripts/run_after_42-setup-private-skills.sh` | Executed during apply; links skills from the private repos in the unmanaged `~/.config/dotfiles/private-skills.repos` into `~/.agents/skills/` | Never replaces a real folder or a foreign link; no config file means no action |
| `private_dot_codex/modify_private_config.toml` | `~/.codex/config.toml` | Merges managed Codex keys; keeps Codex-written state |
| `dot_pi/agent/settings.json` | `~/.pi/agent/settings.json` (ignored target) | Managed keys merged by `run_after_98-pi-local-overrides`; keeps Pi-written keys |
| `private_dot_claude/modify_private_settings.json` | `~/.claude/settings.json` | Created when missing; Claude owns later edits, except unsafe permission settings are reset, the managed credential-file deny rules and the `./tests/all` auto-mode entry are kept present, the managed `skillOverrides` entries are added when missing, the old default status line moves to `statusline.sh`, a missing status line `refreshInterval` (30) and a missing `vimInsertModeRemaps` (`jk` to Escape) are added, as are missing `showThinkingSummaries`, `showClearContextOnPlanAccept`, and `maxProseWidth` (100), a new file starts with Opus 5.6 at low effort, and the retired `feedbackDrafts` key is removed |
| `private_dot_claude/hooks/executable_block-critical-rm.py` | `~/.claude/hooks/block-critical-rm.py` | Claude Code hook that blocks a recursive `rm` of critical targets in every project; `modify_private_settings.json` keeps its entry in the user settings |
| `private_dot_claude/executable_statusline.sh` | `~/.claude/statusline.sh` | Claude Code status line: host, project, branch, model and effort, context and rate limits left, and `cache cold 85k` (the tokens the next request caches again) only when the prompt cache is cold. It reads `COLUMNS`: when the line is too wide, it drops host, venv, and subdirectory, then shortens the labels (`ctx 36% │ 5h 80%`), then drops worktree and effort, and then splits into an identity line and a metrics line. The cold-cache item goes first when the metrics line is still too wide. Reset times and the 7-day limit show only at 20% left or less |
| `dot_gemini/antigravity-cli/modify_private_settings.json` | `~/.gemini/antigravity-cli/settings.json` | Created when missing; Antigravity CLI owns other keys, while `statusLine` stays stacked below the built-in status bar with `statusline.sh` |
| `dot_gemini/antigravity-cli/executable_statusline.sh` | `~/.gemini/antigravity-cli/statusline.sh` | Antigravity CLI stacked status line: right-aligned context and quota left below the built-in status bar |
| `scripts/bootstrap-omarchy.sh` | `~/scripts/bootstrap-omarchy.sh` | Managed bootstrap entry point |
| `scripts/set-chezmoi-local-data.py` | `~/scripts/set-chezmoi-local-data.py` | Saves machine-local role and profile before apply |
| `bootstrap-vps.sh` | `~/bootstrap-vps.sh` | Managed bootstrap entry point |
| `private_dot_config/mise/conf.d/{dotfiles,workstation,omarchy}.toml` | `~/.config/mise/conf.d/` | mise tool pins: every host, workstations (and servers with Pi), and Omarchy's Starship exclusion |
| `private_dot_config/mise/mise.lock` | `~/.config/mise/mise.lock` | sha256 checksums for every mise tool on nine platforms |
| `private_dot_config/mise/modify_config.toml` | `~/.config/mise/config.toml` | Removes the pinned tools and unsafe settings; keeps other user tools |
| `.chezmoiscripts/run_onchange_after_11-setup-mise.sh.tmpl` | Executed during apply; no managed file target | Installs mise and the locked tools, then removes the old tool copies |

Clones can still hold
generated files of the removed OpenRouter agent, Pi maintenance agent and Pi
CLI; `.gitignore` keeps them out of jj, and `.chezmoiignore` keeps them out of
`$HOME`.

## Repository-Only Paths

These paths remain in the source repository and do not render into `$HOME`:

| Source path | Exclusion source |
| --- | --- |
| `README.md` | `README*` in `.chezmoiignore` |
| `.github/` | Repo-only CI rule in `.chezmoiignore` |
| `.githooks/` and `.gitleaksignore` | Repo-only guardrail rules |
| `scripts/check-public-files.py` | Repo-only publication policy check |
| `scripts/refresh-mise-pins.py`, `scripts/check-mise-pins.py`, `scripts/publish-maintenance-candidate.py` | Repo-only mise pin refresh, policy check and publication |
| `tests/` | Repo-only test rule |
| `examples/`, `packages/`, and `ansible/` | Repo-only examples and package/Ansible rules |
| Dated `plans/*.md` | `plans/[0-9]*.md` rule |
| `.claude/settings.local.json` | Client-local repository configuration |
| `.claude/hooks/` | Claude Code hooks registered in `.claude/settings.local.json` |
| Generated `node_modules/`, build output, and Python bytecode | Generated-file rules |

`plans/README.md` is an exception to the dated-plan rule and is managed. The
scratch research and plan files are repository-only.

## Top-Level Ownership

### Chezmoi control data

- `.chezmoidata.toml`: canonical template data and the pins that mise does not own.
- `.chezmoiexternal.toml.tmpl`: external target definitions.
- `.chezmoiignore`: host/profile inclusion and repository-only exclusions.
- `.chezmoiremove`: explicit target removals.

### Managed home source

- `dot_*`, `private_dot_*`, and `private_dot_config/`: normal home configuration.
- `dot_local/bin/` and `dot_local/private_lib/`: managed commands and libraries.
- `dotfiles-docs/`, root agent documents, and `plans/README.md`: managed user and agent
  context, except for the exclusions listed above.

### Apply and bootstrap orchestration

- `.chezmoiscripts/`: apply-time installation and convergence.
- `scripts/` and `bootstrap-vps.sh`: first-run and maintenance entry points.
- `dot_local/private_lib/chezmoi-helpers.sh`: compatibility entry point for shared apply-script modules.

### Agent operating system

- `AGENTS.md`: canonical shared agent policy.
- `ARCHITECTURE.md`: subsystem and change-routing boundaries.
- `plans/README.md`: planning workflow.
- `private_dot_agents/private_skills/`: canonical shared skill source.
- `private_dot_codex/` and `private_dot_claude/`: client-specific rendering and
  configuration.

## Canonical Change Rules

1. Edit this source repository, not a rendered target in `$HOME`.
2. Use `private_dot_config/mise/conf.d/` for mise tool pins and `.chezmoidata.toml` for shared template values and the other pins.
3. Use `private_dot_agents/private_skills/` for shared skill changes.
4. Use `AGENTS.md` for common agent policy and `ARCHITECTURE.md` for system facts.
5. Use `README.md` for user operations even though it is repository-only.
6. Use `./tests/all` as the final non-mutating validation command.
7. Check `chezmoi target-path` and `chezmoi managed` before changing path
   classification or assuming that a source is rendered.

## Why There Is No `.chezmoiroot`

The root of this repository is deliberately the source directory. The update and
maintenance wrappers validate and pass one workspace/source path through jj and
chezmoi. Adding a nested source root would introduce a second path contract and
more wrapper logic without reducing current maintenance risk.
