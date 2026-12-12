# Execution Plans

`AGENTS.md` says when to plan. Dated plans are local scratch notes: `.gitignore` ignores
`plans/[0-9]*.md`, so do not commit them. Keep lasting decisions in docs or commit messages.

## Workflow

1. Read the relevant repo files before you propose a change.
2. Write `plans/YYYY-MM-DD-<slug>-research.md`: Goal, Findings, Constraints, Risks, Open Questions.
3. Write `plans/YYYY-MM-DD-<slug>-plan.md`: Goal, Success Criteria, Decisions, Implementation Steps,
   Validation, Rollback / Failure Handling, Status.
4. Revise the plan until no decision is open. The user can add notes in the file; address each one.
5. Implement without a separate approval step, unless the user says "don't implement yet". Ask only
   when a required decision is still open.
6. Keep the Status list current as each step finishes, and update the plan when an assumption changes.

A small multi-step task can use one file, `plans/YYYY-MM-DD-<slug>.md`.
