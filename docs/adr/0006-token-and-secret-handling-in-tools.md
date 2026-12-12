# Tokens never reach argv, logs, redirects, or unscanned files

- `r2-alert-agent` logs only the error class and status of a failed Telegram send, because the URL holds the bot token.
- `publish-maintenance-candidate.py` uses `gh auth git-credential` as the credential helper; the helper holds no token, and gh reads the short-lived token from its environment.
- `dotfiles-secret-scan` checks Git's index too, so a forced `git add` cannot bypass the private-file rules, and it runs the policy script from the checkout rather than an older installed copy. gitleaks directory scans include ignored files, so for a repository root it scans a snapshot of tracked and non-ignored untracked files: machine-local credentials stay private, and accidental unignored files are still scanned.
