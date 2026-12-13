#!/usr/bin/env python3
"""Prove that the repository gitleaks rules find built samples and skip placeholders.

Samples are built at run time from pieces, so no realistic secret is stored in the
repository. Output names rules and sample numbers only, never sample text.
"""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / ".gitleaks.toml"
CUSTOM_RULES = ("tailscale-key", "openrouter-api-key", "tailnet-hostname", "credential-url")
ALNUM = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
HEX = "0123456789abcdef"
BASE64 = ALNUM + "+/"


def noise(seed, length, alphabet=ALNUM):
    chars, counter = [], 0
    while len(chars) < length:
        digest = hashlib.sha256(f"{seed}:{counter}".encode()).digest()
        chars.extend(alphabet[byte % len(alphabet)] for byte in digest)
        counter += 1
    return "".join(chars[:length])


def positive_samples():
    tskey = "tsk" + "ey-"
    ts_net = ".ts" + ".net"
    scheme_end = ":" + "//"
    key_block = "PRIVATE" + " KEY-----"
    body = "\n".join(noise(f"key-{line}", 64, BASE64) for line in range(4))
    return [
        ("tailscale-key", f"TAILSCALE_AUTH_KEY={tskey}auth-k{noise('ts-id', 10)}CNTRL-{noise('ts-secret', 30)}\n"),
        ("tailscale-key", f'api_key = "{tskey}api-k{noise("ts-api-id", 10)}-{noise("ts-api", 30)}"\n'),
        ("tailscale-key", f"client={tskey}client-k{noise('ts-client-id', 10)}-{noise('ts-client', 40)}\n"),
        ("openrouter-api-key", f"OPENROUTER_API_KEY=sk-or{'-v1-'}{noise('openrouter', 64, HEX)}\n"),
        ("tailnet-hostname", f"ssh admin@laptop.tail{noise('tailnet', 6, HEX)}{ts_net}\n"),
        ("tailnet-hostname", f"proxy https{scheme_end}nas.home-{noise('tailnet-2', 5, HEX)}{ts_net}/\n"),
        ("credential-url", f"DATABASE_URL=postgres{scheme_end}app:{noise('db-password', 20)}@db.internal:5432/app\n"),
        ("credential-url", f"git clone https{scheme_end}deploy:{noise('git-password', 24)}@git.example.org/repo.git\n"),
        ("private-key", f"-----BEGIN OPENSSH {key_block}\n{body}\n-----END OPENSSH {key_block}\n"),
        ("sourcegraph-access-token", f"SRC_ACCESS_TOKEN=sg{'p_'}{noise('sourcegraph', 40, HEX)}\n"),
    ]


def placeholder_samples():
    ts_net = ".ts" + ".net"
    scheme_end = ":" + "//"
    return [
        "TAILSCALE_AUTH_KEY=tsk" + "ey-auth-xxxxx...\n",
        "OPENROUTER_API_KEY=sk-or" + "-v1-...\n",
        "MagicDNS names look like host.example" + ts_net + "\n",
        "Use your-tailnet" + ts_net + " as the tailnet name.\n",
        "ssh admin@<host>.<tailnet>" + ts_net + "\n",
        "postgres" + scheme_end + "user:password@localhost:5432/app\n",
        "https" + scheme_end + "${GITHUB_USER}:${GITHUB_TOKEN}@github.com/owner/repo.git\n",
        "https" + scheme_end + "user:<token>@example.com/\n",
        "redis" + scheme_end + "default:****@cache:6379\n",
        "ssh" + scheme_end + "git@github.com/owner/repo.git\n",
        "https" + scheme_end + "github.com/owner/repo\n",
        "updater | fetching github.com/source" + "graph/conc\nupdater | Base commit SHA: " + noise("commit", 40, HEX) + "\n",
    ]


def findings(gitleaks, config, text):
    result = subprocess.run(
        [gitleaks, "stdin", "--config", str(config), "--redact=100", "--no-banner", "--log-level", "error",
         "--report-format", "json", "--report-path", "-", "--exit-code", "0"],
        input=text.encode(), capture_output=True, check=False)
    if result.returncode != 0:
        raise SystemExit(f"gitleaks failed with status {result.returncode}")
    report = result.stdout.decode().strip() or "[]"
    return sorted({finding["RuleID"] for finding in json.loads(report)})


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--gitleaks", default=shutil.which("gitleaks") or "gitleaks")
    parser.add_argument("--config", default=str(CONFIG))
    args = parser.parse_args()
    if not shutil.which(args.gitleaks):
        print(f"gitleaks not found: {args.gitleaks}. Install it or pass --gitleaks PATH.", file=sys.stderr)
        return 2
    failures = 0
    for number, (rule, text) in enumerate(positive_samples(), 1):
        found = findings(args.gitleaks, args.config, text)
        if rule not in found:
            print(f"FAIL positive sample {number}: expected {rule}, found {found or 'nothing'}")
            failures += 1
    for number, text in enumerate(placeholder_samples(), 1):
        found = findings(args.gitleaks, args.config, text)
        if found:
            print(f"FAIL placeholder sample {number}: expected nothing, found {found}")
            failures += 1
    total = len(positive_samples()) + len(placeholder_samples())
    if failures:
        print(f"Gitleaks rule check failed: {failures} of {total} samples.")
        return 1
    print(f"Gitleaks rule check passed: {total} samples.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
