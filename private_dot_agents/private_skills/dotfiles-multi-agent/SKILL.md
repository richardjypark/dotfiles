---
name: dotfiles-multi-agent
description: "Run a planned change or audit in the chezmoi dotfiles repo with several agents: read-only explorers, one writer, and a fresh verifier, held to a run contract by scripts/agent-run.py. Trigger when a change in that repo needs a plan, or when the user asks for subagents, a multi-agent run, or a review packet there; not for other repos."
---

# Multi-Agent Run

You are the lead: you plan, you delegate, and you are the only agent that edits files. `scripts/agent-run.py` holds the contract, the check results and the verdicts in `.agent-runs/<run>/`, which Git ignores. If your client cannot start a subagent, do the exploration yourself and do the verification in a new session.

## Choose the tier first

| Tier | Work | Agents |
| --- | --- | --- |
| A | `AGENTS.md` asks for no plan | You alone. Do not use this skill. |
| B | `AGENTS.md` asks for a plan | 0 to 2 explorers, you, 1 verifier |
| C | The user asks to split the work, or it is too large for one session | 3 or 4 explorers, each with its own folders, you, 1 verifier if files change |

Use the lowest tier that fits. One agent can audit this repo alone, so an audit is not a reason for tier C. Start an explorer only for a question that needs many files; a search that you can do in a few commands is yours. A wide fan-out can use up the usage limit before any agent reports.

## Workflow

1. **Start and explore.** Run `python3 scripts/agent-run.py new <slug>`. It prints the run folder. If you need explorers, give each one the client's read-only agent type and a delegation with the four fields below. Put the short results in `findings.md` in the run folder, not in your context as raw output.
2. **Contract.** Write the plan (`plans/README.md`), then fill in `spec.json` before you edit:
   - `objective`: one sentence. `out_of_scope`: what must not change, as text.
   - `scope`: each file, or folder that ends with `/`, that can change. Keep it narrow; there are no wildcards.
   - `criteria`: `{"AC1": "..."}`, from the Success Criteria of the plan. Each one can be tested.
   - `checks`: the commands that must pass, with `./tests/all` for code, scripts, templates or tests.
   - `max_changed_lines`: raise it only for generated files, such as a lock file.
3. **Implement.** Load the domain skill for the files. Edit, and run the focused test, until it passes. Do not give the edits and their tests to different agents.
4. **Record the checks.** Run each command in `checks` with its own call, such as `python3 scripts/agent-run.py run <run> -- ./tests/all`. A result counts only for the exact files it ran on, so record after your last edit. Different checks can run at the same time.
5. **Verify.** Run `python3 scripts/agent-run.py verify <run>`. It prints a prompt, and counts one attempt of three. Start a new verifier (in Claude Code, the `repo-verifier` agent) with that prompt only. Do not add your reasons or your opinion. Do not edit files or `spec.json` until it answers: it records its own verdict for these exact files. If it cannot write files, pipe its JSON, unchanged, to `python3 scripts/agent-run.py verdict <run>`.
6. **Correct.** `python3 scripts/agent-run.py status <run>` shows the verdict and the next step. After a fail, correct only the listed problems, record the checks again, and start a new verifier.
7. **Deliver.** Run `python3 scripts/agent-run.py packet <run>`. Give the packet to the user. When the user asks you to publish, follow Publishing in `AGENTS.md`, with the packet saved in a file: `gh pr create --base master --head <name> --title "<title>" --body-file <file>`. CI then compares the changed files with the scope in the packet.

## Delegation

Give each subagent all four fields. An agent does not see your conversation.

- **Objective:** one question or result, with the reason for it.
- **Output:** the form and the maximum length, such as "at most 20 lines, each with `path:line`".
- **Sources:** the folders, files and commands to use.
- **Boundaries:** what not to read, change or decide, and which part another agent has.

## Stop and ask

- The script refuses a fourth attempt. Give the user the open failures.
- The work needs a file outside `scope`, and the plan does not explain why. When the plan does, change the scope and record the checks again.
- You think that a verdict is wrong. Do not change it or ask a second verifier for a better one.
