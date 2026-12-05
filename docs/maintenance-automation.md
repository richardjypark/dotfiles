# Dependency maintenance

GitHub prepares repository tool updates. Each machine installs merged source
through chezmoi. Native package updates remain a separate host operation.

## Background host checks

Linux Omarchy workstations use `dotfiles-update-check.timer` for read-only
checks after login and daily. The service checks the live remote default HEAD,
Arch packages, optional AUR packages, and supported seven-day source pins. It
saves a private report under
`${XDG_STATE_HOME:-$HOME/.local/state}/chezmoi-maintenance/last-update-check.txt`.
It reports incomplete checks as failures and sends a desktop notification when
action is needed. It does not fetch/rebase, apply home files, bump pins, or
install packages.

The user starts installation with `dotfiles-update` in a terminal. The command
requires `OMARCHY_PATH` and clean source matching the cached trunk, describes a blank current JJ
change without replacing an existing message, saves an external
history bundle, runs `omarchy update`, then runs trusted `czu --reviewed`.
Defer an Omarchy reboot until the command finishes. If Omarchy's first prompt
is canceled, it can still return success and allow the dotfiles step to run.
An update error stops the command. This host check does not activate the GitHub
publication schedule or replace the pin proposal and PR checks below.

## Current delivery

The workflow `safe-daily-updates` has a manual pilot. Its default dispatch
reports updates. The optional `publish=true` dispatch creates or refreshes one
pull request. It does not apply home files. The daily schedule is not enabled.
Automatic merge remains off unless its repository variable is explicitly set.

The first group contains patch updates for Neovim, jj, uv, Starship, Bun and
chezmoi. Each release must be stable and at least seven full days old. All four
Linux/macOS artifact hashes must match the exact release. New minor and major
releases are reported for review. Pi and fzf remain manual: Pi needs verified
lock integrity repair; fzf needs an immutable source or verified artifact contract.

Dependabot separately proposes weekly GitHub Actions and OpenRouter npm
updates with a seven-day routine cooldown. All GitHub Actions updates share one
proposal. The CI tools gitleaks and actionlint, which the workflows build from
`.github/tools/go.mod`, share one more. In the OpenRouter agent, the
`@openrouter/*` packages share one group
because the agent and SDK versions must move together. All other minor and
patch updates share a second group. Each other major update remains a separate
proposal for review. The `@openrouter/*` group includes majors, because each
agent major requires one SDK major (agent 1.x requires SDK `^1.5.85`). An SDK
major that no agent release accepts yet installs a second SDK copy and fails
the type check; close that proposal and wait for the agent release. Dependabot
ignores `@types/node` majors; change that major only with the Node runtime
major.

The workflow `dependabot-auto-merge` turns on automatic merge for a narrow set
of Dependabot proposals; GitHub merges them only after the four required checks
pass. It runs on `pull_request_target`, so the workflow and
`scripts/dependabot-auto-merge.py` always come from the default branch, and it
reads the proposal only as Git data. A proposal is eligible only when:

- `dependabot[bot]` opened it from this repository against the default branch;
- every commit is a verified Dependabot commit from GitHub, or a GitHub
  "Update branch" merge of the default branch;
- it changes only the OpenRouter agent `package.json` and `package-lock.json`,
  or `.github/tools/go.mod` and `go.sum` with at least one manifest, or only
  existing workflow files;
- each changed direct dependency is a patch or minor increase (a patch increase
  for 0.x), with no added or removed dependency and no other manifest edit;
- in a workflow file, the only changed lines are
  `uses: owner/repo@<sha> # vX.Y.Z` pins of GitHub-owned actions (`actions/*`
  or `github/*`): the SHA changes and the version is a patch or minor increase;
- the default branch ruleset requires the four checks with base freshness.

Everything else, including third-party actions, other workflow edits, new
workflows, majors, lockfile-only proposals and unsigned commits, stays a
manual review.

`GITHUB_TOKEN` cannot merge a change to a workflow file. For an eligible
GitHub Actions proposal, the `decide` job only reports it, and the `enable`
job turns on automatic merge with a token from the merge App. That job checks
out nothing and runs one `gh pr merge` command. When the App is not
configured, the job is skipped and the proposal stays a manual merge. The 7-day
Dependabot cooldown gives time to find a compromised release before it merges.

To configure the merge App:

1. Create a GitHub App that is separate from the publication App, and install
   it on this repository only. Grant Contents, Pull requests and Workflows
   read and write, and no other permission. Turn off its webhook. Record an
   owner and a key replacement procedure.
2. Create the `dependabot-auto-merge` environment with no reviewers, and limit
   its deployment branches to the default branch. Store the App private key
   there as the secret `DEPENDABOT_MERGE_APP_PRIVATE_KEY`.
3. Set the repository variable `DEPENDABOT_MERGE_APP_CLIENT_ID`.

Do not give workflow writes to the publication App: it publishes upstream
release content. A proposal that becomes
ineligible after a new push has automatic merge turned off again. The strict
checks still block a proposal that falls behind the default branch; use
"Update branch" or `@dependabot rebase`, and automatic merge continues.

The two Pi package directories get no version proposals; their limit is zero,
so Pi direct versions stay with the coordinated updater. Dependabot still
reports Pi alerts and tries security proposals. When Pi controls the vulnerable
package version, a proposal fails with `security_update_not_possible`, or it
bumps `@earendil-works/pi-coding-agent` in one Pi directory only. Close such a
Pi bump: the other directory and `dot_pi/agent/settings.json` keep the old
version, so the Pi pin drift check fails.

Pi releases after 1.0.0 publish no shrinkwrap, but their `package.json` sets
exact versions, such as `undici`, `minimatch` and `cross-spawn`. Fix an alert
in one of them in this order:

1. If a Pi release pins the fixed version, run `chezmoi-bump pi`. It changes
   both `package.json` files, both lockfiles and `dot_pi/agent/settings.json`
   in one change.
2. If no Pi release has the fix yet, add an `overrides` entry with the exact
   fixed version to both Pi `package.json` files. Use the newest patch release
   that passes the age rule: a new advisory can already cover an older fixed
   release. Then regenerate both lockfiles with
   `npm install --package-lock-only --ignore-scripts --omit=dev --before <cutoff>`,
   where the cutoff is three days ago. `npm ls` marks the package as
   overridden. `chezmoi-bump pi` keeps the override, so remove it in the first
   Pi update that pins the fixed version or a newer one.

Both paths must pass the three-day npm age rule of `dependency-policy`. Do not
change only the version, resolved archive and integrity of a nested lockfile
entry. With an exact pin, `npm ci` (npm 11.19, Node 24.22) then stops with
"Missing: <package>@<pinned version> from lock file", and hosts run `npm ci`
before `npm-lock-install.py`. If a Pi release publishes a shrinkwrap again,
`npm-lock-install.py --repair` installs the locked archive over the shrinkwrap
version. The Linux managed npm suites check the installed versions. A Pi
update can bring back an old version, so check the alerts after each Pi
update. Dependabot alerts and security update proposals must also be enabled
in GitHub repository settings.

When a Dependabot pull request is behind the base branch, comment
`@dependabot rebase`. Do not use the update-branch button. After another
account pushes to the branch, Dependabot stops its automatic rebases.

The `close-outdated-prs` workflow runs each day. It closes a pull request when
the base branch already contains all of its changes. It also closes a pull
request that has had no activity for 30 days. It does not close an inactive
Dependabot pull request. When such a pull request closes, Dependabot skips that
version, and a security update can stop. To keep a pull request open, add the
`keep-open` label. A manual dispatch only reports, unless you set `close` to
true.

## Source checks and credentials

Preparation uses read permissions. The existing updater performs its atomic
transaction and rollback checks. A second checker permits only the six tools'
version and platform hash fields and their matching legacy version entries.
Comments, other settings and all other source paths must stay unchanged.

The candidate passes between jobs as base64 JSON, capped at 64 KiB. It contains
the exact base, repository/run identity, file hashes and contents, release dates,
and artifact hashes. The publisher checks this data again from the same trusted
base. It stops if the remote base moves, the PR head changes, an unexpected
branch exists, or more than one routine PR is open.

The publication job installs verified tools and completes fresh release checks
before it mints the App token. It runs trusted publication code, uses explicit
changed paths and a no-reply App identity, and pushes through `dotfiles-push`.
It does not execute candidate scripts or npm packages with that token. If a
branch push succeeds but PR creation fails, a retry can recover the same run's
branch only after it verifies the App identity, parent and exact source bytes.

The `maintenance-policy` workflow uses `pull_request_target` to load trusted
base code. It reads the candidate as Git objects and runs no candidate code.
Its token has content reads and commit-status writes. It records the required
`dependency-policy` result on the candidate head, because a target workflow's
normal check run refers to the base commit. See GitHub's
[event reference](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request_target)
and [commit status API](https://docs.github.com/en/rest/commits/statuses).
The ordinary PR test matrix keeps
read permissions and receives no App key or publication token.

For App PRs and reserved maintenance branches, the policy checks patch scope,
release age and upstream artifact hashes. Other PRs retain tool integrity and
version consistency checks without the routine age or patch restriction.

For every PR, the policy also checks each changed entry in an npm lockfile with
`scripts/check-package-lock-changes.py`. The entry must name the exact public
registry tarball and a SHA-256 or SHA-512 integrity. The registry must report
the same integrity and tarball, and the release must be at least three days
old, the host default. A security fix younger than that fails the status until
it is old enough; run the job again then. New packages, install scripts, `bin`
entries, publisher changes and lost provenance are review notes in the run
summary. They do not fail the check.

## Configure the publication pilot

1. Merge the implementation through the normal protected PR path.
2. Create and install a GitHub App on this repository only. Grant contents and
   pull-request reads/writes. Leave workflow writes, administration and ruleset
   bypass ungranted. Record an owner and key replacement procedure.
3. Create the `dotfiles-maintenance` environment. Restrict deployment to the
   repository default branch. Store `DOTFILES_MAINTENANCE_APP_PRIVATE_KEY` there
   as a secret through the normal GitHub secret process. Keep the key out of
   source files and logs.
4. Set repository variables `DOTFILES_MAINTENANCE_APP_CLIENT_ID` and
   `DOTFILES_MAINTENANCE_APP_SLUG`. The slug excludes the `[bot]` suffix.
   Leave `DOTFILES_MAINTENANCE_PUBLISH` and `DOTFILES_MAINTENANCE_AUTOMERGE`
   unset during the manual pilot.
5. Enable Dependabot alerts and security update proposals. Verify that the old
   `pi-maintenance-agent.timer` and `.service` are inactive on each Linux host.
6. Run a report on the default branch. When an eligible patch exists, dispatch
   the same workflow with `publish=true`. No eligible change produces no PR.
7. Confirm that the real App PR starts ordinary checks without a workflow
   approval, gets a successful `dependency-policy` status on its current head,
   and passes Linux, macOS and gitleaks. Review and merge the pilot manually.

Use GitHub Actions, or run from an authenticated CLI:

```sh
gh workflow run safe-daily-updates.yml
gh workflow run safe-daily-updates.yml -f publish=true
```

App installation tokens are restricted to this repository and expire after one
hour. The token action revokes them at job completion. The private key remains
long-lived and needs periodic replacement.

## Activate routine updates after the pilot

The default branch ruleset requires these exact successful contexts from
GitHub Actions (since 2026-11-20): `gitleaks`, `validation (ubuntu-24.04)`,
`validation (macos-26)` and `dependency-policy`. Keep base freshness and PR
requirements active. The publisher checks those effective rules before it
requests automatic merge. macOS currently runs the core suites; the full
managed npm suites are required on Linux.

Add this trigger under `on` in `safe-daily-updates.yml` only after the pilot and
Linux writer checks pass:

```yaml
schedule:
  - cron: '23 8 * * *'
```

Then set `DOTFILES_MAINTENANCE_PUBLISH=true`. Set
`DOTFILES_MAINTENANCE_AUTOMERGE=true` only after the four required checks are
active. The writer uses one concurrency group and at most one open routine PR.
Its merge request includes the expected head commit and uses the normal rules.

Review failed runs and the last successful check time. GitHub schedules can be
delayed or disabled after inactivity. A schedule does not provide a fixed update
deadline. Security proposals have a separate review path; keep mandatory tests
and integrity checks for urgent fixes.

## Local use and recovery

After deployment of the managed command, use:

```sh
TRUST_ON_FIRST_USE_INSTALLERS=1 czu --reviewed
```

`--reviewed` accepts no additional apply arguments. It requires a clean current
change, syncs the selected source, rejects conflicts and unmerged source changes,
then runs an incremental apply and the health check. It saves a private success
receipt at `${XDG_STATE_HOME:-$HOME/.local/state}/chezmoi-maintenance/last-reviewed-update.json`
only after both succeed. Failure preserves the previous receipt. Plain `czu`
keeps its existing development behavior.

Installer trust remains explicit for each run. Several native installations use
pins as minimum versions; Homebrew and Arch can install newer versions. The
seven-day rule applies to routine source proposals, not every native package.
`czm` and `czl` keep their current behavior until approved macOS and Arch pilots
verify the later command transition. Measure unchanged-tool installs and apply
time before adding a background download timer.

On a failed proposal, keep the PR and its checks for diagnosis. On a publisher
failure, leave report mode available and stop routine publication. On a bad
merged update, use a reviewed forward fix or revert PR. Source rollback does
not undo native package upgrades or restore every host file. Preserve config
backups and prior verified binaries where the installer supports them.

## Verification limits

Offline regression tests cover source scope, artifact identity, stale data,
branch races, App commit identity, guarded push, PR failure/recovery and local
apply gates. They include real Git/jj transactions with simulated GitHub
responses. The GitHub pilot verifies actual App permissions, event behavior and
required status attachment. Approved host pilots verify real installation and
package-manager convergence. Passing offline tests does not replace those pilots.
