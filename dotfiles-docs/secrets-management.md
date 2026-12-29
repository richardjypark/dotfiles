# Secrets Management

This guide covers how to manage secrets in the chezmoi dotfiles repository.

## Current Approach: Untracked Environment Files

The repository uses untracked local files for sensitive values. This avoids committing secrets to git while keeping configuration flexible.

**Bootstrap private config:**
```
~/.config/dotfiles/bootstrap-private.env
```

These files are machine-local and never committed. Example bootstrap contents:

```bash
TAILSCALE_AUTH_KEY=tskey-auth-xxxxx
GITHUB_TOKEN=ghp_xxxxx
```

## Automated Secret Scanning

`.gitleaks.toml` keeps every default gitleaks rule (`[extend] useDefault =
true`) and adds four: `tailscale-key`, `openrouter-api-key`,
`tailnet-hostname` (private `*.ts.net` names) and `credential-url` (a URL with
a password). Each rule has an allow list for documentation placeholders.
`scripts/check-gitleaks-rules.py` builds samples at run time and proves with
the real gitleaks that each rule finds its samples and ignores the
placeholders; the `gitleaks` CI job runs it before each scan.
`tests/test_gitleaks_rules.py` checks the same without gitleaks. Do not turn
off a default rule; make a rule narrower instead. One allow list does that for
the default rule `sourcegraph-access-token`: that rule also matches any bare
40-character hex value, so every Git commit ID in a log that names a
`sourcegraph` package was a finding. Tokens with the `sgp_` prefix are still
found.

This repo checks both file names and secret values:

1. **CI trigger:** `.github/workflows/secret-scan.yml` scans the full Git
   history and checked-out worktree on pull requests, pushes to `master`, a
   weekly schedule, and manual dispatch. Other branches are scanned by their
   pull request and, before every push, by `dotfiles-push`. It also rejects
   tracked ignored files, personal email addresses and
   [private references](#private-references) in new commits. It has no list of
   the [private names](#private-names), because its logs are public. Scanner
   output is fully redacted. The default branch requires the `gitleaks` check; see
   [Publishing to master](#publishing-to-master). On the weekly schedule and on
   manual dispatch, a second job, `github-text`, runs
   `scripts/scan-github-text.py`. It scans text that exists only on GitHub with
   the same rules: issue and pull request titles and bodies, issue, review and
   commit comments, and the logs of the Actions runs of the last eight days,
   without the runs that GitHub skipped. It prints only the rule, the GitHub
   link and the line. It fails on a finding, and also when GitHub refuses a
   download after four attempts. It leaves out logs that GitHub no longer has
   and log files larger than 64 MiB.
   The secret rules do not read pull request review summaries, the wiki or
   Actions artifacts. For new text by you and your bots, the job also applies
   the rules for [private references](#private-references). A finding in a log
   needs the same steps as any leak (see
   [If a secret leaks](#if-a-secret-leaks)); then delete the run's logs.
2. **Local helper:** `dotfiles-secret-scan` runs the same redacted checks from a
   clone. Before `chezmoi apply` has rendered the helper, run the source script
   directly:

   ```bash
   # Full history + current worktree
   dot_local/bin/executable_dotfiles-secret-scan --all

   # Staged-only mode for a Git pre-commit hook
   dot_local/bin/executable_dotfiles-secret-scan --staged
   ```

`chezmoi apply` prepares the source clone on each computer:

- `core.hooksPath` starts the Git hooks in `.githooks/`.
- The push address of `origin` is `file:///use-dotfiles-push`, which does not
  exist, so a raw `git push` or `jj git push` fails. `dotfiles-push` replaces
  the address only for its own run.
- `jj push` starts `dotfiles-push` in this repo. In other repos, it is
  `jj git push`.

`chezmoi-health-check` gives a warning for a clone without this setup. Before
the first apply, use the source command:

```bash
dot_local/bin/executable_dotfiles-push --bookmark my-change --remote origin
# After the first apply:
jj push --bookmark my-change --remote origin
```

The publisher accepts one exact bookmark and a configured remote. It checks
the branch name and the files, message, author and emails of every outgoing
commit, then scans all local Git history and the worktree. An error stops the
push. Fetch the remote before publication so the outgoing-commit check uses
current remote references. `--dry-run` runs the checks and then previews the
push.

Git's pre-commit hook checks staged changes. Its pre-push hook checks outgoing
commits and scans history. Hooks prefer the current source scanner.
JJ does not run Git hooks, so only the blocked push address stops a raw
`jj git push`. Use `dotfiles-push` or `jj push`. The `jp` shortcut uses
`jj push`. CI runs after data has reached GitHub; it cannot
prevent the first publication of a secret. Push protection adds an independent
check for supported secret types.

## Publishing to master

Every change reaches `master` through a pull request. No actor can bypass the
rules, including the repository admin:

```bash
dotfiles-push --bookmark my-change --remote origin
gh pr create --base master --head my-change --fill
gh pr merge my-change --auto --merge --delete-branch
```

GitHub merges the pull request after the required checks pass. The pull
request, its check runs, and the ruleset log are the audit record, and a
`bypass` result in that log is always unexpected.

Expected GitHub settings:

- Ruleset "Protect master" (default branch): block deletion and force pushes;
  require a pull request with 0 approvals and merge commits only; no bypass
  actors. Merge commits keep the branch commit IDs, so local JJ history stays
  valid after the merge.
- Ruleset "Required checks" (default branch): require `gitleaks`,
  `validation (ubuntu-24.04)`, `validation (macos-26)`, and the
  `dependency-policy` commit status, with the branch up to date; no bypass
  actors.
- Actions policy "allow-pull-request-target-for-trusted-gates" (active):
  allow only `pull_request_target` for `maintenance-policy.yml`. From
  December 2, 2026, GitHub blocks `pull_request_target` in public repositories
  that have no Actions event policy. The workflow checks out the base commit
  and reads the pull request only as Git data, so it must stay on
  `pull_request_target`.
- Ruleset "Restrict branch writes to admins" (since 2026-12-13): block
  creation, update and deletion of every branch except `~DEFAULT_BRANCH`,
  `maintenance/routine-pins/*` and `dependabot/**/*`; the Repository admin
  role can always bypass it. The maintenance App has contents write, which
  otherwise lets it push to any branch that has no rules, such as an open
  pull request branch of the admin. With this ruleset, a stolen App key can
  write only two kinds of branch. `dependency-policy` limits the routine
  branches. It does not limit a `dependabot/**/*` branch, because it checks the
  author of the pull request and not the account that pushed. Before you merge
  a Dependabot pull request, check that Dependabot made each commit.
- Ruleset "Restrict tags to admins" (since 2026-12-13): block creation,
  update and deletion of all tags; the Repository admin role can always
  bypass it. The repository has no tags or releases.
- In GitHub ruleset patterns, `**` matches one path segment only:
  `dependabot/**` does not match `dependabot/gomod/x`. Use `**/*` for any
  depth, and test each pattern with
  `gh api 'repos/{owner}/{repo}/rules/branches/<branch>'`.
- Actions permissions (since 2026-12-13): selected actions only (actions
  that GitHub owns, and `jdx/mise-action@*`), and every action must be pinned
  to a full commit SHA. A new third-party action needs a new allowed pattern.
- Fork pull requests: workflow runs need approval for all outside
  contributors.
- Code scanning: CodeQL default setup for `actions` and `python`. Alert 1
  (`actions/untrusted-checkout/high` in `maintenance-policy.yml`) is
  dismissed as a false positive: the job checks out only the base commit and
  reads the pull request as Git data.
- Private vulnerability reporting on.
- Repository: merge commits only, auto-merge on, delete branch on merge on.
- Secret scanning and push protection on. These are free for a public
  repository. Non-provider patterns and validity checks are part of GitHub
  Secret Protection, which only an organization on a GitHub Team or
  Enterprise plan can buy. For this repository, the API accepts the request
  but leaves both off. The local and CI gitleaks scans cover generic secrets.

If `gh pr merge --auto` reports that the pull request is not mergeable just
after a push, GitHub is still computing the merge state; run the command
again. If `master` moves before the merge, rebase the change with `jj rebase`
and run `dotfiles-push` again. If GitHub Actions is down, keep the pull request
queued and retry after the checks are available. Keep both protection rulesets
active.

The [maintenance publisher](maintenance-automation.md) uses a scoped GitHub App
and the same guarded push path. Its pilot PR was merged by hand, and automatic
merge has been on since 2026-12-13. Automatic merge depends on the macOS
validation and trusted `dependency-policy` checks above; do not remove any
required check to keep the publisher running.

Check the live rules and recent rule results:

```bash
gh api 'repos/{owner}/{repo}/rules/branches/master'
gh api 'repos/{owner}/{repo}/rulesets/rule-suites?ref=refs/heads/master'
gh api 'repos/{owner}/{repo}/actions/policies'
gh api 'repos/{owner}/{repo}/rulesets'
gh api 'repos/{owner}/{repo}/actions/permissions'
```

## If a secret leaks

This repository has no validity checks, so treat every finding as a live
secret. A secret in a public repository is public from the moment of the
push, even if its pull request never merges.

1. Revoke or replace the secret at its provider first. For a GitHub App key,
   generate a new private key in the App settings, store it in the App's
   environment secret, then delete the old key.
2. The user puts the new value in the untracked env file. Agents do not edit
   env files that hold real values.
3. Check the provider's logs for use between the push and the revocation.
4. Remove the text from the tree through a normal pull request. A rewrite of
   published history needs written approval, and it does not make the secret
   private again: forks, caches and the GitHub event stream can keep a copy.
5. Close the secret scanning alert as revoked.

## Public identity and private source files

The managed Git and JJ defaults use a GitHub no-reply email address. On a
machine with a repository-local identity override, set the local Git/JJ email
to the no-reply address from GitHub Settings > Emails as well. New outgoing
commits must use a GitHub no-reply address for both author and committer.
Old commit names, emails, timestamps, file contents, and public log copies
remain public. Changing the current configuration does not remove history.

`.gitignore` covers both raw private files and common chezmoi source names,
including SSH/cloud credentials, authentication state, and shell history.
`scripts/check-public-files.py` rejects tracked files that match the ignore
rules, including files added with `git add -f`. It also checks intermediate
outgoing commits, so adding a private file and deleting it before pushing
does not pass the check. Keep intentional public exceptions explicit and narrow.

### Private names

The names of private repositories, projects, domains, hosts, clients and
accounts are only in `~/.config/dotfiles/private-names.txt`. They are not in
this repo, also not as hashes, because a short name is easy to guess. Create
the file with one name on each line:

```bash
(umask 077; printf '%s\n' blue-heron red-owl > ~/.config/dotfiles/private-names.txt)
```

- Write a separator between the words. The entry `blue-heron` finds
  `Blue_Heron`, `blue.heron`, `blue heron` and `blueheron`.
- A name needs four or more letters and digits. A name with fewer than eight
  must start a word and needs its separator: `red-owl` finds `red_owl`, but not
  `redowl`.
- A line that starts with `#` is a note.

`scripts/check-public-files.py` checks staged files before a Git commit, and
the branch name and each new commit before a push. The [gh wrapper](#the-gh-wrapper)
uses it for pull request and issue text. A finding gives the location and the
list line number, never the name. After you change the list, check the current
files:

```bash
python3 scripts/check-public-files.py --tracked
```

For a false match, change the text or make the entry longer. If the text must
stay, add an exception line: `!` and the exact longer text, such as
`!red-owl-trail`.

A list that is missing, empty, not readable, or open to other users stops the
push. chezmoi does not manage the file, so copy it to each computer from which
you publish (`scp -p`). On a computer without the list,
`dotfiles-push --no-name-list` permits one push with only the rules below, and
`gh ... --no-name-list` permits one command. The flag does not work where the
list exists. The CI job and the publication App use it.

### The gh wrapper

On workstations, `~/.local/bin/gh` is a small wrapper in front of the real `gh`.
A command that only reads, or that is for another repository, starts the real
`gh` at once. For each other command, the wrapper checks all arguments, the text
files and standard input first. If a check fails, `gh` does not start.

- `gh pr create` needs `--head BRANCH`, because without it `gh` can push the
  branch itself. The wrapper also checks the commits of that branch, which
  `--fill` uses.
- `gh pr merge` checks the title, the text, the branch name and all commits of
  the pull request. It then adds `--match-head-commit`, so that `gh` accepts only
  the checked commit. `--disable-auto` always works.
- The wrapper refuses text that it cannot read: the editor, `--web`, `--attach`,
  and commits or merges through `gh api`. It also turns off the prompts of `gh`.
  Use `--title` and `--body-file`.

Text that you type on the GitHub web page or in the mobile app has no check
before it is public. The same is true for `gh` with a full path such as
`/opt/homebrew/bin/gh`, and for a shell in which `~/.local/bin` is not in front.
`chezmoi-health-check` gives a warning for the last case.

### Weekly check of GitHub text

This check finds private names that went around the other checks. On a computer
with the list, `czm` and `czl` start it when the last complete check is six or
more days old. It reads each new title, text, comment, review, branch name and
commit on GitHub, from 2026-12-24 on. A finding is a warning with the GitHub
link. `chezmoi-health-check` repeats it until the next check, and also reports a
check that is more than eight days old. To start it at any time:

```bash
python3 scripts/scan-github-text.py --private-names
```

After a finding in a text or a comment, change the text, and delete the old
revision from its edit history on GitHub. The timeline keeps an old title, and
a name in a merged commit stays public.

### Private references

`scripts/check-public-files.py` also finds text that connects this public repo
to private systems:

- an SSH key file name with a label. Generic names such as `id_ed25519` pass.
- a complete SSH public key. A cut-off example passes.
- a link to another repository of the account.

It checks staged files before a Git commit. Before a push and in CI, it checks
the branch name and each new commit: file contents, paths, message and author.
A later commit that removes the text does not help, so change the commit that
added it. The output gives the rule and the location, never the text.

For a false match, change the text. If the text must stay, add the exact value
to the allowlist in the script in a pull request. No flag turns off these rules.

The `private_` prefix sets owner-only target permissions; it provides no
encryption or GitHub access control. `.chezmoiignore` controls which target
files chezmoi manages. Git publication is controlled by Git's index and
`.gitignore`, with the publication checks above as additional protection.

## Optional: GPG Encryption with Chezmoi

For secrets that need to travel with the repo (API keys referenced in templates, etc.), chezmoi supports GPG-encrypted files.

### Setup

1. **Create or import a GPG key:**
   ```bash
   gpg --full-generate-key  # Create new key
   gpg --list-keys           # Find your key ID
   ```

2. **Configure chezmoi to use your key:**
   Add to `~/.config/chezmoi/chezmoi.toml`:
   ```toml
   encryption = "gpg"
   [gpg]
       recipient = "your-email@example.com"
   ```

3. **Add encrypted template data:**
   ```bash
   chezmoi add --encrypt ~/.config/dotfiles/secrets.toml
   ```
   This creates an encrypted file in the source directory that chezmoi decrypts on `apply`.

### Using Encrypted Data in Templates

Create an encrypted data file (e.g., `.chezmoidata/secrets.toml.age` or `.chezmoidata/secrets.toml.asc`):

```toml
[secrets]
api_key = "sk-xxxxx"
```

Reference in templates:
```
{{ .secrets.api_key }}
```

### Workflow

```bash
# Encrypt a file
chezmoi add --encrypt ~/path/to/secret-file

# Edit an encrypted file
chezmoi edit --encrypt ~/path/to/secret-file

# Re-encrypt after GPG key change
chezmoi re-add
```

## Best Practices

1. **Never commit plaintext secrets** to the repository
2. **Use untracked env files** (`bootstrap-private.env`) for deployment-specific secrets
3. **Keep machine-local runtime configs untracked** under `~/.config/dotfiles/`
4. **Use GPG encryption** only when secrets must travel with the repo
5. **Prefer environment variables** over files for runtime secrets
6. **Rotate secrets** if you suspect the GPG key or env file was compromised
7. **Keep plaintext secrets out of Git's index.** Add raw and chezmoi source
   names to `.gitignore`. Use `.chezmoiignore` separately for target exclusions.
   A matching ignore rule does not untrack an existing file. Encrypted source
   files also need reviewed names; do not force-add an ignored private path.

## Reference

- [Chezmoi encryption docs](https://www.chezmoi.io/user-guide/encryption/)
- [GPG quick start](https://www.chezmoi.io/user-guide/encryption/gpg/)
- [age encryption alternative](https://www.chezmoi.io/user-guide/encryption/age/)
