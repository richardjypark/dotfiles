# Dependency maintenance

GitHub prepares repository tool updates. Each machine installs merged source
through chezmoi. Native package updates remain a separate host operation.

## Host updates

The user runs `czl` or `czm` in a terminal. The command applies the merged
dotfiles, then updates the tools and the system packages. Defer an Omarchy reboot
until the command finishes. An update error stops the command.

## Current delivery

The workflow `safe-daily-updates` runs every day and on manual dispatch. Its
schedule is 08:23 UTC, but GitHub can start a scheduled run many hours late: 6
to 21 hours in December 2026. A late run does no harm. Each run reports updates.
When `DOTFILES_MAINTENANCE_PUBLISH=true`, a run with an eligible update creates or refreshes one pull request. A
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

Dependabot separately proposes weekly updates with a seven-day cooldown, which
gives time to find a compromised release. One pull request holds the GitHub
Actions. One holds the CI tools gitleaks and actionlint, which the workflows
build from `.github/tools/go.mod`. Nothing merges them automatically: read the
change, then run `gh pr merge <number> --auto --merge`.

When a Dependabot pull request is behind the base branch, comment
`@dependabot rebase`. Do not use the update-branch button. After another
account pushes to the branch, Dependabot stops its automatic rebases.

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
  `validation (macos-26)` check runs on the `macos-26-intel` image, and only the
  `macos-arm64` workflow tests Apple silicon. It runs after each push to the
  default branch and once a day. A newer commit cancels the run of an older
  one, so one failure can come from any merge after the last good run. From
  22 to 27 December 2026, before this workflow, 28 of 54 pushes needed a
  rerun, and 11 stayed red. If a run was cancelled by hand, run
  `gh run rerun <run-id> --failed`. The `rerun-runner-failures` workflow
  starts when `repository-validation`, `secret-scan`, `maintenance-policy`
  or `macos-arm64` completes with a failure or a cancellation. It reruns only a job whose
  annotation shows a hosted runner fault
  (`scripts/rerun-runner-failures.py`), at most two times
  for each run. It does not rerun a test failure, a run that a newer push
  cancelled, a run of a closed pull request or of an old head commit, or a
  `macos-arm64` run of an old default-branch commit. A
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
`dotfiles-push`. The runner has no private name list, so the publisher uses
`--no-name-list`; the `dependency-policy` check permits only version data on
its branch. It runs no candidate code with that token. If a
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
   bypass ungranted, because this App publishes upstream release content. Record
   an owner and key replacement procedure.
3. Create the `dotfiles-maintenance` environment. Restrict deployment to the
   repository default branch. Store `DOTFILES_MAINTENANCE_APP_PRIVATE_KEY` there
   as a secret through the normal GitHub secret process. Keep the key out of
   source files and logs.
4. Set repository variables `DOTFILES_MAINTENANCE_APP_CLIENT_ID` and
   `DOTFILES_MAINTENANCE_APP_SLUG`. The slug excludes the `[bot]` suffix.
   Leave `DOTFILES_MAINTENANCE_AUTOMERGE` unset until the first App PR passes
   step 7.
5. Enable Dependabot alerts and security update proposals.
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

Run `czu` for the dotfiles only, or `czl` or `czm` for a full update.

`czl` and `czm` trust the pinned installers; `czu` does not. Several native installations use
pins as minimum versions; Homebrew and Arch can install newer versions. The
seven-day rule applies to the mise tools, not every native package. `czm` and
`czl` install the merged mise pins with `mise install`, and never change pins.

## Verification limits

Offline regression tests cover source scope, lock agreement, the refresh step,
branch races, App commit identity, guarded push, PR failure/recovery and local
apply gates. They include real Git/jj transactions with simulated GitHub
responses. The GitHub pilot verifies actual App permissions, event behavior and
required status attachment. Approved host pilots verify real installation and
package-manager convergence. Passing offline tests does not replace those pilots.
