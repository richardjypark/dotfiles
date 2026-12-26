# Architecture

This repo is the source of truth for a chezmoi-managed home directory. The design goal is predictable `chezmoi apply`: source-driven, repeatable, role-aware, and secure by default. `AGENTS.md` has the rules; this file maps the subsystems.

## System Model

1. Source files live in this repo as chezmoi templates, scripts, docs, and skills.
2. `chezmoi` renders those sources into the home directory.
3. `.chezmoiscripts/*` run around apply and install/configure tools.
4. Scripts depend on `dot_local/private_lib/chezmoi-helpers.sh` plus state markers in `~/.cache/chezmoi-state`; use `chezmoi state delete --bucket=entryState --key="$(chezmoi target-path <source-script-path>)"` when you need to invalidate one remembered `run_onchange_*` step without clearing all state.
5. Shell, jj, and helper commands are layered on top of that rendered state.

See `dotfiles-docs/file-layout.md` for the verified source-to-target map, repository-only
exclusions, and canonical ownership rules.

## Subsystems

### Bootstrap and Hardening

- Entry points: `scripts/bootstrap-omarchy.sh`, `bootstrap-vps.sh`, `scripts/server-lockdown-tailscale.sh`, `scripts/setup-personal-cloud-tailscale.sh`
- Responsibility: first-run machine setup, package bootstrapping, secure server posture
- Constraints: non-interactive by default, explicit trust gates for remote installers, role/profile saved before first apply, remote SSH restrictions staged with timed rollback and new-session confirmation

### Template Data and Externals

- Key files: `.chezmoidata.toml`, `private_dot_config/mise/conf.d/`, `private_dot_config/mise/mise.lock`, `.chezmoiexternal.toml.tmpl`
- Responsibility: version pins, template inputs, external dependency revisions
- Constraints: keep pins deterministic and refresh behavior consistent with installer logic; tracked externals use a weekly `168h` refresh unless a specific source requires another policy

### Apply-Time Setup Scripts

- Key files: `.chezmoiscripts/run_onchange_before_*`, `.chezmoiscripts/run_onchange_after_*`, and the small set of always-run `.chezmoiscripts/run_after_*` follow-up scripts
- Responsibility: install and configure tools during `chezmoi apply`
- Constraints: helper-driven, quiet by default, state-aware, role/profile aware

### Interactive Environment

- Key files: `dot_zshrc.tmpl`, `private_dot_config/shell/*`, `private_dot_config/jj/*`
- Responsibility: daily shell/editor/version-control behavior
- Constraints: preserve existing UX patterns, validate changed targets after render

### Agent Operating System

- Key files: `AGENTS.md`, `CLAUDE.md`, `plans/README.md`, `.claude/settings.local.json`, `.claude/hooks/`, `.claude/agents/`, `scripts/agent-run.py`, `private_dot_agents/private_skills/`, `private_dot_codex/`, `private_dot_claude/`, `dot_gemini/`
- Responsibility: tell agents how to plan, edit, validate, and publish in this repo, alone or in a multi-agent run
- Constraints: `private_dot_agents/private_skills/` is the one skill source tree; the client folders hold client config only (`dotfiles-docs/tooling-and-skills.md`)

## Dependency Direction

- Data/version files feed templates and scripts; prefer updating them before duplicating constants elsewhere.
- `dot_local/private_lib/chezmoi-helpers.sh` is the compatibility entry point for setup scripts. It loads `chezmoi/core.sh` and `chezmoi/artifacts.sh` relative to its own path.
- `run_onchange` templates include helper checksums. A helper edit changes their rendered content and makes chezmoi rerun them. `run_after` scripts run on each apply. Before-scripts use the selected source helper; after-scripts use the deployed helper.
- Install state is not proof of readiness. Scripts check the command and required files before they skip work. Quiet failures keep the command status and show bounded diagnostic output.
- Runtime docs (`README.md`, `dotfiles-docs/`) explain user workflows; agent docs (`AGENTS.md`, skills, `plans/README.md`) explain implementation workflows.
- Skills should reference deeper docs or references instead of duplicating long repo context.

## Change Routing

| If changing... | Inspect first | Validate with... |
| --- | --- | --- |
| Bootstrap or hardening behavior | `README.md`, bootstrap scripts, `chezmoi-bootstrap-operator` | `bash -n` on touched scripts, then `chezmoi diff` |
| `.chezmoiscripts/*` behavior | adjacent scripts, helper library, `chezmoi-script-maintainer` | `bash -n` or `chezmoi execute-template ... | bash -n`, then `chezmoi diff` |
| Version pins or externals | pin files, relevant setup scripts, `dotfiles-version-refresh` | template render checks, then `chezmoi apply --dry-run --refresh-externals` |
| Shell behavior | `dot_zshrc.tmpl`, relevant `private_dot_config/*` files | `chezmoi diff`; after an approved apply, `zsh -n ~/.zshrc` |
| Agent docs, skills, or Codex/Claude config | `AGENTS.md`, `CLAUDE.md`, `dotfiles-docs/tooling-and-skills.md`, `.claude/settings.local.json`, `private_dot_agents/private_skills/`, `private_dot_codex/`, `private_dot_claude/` | link and reference review, `tests/test_agent_instructions.py`, then `chezmoi diff` |
| Test or CI behavior | `tests/`, `.github/workflows/`, relevant production callers | focused test while editing, then `./tests/all`; CI requires every suite |

`./tests/all` does not install packages in its default local mode, and it reports a suite as skipped when its tool is absent. A cold chezmoi cache downloads the externals, so a run without network access fails those suites. CI sets `REQUIRE_ALL_TESTS=1`, so a skipped suite fails the job.

## Deep Dives

- `dotfiles-docs/file-layout.md`
- `dotfiles-docs/architecture-and-performance.md`
- `dotfiles-docs/bootstrap-and-flags.md`
- `dotfiles-docs/tooling-and-skills.md`
- `dotfiles-docs/developer-platforms.md`
- `dotfiles-docs/secrets-management.md`
