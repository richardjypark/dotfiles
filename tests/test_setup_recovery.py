#!/usr/bin/env python3
"""Exercise setup recovery without network access or host installations."""

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


def render(name):
    return subprocess.check_output(
        ["chezmoi", "--source", str(ROOT), "execute-template"],
        input=(ROOT / ".chezmoiscripts" / name).read_text(), text=True, timeout=15,
    )


def executable(path, contents):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(contents)
    path.chmod(0o755)


HOST_ENV_PREFIXES = ("MISE_", "NVM_", "XDG_", "NPM_", "npm_", "NODE_", "CHEZMOI_")


class SetupFixture(unittest.TestCase):
    """The one owner of the scratch home, helper library, and isolated environment.

    Every test that runs a rendered setup script builds on this class, so no
    test can see the host's mise, nvm, npm, or chezmoi state. Put a fake for
    any host tool a script may call in self.bin; do not rely on PATH order.
    """

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.home = self.base / "home"
        self.bin = self.home / ".local/bin"
        self.bin.mkdir(parents=True)
        self.state = self.base / "state"
        self.helper = ROOT / "dot_local/private_lib/chezmoi-helpers.sh"
        lib = self.home / ".local/lib"
        lib.mkdir()
        shutil.copyfile(self.helper, lib / "chezmoi-helpers.sh")
        shutil.copytree(ROOT / "dot_local/private_lib/chezmoi", lib / "chezmoi")
        executable(self.bin / "mise", "#!/bin/sh\nexit 1\n")
        self.env = {name: value for name, value in os.environ.items()
                    if not name.startswith(HOST_ENV_PREFIXES)}
        self.env.update(HOME=str(self.home), STATE_DIR=str(self.state),
                        PATH=f"{self.bin}:/usr/bin:/bin", VERBOSE="false",
                        GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null",
                        TRUST_ON_FIRST_USE_INSTALLERS="0", CHEZMOI_FORCE_UPDATE="0")
        self.env.pop("CHEZMOI_HELPERS_LOADED", None)

    def run_bash(self, script):
        return subprocess.run(["/bin/bash", "-c", script], env=self.env,
                              capture_output=True, text=True, timeout=20)

    def test_host_toolchain_cannot_leak_into_the_fixture(self):
        result = self.run_bash('command -v mise; mise which npm || echo no-npm-from-mise')
        self.assertEqual(result.stdout.splitlines()[0], str(self.bin / "mise"))
        self.assertIn("no-npm-from-mise", result.stdout)
        leaked = sorted(name for name in self.env
                        if name.startswith(HOST_ENV_PREFIXES) and name != "CHEZMOI_FORCE_UPDATE")
        self.assertEqual(leaked, [])


class MiseSetupTest(SetupFixture):
    @classmethod
    def setUpClass(cls):
        cls.mise_setup = render("run_onchange_after_11-setup-mise.sh.tmpl")

    def setUp(self):
        super().setUp()
        self.installs = self.home / ".local/share/mise/installs/node"
        self.pnpm_installs = self.home / ".local/share/mise/installs/pnpm"
        config = self.home / ".config/mise/config.toml"
        config.parent.mkdir(parents=True)
        config.write_text('[tools]\nnode = "24.22.1"\n')
        self.env.update(TEST_INSTALLS=str(self.installs), TEST_PNPM_INSTALLS=str(self.pnpm_installs),
                        TEST_PRUNABLE="node 24.21.0\npnpm 10.30.3",
                        TEST_LIST_FAIL="0", TEST_PRUNE_FAIL="0")
        executable(self.bin / "mise", '''#!/usr/bin/env bash
set -eu
case "$*" in
    "ls --prunable --no-header")
        [ "$TEST_LIST_FAIL" = 0 ] || exit 1
        [ -n "$TEST_PRUNABLE" ] && printf '%s\\n' "$TEST_PRUNABLE"
        ;;
    "where node@"*) printf '%s/%s\\n' "$TEST_INSTALLS" "${2#node@}" ;;
    "where pnpm@"*) printf '%s/%s\\n' "$TEST_PNPM_INSTALLS" "${2#pnpm@}" ;;
    "prune --yes --tools "*)
        printf '%s\\n' "$*" >> "$HOME/prune-called"
        if [ "$TEST_PRUNE_FAIL" = 1 ]; then
            echo 'fixture prune error' >&2
            exit 1
        fi
        ;;
    "ls --missing --no-header") printf '%s' "${TEST_MISSING:-}" ;;
    "which "*)
        case " ${TEST_MISE_WHICH:-} " in
            *" ${2} "*) ;;
            *) exit 1 ;;
        esac
        ;;
    install|reshim|"exec -- "*|--version) ;;
    *) echo "unexpected mise call: $*" >&2; exit 2 ;;
esac
''')

    def link_tool_into(self, version, name="user-tool"):
        target = self.installs / version / "bin" / name
        executable(target, '#!/bin/sh\necho fixture\n')
        (self.bin / name).symlink_to(target)
        return target

    def run_setup(self):
        result = self.run_bash(self.mise_setup)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def test_unused_mise_tools_are_pruned(self):
        self.link_tool_into("24.22.1")
        self.run_setup()
        self.assertEqual(
            (self.home / "prune-called").read_text().splitlines(),
            ["prune --yes --tools node", "prune --yes --tools pnpm"],
        )

    def test_old_node_version_with_a_link_is_kept_while_other_tools_prune(self):
        target = self.link_tool_into("24.21.0")
        self.run_setup()
        self.assertEqual(
            (self.home / "prune-called").read_text().splitlines(),
            ["prune --yes --tools pnpm"],
        )
        self.assertEqual((self.bin / "user-tool").resolve(), target)

    def test_legacy_codex_packages_are_pruned_only_when_mise_manages_codex(self):
        self.env["TEST_PRUNABLE"] = ""
        standalone_old = self.home / ".codex/packages/standalone/releases/0.151.0-aarch64-apple-darwin"
        standalone_cur = self.home / ".codex/packages/standalone/releases/0.159.2-aarch64-apple-darwin"
        daemon_old = self.home / ".codex/packages/app-server-daemon/releases/0.160.0-aarch64-apple-darwin"
        daemon_cur = self.home / ".codex/packages/app-server-daemon/releases/0.163.0-aarch64-apple-darwin"
        for folder in (standalone_old, standalone_cur, daemon_old, daemon_cur):
            folder.mkdir(parents=True)
            (folder / "bin").write_text("fixture\n")
        (self.home / ".codex/packages/standalone/current").symlink_to(standalone_cur)
        (self.home / ".codex/packages/app-server-daemon/current").symlink_to(daemon_cur)

        self.run_setup()
        self.assertTrue(standalone_old.exists())
        self.assertTrue(daemon_old.exists())

        self.env["TEST_MISE_WHICH"] = "codex"
        self.run_setup()
        self.assertFalse(standalone_old.exists())
        self.assertFalse(daemon_old.exists())
        self.assertTrue(standalone_cur.exists())
        self.assertTrue(daemon_cur.exists())

    def test_legacy_copies_are_removed_and_other_commands_are_kept(self):
        self.env["TEST_PRUNABLE"] = ""
        executable(self.bin / "jj", "#!/bin/sh\n")
        executable(self.bin / "uvx", "#!/bin/sh\n")
        executable(self.bin / "chezmoi", "#!/bin/sh\n")
        executable(self.home / ".local/neovim/bin/nvim", "#!/bin/sh\n")
        (self.bin / "nvim").symlink_to(self.home / ".local/neovim/bin/nvim")
        (self.bin / "uv").symlink_to("/opt/homebrew/bin/uv")
        self.link_tool_into("24.21.0", "claude")
        (self.bin / "pi").symlink_to("/elsewhere/pi")
        self.run_setup()
        for name in ("jj", "nvim", "uv", "uvx", "claude"):
            self.assertFalse((self.bin / name).is_symlink() or (self.bin / name).exists(), name)
        self.assertFalse((self.home / ".local/neovim").exists())
        self.assertTrue((self.bin / "chezmoi").exists())
        self.assertTrue((self.bin / "pi").is_symlink())

    def test_legacy_bun_copies_are_removed_only_when_mise_manages_bun(self):
        self.env["TEST_PRUNABLE"] = ""
        bun_dir = self.home / ".bun/bin"
        bun = bun_dir / "bun"
        bunx = bun_dir / "bunx"
        other = bun_dir / "other-pkg"
        executable(bun, "#!/bin/sh\n")
        bunx.symlink_to(bun)
        executable(other, "#!/bin/sh\n")

        self.run_setup()
        self.assertTrue(bun.exists())
        self.assertTrue(bunx.is_symlink())
        self.assertTrue(other.exists())

        self.env["TEST_MISE_WHICH"] = "bun"
        self.run_setup()
        self.assertFalse(bun.exists() or bun.is_symlink())
        self.assertFalse(bunx.exists() or bunx.is_symlink())
        self.assertTrue(other.exists())

        bun.symlink_to("/opt/homebrew/bin/bun")
        bunx.symlink_to("./bun")
        self.run_setup()
        self.assertFalse(bun.is_symlink())
        self.assertFalse(bunx.is_symlink())

        bun.symlink_to("/elsewhere/bun")
        bunx.symlink_to("/elsewhere/bunx")
        self.run_setup()
        self.assertTrue(bun.is_symlink())
        self.assertTrue(bunx.is_symlink())

    def test_missing_tools_fail_before_removing_old_copies(self):
        executable(self.bin / "jj", "#!/bin/sh\n")
        self.env.update(TEST_MISSING="jj  0.48.0  ~/.config/mise/conf.d/dotfiles.toml", TRUST_ON_FIRST_USE_INSTALLERS="1")
        result = self.run_bash(self.mise_setup)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("did not install every configured tool", result.stdout + result.stderr)
        self.assertTrue((self.bin / "jj").exists())

    def test_downloads_need_installer_trust(self):
        executable(self.bin / "jj", "#!/bin/sh\n")
        self.env["TEST_MISSING"] = "jj  0.48.0  ~/.config/mise/conf.d/dotfiles.toml"
        result = self.run_bash(self.mise_setup)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("without explicit trust", result.stdout + result.stderr)
        self.assertNotIn("did not install", result.stdout + result.stderr)
        self.assertTrue((self.bin / "jj").exists())

    def test_nothing_to_prune_or_unknown_list_skips_prune(self):
        self.env["TEST_PRUNABLE"] = ""
        self.run_setup()
        self.assertFalse((self.home / "prune-called").exists())
        self.env.update(TEST_PRUNABLE="24.21.0", TEST_LIST_FAIL="1")
        self.run_setup()
        self.assertFalse((self.home / "prune-called").exists())

    def test_prune_failure_warns_without_failing_setup(self):
        self.env.update(TEST_PRUNABLE="node 24.21.0", TEST_PRUNE_FAIL="1")
        result = self.run_setup()
        self.assertIn("could not remove unused node versions", result.stdout)
        self.assertIn("fixture prune error", result.stderr)



class TailscaleSetupTest(SetupFixture):
    @classmethod
    def setUpClass(cls):
        cls.script = render("run_onchange_after_37-setup-tailscale.sh.tmpl")

    def setUp(self):
        super().setUp()
        (self.home / ".local/share").mkdir()
        self.same_bin = f"{self.home}/.local/share/../bin"
        for name in ("tailscale", "tailscaled"):
            executable(self.bin / name, "#!/bin/sh\necho 99.0.0\n")

    def test_forced_update_keeps_only_the_packaged_tailscale(self):
        system, calls = self.base / "system", self.base / "calls"
        executable(system / "uname", '#!/bin/sh\n[ "$1" = -m ] && echo x86_64 || echo Linux\n')
        executable(system / "sudo", '#!/bin/sh\n[ "$1" = -n ] && shift\nexec "$@"\n')
        executable(system / "tailscale", "#!/bin/sh\necho 1.0.0\n")
        for name in ("apt-get", "curl"):
            executable(system / name, f'#!/bin/sh\necho {name} >> "{calls}"\n')
        self.env.update(PATH=f"{self.same_bin}:{system}:/usr/bin:/bin",
                        TRUST_ON_FIRST_USE_INSTALLERS="1", CHEZMOI_FORCE_UPDATE="1")
        result = self.run_bash(self.script)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(calls.read_text().split(), ["apt-get", "apt-get"])
        self.assertEqual(list(self.bin.glob("tailscale*")), [])

    def test_the_only_tailscale_copy_is_not_a_packaged_one(self):
        function = re.search(r"^packaged_tailscale\(\) \{.*?^\}", self.script, re.M | re.S).group()
        self.env["PATH"] = f"{self.bin}:{self.same_bin}"
        self.assertEqual(self.run_bash(f"{function}\npackaged_tailscale").returncode, 1)


if __name__ == "__main__":
    unittest.main()
