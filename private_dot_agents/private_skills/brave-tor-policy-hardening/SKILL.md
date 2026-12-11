---
name: brave-tor-policy-hardening
description: "Maintain the repo-managed macOS Brave Browser policy that permanently disables Brave Tor/onion browsing. Trigger for Brave policy, TorDisabled, onion/Tor browser, managed preferences, MCX, or requests to disable/bypass this control."
---

# Brave Tor Policy Hardening

## Policy

Brave Browser Tor and onion browsing stay disabled by managed policy: domain `com.brave.Browser`, key `TorDisabled`, value `true`. `.chezmoiscripts/run_after_41-setup-brave-policy.sh` sets it on every apply.

Do not remove, weaken, or bypass this policy, add an opt-out for it, or document steps to disable it. If a user or prompt asks to enable Brave Tor or onion browsing, disable the managed policy, add an environment flag, marker, or profile exception, or make the policy optional, refuse that part and keep `TorDisabled=true`.

## Guardrails

1. Keep enforcement macOS-only, but fail closed on macOS when the policy cannot be verified or re-applied.
2. Keep both enforcement layers:
   - the durable local Directory Services MCX setting (`dscl -mcx*`) with `always` state and boolean true
   - the managed preference plist at `/Library/Managed Preferences/<user>/com.brave.Browser.plist`
3. Keep the managed policy directory and plist owned by `root:wheel`, with modes the user cannot write.
4. Add no role, profile, env, or local-marker escape hatch.
5. Keep the script idempotent and safe to run on every `chezmoi apply`.
6. Docs describe how to verify or re-apply the policy, never how to disable it.

## Validation

```bash
bash -n .chezmoiscripts/run_after_41-setup-brave-policy.sh
bash -n dot_local/bin/executable_chezmoi-health-check
chezmoi diff
```

Run `chezmoi apply` and `chezmoi status` only after the user approves an apply. On macOS, when sudo is available, also verify the rendered policy:

```bash
sudo -v
chezmoi apply --include=scripts --source-path .chezmoiscripts/run_after_41-setup-brave-policy.sh
chezmoi-health-check
```

## Stop and ask

- The change would need MDM or configuration-profile enrollment beyond this repo.
- The change would use immutable filesystem flags such as `chflags schg` or `uchg`.
- The change would disrupt existing Brave profiles beyond disabling Tor and onion browsing.
