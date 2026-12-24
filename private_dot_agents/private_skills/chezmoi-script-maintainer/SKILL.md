---
name: chezmoi-script-maintainer
description: "Maintain `.chezmoiscripts/*` setup scripts in the chezmoi dotfiles repo. Trigger when work in that repo touches run_onchange/run_after scripts, helper-driven installer logic, or role/profile-gated tool setup behavior; not for other repos' setup scripts."
---

# Chezmoi Script Maintainer

Read `references/script-patterns.md` first.

## Rules

- Match the names and order of adjacent scripts: `run_onchange_before_*` for prerequisites, `run_onchange_after_*` for most setup, `run_after_*` only for the few steps that must run on every apply.
- Use `#!/usr/bin/env bash` and `set -euo pipefail`, then source `$HOME/.local/lib/chezmoi-helpers.sh`. It loads `chezmoi/core.sh` and `artifacts.sh`, which set `VERBOSE`, `STATE_DIR`, `vecho`, and `eecho`. Do not define them again.
- Keep scripts idempotent: a repeated `chezmoi apply` skips expensive work. Check fast (command exists, version matches) before you run an installer.
- Track one-time work with `should_skip_state` and `mark_state`. `should_skip_state` honors a forced update; use `state_exists` only when a forced update must not rerun the step.
- Gate remote installers and downloads with `require_trust_for_remote_installer` or `require_trust_for_remote_download` (`TRUST_ON_FIRST_USE_INSTALLERS=1`).
- Keep non-interactive defaults; use interactive sudo only behind `CHEZMOI_BOOTSTRAP_ALLOW_INTERACTIVE_SUDO`.
- Put shared logic in `dot_local/private_lib/chezmoi/`; a tool-specific module can use a subdirectory.
- A `run_onchange_*` script that uses the helpers includes `{{ includeTemplate "setup/helper-hashes.tmpl" . }}`, so helper edits re-trigger it. Add each new shared module to `.chezmoitemplates/setup/helper-hashes.tmpl`. `run_after_*` scripts need no hash.
- To rerun one remembered `run_onchange_*` script, use `chezmoi state delete --bucket=entryState --key="$(chezmoi target-path <source-script-path>)"`; do not clear the whole state directory.
- Update `README.md` when setup, role, or command behavior changes.

## Stop and ask

- The change needs new secret input or touches private env handling.
- An installer would become trusted or interactive by default.
- It is unclear whether the logic belongs in `.chezmoiscripts/*`, bootstrap, or version-pin data.

## Validation

```bash
for f in .chezmoiscripts/*; do
  case "$f" in
    *.tmpl) chezmoi execute-template < "$f" | bash -n ;;
    *) bash -n "$f" ;;
  esac || echo "FAIL $f"
done
for f in dot_local/private_lib/chezmoi-helpers.sh dot_local/private_lib/chezmoi/*.sh; do bash -n "$f" || echo "FAIL $f"; done
python3 tests/test_setup_recovery.py     # setup fixture, mise setup
python3 tests/test_helper_modules.py     # shared helper modules
python3 tests/test_native_installers.py  # native installer recovery
chezmoi apply --dry-run
```
