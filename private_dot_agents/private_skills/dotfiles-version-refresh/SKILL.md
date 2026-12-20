---
name: dotfiles-version-refresh
description: "Update pinned tool versions and external dependency references in the chezmoi dotfiles repo (private_dot_config/mise/conf.d/, .chezmoidata.toml, .chezmoiexternal.toml.tmpl). Trigger when a pin, plugin, archive, or externals refresh in that repo changes; not for version pins in other repos."
---

# Dotfiles Version Refresh

Read `references/version-map.md` first: it lists the pins that need manual edits and the scripts that read them.

## Workflow

1. mise owns the cross-platform tools in `private_dot_config/mise/conf.d/`. The daily `safe-daily-updates` workflow moves each one to the newest release in its major version that is at least seven days old and opens a pull request. `czvc` lists newer releases.
2. For a major version or an urgent fix, edit the exact version in `conf.d/`, then regenerate `mise.lock` and check it with the commands in `references/version-map.md`.
3. For the other pins (Python, Go, chezmoi, Tailscale, the Antigravity CLI, the zsh externals, and the `pi-autoresearch` commit), edit every location in `references/version-map.md` by hand.
4. Keep versions pinned and deterministic, and keep `refreshPeriod` values aligned with the current policy. Update `README.md` when user-visible behavior or commands change.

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

Run `chezmoi diff` before you finish to confirm that only the intended pins change.
