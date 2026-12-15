#!/usr/bin/env python3
"""Unit tests for dot_local/bin/executable_brew-cask-audit."""

from __future__ import annotations

import json
import os
import plistlib
import stat
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "dot_local/bin/executable_brew-cask-audit"
TEMP_HELPER = ROOT / "tests/lib/temp.sh"


class BrewCaskAuditTest(unittest.TestCase):
    def setUp(self) -> None:
        made = subprocess.run(
            ["bash", "-c", '. "$1"; new_test_temp_dir task_dir; printf "%s" "$task_dir"',
             "test-temp", str(TEMP_HELPER)],
            capture_output=True, text=True, check=True,
        )
        self.temp = Path(made.stdout)
        self.addCleanup(self.remove_temp)
        self.bin_dir = self.temp / "bin"
        self.bin_dir.mkdir()
        self.apps_dir = self.temp / "Applications"
        self.apps_dir.mkdir()
        self.state_file = self.temp / "state" / "state.json"
        self.brew_data_file = self.temp / "brew.json"
        self.call_log = self.temp / "calls.log"
        self.app_path = self.apps_dir / "GhostPepper.app"
        self.write_app_bundle("2.4.4", ["NSMicrophoneUsageDescription"], ["com.example.gp"], "https://example.com/appcast.xml")
        self.write_brew_state(installed="2.4.4", version="2.4.4", outdated=False)
        self.install_shims()
        self.env = {
            **os.environ,
            "PATH": f"{self.bin_dir}{os.pathsep}{os.environ['PATH']}",
            "BREW_CASK_AUDIT_ALLOW_NON_DARWIN": "1",
            "BREW_CASK_AUDIT_APPDIR": str(self.apps_dir),
            "TEST_BREW_JSON": str(self.brew_data_file),
            "TEST_CALL_LOG": str(self.call_log),
            "TEST_TEAM_ID": "BBVMGXR9AY",
            "TEST_CDHASH": "aaaa1111bbbb2222",
            "TEST_VERIFY_EXIT": "0",
            "TEST_STAPLE_EXIT": "65",
            "TEST_PGREP_PID": "4242",
            "TEST_LSOF_OUTPUT": "",
        }

    def remove_temp(self) -> None:
        subprocess.run(
            ["bash", "-c", '. "$1"; remove_test_temp_dir "$2"',
             "test-temp", str(TEMP_HELPER), str(self.temp)],
            check=True,
        )

    def write_app_bundle(
        self,
        version: str,
        privacy_keys: list[str],
        url_schemes: list[str],
        su_feed_url: str,
    ) -> None:
        contents = self.app_path / "Contents"
        macos_dir = contents / "MacOS"
        macos_dir.mkdir(parents=True, exist_ok=True)
        (macos_dir / "GhostPepper").write_text("binary\n", encoding="utf-8")
        plist: dict[str, object] = {
            "CFBundleShortVersionString": version,
            "CFBundleExecutable": "GhostPepper",
            "CFBundleURLTypes": [{"CFBundleURLSchemes": url_schemes}],
        }
        if su_feed_url:
            plist["SUFeedURL"] = su_feed_url
        for key in privacy_keys:
            plist[key] = "Test usage description"
        with (contents / "Info.plist").open("wb") as handle:
            plistlib.dump(plist, handle)

    def write_brew_state(
        self,
        installed: str | None,
        version: str,
        outdated: bool,
        sha256: str = "deadbeef",
    ) -> None:
        payload = {
            "formulae": [],
            "casks": [
                {
                    "token": "ghostpepper",
                    "full_token": "ghostpepper",
                    "homepage": "https://github.com/matthartman/ghost-pepper",
                    "url": f"https://github.com/matthartman/ghost-pepper/releases/download/v{version}/GhostPepper.dmg",
                    "version": version,
                    "installed": installed,
                    "outdated": outdated,
                    "sha256": sha256,
                    "artifacts": [
                        {"app": ["GhostPepper.app"], "target": str(self.app_path)},
                    ],
                }
            ],
        }
        self.brew_data_file.write_text(json.dumps(payload), encoding="utf-8")

    def write_shim(self, name: str, body: str) -> None:
        path = self.bin_dir / name
        path.write_text(body, encoding="utf-8")
        path.chmod(0o755)

    def install_shims(self) -> None:
        self.write_shim(
            "brew",
            """#!/bin/sh
printf 'brew %s\\n' "$*" >> "$TEST_CALL_LOG"
if [ "$1" = "info" ]; then
    cat "$TEST_BREW_JSON"
    exit 0
fi
if [ "$1" = "upgrade" ] || [ "$1" = "install" ]; then
    if [ -n "${TEST_UPGRADE_SCRIPT:-}" ]; then
        sh "$TEST_UPGRADE_SCRIPT"
    fi
    exit "${TEST_UPGRADE_EXIT:-0}"
fi
exit 1
""",
        )
        self.write_shim(
            "codesign",
            """#!/bin/sh
printf 'codesign %s\\n' "$*" >> "$TEST_CALL_LOG"
if [ "$1" = "--verify" ]; then
    if [ "${TEST_VERIFY_EXIT:-0}" != "0" ]; then
        echo "invalid signature" >&2
    fi
    exit "${TEST_VERIFY_EXIT:-0}"
fi
if [ "$1" = "-dv" ]; then
    printf 'CodeDirectory v=20500 flags=0x10000(runtime)\\n' >&2
    printf 'CDHash=%s\\n' "${TEST_CDHASH}" >&2
    printf 'Authority=Developer ID Application: Test Dev (%s)\\n' "${TEST_TEAM_ID}" >&2
    printf 'TeamIdentifier=%s\\n' "${TEST_TEAM_ID}" >&2
    exit 0
fi
exit 1
""",
        )
        self.write_shim(
            "xcrun",
            """#!/bin/sh
printf 'xcrun %s\\n' "$*" >> "$TEST_CALL_LOG"
exit "${TEST_STAPLE_EXIT:-0}"
""",
        )
        self.write_shim(
            "pgrep",
            """#!/bin/sh
if [ -n "${TEST_PGREP_PID:-}" ]; then
    printf '%s\\n' "$TEST_PGREP_PID"
    exit 0
fi
exit 1
""",
        )
        self.write_shim(
            "lsof",
            """#!/bin/sh
if [ -n "${TEST_LSOF_OUTPUT:-}" ]; then
    printf '%s\\n' "$TEST_LSOF_OUTPUT"
    exit 0
fi
exit 1
""",
        )

    def run_audit(self, *args: str, env_override: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        env = {**self.env, **(env_override or {})}
        return subprocess.run(
            ["python3", str(SCRIPT), "--state", str(self.state_file), *args],
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
        )

    def test_first_run_audits_and_second_run_skips(self) -> None:
        first = self.run_audit("ghostpepper")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.assertIn("[PASS] codesign --verify --deep --strict", first.stdout)
        self.assertIn("[WARN] no notarization ticket stapled", first.stdout)
        self.assertIn("[PASS] active network sockets: none", first.stdout)
        self.assertIn("[OK] ghostpepper 2.4.4 audited and recorded", first.stdout)
        self.assertEqual(stat.S_IMODE(self.state_file.stat().st_mode), 0o600)

        self.call_log.unlink()
        second = self.run_audit("ghostpepper")
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertIn("[SKIP] ghostpepper 2.4.4 unchanged since last audit", second.stdout)
        calls = self.call_log.read_text(encoding="utf-8")
        self.assertNotIn("codesign --verify", calls)
        self.assertNotIn("xcrun stapler", calls)

    def test_outdated_cask_reports_diff_without_upgrading_until_requested(self) -> None:
        self.assertEqual(self.run_audit("ghostpepper").returncode, 0)
        self.write_brew_state(installed="2.4.4", version="2.4.5", outdated=True, sha256="cafe0123")
        self.call_log.unlink()

        check = self.run_audit("ghostpepper")
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        self.assertIn("[UPDATE] ghostpepper: 2.4.4 -> 2.4.5", check.stdout)
        self.assertIn("https://github.com/matthartman/ghost-pepper/compare/v2.4.4...v2.4.5", check.stdout)
        self.assertIn("cafe0123", check.stdout)
        self.assertNotIn("brew upgrade", self.call_log.read_text(encoding="utf-8"))

    def test_upgrade_flag_upgrades_audits_and_warns_on_plist_drift(self) -> None:
        self.assertEqual(self.run_audit("ghostpepper").returncode, 0)
        self.write_brew_state(installed="2.4.4", version="2.4.5", outdated=True)

        upgrade_script = self.temp / "upgrade.sh"
        upgrade_script.write_text(
            f"""#!/bin/sh
python3 - <<'PY'
import json, plistlib
from pathlib import Path
app = Path({str(self.app_path)!r})
plist_path = app / "Contents/Info.plist"
plist = plistlib.loads(plist_path.read_bytes())
plist["CFBundleShortVersionString"] = "2.4.5"
plist["NSCameraUsageDescription"] = "Camera"
plist["CFBundleURLTypes"] = [{{"CFBundleURLSchemes": ["com.example.gp", "com.example.extra"]}}]
plist["SUFeedURL"] = "https://other.example/appcast.xml"
plist_path.write_bytes(plistlib.dumps(plist))
brew = Path({str(self.brew_data_file)!r})
data = json.loads(brew.read_text())
data["casks"][0]["installed"] = "2.4.5"
data["casks"][0]["outdated"] = False
brew.write_text(json.dumps(data))
PY
""",
            encoding="utf-8",
        )

        result = self.run_audit(
            "--upgrade",
            "ghostpepper",
            env_override={"TEST_UPGRADE_SCRIPT": str(upgrade_script), "TEST_CDHASH": "cccc3333dddd4444"},
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("==> brew upgrade --cask ghostpepper", result.stdout)
        self.assertIn("[WARN] new privacy keys since last audit: NSCameraUsageDescription", result.stdout)
        self.assertIn("[WARN] new URL schemes since last audit: com.example.extra", result.stdout)
        self.assertIn("[WARN] update feed changed: https://example.com/appcast.xml -> https://other.example/appcast.xml", result.stdout)
        saved = json.loads(self.state_file.read_text(encoding="utf-8"))
        self.assertEqual(saved["ghostpepper"]["version"], "2.4.5")

    def test_changed_team_identifier_fails_closed_until_accepted(self) -> None:
        self.assertEqual(self.run_audit("ghostpepper").returncode, 0)
        failed = self.run_audit(
            "ghostpepper",
            env_override={"TEST_TEAM_ID": "EVILTEAM99", "TEST_CDHASH": "9999eeee"},
        )
        self.assertEqual(failed.returncode, 1)
        self.assertIn("[FAIL] TeamIdentifier changed: BBVMGXR9AY -> EVILTEAM99", failed.stdout)
        saved = json.loads(self.state_file.read_text(encoding="utf-8"))
        self.assertEqual(saved["ghostpepper"]["apps"][str(self.app_path)]["team_id"], "BBVMGXR9AY")

        accepted = self.run_audit(
            "--accept-change",
            "ghostpepper",
            env_override={"TEST_TEAM_ID": "EVILTEAM99", "TEST_CDHASH": "9999eeee"},
        )
        self.assertEqual(accepted.returncode, 0, accepted.stdout + accepted.stderr)
        self.assertIn("[WARN] TeamIdentifier changed (accepted): BBVMGXR9AY -> EVILTEAM99", accepted.stdout)

    def test_silent_binary_change_triggers_audit_and_reports_sockets(self) -> None:
        self.assertEqual(self.run_audit("ghostpepper").returncode, 0)
        result = self.run_audit(
            "ghostpepper",
            env_override={
                "TEST_CDHASH": "sparkle9999",
                "TEST_LSOF_OUTPUT": "COMMAND PID USER FD TYPE DEVICE SIZE/OFF NODE NAME\nGhostPepp 4242 rich 12u IPv4 0x1 0t0 TCP 10.0.0.2:51234->198.51.100.5:443 (ESTABLISHED)",
            },
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("==> Auditing ghostpepper 2.4.4", result.stdout)
        self.assertIn("[WARN] active network sockets (1):", result.stdout)
        self.assertIn("198.51.100.5:443", result.stdout)

    def test_invalid_signature_fails_and_invalid_token_rejected(self) -> None:
        bad_sig = self.run_audit("ghostpepper", env_override={"TEST_VERIFY_EXIT": "1"})
        self.assertEqual(bad_sig.returncode, 1)
        self.assertIn("[FAIL] codesign verify failed", bad_sig.stdout)
        self.assertFalse(self.state_file.exists())

        bad_token = self.run_audit("--not-a-cask")
        self.assertEqual(bad_token.returncode, 2)


if __name__ == "__main__":
    unittest.main()
