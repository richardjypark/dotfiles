# Version Map

Use this map to propagate version bumps safely.

## Pins That mise Owns

`private_dot_config/mise/conf.d/dotfiles.toml` (every host) and `conf.d/workstation.toml` (workstations) pin exact versions. `private_dot_config/mise/mise.lock` holds a sha256 checksum for each tool on nine platforms. The daily workflow runs `scripts/refresh-mise-pins.py` and updates both. After a manual version edit, run these commands from the source root with the sandbox off (mise needs TLS):

```bash
env $(env | awk -F= '/^MISE_/{print "-u " $1}') MISE_CONFIG_DIR="$PWD/private_dot_config/mise" MISE_LOCKFILE_AUTO_PRUNE=true mise lock --global <tool>...
python3 scripts/check-mise-pins.py --source . --base master
```

Name only the tools you changed, so the other entries stay byte-identical. Do not pass `--platform` to `mise lock`: `mise install` adds the missing default platforms, and the managed lock then drifts.

## Pins That Need Manual Edits

- `.chezmoidata.toml`
  - `python.version`
  - `[pinned.go]`
  - `[pinned.chezmoi]` (the prerequisites minimum and the CI install) and `[pinned.tailscale]`, each with its release SHA-256 values
  - `[pinned.hermes_agent]` `version`, `ref`, `repo_url`, `branch`, and `extras`
  - `[pinned.antigravity_cli]` `version`, `build`, `linux_x86_64_sha256`, and `linux_arm64_sha256` (Linux only; macOS follows the Homebrew cask `antigravity-cli`). Read `https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests/linux_amd64.json` and `linux_arm64.json`: each `url` holds `<version>-<build>`. Download both tarballs, confirm each SHA-512 equals the manifest `sha512`, then pin the SHA-256 of each file.
- `.chezmoiexternal.toml.tmpl`
  - Oh My Zsh archive commit URL and the zsh-syntax-highlighting and zsh-autosuggestions tags
- `pi-autoresearch` commit
  - `PI_AUTORESEARCH_SOURCE` in `.chezmoiscripts/run_onchange_after_11-setup-mise.sh.tmpl` and the `packages` entry in `dot_pi/agent/settings.json`.
- Project-specific Erlang, Elixir, Node, and package-manager versions belong in each project's `mise.toml`.
- `.github/workflows/*.yml`
  - `go-version` follows the `[pinned.go]` minor line, every workflow sets top-level `permissions: {}`, secret-bearing workflows use only GitHub-owned actions, and any `jdx/mise-action` pins share one commit. `tests/test_ci_versions.py` checks these rules.
  - PyYAML in `repository-validation.yml` has no updater. Bump `PYYAML_VERSION` and `PYYAML_SHA256` together; take the sdist SHA256 from the PyPI JSON API (`https://pypi.org/pypi/PyYAML/<version>/json`).
- `.github/tools/ci-binaries.toml`
  - Checksum-pinned Linux `x86_64` release tarballs for CI (`mise` in `safe-daily-updates.yml` and `zizmor` in `repository-validation.yml`), installed by `scripts/install-ci-binary.py`. Choose releases at least seven days old and verify each tarball SHA-256 before bumping.
- `.github/tools/shell-test-debs.sha256`
  - The zsh, zsh-common, and ripgrep packages for the Linux CI job (Ubuntu 24.04, amd64), as `<sha256>  <file>` lines. Take each hash from the signed index with `apt-cache show <package>=<version>` on Ubuntu 24.04 amd64. A changed list changes the cache key, so the next run downloads and checks the new files.
- `dot_local/bin/executable_dotfiles-secret-scan`
  - The local gitleaks default. Set it to the `.github/tools/go.mod` version when you merge a gitleaks update.

## Pins That Dependabot Owns

`.github/dependabot.yml` proposes these updates as PRs: GitHub Actions and the CI tools gitleaks and actionlint in `.github/tools/go.mod`. `.github/tools/tools.go` keeps the CI tools direct requirements, because Dependabot does not update Go tool directives.

## Script Touchpoints

- `.chezmoiscripts/run_onchange_after_11-setup-mise.sh.tmpl`
  - Installs the locked mise tools, Python from `python.version`, and the pinned `pi-autoresearch` commit. Its hash covers the two `conf.d` files and `mise.lock`, so a pin change reruns it.
- `private_dot_config/mise/modify_config.toml`
  - Removes the pinned tools from `~/.config/mise/config.toml`. It reads their names from `conf.d`, so a new pin needs no edit here.
- `.chezmoiscripts/run_onchange_after_36-setup-antigravity-cli.sh.tmpl`
  - Keep the release URL layout (`<version>-<build>/linux-x64|linux-arm/…`) aligned with `[pinned.antigravity_cli]`.
- `.chezmoiscripts/run_onchange_after_29-setup-ibkr-data-deps.sh.tmpl`
  - Keep managed Go setup aligned with `.chezmoidata.toml` `[pinned.go]`.
- `.chezmoiscripts/run_after_39-setup-hermes-agent.sh.tmpl` and `dot_local/private_lib/chezmoi/hermes/`
  - Keep the managed Hermes checkout, uv extras, local TUI patch sentinels, TUI prebuild, gateway service behavior, and public preference convergence aligned with `.chezmoidata.toml` `[pinned.hermes_agent]` and `[hermes.*]` data.

## Documentation Touchpoints

- `README.md`
  - Refresh installation, profile, and trust-flag guidance when behavior changes.

## Consistency Checks

1. The version appears in all required pin locations.
2. Rendered templates parse as valid shell/TOML.
3. `chezmoi apply --dry-run --refresh-externals` completes without template or fetch-configuration errors.
4. `chezmoi diff` shows only expected pin and documentation updates.
5. Hermes Agent bumps verify the resolved upstream commit, `pyproject.toml`/`hermes_cli.__version__`, local TUI patch sentinel lines, `hermes --version`, and a gateway service restart when enabled.
