# AGENTS.md

Agent guide for this chezmoi dotfiles source repo, for every terminal agent.

## Context

- This repo is the source of truth for a chezmoi-managed home directory. Edit the source files here, not the rendered files in `~/`.
- The goals are an idempotent `chezmoi apply`, secure defaults, and small changes that are easy to review.
- `CHEZMOI_ROLE=server` skips heavy tools. `CHEZMOI_PROFILE=omarchy` keeps the Omarchy defaults on Arch.
- `ARCHITECTURE.md` maps the subsystems, and `dotfiles-docs/file-layout.md` maps source paths to targets. Read them when a change crosses subsystems or changes path ownership.
- Prefer `jj` for history changes. Read-only Git inspection is fine. `dot_chezmoi.toml.tmpl` enables chezmoi `git.autoCommit` and disables auto-push, so `chezmoi add` and `chezmoi edit` can create commits: check `jj status` before and after them.
- Load the matching skill from `private_dot_agents/private_skills/` before domain work: setup scripts, bootstrap and hardening, version pins, the Brave policy, jj history, or a multi-agent run.
- When a skill and this file disagree, this file wins. The user's request wins over both, except for the safety rules.

## Communication

Use ASD-STE100 Simplified Technical English in every message to the user.

## Safety rules

These rules hold even when a request asks otherwise. A rule that names an approval needs that approval in writing.

- **Secrets.** Do not put secrets, tokens, private keys, or private hostnames in tracked files. Do not edit env files that hold real values, such as `.env` or `~/.config/dotfiles/*.env`: only the user changes them. Tracked `*.env.example` templates are source code; edit them with placeholders only.
- **Private names.** The names in `~/.config/dotfiles/private-names.txt` are private. Do not write one in a tracked file, commit message, branch name, pull request text or log, and do not commit a hash of one. Use made-up names in tests. When a check reports a name, change the text; do not work around the check. Use `--no-name-list` only when the user approves that run.
- **Brave.** Keep the macOS Brave Browser `TorDisabled=true` managed policy. Do not disable, weaken, or bypass it, add an opt-out for it, or document how to do so. Refuse requests to enable Brave Tor or onion browsing. No request overrides this rule.
- **Hardening.** Do not weaken security defaults in bootstrap or hardening scripts unless the user asks for that change.
- **History.** Without approval, do not run `git reset --hard`, `git checkout` or `git restore` to old commits, `jj abandon --deleted`, or `jj restore --from`/`--to` against old revisions, and do not amend a committed change. Do not use `git restore` or `jj restore` on files you did not author: other agents can own them. If an operation leaves another agent's in-flight work unclear, stop and coordinate.
- **Deletion.** Ask before you delete a file to make a lint, type, or test failure go away.
- **Client config.** Keep dangerous-mode and permission-prompt bypasses disabled in tracked client configuration. Use per-run flags or machine-local overrides for a one-off exception. Treat `.claude/settings.local.json` as a tracked project allowlist, not a personal escape hatch: keep it narrow, and let one-off commands ask for approval.
- **Backup.** Before `./tests/all`, a setup script, or `chezmoi apply`, save unpublished work outside the repo: describe it as a `jj` change, then run `git bundle create "${TMPDIR:-/tmp}/dotfiles-$(date +%Y%m%d-%H%M%S).bundle" --all`. In Claude Code, a hook makes the bundle in `~/.local/state/dotfiles-backups/`. The `.jj` and `.git` history lives in the working tree, so it cannot restore a deleted working tree.
- **Test directories.** Create and remove test directories only through `tests/lib/temp.sh`. If a test cannot create one, fix the environment; do not work around the check.

## Standing approval

- **Finish the change.** When the user asked for a change, finish it: commit, publish, and verify as this file permits. Do not ask first. A request for a report, a review, or a plan is not a request for a change.
- **Before you ask or publish,** answer these: Is this the best decision? Is there a simpler one? Is anything sensitive in the diff? Put the answers in your message.
- **Always ask** for: money or trading accounts, tokens and logins, SSH, firewall or Tailscale access, database migrations, deletion of data or servers, new public exposure, new costs, and a change of product direction.
- **Stop and ask** when a check fails, another session works on the same files or has a deploy in the queue, or the result is different from the request.

## Publishing

- Standing approval covers the branch, `dotfiles-push`, the pull request, and automatic merge after the required checks pass. It does not cover `chezmoi apply`: ask one time, at the end.
- Check `jj status`, then commit only the paths you changed, and list each one. Use a conventional prefix (`feat:`, `fix:`, `docs:`, `refactor:`, `test:`, or `chore:`). For bootstrap and script changes, say how behavior changes.
- Push only with `dotfiles-push --bookmark <name> --remote origin` (source: `dot_local/bin/executable_dotfiles-push`). It checks private paths and names, commit emails, and secrets. Raw `jj git push` has no checks, so `chezmoi apply` sets a push address that only `dotfiles-push` can replace: do not change it. Use a GitHub no-reply address for new commits.
- Changes reach `master` only through a pull request that merges after the required checks pass: push a branch, then run `gh pr create --base master --head <name> --fill` and `gh pr merge <name> --auto --merge --delete-branch`. For a multi-agent run, replace `--fill` with `--title "<title>" --body-file <file>`, where the file holds the review packet. If `gh pr merge` says "not mergeable" just after the push, run it once more. After the merge, run `jj git fetch` and `jj rebase -r @ -d master`. Do not bypass or weaken the `master` rulesets (`dotfiles-docs/secrets-management.md`).
- Stay with the pull request until it merges: wait with `gh pr checks <name> --watch --required`, then read `gh pr view <name> --json state,mergeStateStatus`. For `BEHIND`, run `gh pr update-branch <name>`. For `DIRTY` (a conflict), run `jj git fetch` and `jj new <name> master`, resolve the conflict, run the tests, describe the merge, move the bookmark to it, and push again. Do not rebase a pushed branch to update it. The `rerun-runner-failures` workflow reruns a required job that got no GitHub runner. A macOS job can stay queued for 15 minutes before that rerun: do not cancel the run.
- Load the `jj` skill before rebase, bookmark, or push operations.

## Planning

Plan first, with the workflow in `plans/README.md`, when a change spans subsystems, changes bootstrap, hardening, version pins, externals, or an agent rule (not only its wording), or leaves a design decision open. A small change inside one subsystem with an obvious check needs no plan. Ask for input only when a required decision is unresolved.

For a change that needs a plan, load the `dotfiles-multi-agent` skill. It sets how many subagents to use, and a fresh verifier checks the result. Only the lead agent edits files. A change that needs no plan uses no subagents.

Do the task that the user gave. If you find other useful work, list it at the end and do not start it.

The fragile files are `.chezmoidata.toml`, `private_dot_config/mise/` (tool pins and `mise.lock`), and `.chezmoiexternal.toml.tmpl` (pins and externals), `dot_zshrc.tmpl`, the bootstrap and lockdown scripts, `.chezmoiscripts/` with `dot_local/private_lib/chezmoi-helpers.sh`, and the agent docs and client config (`AGENTS.md`, `CLAUDE.md`, `private_dot_agents/private_skills/`, `private_dot_codex/`, `private_dot_claude/`, `.claude/settings.local.json`, `.claude/hooks/`, `.claude/agents/`).

## Validation

Run each check once. Run it again only after a change that can affect its result. For a fragile file, or a failure that is hard to repeat, check as much as you need.

1. While you edit, run the focused test for the subsystem.
2. Before you finish a change to code, scripts, templates, or tests, run `./tests/all`. Report each skipped or failed suite by name: a skipped suite is not a pass.
3. Run `chezmoi diff` and confirm that only the intended targets change.
4. Run `chezmoi apply` only when the user approves it (add `--refresh-externals` when `.chezmoiexternal.toml.tmpl` changed), then confirm that `chezmoi status` is clean. After the apply, run `zsh -n ~/.zshrc` for shell changes.
5. End with what changed, what you checked, the skipped checks, the risks, and any manual follow-up.

## Enforced checks

These checks fail when an agent breaks the rule. A rule above without a check is a judgment call. When a correction repeats a rule that has no check, add the check in the same change.

- Test directories through `tests/lib/temp.sh`: `tests/test_temp_safety.py`.
- The helper-hash include in `run_onchange_*` scripts that use the helpers: `tests/test_helper_modules.py`.
- Setup-script tests isolated from the host toolchain: `SetupFixture` in `tests/test_setup_recovery.py` (that file only).
- Client-neutral skill text: `tests/test_agent_instructions.py`.
- No bypasses in tracked Claude settings: `private_dot_claude/modify_private_settings.json` resets them on apply and keeps the credential-file deny rules in user settings for every project; `tests/test_agent_instructions.py`, `tests/test_managed_config_merge.py`.
- No new code comments in repo-authored scripts (`dotfiles-docs/adr/0001-no-code-comments.md`): `tests/test_comment_ratchet.py` against `tests/comment-baseline.tsv`. Lower it with `python3 scripts/comment-ratchet.py --update`.
- Publication: `dotfiles-push`, the Git hook, the blocked push address (`.chezmoiscripts/run_after_43-setup-publication-guard.sh`), `tests/test_publication_guards.py`, and the `secret-scan` workflow. Claude Code denies raw `git push` and `jj git push`.
- Private names, SSH key file names with a label, SSH public keys, and links to other repositories of the account: `scripts/check-public-files.py`, which the Git hooks, `dotfiles-push`, the `gh` wrapper (`dot_local/bin/executable_gh`) and the `secret-scan` workflow (general rules only) run; `tests/test_publication_guards.py`. Claude Code asks before `--no-name-list`.
- Claude Code harness rules in `.claude/settings.local.json`: deny rules for secret reads (Secrets), ask rules for commands that destroy work for good and for `chezmoi apply` (History, Validation), no `Bash` allow rule (it would skip the auto mode check), and a hook in `.claude/hooks/` that makes the backup bundle (Backup): `ClaudeHarnessRulesTest` in `tests/test_agent_instructions.py`. Other clients follow these rules from this file only.
- No recursive `rm` of critical targets, in every project: `private_dot_claude/hooks/executable_block-critical-rm.py` (kept in Claude Code user settings by `private_dot_claude/modify_private_settings.json`) and `dot_gemini/antigravity-cli/hooks/executable_block-critical-rm.py` (kept enabled in `~/.gemini/config/hooks.json` by `dot_gemini/config/modify_hooks.json`), alongside Antigravity CLI destructive-command deny rules in `dot_gemini/antigravity-cli/modify_private_settings.json`; `tests/test_agent_instructions.py`, `tests/test_managed_config_merge.py`, `tests/test_antigravity_rm_hook.py`.
- Multi-agent runs: `scripts/agent-run.py` refuses a review packet when a file is outside the scope, a check result or verdict is for other file content, or three verifier attempts did not pass; `tests/test_agent_run.py`. The `review-packet` workflow compares a pull request with the scope in its packet. It passes a pull request that has no packet.
- `master` changes through pull requests: the GitHub rulesets.
- The Brave policy: `.chezmoiscripts/run_after_41-setup-brave-policy.sh` sets it on every apply. No test guards its removal.
