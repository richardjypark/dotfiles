# Dependency maintenance

GitHub prepares repository tool updates. Each machine installs merged source
through chezmoi. Native package updates remain a separate host operation.

## Background host checks

Linux Omarchy workstations use `dotfiles-update-check.timer` for read-only
checks after login and daily. The service checks the live remote default HEAD,
Arch packages, and optional AUR packages. It saves a private report under
`${XDG_STATE_HOME:-$HOME/.local/state}/chezmoi-maintenance/last-update-check.txt`.
It reports incomplete checks as failures and sends a desktop notification when
action is needed. It does not fetch/rebase, apply home files, change pins, or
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

The workflow `safe-daily-updates` runs every day at 08:23 UTC and on manual
dispatch. Each run reports updates. When `DOTFILES_MAINTENANCE_PUBLISH=true`, a
run with an eligible update creates or refreshes one pull request. A
`publish=true` dispatch does the same at once. The workflow does not apply home
files. Automatic merge remains off unless its repository variable is explicitly
set.

Each run copies `private_dot_config/mise/conf.d/dotfiles.toml`,
`conf.d/workstation.toml` and `mise.lock` into a temporary mise home
(`scripts/refresh-mise-pins.py`). For each tool it asks
`mise latest <tool>@<major>`, which applies the config's
`minimum_release_age = "7d"`, so every release is at least seven days old. It
writes each newer version in the same major version, then runs
`mise lock --global` for those tools only, which records a sha256 checksum for
each of them on nine platforms. With no newer release, it changes nothing. A new
major version needs a manual change. The pins outside mise
(chezmoi, Tailscale, Go, the zsh plugins and the Antigravity CLI)
are manual changes too.

Dependabot separately proposes weekly GitHub Actions and CI tool updates with
a seven-day routine cooldown. GitHub-owned actions (`actions/*` and `github/*`)
share one proposal (`github-owned-actions`), and third-party actions share a
separate proposal (`third-party-actions`) so third-party bumps do not block
automatic merge of GitHub-owned action updates. The CI tools gitleaks and
actionlint, which the workflows build from `.github/tools/go.mod`, share one
more.

The workflow `dependabot-auto-merge` turns on automatic merge for a narrow set
of Dependabot proposals; GitHub merges them only after the four required checks
pass. It runs on `pull_request_target`, so the workflow and
`scripts/dependabot-auto-merge.py` always come from the default branch, and it
reads the proposal only as Git data. A proposal is eligible only when:

- `dependabot[bot]` opened it from this repository against the default branch;
- every commit is a verified Dependabot commit from GitHub, or a GitHub
  "Update branch" merge of the default branch;
- it changes only `.github/tools/go.mod` and `go.sum` with the manifest, or
  only existing workflow files;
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

### Pull requests that do not merge

Automatic merge waits for the four required checks on a branch that is up to
date with the default branch. Three conditions stop it:

- **No hosted runner.** GitHub can fail to give a job a runner, most often a
  macOS arm64 job. The job is cancelled with no steps, and its annotation says
  "The job was not acquired by Runner". In the runs of December 2026, a macOS
  job started in less than 10 seconds, or after approximately 5 or 10 minutes,
  or GitHub cancelled it after 15 minutes. While the job is queued, its
  annotation can report macOS arm64 capacity constraints. Do not cancel a
  queued run: the annotation of a manual cancel does not show a runner fault,
  so the automatic rerun does not start. For this reason, the required
  `validation (macos-26)` check runs on the `macos-26-intel` image, and only a
  push to the default branch tests Apple silicon. An arm64 fault thus shows
  after the merge: read the `repository-validation` run of the push. If a run was cancelled by hand, run
  `gh run rerun <run-id> --failed`. The `rerun-runner-failures` workflow
  starts when `repository-validation`, `secret-scan` or `maintenance-policy`
  completes with a failure or a cancellation. It reruns only a job whose
  annotation shows a hosted runner fault
  (`scripts/rerun-runner-failures.py`), at most two times
  for each run. It does not rerun a test failure, a run that a newer push
  cancelled, or a run of a closed pull request or of an old head commit. A
  manual dispatch with `run_id` only reports.
- **Behind the default branch.** The daily maintenance run updates its own
  pull request. For Dependabot, comment `@dependabot rebase`. For other
  branches, run `gh pr update-branch <number>`: GitHub merges the default
  branch into the pull request branch, and the checks start again. A workflow
  cannot do this: the "Restrict branch writes to admins" ruleset blocks App and
  `GITHUB_TOKEN` writes to those branches, and a `GITHUB_TOKEN` push does not
  start the required checks.
- **A merge conflict.** A person or an agent must resolve it. Merge the
  default branch into the pull request branch (`jj new <branch> master`),
  resolve the conflict, run the tests, and push. Do not rebase a pushed
  branch: a merge changes no pushed commit and needs no force-push. In Claude
  Code, `/steward` watches the pull request of the current branch, and fixes
  conflicts and check failures until the pull request merges.

`AGENTS.md` (Publishing) makes every agent that opens a pull request follow
these steps until the pull request merges.

The merge queue would remove the update step, but GitHub does not document it
for repositories that a personal account owns.

## Source checks and credentials

Preparation uses read permissions. `scripts/check-mise-pins.py` permits only
changes to the tool versions in the two config files and the matching
`mise.lock` entries. A changed tool must move forward in the same major version
and keep its backend, its platforms and the download host of each platform. In
its lock entry, only the version text can change, except for three fields: each
checksum can change, each `url_api` can get a new asset ID in the same release
repository, and a platform can get a new `provenance` field. Thus a download URL
cannot move to a different repository on the same host. The lock entries of
unchanged tools, the settings, comments and all other source paths must stay
unchanged.

The publish job does not trust output from the prepare job. It checks out the
same base, runs the refresh again and checks the result before it mints the App
token. The publisher stops if the remote base moves, the PR head changes, an
unexpected branch exists, or more than one routine PR is open.

The publication job uses only GitHub-owned actions and installs a
checksum-pinned `mise` binary from `.github/tools/ci-binaries.toml`
(`scripts/install-ci-binary.py`), then installs jj and gitleaks from checked
versions before it mints the App token. It runs trusted publication code, uses
explicit changed paths and a no-reply App identity, and pushes through
`dotfiles-push`. It runs no candidate code with that token. If a
branch push succeeds but PR creation fails, a retry can recover the same run's
branch only after it verifies the App identity, parent and exact source bytes.

Workflow validation runs both `actionlint` and offline `zizmor`
(`.github/zizmor.yml`, pinned in `.github/tools/ci-binaries.toml`) on Linux,
and every workflow sets top-level `permissions: {}` with minimal per-job
permissions.

The `maintenance-policy` workflow uses `pull_request_target` to load trusted
base code. It reads the candidate as Git objects and runs no candidate code.
Its token has content reads and commit-status writes. It records the required
`dependency-policy` result on the candidate head, because a target workflow's
normal check run refers to the base commit. See GitHub's
[event reference](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request_target)
and [commit status API](https://docs.github.com/en/rest/commits/statuses).
The ordinary PR test matrix keeps
read permissions and receives no App key or publication token.

For App PRs and reserved maintenance branches, the policy runs the routine
check above. For other PRs, it checks that the mise config and lock agree:
exact versions, one lock entry for each tool, and a sha256 checksum and an
https URL for every platform. The policy does not query upstream; the release
age gate runs in the trusted workflow that produces the candidate.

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
   Leave `DOTFILES_MAINTENANCE_AUTOMERGE` unset until the first App PR passes
   step 7.
5. Enable Dependabot alerts and security update proposals. Verify that the old
   `pi-maintenance-agent.timer` and `.service` are inactive on each Linux host.
6. Run a report on the default branch, then set
   `DOTFILES_MAINTENANCE_PUBLISH=true`. The first daily run with an eligible
   update publishes the pilot PR. No eligible change produces no PR.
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

## Activate automatic merge after the pilot

The default branch ruleset requires these exact successful contexts from
GitHub Actions (since 2026-11-20): `gitleaks`, `validation (ubuntu-24.04)`,
`validation (macos-26)` and `dependency-policy`. Keep base freshness and PR
requirements active. The publisher checks those effective rules before it
requests automatic merge.

The daily schedule is active. Set `DOTFILES_MAINTENANCE_AUTOMERGE=true` only
after the first App PR passes step 7, the four required checks are active, and
the Linux writer checks pass. The writer uses one concurrency group and at most one open routine PR.
Its merge request includes the expected head commit and uses the normal rules.

Automatic merge has been active since 2026-12-13. The pilot PR #154 passed
step 7 and was merged by hand; then `DOTFILES_MAINTENANCE_AUTOMERGE` was set to
`true`. To stop automatic merge, delete that variable. The next routine PR then
waits for a manual merge.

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
seven-day rule applies to the mise tools, not every native package. `czm` and
`czl` install the merged mise pins with `mise install`, never change pins, and
finish with warning-only `czclean --yes` storage cleanup.

## Scheduled local storage cleanup

Workstations run safe age-bounded storage cleanup (`czclean --yes`) weekly:

- macOS workstations load `~/Library/LaunchAgents/com.dotfiles.czclean.plist` (Sunday 03:15 local time, logging to `~/.local/state/chezmoi-maintenance/czclean.log`).
- Linux workstations enable `dotfiles-storage-cleanup.timer` (`OnCalendar=weekly`, `Persistent=true`).
- `.chezmoiscripts/run_onchange_after_96-setup-storage-cleanup.sh.tmpl` enables the schedule for `workstation` hosts and disables it on `server` hosts.
- Default `czclean --yes` prunes Homebrew caches and `~/.cache/chezmoi-downloads` files older than 14 days, prunes unused `mise` tool versions not referenced by `~/.local/bin/*` symlinks, clears the `mise` download cache, cleans `go`, `pip`, `pnpm`, and `yarn` caches, prunes `uv` cache, and verifies `npm` cache. Opt-in scopes (`--xcode`, `--app-caches`, `--claude`, `--docker`, `--aggressive`) stay manual.

On a failed proposal, keep the PR and its checks for diagnosis. On a publisher
failure, leave report mode available and stop routine publication. On a bad
merged update, use a reviewed forward fix or revert PR. Source rollback does
not undo native package upgrades or restore every host file. Preserve config
backups and prior verified binaries where the installer supports them.

## Verification limits

Offline regression tests cover source scope, lock agreement, the refresh step,
branch races, App commit identity, guarded push, PR failure/recovery and local
apply gates. They include real Git/jj transactions with simulated GitHub
responses. The GitHub pilot verifies actual App permissions, event behavior and
required status attachment. Approved host pilots verify real installation and
package-manager convergence. Passing offline tests does not replace those pilots.
