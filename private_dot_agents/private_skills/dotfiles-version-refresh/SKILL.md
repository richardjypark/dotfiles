---
name: dotfiles-version-refresh
description: "Update pinned tool versions and external dependency references for this chezmoi repo. Trigger when any tool, plugin, archive, or externals refresh behavior changes."
---

# Dotfiles Version Refresh

Read `references/version-map.md` first: it lists the pins that need manual edits and the scripts that read them.

## Workflow

1. Check what is outdated with `chezmoi-bump --check` (or `czvc`). For the routine policy (stable releases at least seven days old), run `chezmoi-bump --automatic --all --check`.
2. For the dependencies that `chezmoi-bump --help` lists, use the tool; do not edit their pins by hand. It updates every pin location and checksum, verifies the result, and rolls back on failure. Preview with `chezmoi-bump --dry-run <dep>`. Apply with `chezmoi-bump <dep>` (or `czb <dep>`); `--all` bumps every outdated dependency.
3. For other pins (Hermes Agent, Python, Go, Oh My Zsh, mise Node), edit every location in `references/version-map.md` by hand.
4. Keep versions pinned and deterministic, and keep `refreshPeriod` values aligned with the current policy. Update `README.md` when user-visible behavior or commands change.

## Hermes Agent

- Pin `.chezmoidata.toml` `[pinned.hermes_agent]` to the resolved version and exact commit `ref`.
- If the user responds to Hermes' own "Update available" banner, run `hermes update`, pin the resulting upstream `main` commit, then verify that `hermes --version` reports `Up to date`.
- The setup script reverts its own TUI patches before it checks out a new ref, and it refuses to overwrite any other local change. If apply stops with "local changes exist", inspect `git -C ~/.local/share/hermes-agent diff` before you remove anything.
- After apply, `git -C ~/.local/share/hermes-agent status --short` must show only the managed TUI patch files.
- Restart `hermes-gateway.service` when the gateway marker is enabled, so the always-on process uses the new checkout.

## Stop and ask

- The outcome needs an unpinned "latest" channel.
- It is unclear which file is authoritative for a version value.
- The refresh policy or user-facing maintenance commands would change materially.

## Validation

```bash
chezmoi execute-template < .chezmoiexternal.toml.tmpl | python3 -c 'import sys, tomllib; tomllib.loads(sys.stdin.read())'
for f in .chezmoiscripts/*.tmpl; do chezmoi execute-template < "$f" | bash -n || echo "FAIL $f"; done
chezmoi apply --dry-run --refresh-externals
```

Run `chezmoi diff` before you finish to confirm that only the intended pins change. For a Hermes Agent bump on an enabled host, and after the user approves an apply, also run `TRUST_ON_FIRST_USE_INSTALLERS=1 chezmoi apply`, `hermes --version`, and `chezmoi status --exclude scripts`.
