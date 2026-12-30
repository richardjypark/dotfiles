#!/usr/bin/env python3
"""Check that modify templates merge managed keys and keep tool-written keys."""

import json
import os
import re
from pathlib import Path
import subprocess
import tempfile
import tomllib
from typing import NamedTuple
import unittest


ROOT = Path(__file__).resolve().parents[1]
ANTIGRAVITY = "dot_gemini/antigravity-cli/modify_private_settings.json"


class MergeCase(NamedTuple):
    source: str
    target: str
    managed_path: tuple[str, ...]
    drift_value: str
    tool_text: str
    tool_path: tuple[str, ...]
    tool_value: str


CASES = (
    MergeCase(
        source="private_dot_codex/modify_private_config.toml",
        target=".codex/config.toml",
        managed_path=("model",),
        drift_value="gpt-older",
        tool_text='\n[hooks.state."/tmp/hooks.json:session_start:0:0"]\ntrusted_hash = "sha256:abc"\n',
        tool_path=("hooks", "state", "/tmp/hooks.json:session_start:0:0", "trusted_hash"),
        tool_value="sha256:abc",
    ),
)
MISE = "private_dot_config/mise/modify_config.toml"
MISE_FILES = ("private_dot_config/mise/conf.d/dotfiles.toml", "private_dot_config/mise/conf.d/workstation.toml",
              "private_dot_config/mise/mise.lock")


def lookup(config, path):
    for part in path:
        config = config[part]
    return config


class ManagedConfigMergeTest(unittest.TestCase):
    def test_modify_templates_keep_tool_keys_and_reset_managed_drift(self):
        for case in CASES:
            source_name, target_name = case.source, case.target
            managed_path, drift_value = case.managed_path, case.drift_value
            tool_text, tool_path, tool_value = case.tool_text, case.tool_path, case.tool_value
            with self.subTest(target=target_name), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                source = root / "source" / source_name
                source.parent.mkdir(parents=True)
                source.write_bytes((ROOT / source_name).read_bytes())
                home = root / "home"
                home.mkdir()
                config = root / "config.toml"
                config.write_text("[data]\n")
                command = ["chezmoi", "--source", str(root / "source"), "--destination", str(home),
                           "--config", str(config), "--persistent-state", str(root / "state")]
                env = {**os.environ, "HOME": str(home)}
                target = home / target_name

                def chezmoi(*args):
                    return subprocess.run(command + list(args), env=env, check=True,
                                          capture_output=True, text=True).stdout

                chezmoi("apply", "--no-tty")
                created = target.read_text()
                self.assertTrue(created.startswith("#"))
                expected = lookup(tomllib.loads(created), managed_path)

                target.write_text(created + tool_text)
                with_tool_keys = target.read_bytes()
                self.assertEqual(chezmoi("status"), "")
                chezmoi("apply", "--no-tty")
                self.assertEqual(target.read_bytes(), with_tool_keys)

                target.write_text(created.replace(f'"{expected}"', f'"{drift_value}"', 1) + tool_text)
                self.assertIn(target_name, chezmoi("status"))
                chezmoi("apply", "--no-tty")
                merged = tomllib.loads(target.read_text())
                self.assertEqual(lookup(merged, managed_path), expected)
                self.assertEqual(lookup(merged, tool_path), tool_value)
                self.assertEqual(chezmoi("status"), "")

    def apply_to(self, source_name, target_name, live_text, template_text=None, parse=tomllib.loads, extra=()):
        """Apply one modify template to a live file; return the parsed result and `chezmoi status`."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in extra:
                copy = root / "source" / name
                copy.parent.mkdir(parents=True, exist_ok=True)
                copy.write_bytes((ROOT / name).read_bytes())
            source = root / "source" / source_name
            source.parent.mkdir(parents=True, exist_ok=True)
            source.write_text(template_text or (ROOT / source_name).read_text())
            home = root / "home"
            target = home / target_name
            target.parent.mkdir(parents=True)
            target.write_text(live_text)
            config = root / "config.toml"
            config.write_text("[data]\n")
            command = ["chezmoi", "--source", str(root / "source"), "--destination", str(home),
                       "--config", str(config), "--persistent-state", str(root / "state")]
            env = {**os.environ, "HOME": str(home)}
            subprocess.run(command + ["apply", "--no-tty"], env=env, check=True,
                           capture_output=True, text=True)
            result = target.read_text()
            status = subprocess.run(command + ["status"], env=env, check=True,
                                    capture_output=True, text=True).stdout
            return parse(result), status

    def test_codex_removes_unsafe_values_at_any_depth(self):
        live = """approval_policy = "never"
sandbox_mode = "danger-full-access"
bypass_hook_trust = true
dangerously_bypass_approvals_and_sandbox = true
[profiles.fast]
approval_policy = "never"
sandbox_mode = "danger-full-access"
model = "keep-me"
[profiles.fast.sandbox_workspace_write]
dangerously_allow_all_unix_sockets = true
network_access = true
[sandbox_workspace_write]
dangerously_allow_non_loopback_proxy = true
dangerously_allow_all_unix_sockets = false
[hooks.state."/tmp/hooks.json:session_start:0:0"]
trusted_hash = "sha256:abc"
"""
        config, status = self.apply_to("private_dot_codex/modify_private_config.toml",
                                       ".codex/config.toml", live)
        for key in ("approval_policy", "sandbox_mode", "bypass_hook_trust",
                    "dangerously_bypass_approvals_and_sandbox"):
            self.assertNotIn(key, config)
        self.assertEqual(config["profiles"]["fast"], {"model": "keep-me",
                                                       "sandbox_workspace_write": {"network_access": True}})
        self.assertEqual(config["sandbox_workspace_write"], {"dangerously_allow_all_unix_sockets": False})
        self.assertEqual(config["hooks"]["state"]["/tmp/hooks.json:session_start:0:0"]["trusted_hash"],
                         "sha256:abc")
        self.assertEqual(config["model"], "gpt-6-luna")
        self.assertEqual(status, "")

    def test_codex_keeps_safe_explicit_values(self):
        live = 'approval_policy = "on-request"\nsandbox_mode = "workspace-write"\n'
        config, status = self.apply_to("private_dot_codex/modify_private_config.toml",
                                       ".codex/config.toml", live)
        self.assertEqual(config["approval_policy"], "on-request")
        self.assertEqual(config["sandbox_mode"], "workspace-write")
        self.assertEqual(status, "")

    def test_codex_drops_the_deprecated_multi_agent_flag(self):
        live = '[features]\nmulti_agent = true\nhooks = true\n'
        config, status = self.apply_to("private_dot_codex/modify_private_config.toml",
                                       ".codex/config.toml", live)
        self.assertNotIn("multi_agent", config["features"])
        self.assertIs(config["features"]["hooks"], True)
        self.assertEqual(status, "")

    def test_mise_removes_auto_trust_settings_and_managed_tools(self):
        live = """[settings]
trusted_config_paths = ["/"]
yes = true
experimental = true
[tools]
node = "24.14.0"
codex = "latest"
"aqua:neovim/neovim" = "0.1.0"
jq = "1.7.1"
"""
        config, status = self.apply_to(MISE, ".config/mise/config.toml", live, extra=MISE_FILES)
        self.assertEqual(config["settings"], {"experimental": True})
        self.assertEqual(config["tools"], {"jq": "1.7.1"})
        self.assertEqual(status, "")

    def test_mise_keeps_a_clean_user_config_byte_for_byte(self):
        live = '[tools]\njq = "1.7.1" # mine\n'
        config, status = self.apply_to(MISE, ".config/mise/config.toml", live, parse=str, extra=MISE_FILES)
        self.assertEqual(config, live)
        self.assertEqual(status, "")

    def test_mise_starts_an_empty_config(self):
        config, status = self.apply_to(MISE, ".config/mise/config.toml", "", extra=MISE_FILES)
        self.assertEqual(config, {"tools": {}})
        self.assertEqual(status, "")

    def test_retired_keys_are_deleted(self):
        for source_name, target_name, live, path in (
            ("private_dot_codex/modify_private_config.toml", ".codex/config.toml",
             '[features]\nold_flag = true\nother = 1\n', ("features", "old_flag")),
        ):
            with self.subTest(target=target_name):
                template = (ROOT / source_name).read_text()
                marker = "{{- $retired := list"
                self.assertEqual(template.count(marker), 1)
                template = template.replace(marker, '%s "%s"' % (marker, ".".join(path)))
                config, status = self.apply_to(source_name, target_name, live, template)
                self.assertNotIn(path[1], config[path[0]])
                self.assertEqual(status, "")

    def test_antigravity_merges_status_title_and_safety_while_keeping_user_settings(self):
        managed_deny = [
            "read_file(~/.config/gh/hosts.yml)",
            "read_file(~/.git-credentials)",
            "read_file(~/.aws/credentials)",
            "read_file(~/.codex/auth.json)",
            "read_file(~/.claude/.credentials.json)",
            "command(sudo)",
            "command(su)",
            "command(dd)",
            "command(mkfs)",
            r"command(regex:mkfs\..+)",
            "command(wipefs)",
            "command(shred)",
            "command(fdisk)",
            "command(sfdisk)",
            "command(parted)",
            "command(gdisk)",
            "command(diskutil eraseDisk)",
            "command(diskutil eraseVolume)",
            "command(diskutil partitionDisk)",
            "command(git reset --hard)",
            "command(git clean)",
            "command(git push --force)",
            "command(git push -f)",
            r"command(regex:git push (--force|-f|\+).*)",
            r"command(regex:git push \S+ (--force|-f|\+).*)",
            r"command(regex:git push \S+ \S+ (--force|-f|\+).*)",
        ]
        live = json.dumps({
            "model": "gemini-4-neon",
            "colorScheme": "tokyo night",
            "useG1Credits": True,
            "toolPermission": "always-proceed",
            "permissions": {
                "allow": ["Read", "command(git)", "command(*)", "command", "unsandboxed(*)", "write_file(*)"],
                "deny": ["command(custom-tool)", "command(sudo)"],
            },
            "statusLine": {
                "type": "command",
                "command": "bash ~/.gemini/antigravity-cli/statusline.sh",
                "padding": 1,
                "enabled": True,
                "stack_with_default": False,
            },
            "title": {
                "type": "command",
                "command": "~/.gemini/antigravity-cli/old-title.sh",
                "enabled": False,
            },
        })
        settings, status = self.apply_to(
            ANTIGRAVITY, ".gemini/antigravity-cli/settings.json", live, parse=json.loads
        )
        self.assertEqual(settings["model"], "gemini-4-neon")
        self.assertEqual(settings["colorScheme"], "tokyo night")
        self.assertIs(settings["useG1Credits"], True)
        self.assertNotIn("toolPermission", settings)
        self.assertEqual(settings["permissions"]["allow"], ["Read", "command(git)"])
        self.assertEqual(
            settings["permissions"]["deny"],
            ["command(custom-tool)", "command(sudo)"] + [rule for rule in managed_deny if rule != "command(sudo)"],
        )
        self.assertEqual(
            settings["statusLine"],
            {
                "type": "command",
                "command": "~/.gemini/antigravity-cli/statusline.sh",
                "padding": 1,
                "enabled": True,
                "stack_with_default": True,
            },
        )
        self.assertEqual(
            settings["title"],
            {
                "type": "command",
                "command": "~/.gemini/antigravity-cli/title.sh",
                "enabled": False,
            },
        )
        self.assertEqual(status, "")

        turbo, _ = self.apply_to(
            ANTIGRAVITY,
            ".gemini/antigravity-cli/settings.json",
            json.dumps({"toolPermission": "turbo", "permissions": {"allow": ["read_file(*)", "unsandboxed"]}}),
            parse=json.loads,
        )
        self.assertNotIn("toolPermission", turbo)
        self.assertEqual(turbo["permissions"]["allow"], [])

        safe_preset, _ = self.apply_to(
            ANTIGRAVITY,
            ".gemini/antigravity-cli/settings.json",
            json.dumps({"toolPermission": "proceed-in-sandbox"}),
            parse=json.loads,
        )
        self.assertEqual(safe_preset["toolPermission"], "proceed-in-sandbox")

        repaired, status = self.apply_to(
            ANTIGRAVITY,
            ".gemini/antigravity-cli/settings.json",
            json.dumps({"model": "gemini-4-neon", "statusLine": True, "title": "bad", "permissions": "bad"}),
            parse=json.loads,
        )
        self.assertEqual(repaired["model"], "gemini-4-neon")
        self.assertEqual(
            repaired["statusLine"],
            {
                "type": "command",
                "command": "~/.gemini/antigravity-cli/statusline.sh",
                "stack_with_default": True,
            },
        )
        self.assertEqual(
            repaired["title"],
            {
                "type": "command",
                "command": "~/.gemini/antigravity-cli/title.sh",
            },
        )
        self.assertEqual(repaired["permissions"], {"deny": managed_deny})
        self.assertEqual(status, "")

    def test_antigravity_keeps_matching_settings_byte_for_byte_and_creates_private_file(self):
        managed_deny = [
            "read_file(~/.config/gh/hosts.yml)",
            "read_file(~/.git-credentials)",
            "read_file(~/.aws/credentials)",
            "read_file(~/.codex/auth.json)",
            "read_file(~/.claude/.credentials.json)",
            "command(sudo)",
            "command(su)",
            "command(dd)",
            "command(mkfs)",
            r"command(regex:mkfs\..+)",
            "command(wipefs)",
            "command(shred)",
            "command(fdisk)",
            "command(sfdisk)",
            "command(parted)",
            "command(gdisk)",
            "command(diskutil eraseDisk)",
            "command(diskutil eraseVolume)",
            "command(diskutil partitionDisk)",
            "command(git reset --hard)",
            "command(git clean)",
            "command(git push --force)",
            "command(git push -f)",
            r"command(regex:git push (--force|-f|\+).*)",
            r"command(regex:git push \S+ (--force|-f|\+).*)",
            r"command(regex:git push \S+ \S+ (--force|-f|\+).*)",
        ]
        live = (
            '{\n "colorScheme": "dark",\n'
            ' "permissions": {\n  "deny": [\n'
            + ',\n'.join(f'   {json.dumps(rule)}' for rule in managed_deny)
            + '\n  ]\n },\n'
            ' "statusLine": {\n'
            '  "stack_with_default": true,\n'
            '  "type": "command",\n'
            '  "command": "~/.gemini/antigravity-cli/statusline.sh",\n'
            '  "enabled": false\n'
            ' },\n'
            ' "title": {\n'
            '  "type": "command",\n'
            '  "command": "~/.gemini/antigravity-cli/title.sh",\n'
            '  "enabled": false\n'
            ' }\n}\n'
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source" / ANTIGRAVITY
            source.parent.mkdir(parents=True)
            source.write_bytes((ROOT / ANTIGRAVITY).read_bytes())
            target = root / "home/.gemini/antigravity-cli/settings.json"
            target.parent.mkdir(parents=True)
            target.write_text(live)
            (root / "home/.gemini").chmod(0o755)
            target.parent.chmod(0o755)
            target.chmod(0o600)
            (root / "config.toml").write_text("umask = 0o022\n[data]\n")
            command = ["chezmoi", "--source", str(root / "source"), "--destination", str(root / "home"),
                       "--config", str(root / "config.toml"), "--persistent-state", str(root / "state")]
            env = {**os.environ, "HOME": str(root / "home")}
            self.assertEqual(subprocess.run(command + ["status"], env=env, check=True,
                                            capture_output=True, text=True).stdout, "")
            subprocess.run(command + ["apply", "--no-tty"], env=env, check=True, capture_output=True)
            self.assertEqual(target.read_text(), live)
            target.unlink()
            subprocess.run(command + ["apply", "--no-tty"], env=env, check=True, capture_output=True)
            created = json.loads(target.read_text())
            self.assertEqual(
                created,
                {
                    "permissions": {"deny": managed_deny},
                    "statusLine": {
                        "type": "command",
                        "command": "~/.gemini/antigravity-cli/statusline.sh",
                        "stack_with_default": True,
                    },
                    "title": {
                        "type": "command",
                        "command": "~/.gemini/antigravity-cli/title.sh",
                    },
                },
            )
            self.assertEqual(subprocess.run(command + ["status"], env=env, check=True,
                                            capture_output=True, text=True).stdout, "")
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            self.assertEqual((root / "home/.gemini").stat().st_mode & 0o777, 0o755)

    def test_antigravity_fails_closed_on_invalid_or_non_object_json(self):
        for broken in ("{invalid", "[]", "null"):
            with self.subTest(broken=broken), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                source = root / "source" / ANTIGRAVITY
                source.parent.mkdir(parents=True)
                source.write_bytes((ROOT / ANTIGRAVITY).read_bytes())
                target = root / "home/.gemini/antigravity-cli/settings.json"
                target.parent.mkdir(parents=True)
                target.write_text(broken)
                (root / "config.toml").write_text("[data]\n")
                command = ["chezmoi", "--source", str(root / "source"), "--destination", str(root / "home"),
                           "--config", str(root / "config.toml"), "--persistent-state", str(root / "state")]
                env = {**os.environ, "HOME": str(root / "home")}
                result = subprocess.run(command + ["apply", "--no-tty"], env=env,
                                        capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(target.read_text(), broken)


if __name__ == "__main__":
    unittest.main()
