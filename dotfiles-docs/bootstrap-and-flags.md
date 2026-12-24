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
Workstations also get `jujutsu` and `htop`.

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

## Update Command

`czu` updates the dotfiles. `czl`, `czm` and `czu --all` are the same full update; `README.md` lists its steps.

- The source is `CHEZMOI_SOURCE_DIR`, or `chezmoi source-path`. In a jj workspace, `czu` fetches from `origin` and moves the current change onto `trunk()`. In a plain Git clone, it runs `git pull --ff-only`.
- If jj cannot find the default branch, `czu` stops. Run `jj trunk-sync` (`jj-sync-trunk`) to set it.
- The sync records local edits before the fetch. It rebases with `--ignore-working-copy`, then runs `jj workspace update-stale`. If the remote rewrote trunk history, the fetch moves `@` onto `root()`. A rebase that updates the files itself would first check out that empty tree, delete the tracked files, and add every ignored file to `@`. The sync prints a warning when trunk history was rewritten; list the old local copies with `jj log -r "heads(remote_bookmarks(remote='origin').. ~ ::@)"`, and run `jj abandon` on them only after you check that they hold no needed work.
- The full update sets `TRUST_ON_FIRST_USE_INSTALLERS=1` and `CHEZMOI_FORCE_UPDATE=1` for the apply. The second flag also pulls the private skill repositories. On macOS it sets `CHEZMOI_MACOS_MAINTENANCE_MODE=1`.
- A failed step stops the steps after it. The [weekly check of GitHub text](secrets-management.md#weekly-check-of-github-text) only warns.
