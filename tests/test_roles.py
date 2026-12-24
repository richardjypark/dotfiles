#!/usr/bin/env python3
"""Check role rendering and saved local data in temporary homes."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

try:
    import yaml
except ModuleNotFoundError:
    yaml = None


ROOT = Path(__file__).resolve().parents[1]
LOCAL_DATA = ROOT / "scripts/set-chezmoi-local-data.py"


class RoleAndOverrideTest(unittest.TestCase):
    def render_zshrc(self, os_name):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            home = root / "home"
            home.mkdir()
            for name in ("dot_zshrc.tmpl", ".chezmoitemplates/resolved-role",
                         ".chezmoitemplates/resolved-profile"):
                target = source / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((ROOT / name).read_bytes())
            config = root / "config.toml"
            config.write_text('[data]\nrole = "workstation"\nprofile = "standard"\n')
            command = ["chezmoi", "--source", str(source), "--destination", str(home),
                       "--config", str(config),
                       "--override-data", json.dumps({"chezmoi": {"os": os_name}})]
            env = {**os.environ, "HOME": str(home)}
            return subprocess.run(command + ["cat", str(home / ".zshrc")], env=env,
                                  check=True, capture_output=True, text=True).stdout

    def test_macos_zshrc_does_not_start_herdr(self):
        rendered = self.render_zshrc("darwin")
        self.assertNotIn("exec herdr", rendered, "macOS uses Rex as the terminal multiplexer")
        self.assertIn("exec herdr", self.render_zshrc("linux"))

    def test_linux_zshrc_does_not_start_herdr_inside_rex(self):
        rendered = self.render_zshrc("linux")
        self.assertIn('[[ -z "${REX_SESSION:-}" ]]', rendered, "Herdr inside Rex breaks the clipboard")

    def test_omarchy_uses_managed_zshrc_without_herdr(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            home = root / "home"
            home.mkdir()
            for name in (".chezmoiignore", "dot_zshenv", "dot_zshrc.tmpl", "private_dot_config/ghostty/config",
                         ".chezmoitemplates/resolved-role", ".chezmoitemplates/resolved-profile"):
                target = source / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((ROOT / name).read_bytes())
            config = root / "config.toml"
            config.write_text('[data]\nrole = "workstation"\nprofile = "omarchy"\n')
            command = ["chezmoi", "--source", str(source), "--destination", str(home),
                       "--config", str(config),
                       "--override-data", json.dumps({"chezmoi": {"os": "linux"}})]
            env = {**os.environ, "HOME": str(home)}
            managed = subprocess.run(command + ["managed"], env=env, check=True,
                                     capture_output=True, text=True).stdout.splitlines()
            ignored = subprocess.run(command + ["ignored"], env=env, check=True,
                                     capture_output=True, text=True).stdout.splitlines()
            self.assertIn(".zshrc", managed)
            self.assertIn(".zshenv", managed, ".zshrc activates mise only when .zshenv sets DOTFILES_MISE_BIN")
            self.assertIn(".config/ghostty/config", ignored)
            rendered = subprocess.run(command + ["cat", str(home / ".zshrc")], env=env,
                                      check=True, capture_output=True, text=True).stdout
            self.assertNotIn("exec herdr", rendered, "Omarchy login shells must not start Herdr")
            self.assertIn('"$DOTFILES_MISE_BIN" activate zsh', rendered)
            zshenv = subprocess.run(command + ["cat", str(home / ".zshenv")], env=env,
                                    check=True, capture_output=True, text=True).stdout
            self.assertIn("DOTFILES_MISE_BIN=", zshenv)

    def test_gh_wrapper_is_not_installed_on_servers(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in (".chezmoiignore", "dot_local/bin/executable_gh", "dot_local/bin/executable_dotfiles-push",
                         ".chezmoitemplates/resolved-role", ".chezmoitemplates/resolved-profile"):
                target = root / "source" / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((ROOT / name).read_bytes())
            config = root / "config.toml"
            for role, expected in (("workstation", True), ("server", False)):
                config.write_text(f'[data]\nrole = "{role}"\nprofile = "standard"\n')
                managed = subprocess.run(["chezmoi", "--source", str(root / "source"), "--destination", str(root / "home"),
                                          "--config", str(config), "managed"], env={**os.environ, "HOME": str(root / "home")},
                                         check=True, capture_output=True, text=True).stdout.splitlines()
                self.assertIn(".local/bin/dotfiles-push", managed)
                self.assertEqual(".local/bin/gh" in managed, expected, role)

    def test_role_change_reruns_onchange_with_one_persistent_state(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            destination = root / "home"
            templates = source / ".chezmoitemplates"
            scripts = source / ".chezmoiscripts"
            templates.mkdir(parents=True)
            scripts.mkdir()
            destination.mkdir()
            (templates / "resolved-role").write_bytes((ROOT / ".chezmoitemplates/resolved-role").read_bytes())
            (scripts / "run_onchange_after_00-role.sh.tmpl").write_text(
                '#!/bin/sh\nprintf "%s\\n" "{{ includeTemplate "resolved-role" . }}" '
                '>> "{{ .chezmoi.destDir }}/role-log"\n'
            )
            config = root / "chezmoi.toml"
            command = ["chezmoi", "--source", str(source), "--destination", str(destination),
                       "--config", str(config), "--persistent-state", str(root / "state"), "apply"]
            for role in ("server", "workstation", "server"):
                config.write_text(f'[git]\nautoCommit = false\n[data]\nrole = "{role}"\n')
                subprocess.run(command, check=True, capture_output=True, text=True)
            self.assertEqual((destination / "role-log").read_text().splitlines(),
                             ["server", "workstation", "server"])

    def test_always_run_script_does_not_count_as_file_drift(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            destination = root / "home"
            scripts = source / ".chezmoiscripts"
            scripts.mkdir(parents=True)
            destination.mkdir()
            (source / "dot_probe").write_text("same\n")
            (scripts / "run_after_00-always.sh").write_text("#!/bin/sh\ntrue\n")
            config = root / "chezmoi.toml"
            config.write_text("[git]\nautoCommit = false\n")
            base = ["chezmoi", "--source", str(source), "--destination", str(destination),
                    "--config", str(config), "--persistent-state", str(root / "state")]
            subprocess.run(base + ["apply"], check=True, capture_output=True, text=True)
            all_status = subprocess.run(base + ["status"], check=True, capture_output=True, text=True).stdout
            file_status = subprocess.run(base + ["status", "--exclude=scripts"],
                                         check=True, capture_output=True, text=True).stdout
            self.assertTrue(all_status.strip())
            self.assertEqual(file_status.strip(), "")

    def test_saved_role_and_explicit_override(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "chezmoi.toml"
            config.write_text('[data]\nrole = "server"\nprofile = "standard"\n')
            command = ["chezmoi", "--source", str(ROOT), "--config", str(config)]
            script = (ROOT / ".chezmoiscripts/run_onchange_after_11-setup-mise.sh.tmpl").read_text()
            env = {**os.environ, "CHEZMOI_ROLE": "", "CHEZMOI_PROFILE": ""}
            server = subprocess.run(command + ["execute-template"], input=script, text=True,
                                    capture_output=True, check=True, env=env).stdout
            self.assertIn('RESOLVED_ROLE="server"', server)
            env["CHEZMOI_ROLE"] = "workstation"
            workstation = subprocess.run(command + ["execute-template"], input=script, text=True,
                                         capture_output=True, check=True, env=env).stdout
            self.assertIn('RESOLVED_ROLE="workstation"', workstation)
            self.assertNotEqual(server, workstation)
            env["CHEZMOI_ROLE"] = "invalid"
            result = subprocess.run(command + ["execute-template"], input=script, text=True,
                                    capture_output=True, env=env)
            self.assertNotEqual(result.returncode, 0)

    def test_local_data_preserves_other_config(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            config = home / "active.toml"
            config.write_text('[git]\nautoPush = false\n\n[data]\nother = "keep"\nrole = "workstation"\n')
            bin_dir = home / "bin"
            bin_dir.mkdir()
            stub = bin_dir / "chezmoi"
            stub.write_text('#!/bin/sh\nprintf \'{"chezmoi":{"configFile":"%s"}}\\n\' "$TEST_CONFIG_PATH"\n')
            stub.chmod(0o755)
            env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "TEST_CONFIG_PATH": str(config)}
            command = ["python3", str(LOCAL_DATA), "--role", "server", "--profile", "omarchy"]
            subprocess.run(command, env=env, check=True)
            first = config.read_bytes()
            mtime = config.stat().st_mtime_ns
            self.assertIn(b'other = "keep"', first)
            self.assertIn(b'role = "server"', first)
            self.assertIn(b'profile = "omarchy"', first)
            subprocess.run(command, env=env, check=True)
            self.assertEqual(config.read_bytes(), first)
            self.assertEqual(config.stat().st_mtime_ns, mtime)

            for suffix, content in ((".json", '{"git":{"autoPush":false},"data":{"other":"keep"}}'),
                                    (".yaml", 'git:\n  autoPush: false\ndata:\n  other: keep\n')):
                if suffix == ".yaml" and yaml is None:
                    continue
                structured = home / f"active{suffix}"
                structured.write_text(content)
                env["TEST_CONFIG_PATH"] = str(structured)
                subprocess.run(command, env=env, check=True)
                parsed = json.loads(structured.read_text()) if suffix == ".json" else yaml.safe_load(structured.read_text())
                self.assertEqual(parsed["data"], {"other": "keep", "role": "server", "profile": "omarchy"})
                self.assertFalse(parsed["git"]["autoPush"])
            if yaml is None:
                self.skipTest("PyYAML is not installed; the YAML config case did not run")


if __name__ == "__main__":
    program = unittest.main(exit=False)
    if not program.result.wasSuccessful():
        sys.exit(1)
    sys.exit(77 if program.result.skipped else 0)
