# Bootstrap And Flags

This document is the detailed reference behind the quick commands in `README.md`.

## Omarchy Bootstrap

Script: `scripts/bootstrap-omarchy.sh`

```bash
~/.local/share/chezmoi/scripts/bootstrap-omarchy.sh --role workstation
~/.local/share/chezmoi/scripts/bootstrap-omarchy.sh --role server
```

Flags:

- `--role workstation|server` (required)
- `--repo <chezmoi-repo>` (optional, default `richardjypark`)

Environment:

- `PRIVATE_ENV_FILE` (default `~/.config/dotfiles/bootstrap-private.env`)
- `TRUST_ON_FIRST_USE_INSTALLERS=1` (required for remote installer/download paths)
- `DOTFILES_REPO` (alternate repo selector)
- `CHEZMOI_DOWNLOAD_CACHE_DIR` (default `~/.cache/chezmoi-downloads`)

Base package set includes `bat`, `git-delta`, `eza`, and `gh` so preview/diff/list
replacements and GitHub CLI workflows work immediately on Omarchy hosts.

## Debian/Ubuntu VPS Bootstrap

Script: `bootstrap-vps.sh`

Expected posture:

- no passwordless sudo by default
- no root key copy by default
- no automatic remote installers unless explicitly trusted

Common env vars:

- `USERNAME`
- `DOTFILES_REPO`
- `TRUST_ON_FIRST_USE_INSTALLERS=1`
- `ALLOW_PASSWORDLESS_SUDO=1` (opt-in)
- `COPY_ROOT_AUTH_KEYS=1` (opt-in)

The bootstrap rejects `LOCK_SSH_TO_TAILSCALE=1` and `DISABLE_ROOT_LOGIN=1`.
Use `scripts/server-lockdown-tailscale.sh` from a working Tailscale SSH session
for those changes. It stages a five-minute rollback; confirm from another new
Tailscale SSH connection with `--confirm`.

Bootstrap installs `bat`, then attempts `git-delta`/`delta` and `eza`/`exa` from apt
repositories when available. Runtime shell config auto-detects command-name variants
(`bat`/`batcat`, `eza`/`exa`). The apply-time prerequisites script also installs
`jq`, which the agent status lines need.

## Role/Profile Behavior

Canonical expansion model:

1. Nonempty process `CHEZMOI_ROLE` and `CHEZMOI_PROFILE` overrides.
2. Saved `[data]` values in the active local chezmoi config.
3. Supported host detection for Omarchy, then legacy hostname fallback.
4. Defaults: `workstation` and `standard`.

Use role/profile conditions in templates/scripts before adding hostname-specific logic.

## Update Helper Commands

`czu`, `czuf`, `czl`, and `czm` are managed wrapper commands installed to `~/.local/bin`.

- `czu`/`czuf` resolve one canonical source workspace from `CHEZMOI_SOURCE_DIR`, backward-compatible `CHEZMOI_DIR`, or `chezmoi source-path`. The selected path must be an absolute existing JJ workspace root containing `.chezmoidata.toml`; resolution fails closed instead of silently using `$HOME/.local/share/chezmoi`.
- `czu`/`czuf` call `jj-sync-trunk --remote origin` for authoritative remote-head detection and durable repo-local `trunk()` repair, then rebase the current change onto `trunk()`. They do not duplicate fetch/default-branch parsing.
- The sync records local edits before the fetch. It rebases with `--ignore-working-copy`, then runs `jj workspace update-stale`. If the remote rewrote trunk history, the fetch moves `@` onto `root()`. A rebase that updates the files itself would first check out that empty tree, delete the tracked files, and add every ignored file to `@`. The sync prints a warning when trunk history was rewritten; list the old local copies with `jj log -r "heads(remote_bookmarks(remote='origin').. ~ ::@)"`, and run `jj abandon` on them only after you check that they hold no needed work.
- on Omarchy hosts, wrappers default to `omarchy` only when the process override and saved profile are empty
- `czuf` adds `TRUST_ON_FIRST_USE_INSTALLERS=1 CHEZMOI_FORCE_UPDATE=1` and applies the same selected source with `--refresh-externals --force`; it does not run broad package-manager upgrades or change pins
- `czl` is the Omarchy/Arch daily maintenance wrapper: it runs `czuf`, then `mise install` from `$HOME`, then `omarchy update` on Omarchy or `sudo pacman -Syu --noconfirm` on other Arch hosts. A failed step stops the steps after it.
- `czm` is the macOS daily maintenance wrapper: it runs `czuf` with `CHEZMOI_MACOS_MAINTENANCE_MODE=1`, then `mise install` from `$HOME`, `brew update`, and greedy cask and formula upgrades with `--yes` (Homebrew 7 asks for confirmation by default; `--yes` does not answer sudo or macOS approval prompts). `brew cleanup` runs last and warns rather than failing an otherwise successful maintenance run.
- At the end, both start the [weekly check of GitHub text](secrets-management.md#weekly-check-of-github-text). A finding is only a warning.
- `czl` and `czm` never change pins; the daily GitHub workflow does. They accept `--plan` for a non-installing preview, `--verbose` for synchronization/command traces, and `--help`. Other arguments exit 2 before any command runs.
- plan mode performs no fetch/rebase/config write, package installation, tracked-source mutation, or destination apply. It may perform network reads/cache writes while running `jj-sync-trunk --dry-run --no-fetch`, `chezmoi diff`, and read-only package checks.
