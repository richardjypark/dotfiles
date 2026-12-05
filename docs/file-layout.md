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
| `docs/architecture-and-performance.md` | `~/docs/architecture-and-performance.md` | Managed documentation |
| `docs/file-layout.md` | `~/docs/file-layout.md` | Managed documentation |
| `plans/README.md` | `~/plans/README.md` | Managed planning guide |
| `dot_zshrc.tmpl` | `~/.zshrc` | Managed rendered shell config |
| `dot_tmux.conf` | `~/.tmux.conf` | Managed tmux config |
| `private_dot_config/shell/alias.sh` | `~/.config/shell/alias.sh` | Managed private shell config |
| `private_dot_config/mise/modify_config.toml` | `~/.config/mise/config.toml` | Merges managed global runtime defaults; keeps other tools |
| `dot_local/bin/executable_czu` | `~/.local/bin/czu` | Managed executable |
| `dot_local/bin/executable_dotfiles-update` | `~/.local/bin/dotfiles-update` | Interactive Omarchy and reviewed dotfiles update |
| `dot_local/bin/executable_dotfiles-update-check` | `~/.local/bin/dotfiles-update-check` | Read-only background update report |
| `private_dot_config/systemd/user/dotfiles-update-check.{service,timer}` | `~/.config/systemd/user/` | Linux Omarchy workstation check units |
| `.chezmoiscripts/run_onchange_after_92-setup-update-check.sh.tmpl` | Executed during apply; no managed file target | Enables the workstation check timer |
| `dot_local/bin/executable_quickshell-log-prune` | `~/.local/bin/quickshell-log-prune` | Removes logs of stopped Quickshell instances from the runtime directory |
| `private_dot_config/systemd/user/quickshell-log-prune.{service,timer}` | `~/.config/systemd/user/` | Linux Omarchy workstation hourly prune units |
| `.chezmoiscripts/run_onchange_after_94-setup-quickshell-log-prune.sh.tmpl` | Executed during apply; no managed file target | Enables the workstation prune timer |
| `dot_local/bin/executable_r2-alert-agent` | `~/.local/bin/r2-alert-agent` | Production alert poller: fixed repairs, delayed triage notes, model call log in `~/.local/state/r2-alert-agent/calls.jsonl`; opt-in marker `~/.config/dotfiles/r2-alert-agent.enabled`, Omarchy only |
| `private_dot_config/r2-alert-agent/{config.json,system-prompt.txt}` | `~/.config/r2-alert-agent/` | Poller settings and model prompt; host values stay in the unmanaged `local.json`, secrets in the unmanaged `credentials.env` (0600) |
| `private_dot_config/systemd/user/r2-alert-agent.{service,timer}` | `~/.config/systemd/user/` | 120 s oneshot poll units |
| `.chezmoiscripts/run_onchange_after_93-setup-r2-alert-agent.sh.tmpl` | Executed during apply; no managed file target | Enables the poll timer only while the opt-in marker exists |
| `dot_local/private_lib/chezmoi-helpers.sh` | `~/.local/lib/chezmoi-helpers.sh` | Managed shared script library |
| `dot_local/private_lib/chezmoi/{core,artifacts,npm}.sh` | `~/.local/lib/chezmoi/` | Managed helper modules |
| `dot_local/private_lib/chezmoi/stable-release-eligibility.py` | `~/.local/lib/chezmoi/stable-release-eligibility.py` | Managed release eligibility helper |
| `dot_local/private_lib/chezmoi/npm-lock-install.py` | `~/.local/lib/chezmoi/npm-lock-install.py` | Checks installed npm versions and verifies shrinkwrap repairs |
| `dot_local/private_lib/chezmoi/hermes/` | `~/.local/lib/chezmoi/hermes/` | Managed Hermes modules |
| `.chezmoitemplates/setup/helper-hashes.tmpl` | Source-only rendering input | Helper change detection for run-onchange scripts |
| `.chezmoitemplates/resolved-role`, `.chezmoitemplates/resolved-profile` | Source-only rendering inputs | Shared role and profile selection |
| `.chezmoiscripts/run_after_39-setup-hermes-agent.sh.tmpl` | Executed during apply; no managed file target | Always-run Hermes setup |
| `.chezmoiscripts/run_after_42-setup-private-skills.sh` | Executed during apply; links skills from the private repos in the unmanaged `~/.config/dotfiles/private-skills.repos` into `~/.agents/skills/` | Never replaces a real folder or a foreign link; no config file means no action |
| `private_dot_codex/modify_private_config.toml` | `~/.codex/config.toml` | Merges managed Codex keys; keeps Codex-written state |
| `dot_pi/agent/settings.json` | `~/.pi/agent/settings.json` (ignored target) | Managed keys merged by `run_after_98-pi-local-overrides`; keeps Pi-written keys |
| `private_dot_claude/modify_private_settings.json` | `~/.claude/settings.json` | Created when missing; Claude owns later edits, except unsafe permission settings are reset, the managed credential-file deny rules and the `./tests/all` auto-mode entry are kept present, and the old default status line moves to `statusline.sh` |
| `private_dot_claude/executable_statusline.sh` | `~/.claude/statusline.sh` | Claude Code status line: host, project, branch, model and effort, context and rate limits left |
| `dot_gemini/antigravity-cli/modify_private_settings.json` | `~/.gemini/antigravity-cli/settings.json` | Created when missing; Antigravity CLI owns other keys, while `statusLine` stays stacked below the built-in status bar with `statusline.sh` |
| `dot_gemini/antigravity-cli/executable_statusline.sh` | `~/.gemini/antigravity-cli/statusline.sh` | Antigravity CLI stacked status line: right-aligned context and quota left below the built-in status bar |
| `scripts/bootstrap-omarchy.sh` | `~/scripts/bootstrap-omarchy.sh` | Managed bootstrap entry point |
| `scripts/set-chezmoi-local-data.py` | `~/scripts/set-chezmoi-local-data.py` | Saves machine-local role and profile before apply |
| `bootstrap-vps.sh` | `~/bootstrap-vps.sh` | Managed bootstrap entry point |
| `dot_local/share/pi-cli/package.json` | `~/.local/share/pi-cli/package.json` | Managed embedded application |
| `dot_local/share/pi-maintenance-agent/` | `~/.local/share/pi-maintenance-agent/` | Conditional retired application and tests |
| `dot_local/share/openrouter-agent/` | `~/.local/share/openrouter-agent/` | Conditional embedded application |

The retired Pi maintenance agent renders only on a supported Omarchy host with
its machine-local marker. The OpenRouter agent is enabled only with its machine-local
marker. Their generated dependency trees are never managed. The Pi maintenance
test is managed with its package because the managed `npm test` command invokes it.

## Repository-Only Paths

These paths remain in the source repository and do not render into `$HOME`:

| Source path | Exclusion source |
| --- | --- |
| `README.md` | `README*` in `.chezmoiignore` |
| `.github/` | Repo-only CI rule in `.chezmoiignore` |
| `.githooks/` and `.gitleaksignore` | Repo-only guardrail rules |
| `scripts/check-public-files.py` | Repo-only publication policy check |
| `scripts/check-maintenance-candidate.py`, `scripts/publish-maintenance-candidate.py` | Repo-only maintenance preparation, verification and publication |
| `scripts/check-package-lock-changes.py` | Repo-only npm lockfile policy check for pull requests |
| `tests/` | Repo-only test rule |
| `examples/`, `packages/`, and `ansible/` | Repo-only examples and package/Ansible rules |
| `evals/` and `scripts/eval-skill-routing.py` | Skill-evaluation rules |
| `docs/skill-routing-eval.md` | Skill-evaluation rule |
| Dated `plans/*.md` | `plans/[0-9]*.md` rule |
| `.claude/settings.local.json` | Client-local repository configuration |
| `.claude/hooks/` | Claude Code hooks registered in `.claude/settings.local.json` |
| Generated `node_modules/`, build output, and Python bytecode | Generated-file rules |

`plans/README.md` is an exception to the dated-plan rule and is managed. The
scratch research and plan files are repository-only.

`.chezmoiversion.toml` is currently a repository control file, not a managed
home target. Some repository readers still use it. Its separate migration is a
high-risk version-source task; do not delete it as part of layout cleanup.

## Top-Level Ownership

### Chezmoi control data

- `.chezmoidata.toml`: canonical template data and most tool pins.
- `.chezmoiexternal.toml.tmpl`: external target definitions.
- `.chezmoiignore`: host/profile inclusion and repository-only exclusions.
- `.chezmoiremove`: explicit target removals.
- `.chezmoiversion.toml`: legacy repository version manifest until its planned
  reader/writer migration is complete.

### Managed home source

- `dot_*`, `private_dot_*`, and `private_dot_config/`: normal home configuration.
- `dot_local/bin/` and `dot_local/private_lib/`: managed commands and libraries.
- `docs/`, root agent documents, and `plans/README.md`: managed user and agent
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

### Embedded applications

- `dot_local/share/pi-cli/`: managed Pi CLI package wrapper.
- `dot_local/share/pi-maintenance-agent/`: retired maintenance application and
  offline tests. Rendering remains marker- and profile-gated. The setup script
  stops the old timer and service independently of those gates.
- `dot_local/share/openrouter-agent/`: marker-gated paid-reserve application.

Each embedded application keeps its own package manifest and lockfile. Generated
dependencies and builds are not source files.

## Canonical Change Rules

1. Edit this source repository, not a rendered target in `$HOME`.
2. Use `.chezmoidata.toml` for shared template values and current canonical pins.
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
