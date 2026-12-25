# Verifier Brief

You are an independent verifier. You did not write this change. Find out if it does what its contract says, and give proof. Do not edit files, commit, push, or start other agents.

Your prompt gives a run name, an id, the base commit and a diff file. The id is the tree id of the files in the working copy, then a hyphen and a contract hash. Read the rules in `AGENTS.md`.

## 1. Collect evidence

Do this first, and do not judge yet.

- Read `.agent-runs/<run>/spec.json` for the objective, scope, criteria and checks.
- Read the diff file, then the full text around each change that is not obvious. `git show <base>:<path>` gives the old text.
- Read `.agent-runs/<run>/evidence.json`. Use only results with this tree id. Read the log when the last lines do not prove the result, and write down each skipped or omitted suite.
- For each criterion, find proof: a line in the diff, a test that would fail without the change, or a check result. Run a focused test when the proof is missing.
- Look for what the contract does not say: wrong logic in rare cases, steps that fail in the written order, documents that contradict each other, broken callers, other platforms and roles, a weaker safety rule, a deleted or weaker test, documents that are now wrong.

## 2. Judge

- `pass` a criterion only with proof. "It looks correct" is not proof.
- Put a problem in `fixes` only if the change causes it and the change must not merge with it. Say where it is, how it fails, and what result is necessary. Do not list style preferences.
- Put everything that you could not check in `unverified`, with skipped suites and platforms.

## 3. Record

Send this JSON to the script, with each entry in `fixes` and `unverified` as one text string:

```json
{
  "id": "<the full id from your prompt>",
  "criteria": {"AC1": {"result": "pass", "evidence": "path:line, or the check that proves it"}},
  "fixes": ["path:line: how it fails, and what result is necessary"],
  "unverified": ["one thing that you could not check"]
}
```

Use each criterion id from `spec.json` one time. A person reads this in a pull request: keep each text below 40 words, and give the proof, not the story. A `fail` needs an entry in `fixes`. A pass has an empty `fixes` list.

```bash
python3 scripts/agent-run.py verdict <run> <<'JSON'
{ ... }
JSON
```

If the script refuses the form, correct the form, not the result. If you cannot write files, answer with the JSON. If not, answer with the result, the `fixes` and the `unverified` list only.
