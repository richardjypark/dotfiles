# Installers activate a new binary only after it works, and ~/.local/bin wins

Setup scripts replace tools on machines that are in daily use, so a failed upgrade must leave the old tool working.

- **Stage, check, then activate.** `install_checked_binary` (`dot_local/private_lib/chezmoi/artifacts.sh`) copies the new binary into the destination directory, runs it, and only then replaces the old target. mise installs each version in its own directory, so a failed install keeps the old one. The mise setup script removes old tool links only after every configured tool is installed, and only links that point into trees we managed or into Homebrew.
- **mise tools come first in PATH.** `~/.zshenv` puts the mise shims before `~/.local/bin` and Homebrew, so another copy, such as Omarchy's `claude` wrapper, cannot hide a pinned tool.
- **Package-manager installs may lag the pin.** Homebrew casks can lag Tailscale's stable release, and we do not pin a macOS Tailscale app artifact. Treat the cask like other package-manager installs: warn, mark a lag state, and retry exact-version tracking on a later apply.
- **Pins are the steady state.** `czuf`, `czm`, and `czl` run `mise install`, so each machine converges to the merged pins.
- **mise comes from a package manager.** The mise setup script installs mise with Homebrew, pacman, or, on Debian/Ubuntu, `extrepo`, because it gives a signed repository definition. Servers install only the workstation tools when Pi or the Hermes TUI is enabled.
- **Prerequisites stay cheap and tolerant.** Sudo is probed lazily so warm applies skip the probe. `jq` is essential because apply-time scripts (the Pi settings merge) need it. Interactive extras (delta, eza) are best effort, because package names vary by distro and the shell has fallbacks. `brew_install_formula` lets the caller choose a retry without `--quiet` to keep package-specific fallbacks.
- **Before-scripts load helpers from the selected source.** `run_onchange_before_*` scripts run before the home copy of the helper library updates, so `scripts/lib/load-helpers.sh` loads the helper from the chezmoi source directory.
- **The chezmoi installer can ignore `-b`.** `bootstrap-vps.sh` moves the binary from `~/.local/bin` when that happens.
