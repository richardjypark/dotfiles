# github.com/richardjypark/dotfiles

Dotfiles managed with [chezmoi](https://github.com/twpayne/chezmoi).

## Fresh Machine Install

### Omarchy / Arch (personal machine or server)

```bash
sudo pacman -S --noconfirm --needed chezmoi git curl
chezmoi init richardjypark
```

Run role bootstrap:

```bash
# Personal workstation
~/.local/share/chezmoi/scripts/bootstrap-omarchy.sh --role workstation

# Personal server
~/.local/share/chezmoi/scripts/bootstrap-omarchy.sh --role server
```

For server hardening (after confirming Tailscale SSH access):

```bash
sudo ~/.local/share/chezmoi/scripts/server-lockdown-tailscale.sh
```

Run that command from a working Tailscale SSH session as the non-root operator.
It deletes a public `allow` or `limit` rule for the SSH port. If another public
SSH rule stays, it stops and restores the old settings.
Keep it open, start a new Tailscale SSH session, and confirm within five minutes:

```bash
sudo ~/.local/share/chezmoi/scripts/server-lockdown-tailscale.sh --confirm
```

The local timer restores the prior SSH and UFW configuration if confirmation
does not arrive. If the timer fires while `--confirm` runs, the two take turns
on one lock: a confirmation that gets the lock first keeps the lockdown, and a
rollback that gets it first makes `--confirm` report that no lockdown is
pending. For the personal-cloud nftables path, first run
`scripts/setup-personal-cloud-tailscale.sh`, set the tailnet SSH policy, and
verify a new Tailscale SSH session. Run it with `--lockdown` from that session,
then run it with `--confirm` from another new session within five minutes.
Keep the first session open and do not restart the server before confirmation.
The rollback timer and its saved files are in `/run` and do not survive a restart.

### Debian / Ubuntu VPS

Clone and run as root on a fresh VPS. Set `USERNAME` to the intended non-root
administrator and install a public key for that user before this command, or
use `COPY_ROOT_AUTH_KEYS=1` when root already has a usable authorized key.

```bash
git clone https://github.com/richardjypark/dotfiles.git ~/.local/share/chezmoi
cd ~/.local/share/chezmoi
USERNAME=rich DOTFILES_REPO="https://github.com/richardjypark/dotfiles.git" TRUST_ON_FIRST_USE_INSTALLERS=1 bash ./bootstrap-vps.sh
```

### macOS (workstation)

```bash
brew install chezmoi git curl
chezmoi init --apply richardjypark
TRUST_ON_FIRST_USE_INSTALLERS=1 chezmoi apply
```

Bootstrap saves `role=server` and `profile=standard` in the active local
chezmoi config before the first apply. Omarchy bootstrap saves the selected
role and `profile=omarchy`. Later plain applies use those saved values.
Nonempty `CHEZMOI_ROLE` and `CHEZMOI_PROFILE` values override them for one run;
`standard` explicitly keeps the regular shell targets on a host with Omarchy.

mise is the one installer for the cross-platform command-line tools. Every
host gets jj, Neovim, ripgrep, Starship, uv, and fzf
(`private_dot_config/mise/conf.d/dotfiles.toml`). Workstations also get Node,
pnpm, yarn, Bun, Codex, and Claude Code (`conf.d/workstation.toml`).
`private_dot_config/mise/mise.lock` holds a sha256 checksum for each tool on
nine platforms, and mise refuses a download that does not match. Global tools
run in locked mode (`locked = true`, `locked_scopes = ["global"]` in
`conf.d/dotfiles.toml`): `mise install` takes each version and download URL
only from `mise.lock`, never from the GitHub API, and fails for a global tool
that has no lock entry. Those are the URLs that `dependency-policy` checks.
Project tools are not affected. Locked scopes need mise 2026.9.1 or later; an
older mise also locks project tools. Omarchy keeps its own Starship. Put a
personal global tool in a project `mise.toml`: a tool added with `mise use -g`
changes the managed lock, and chezmoi then reports drift. Do not
`chezmoi re-add` that lock: this repo is public.

Projects choose their own Node and Elixir/Erlang versions with mise; uv owns
Python. See [developer platforms](dotfiles-docs/developer-platforms.md) for the
mixed-monorepo example, package sets, lint checks, and the optional free
Colima path. Servers skip the workstation tools. Each apply deletes Node
versions that no mise config selects, unless a `~/.local/bin` link still uses
one.

Interactive shells keep a reachable inherited SSH agent, including forwarded
agents with no loaded keys. macOS uses the session agent when available; Linux
starts one reusable local OpenSSH agent when needed. Set `DOTFILES_SSH_AGENT=gpg`
locally only when your GnuPG agent has SSH support configured. Shell startup
does not create or replace `gpg-agent.conf`.

### Rex Server on Omarchy

On an Omarchy workstation with Rex installed, `chezmoi apply` starts the Rex
server at boot and adds a Tailscale listener. It does not restart a running
server, because a restart ends the programs in its terminals. On a new machine,
do these steps by hand: install the `rex` package, run `chezmoi apply`, reboot,
then run `tailscale serve --bg "unix:$XDG_RUNTIME_DIR/rex/serve.sock"` once.

### macOS Brave Browser Tor Policy

On macOS, `chezmoi apply` enforces a non-optional Brave Browser managed policy:
`com.brave.Browser` `TorDisabled=true`. The repo intentionally has no
role/profile/env opt-out for this control; re-run `chezmoi apply` with sudo
available if `chezmoi-health-check` reports policy drift.

## Update Commands

| Command | What it does | When to use |
| --- | --- | --- |
| `czu` | Gets the latest dotfiles, moves local work onto them, and applies them. It stops before the apply when local work has a conflict. Other arguments go to `chezmoi apply`. | Each time you want the latest dotfiles. If an installer asks for trust, use `czl` or `czm`, or set `TRUST_ON_FIRST_USE_INSTALLERS=1`. |
| `czl`, `czm`, `czu --all` | Three names for one full update: `czu` with trusted installers, fresh externals and `--force`, then `mise install`, the system update (Omarchy, pacman or Homebrew) and the weekly check of GitHub text. It does not change pins. | Routine update of a computer. `--force` overwrites local edits of managed files. |
| `quickshell-log-prune` | Deletes the `$XDG_RUNTIME_DIR/quickshell/by-id/` folders and logs of Quickshell instances that `qs list --all` does not report as live and that are older than 10 minutes. Deletes nothing when `qs list` fails. | Runs hourly from `quickshell-log-prune.timer` on Linux Omarchy workstations, so old shell logs cannot fill the small runtime tmpfs. |
| `chezmoi-health-check` | Managed helper in `~/.local/bin/chezmoi-health-check`: reports managed files that differ, missing mise tools, new agent skills, bootstrap security flags, private file permissions, publication guards, and the Brave policy. It exits 1 when a check fails. | Run after bootstrap/apply or when debugging local drift. |
| `dotfiles-secret-scan` | Managed helper in `~/.local/bin/dotfiles-secret-scan`: runs redacted gitleaks scans over full Git history, the current worktree, or staged Git changes. It installs the pinned gitleaks version into the user cache when needed and Go is available. | Check for leaked secrets, personal access tokens, private keys, and credential-like values before publishing dotfiles changes. |
| `dotfiles-push --bookmark NAME [--remote NAME] [--dry-run] [--no-name-list]` | Checks private source paths, private names and references, outgoing commit emails, and secrets before pushing one exact JJ bookmark. | Publish this repository. `chezmoi apply` sets up the Git hooks and `jj push`, and a raw push fails. See [secrets management](dotfiles-docs/secrets-management.md). |
| `gh` | Managed wrapper in `~/.local/bin/gh` on workstations: for a command that sends text to this repo, it checks the text for private names before the real `gh` starts. All other commands start the real `gh` at once. | Use `gh` as usual. `gh pr create` for this repo needs `--head`. |
| `jj-sync-trunk` / `jj trunk-sync` | Managed helper in `~/.local/bin/jj-sync-trunk`: detects the current repo's remote default branch and sets a repo-local `trunk()` override when jj's built-in/common trunk resolution is missing or not durable. | Fix or verify per-repo jj trunk behavior without hardcoding `dev`, `main`, or `master` globally. |

`cz*` commands are installed in `~/.local/bin` and do not rely on shell aliases.
Aliases in `~/.config/shell/alias.sh` are convenience shortcuts only.
Repo-managed `jj fetch` is intentionally quiet (`jj git fetch --quiet`); run raw `jj git fetch` when you want rebase/abandon diagnostics.

If a disk becomes full, `npm cache clean --force` and `uv cache clean` free the
largest caches. They fill again when you use these tools.

Maintenance mode contract:
- Only the daily GitHub workflow changes pins. It moves each mise tool to the newest release in the same major version that is at least seven days old. When `DOTFILES_MAINTENANCE_PUBLISH=true`, it opens one pull request through a scoped App and the protected PR path. See [maintenance automation](dotfiles-docs/maintenance-automation.md) for setup, tests and activation gates.
- `CHEZMOI_SOURCE_DIR` selects another source folder. If it is not set, `czu` uses `chezmoi source-path`.

### Update an Omarchy computer

Run `czl`. Keep its password and migration prompts visible. If Omarchy offers a
reboot, defer it until the command prints `Update complete`. A failed step stops
the steps after it. Pin updates arrive as pull requests from the daily workflow;
`czl` installs the pins that are merged. GitHub merges these routine pull
requests after the required checks pass; see
[maintenance automation](dotfiles-docs/maintenance-automation.md).

### Sync a jj Repo to Its Remote Default Branch

Use this branch-agnostic one-liner to fetch `origin`, detect its current default
branch (`master`, `main`, `dev`, or another name), and start a clean working-copy
commit from the updated remote trunk:

```bash
jj trunk-sync --remote origin && jj new 'trunk()'
```

`jj trunk-sync` updates the repo-local `trunk()` definition when needed. `jj new`
then leaves any previous local changes safely in their existing jj changes instead
of replaying or discarding them. To intentionally preserve and replay the current
local stack on the updated trunk, use `jj rebase -b @ -d 'trunk()'` instead; that
operation can produce conflicts.

Shell tool behavior:
- Interactive shell aliases map `ls`/`ll`/`la`/`lt` to `eza` (or `exa` fallback) when installed.
- Interactive shell aliases map `diff` to `delta` when installed.
- Git pager and interactive patch diff filtering prefer `delta` and fall back to `less`/plain output when missing.

## Role + Profile Matrix

| Dimension | Value | Effect |
| --- | --- | --- |
| `CHEZMOI_ROLE` | `workstation` | Full personal workstation toolchain. |
| `CHEZMOI_ROLE` | `server` | Server-focused setup, skips workstation-only tooling. |
| `CHEZMOI_PROFILE` | `omarchy` | Manage `.zshenv` and `.zshrc` so zsh has mise tools on `PATH`, without a Herdr auto-start; keep local Omarchy terminal settings. Only a host with Omarchy gets the Hyprland files. |
| `CHEZMOI_PROFILE` | `standard` | Keep standard managed shell/terminal targets. |

| Optional tool | Server default | Opt-in marker | Runtime |
| --- | --- | --- | --- |
| Private skills | Same as workstation | `~/.config/dotfiles/private-skills.repos`: one `<git-url> [<checkout-dir>]` per line | Git; clones to `~/.local/share/private-skills/<repo>` by default, links each `skills/<name>/` into `~/.agents/skills/`, pulls only on a forced update (`czl` or `czm`) |

Examples:

```bash
CHEZMOI_ROLE=server chezmoi update
CHEZMOI_PROFILE=omarchy chezmoi update
CHEZMOI_ROLE=server TRUST_ON_FIRST_USE_INSTALLERS=1 chezmoi apply
```

## Optional Private Bootstrap Inputs

Create a local untracked env file for machine-specific values:

```bash
mkdir -p ~/.config/dotfiles
cp ~/.local/share/chezmoi/scripts/bootstrap-private-env.example ~/.config/dotfiles/bootstrap-private.env
chmod 600 ~/.config/dotfiles/bootstrap-private.env
$EDITOR ~/.config/dotfiles/bootstrap-private.env
```

### Partly managed agent configs

Codex, mise, and Claude Code write their own state to their config files,
so `chezmoi apply` sets only the tracked keys and keeps all other keys:

| Target | Source | Kept |
| --- | --- | --- |
| `~/.codex/config.toml` | `private_dot_codex/modify_private_config.toml` | Hook trust records, TUI notices, other projects |
| `~/.config/mise/config.toml` | `private_dot_config/mise/modify_config.toml` | Tools that `conf.d` does not pin, such as `jq`; a pinned tool, such as Omarchy's `claude = "latest"`, is removed |
| `~/.claude/settings.json` | `private_dot_claude/modify_private_settings.json` | All keys other than the managed safety rules and the retired `feedbackDrafts`; missing interface defaults are added |
| `~/.gemini/antigravity-cli/settings.json` | `dot_gemini/antigravity-cli/modify_private_settings.json` | All keys (including `colorScheme` and `usageIndicators`) other than the managed `statusLine`, `title`, and safety rules |
| `~/.gemini/config/hooks.json` | `dot_gemini/config/modify_hooks.json` | All hooks other than `sandbox-first` and `block-critical-rm`, plus the `enabled` value of `sandbox-first` |

- A file that already has the tracked values is not written again, and
  `chezmoi status` stays clean. A new file gets the tracked text with its comments.
- Safety keys are removed at any depth: Codex `approval_policy = "never"`,
  `sandbox_mode = "danger-full-access"`, and `dangerously_*` or
  `bypass_hook_trust` set to `true`; mise `settings.trusted_config_paths` and
  `settings.yes = true`; Claude `skipDangerousModePermissionPrompt = true`
  (set back to `false`), `enableAllProjectMcpServers = true`,
  `permissions.defaultMode = "bypassPermissions"`, and the blanket
  `permissions.allow` rules `Bash`, `Bash(*)`, and `Bash(:*)`; Antigravity CLI
  `toolPermission` set to `"always-proceed"` or `"turbo"`, and blanket
  `permissions.allow` rules (`command`, `command(*)`, `unsandboxed`,
  `unsandboxed(*)`, `read_file(*)`, `write_file(*)`) alongside managed
  credential-file `read_file(...)` and destructive-command `command(...)` rules
  in `permissions.deny`. For a one-time
  exception, use a per-run flag such as `codex --sandbox danger-full-access`,
  `claude --dangerously-skip-permissions`, or
  `agy --dangerously-skip-permissions`.
- To stop managing a Codex or mise key, move its dotted path to `$retired` in
  the template, so apply also deletes it from existing files.
- An invalid TOML or JSON file stops `chezmoi apply` with an error that names
  the file and does not change it. Move the file away (for example to
  `config.toml.bad`) and apply again.
- Omarchy's `~/.local/bin/claude` wrapper stays, but the mise shims come
  before `~/.local/bin` on `PATH`, so `claude` runs the pinned release.

### Antigravity CLI (Google)

Workstations get Google's Antigravity CLI, `agy`, from
`run_onchange_after_36-setup-antigravity-cli.sh.tmpl`. Servers skip it.

- macOS installs the Homebrew cask `antigravity-cli`. The cask turns off the
  CLI's own updates, and `czm` upgrades it with the other casks.
- Linux installs the pinned official release from
  `storage.googleapis.com/antigravity-public` (checksum in `.chezmoidata.toml`
  `[pinned.antigravity_cli]`) to `~/.local/share/antigravity-cli/`, behind a
  `~/.local/bin/agy` wrapper that sets `AGY_CLI_DISABLE_AUTO_UPDATE=true`.
  It needs `TRUST_ON_FIRST_USE_INSTALLERS=1`.
- Setup does not run `agy install`, because chezmoi owns the shell startup files.
- `dot_gemini/antigravity-cli/modify_private_settings.json` keeps `statusLine`
  pointing at `~/.gemini/antigravity-cli/statusline.sh` with
  `stack_with_default: true`, keeps `title` pointing at
  `~/.gemini/antigravity-cli/title.sh`, removes `toolPermission` bypasses and
  blanket `permissions.allow` rules, and keeps credential-file and
  destructive-command deny rules (root privileges, disk/wipe tools, and
  destructive Git commands) while preserving user-added deny rules and all
  other CLI settings (including themes). The status line prints
  right-aligned context and quota remaining with always-on 5-hour reset times,
  7-day low warnings and underused-pace notices, and narrow-terminal compaction.
  The title script shows approval alerts, working state, workspace, and
  conversation title.
- `dot_gemini/config/modify_hooks.json` keeps the `sandbox-first` and
  `block-critical-rm` hooks. Auto mode sends each command that asks to leave
  the sandbox to a Gemini safety review, and asks you when that review fails,
  for example when the Gemini quota is used up. `sandbox-first` runs basic read
  commands (such as `sed -n`, `grep`, `ls`, and `git status`) in the sandbox
  instead, so they need no review. The same command sent again within two
  minutes, and all other commands, get the normal review. To turn
  `sandbox-first` off, set `"enabled": false` on it in
  `~/.gemini/config/hooks.json`. `block-critical-rm` blocks recursive `rm` of
  critical or overly broad targets (root, system directories, home, top-level
  home entries, `~/.ssh`, `~/.gnupg`, active workspaces, the dotfiles repo, and
  `.git`/`.jj`) in every project and stays active on every apply.
- Sign in once: run `agy` in a terminal and choose Google sign-in (Google AI
  Pro and Ultra work). The CLI keeps the sign-in in the system keyring.
  Then `agy -p "<prompt>" --output-format text` runs one prompt without a TTY,
  so another agent can call it. Do not copy its sign-in into other tools;
  Google's terms forbid that.

## Script Contract

Setup scripts under `.chezmoiscripts/` are expected to:

1. Load `chezmoi-helpers.sh` through the shared loader. Before-scripts use the selected source checkout; after-scripts use the deployed copy.
2. Stay idempotent across repeated `chezmoi apply` runs.
3. Stay quiet by default (`vecho` for verbose detail, `eecho` for essential output).
4. Use state markers under `~/.cache/chezmoi-state`.
5. Gate remote installers/downloads behind `TRUST_ON_FIRST_USE_INSTALLERS=1`.

The compatibility helper loads small `core` and `artifacts` modules
from `~/.local/lib/chezmoi/`. A failed quiet command prints its captured error
and keeps its exit status. A state marker is written only after a tool passes
its readiness check. Release installers stage and check a new binary before
they replace the old one. The helper checksum in each `run_onchange` script makes a helper
change trigger that script again. `run_after` scripts run on each apply.

See `dotfiles-docs/architecture-and-performance.md` for implementation details.

## Advanced Docs

- `ARCHITECTURE.md`
- `plans/README.md`
- `dotfiles-docs/file-layout.md`
- `dotfiles-docs/bootstrap-and-flags.md`
- `dotfiles-docs/architecture-and-performance.md`
- `dotfiles-docs/tooling-and-skills.md`
- `dotfiles-docs/secrets-management.md`
