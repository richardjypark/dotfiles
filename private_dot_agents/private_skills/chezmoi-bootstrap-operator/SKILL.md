---
name: chezmoi-bootstrap-operator
description: "Maintain bootstrap workflows in the chezmoi dotfiles repo (scripts/bootstrap-omarchy.sh, bootstrap-vps.sh, scripts/server-lockdown-tailscale.sh) across Omarchy and Debian/Ubuntu VPS paths. Trigger when work in that repo touches bootstrap command selection, bootstrap scripts, or server lockdown behavior; not for other repos' bootstrap or hardening code."
---

# Chezmoi Bootstrap Operator

Read `references/bootstrap-matrix.md` first: it has the commands, flags, trust-gate defaults, and private-input handling for each path.

## Paths

- Omarchy machine: `scripts/bootstrap-omarchy.sh`
- Debian/Ubuntu VPS: `bootstrap-vps.sh`
- Post-bootstrap hardening (UFW): `scripts/server-lockdown-tailscale.sh`
- Personal-cloud hardening (nftables): `scripts/setup-personal-cloud-tailscale.sh`, then `--lockdown` and `--confirm` from new Tailscale SSH sessions

## Rules

- Make the smallest safe change. Keep scripts idempotent and non-interactive by default.
- Gate remote installers behind `TRUST_ON_FIRST_USE_INSTALLERS=1`.
- Keep role behavior consistent (`workstation` vs `server`).
- Keep private bootstrap values in local env files (`~/.config/dotfiles/bootstrap-private.env`), never in tracked files.
- For server changes, keep phased hardening: verify access first, then tighten SSH and firewall rules.
- When Omarchy `czl` or pacman fails, check for `/var/lib/pacman/db.lck` and active package-manager processes before you retry. A root-owned stale lock is machine state: report the evidence and the fix, but do not remove it from managed scripts unless the user accepts that policy.
- Update the setup, flag, and role/profile sections of `README.md` when user-visible behavior changes.

## Stop and ask

- The change would weaken security defaults.
- Private bootstrap values would move into tracked files.
- A lockdown change could cut off SSH or Tailscale access or make recovery unclear.

## Validation

```bash
for f in scripts/bootstrap-omarchy.sh scripts/server-lockdown-tailscale.sh bootstrap-vps.sh scripts/setup-personal-cloud-tailscale.sh; do
  bash -n "$f" || echo "FAIL $f"
done
```

For behavior checks, run only the relevant command path from `references/bootstrap-matrix.md`.
