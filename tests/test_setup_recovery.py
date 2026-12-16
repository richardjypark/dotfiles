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


class SetupRecoveryTest(SetupFixture):
    @classmethod
    def setUpClass(cls):
        cls.hermes = render("run_after_39-setup-hermes-agent.sh.tmpl")

    def setUp(self):
        super().setUp()
        self.prefix = self.base / "npm"
        self.env.update(TEST_PREFIX=str(self.prefix), TEST_INSTALL_FAIL="0")
        executable(self.bin / "npm", '''#!/usr/bin/env bash
set -eu
case "$1" in
    -v) echo 11.9.0 ;;
    prefix) echo "$TEST_PREFIX" ;;
    install)
        printf '%s\n' "$*" > "$HOME/install-called"
        if [ "$TEST_INSTALL_FAIL" = 1 ]; then
            echo 'fixture npm install error' >&2
            exit 1
        fi
        mkdir -p "$TEST_PREFIX/bin"
        printf '#!/bin/sh\necho "999.0.0 (Claude Code)"\n' > "$TEST_PREFIX/bin/claude"
        chmod +x "$TEST_PREFIX/bin/claude"
        ;;
    *) exit 2 ;;
esac
''')

    def test_hermes_entrypoint_skips_disabled_install(self):
        result = self.run_bash(self.hermes)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertFalse((self.home / ".local/share/hermes-agent").exists())

    def test_hermes_entrypoint_retries_failed_sync_without_marking_ready(self):
        install = self.home / ".local/share/hermes-agent"
        venv_bin = install / ".venv/bin"
        venv_bin.mkdir(parents=True)
        (install / ".git").mkdir()
        hermes_ref = re.search(r'^HERMES_REF="([^"]+)"$', self.hermes, re.MULTILINE).group(1)
        executable(self.bin / "git", f'''#!/bin/sh
case "$*" in
    *"rev-parse HEAD") echo "{hermes_ref}" ;;
    *) exit 0 ;;
esac
''')
        executable(self.bin / "uv", '''#!/bin/sh
echo sync >> "$HOME/uv.log"
if [ "$UV_FAIL" = 1 ]; then echo 'fixture uv failure' >&2; exit 2; fi
exit 0
''')
        executable(venv_bin / "hermes", '''#!/bin/sh
case "$1" in
    --version) echo 'Hermes Agent 999.0.0' ;;
    config) exit 0 ;;
    *) exit 3 ;;
esac
''')
        (self.home / ".config/dotfiles").mkdir(parents=True)
        (self.home / ".config/dotfiles/hermes-agent.enabled").touch()
        (self.home / ".hermes").mkdir()
        (self.home / ".hermes/config.yaml").write_text("model: {}\n")
        self.env.update(UV_FAIL="1", TRUST_ON_FIRST_USE_INSTALLERS="1")
        failed = self.run_bash(self.hermes)
        self.assertEqual(failed.returncode, 2, failed.stdout + failed.stderr)
        self.assertIn("fixture uv failure", failed.stderr)
        self.assertFalse(list(self.state.glob("hermes-agent-env-*.done")))

        self.env["UV_FAIL"] = "0"
        succeeded = self.run_bash(self.hermes)
        self.assertEqual(succeeded.returncode, 0, succeeded.stdout + succeeded.stderr)
        self.assertTrue(list(self.state.glob("hermes-agent-env-*.done")))
        self.assertTrue(list(self.state.glob("hermes-agent-*.done")))
        self.assertEqual((self.home / "uv.log").read_text().splitlines(), ["sync", "sync"])

        repeated = self.run_bash(self.hermes)
        self.assertEqual(repeated.returncode, 0, repeated.stdout + repeated.stderr)
        self.assertEqual((self.home / "uv.log").read_text().splitlines(), ["sync", "sync"])

    def test_tui_install_uses_ci_and_reports_npm_errors(self):
        self.env.update(INSTALL_DIR=str(self.home), TUI_DIR=str(self.home),
                        HERMES_TUI_BY_DEFAULT="true")
        executable(self.bin / "npm", '''#!/bin/sh
[ "$1" = ci ] || exit 99
echo 'fixture ci failure' >&2
exit 1
''')
        result = self.run_bash('''set -euo pipefail
eecho() { echo "$@"; }
tui_npm_deps_ready() { return 1; }
require_trust_for_remote_download() { return 0; }
set +u
. "''' + str(ROOT / 'dot_local/private_lib/chezmoi/hermes/tui.sh') + '''"
set -u
resolve_npm_cmd() { printf '%s\n' "$HOME/.local/bin/npm"; }
resolve_node_cmd() { echo /usr/bin/node; }
ensure_hermes_tui_prebuilt
''')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("fixture ci failure", result.stderr)

    def test_tui_failed_install_retries_then_builds_once(self):
        self.env.update(INSTALL_DIR=str(self.home), TUI_DIR=str(self.home),
                        HERMES_TUI_BY_DEFAULT="true", TEST_NPM_FAIL="1")
        executable(self.bin / "npm", '''#!/usr/bin/env bash
set -eu
case "$1" in
    ci)
        echo ci >> "$HOME/npm.log"
        if [ "$TEST_NPM_FAIL" = 1 ]; then echo 'fixture ci failure' >&2; exit 1; fi
        touch "$HOME/deps.ready"
        ;;
    run)
        echo build >> "$HOME/npm.log"
        touch "$HOME/build.ready"
        ;;
    *) exit 2 ;;
esac
''')
        script = f'''set -euo pipefail
eecho() {{ echo "$@"; }}
run_quiet() {{ "$@"; }}
tui_npm_deps_ready() {{ [ -f "$HOME/deps.ready" ]; }}
tui_build_fresh() {{ [ -f "$HOME/build.ready" ]; }}
require_trust_for_remote_download() {{ return 0; }}
set +u
. "{ROOT}/dot_local/private_lib/chezmoi/hermes/tui.sh"
set -u
resolve_npm_cmd() {{ printf '%s\\n' "$HOME/.local/bin/npm"; }}
resolve_node_cmd() {{ echo /usr/bin/node; }}
tui_npm_deps_ready() {{ [ -f "$HOME/deps.ready" ]; }}
tui_build_fresh() {{ [ -f "$HOME/build.ready" ]; }}
ensure_hermes_tui_prebuilt
'''
        failed = self.run_bash(script)
        self.assertNotEqual(failed.returncode, 0, failed.stdout + failed.stderr)
        self.assertFalse((self.home / "build.ready").exists())
        self.env["TEST_NPM_FAIL"] = "0"
        succeeded = self.run_bash(script)
        self.assertEqual(succeeded.returncode, 0, succeeded.stdout + succeeded.stderr)
        before = (self.home / "npm.log").read_text()
        repeated = self.run_bash(script)
        self.assertEqual(repeated.returncode, 0, repeated.stdout + repeated.stderr)
        self.assertEqual((self.home / "npm.log").read_text(), before)
        self.assertEqual(before.splitlines(), ["ci", "ci", "build"])

    def test_tui_repeat_patch_keeps_file_timestamp(self):
        target = self.home / "theme.ts"
        target.write_text("known line\n")
        before = target.stat().st_mtime_ns
        script = f'''set -eo pipefail
. "{ROOT}/dot_local/private_lib/chezmoi/hermes/tui.sh"
replace_hermes_tui_exact_line "{target}" "known line" "known line"
'''
        result = self.run_bash(script)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(target.stat().st_mtime_ns, before)

    def test_unknown_tui_theme_is_not_partly_rewritten(self):
        theme = self.home / "ui-tui/src/theme.ts"
        theme.parent.mkdir(parents=True)
        theme.write_text("    diffAdded: 'user color',\n"
                         "    diffRemoved: 'rgb(255,220,220)',\n")
        before = theme.read_bytes()
        self.env["INSTALL_DIR"] = str(self.home)
        result = self.run_bash(f'''set -eo pipefail
eecho() {{ echo "$@"; }}
vecho() {{ :; }}
. "{ROOT}/dot_local/private_lib/chezmoi/hermes/tui.sh"
ensure_hermes_tui_diff_color_patch
''')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("unknown layout", result.stdout)
        self.assertEqual(theme.read_bytes(), before)

    def test_supported_tui_theme_patch_is_repeatable(self):
        theme = self.home / "ui-tui/src/theme.ts"
        theme.parent.mkdir(parents=True)
        theme.write_text("\n".join((
            "    diffAdded: 'rgb(220,255,220)',",
            "    diffRemoved: 'rgb(255,220,220)',",
            "    diffAddedWord: 'rgb(36,138,61)',",
            "    diffRemovedWord: 'rgb(207,34,46)',",
            "    diffAdded: 'rgb(200,240,200)',",
            "    diffRemoved: 'rgb(240,200,200)',",
            "    diffAddedWord: 'rgb(27,94,32)',",
            "    diffRemovedWord: 'rgb(183,28,28)',",
        )) + "\n")
        self.env.update(INSTALL_DIR=str(self.home),
                        HERMES_TUI_DIFF_ADDED_BG="blue", HERMES_TUI_DIFF_REMOVED_BG="red",
                        HERMES_TUI_DIFF_ADDED_FG="cyan", HERMES_TUI_DIFF_REMOVED_FG="pink",
                        HERMES_TUI_DIFF_LIGHT_ADDED_BG="lightblue",
                        HERMES_TUI_DIFF_LIGHT_REMOVED_BG="lightred",
                        HERMES_TUI_DIFF_LIGHT_ADDED_FG="lightcyan",
                        HERMES_TUI_DIFF_LIGHT_REMOVED_FG="lightpink")
        script = f'''set -eo pipefail
eecho() {{ echo "$@"; }}
vecho() {{ :; }}
. "{ROOT}/dot_local/private_lib/chezmoi/hermes/tui.sh"
ensure_hermes_tui_diff_color_patch
'''
        result = self.run_bash(script)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("diffAdded: 'blue'", theme.read_text())
        before = (theme.read_bytes(), theme.stat().st_mtime_ns)
        result = self.run_bash(script)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((theme.read_bytes(), theme.stat().st_mtime_ns), before)

    def test_current_hermes_tui_layout_is_patched_and_reversible(self):
        theme = self.home / "ui-tui/src/theme.ts"
        app = self.home / "ui-tui/src/app/useMainApp.ts"
        chrome = self.home / "ui-tui/src/components/appChrome.tsx"
        for path in (theme, app, chrome):
            path.parent.mkdir(parents=True, exist_ok=True)
        theme.write_text("\n".join((
            "    diffAdded: 'rgb(31,37,33)',",
            "    diffRemoved: 'rgb(40,33,35)',",
            "    diffAddedWord: 'rgb(112,143,104)',",
            "    diffRemovedWord: 'rgb(166,100,104)',",
        )) + "\n")
        app.write_text("\n".join((
            "      // Let the cwd/branch label use a wider budget; the status rule still",
            "      // caps it to available right-side space, and the final Text truncates",
            "      // from the start so branch/repo context stays visible.",
            "      cwdLabel: fmtProjectCwdBranch(cwd, gitBranch, ui.info?.project?.name, 28),",
            "      voiceLabel: voiceRecording",
            "        ? '● REC'",
            "        : voiceProcessing",
            "          ? '◉ STT'",
            "          : `voice ${voiceEnabled ? 'on' : 'off'}${voiceTts ? ' [tts]' : ''}`",
        )) + "\n")
        chrome.write_text(
            '            <Text bold={!!sessionTitle} color={sessionTitle ? t.color.accent : t.color.label} wrap="truncate-end">\n'
        )
        self.env.update(
            INSTALL_DIR=str(self.home),
            HERMES_TUI_DIFF_ADDED_BG="rgb(31,37,33)",
            HERMES_TUI_DIFF_REMOVED_BG="rgb(40,33,35)",
            HERMES_TUI_DIFF_ADDED_FG="rgb(112,143,104)",
            HERMES_TUI_DIFF_REMOVED_FG="rgb(166,100,104)",
        )
        script = f'''set -eo pipefail
eecho() {{ echo "$@"; }}
vecho() {{ :; }}
. "{ROOT}/dot_local/private_lib/chezmoi/hermes/tui.sh"
ensure_hermes_tui_diff_color_patch
ensure_hermes_tui_status_patch
'''
        result = self.run_bash(script)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Warning:", result.stdout)
        self.assertIn("fmtProjectCwdBranch(cwd, gitBranch, ui.info?.project?.name, 56)", app.read_text())
        self.assertIn("voiceEnabled ? `voice on${voiceTts ? ' [tts]' : ''}` : ''", app.read_text())
        self.assertIn('wrap="truncate-start"', chrome.read_text())
        before = tuple((path.read_bytes(), path.stat().st_mtime_ns) for path in (theme, app, chrome))
        repeated = self.run_bash(script)
        self.assertEqual(repeated.returncode, 0, repeated.stdout + repeated.stderr)
        self.assertEqual(tuple((path.read_bytes(), path.stat().st_mtime_ns) for path in (theme, app, chrome)), before)
        revert = f'''set -eo pipefail
eecho() {{ echo "$@"; }}
vecho() {{ :; }}
. "{ROOT}/dot_local/private_lib/chezmoi/hermes/tui.sh"
remove_hermes_tui_status_patch
'''
        reverted = self.run_bash(revert)
        self.assertEqual(reverted.returncode, 0, reverted.stdout + reverted.stderr)
        self.assertIn("fmtProjectCwdBranch(cwd, gitBranch, ui.info?.project?.name, 28)", app.read_text())
        self.assertIn("voice ${voiceEnabled ? 'on' : 'off'}", app.read_text())
        self.assertIn('wrap="truncate-end"', chrome.read_text())

    def test_skin_theme_static_colors_revert_to_checkout(self):
        install = self.home / "hermes"
        theme = install / "ui-tui/src/theme.ts"
        theme.parent.mkdir(parents=True)
        native = "\n".join((
            "    thinking: c('ui_thinking') ?? derived.thinking,",
            "    diffAdded: c('diff_added') ?? derived.diffAdded,",
            "    diffRemoved: c('diff_removed') ?? derived.diffRemoved,",
            "    diffAddedWord: c('diff_added_word') ?? derived.diffAddedWord,",
            "    diffRemovedWord: c('diff_removed_word') ?? derived.diffRemovedWord,",
            "    syntaxString: c('syntax_string') ?? derived.syntaxString,",
        )) + "\n"
        theme.write_text(native)
        git = ["git", "-C", str(install), "-c", "user.name=test", "-c", "user.email=test@example.invalid"]
        subprocess.run(["git", "init", "-q", str(install)], env=self.env, check=True)
        subprocess.run(git + ["add", "."], env=self.env, check=True)
        subprocess.run(git + ["commit", "-qm", "fixture"], env=self.env, check=True)
        patched = (native
                   .replace("c('diff_added') ?? derived.diffAdded", "'rgb(31,37,33)'")
                   .replace("c('diff_removed') ?? derived.diffRemoved", "'rgb(40,33,35)'")
                   .replace("c('diff_added_word') ?? derived.diffAddedWord", "'rgb(112,143,104)'")
                   .replace("c('diff_removed_word') ?? derived.diffRemovedWord", "'rgb(166,100,104)'"))
        self.env.update(
            INSTALL_DIR=str(install),
            HERMES_TUI_DIFF_ADDED_BG="rgb(31,37,33)",
            HERMES_TUI_DIFF_REMOVED_BG="rgb(40,33,35)",
            HERMES_TUI_DIFF_ADDED_FG="rgb(112,143,104)",
            HERMES_TUI_DIFF_REMOVED_FG="rgb(166,100,104)",
        )
        script = f'''set -euo pipefail
eecho() {{ echo "$@"; }}
vecho() {{ :; }}
set +u
. "{ROOT}/dot_local/private_lib/chezmoi/hermes/tui.sh"
set -u
remove_hermes_tui_diff_color_patch
'''
        user_edit = patched.replace("derived.syntaxString", "'user color'")
        theme.write_text(user_edit)
        kept = self.run_bash(script)
        self.assertEqual(kept.returncode, 0, kept.stdout + kept.stderr)
        self.assertEqual(theme.read_text(), user_edit)

        theme.write_text(patched)
        reverted = self.run_bash(script)
        self.assertEqual(reverted.returncode, 0, reverted.stdout + reverted.stderr)
        self.assertNotIn("Warning:", reverted.stdout)
        self.assertEqual(theme.read_text(), native)
        status = subprocess.run(["git", "-C", str(install), "status", "--porcelain"],
                                env=self.env, capture_output=True, text=True, check=True)
        self.assertEqual(status.stdout, "")

    def test_unknown_tui_status_is_not_partly_rewritten(self):
        app = self.home / "ui-tui/src/app/useMainApp.ts"
        chrome = self.home / "ui-tui/src/components/appChrome.tsx"
        app.parent.mkdir(parents=True)
        chrome.parent.mkdir(parents=True)
        app.write_text("      voiceLabel: userOverride,\n"
                       "      cwdLabel: fmtCwdBranch(cwd, gitBranch, 28),\n")
        chrome.write_text('            <Text color={t.color.label} wrap="truncate-end">\n')
        before = (app.read_bytes(), chrome.read_bytes())
        self.env["INSTALL_DIR"] = str(self.home)
        result = self.run_bash(f'''set -eo pipefail
eecho() {{ echo "$@"; }}
vecho() {{ :; }}
. "{ROOT}/dot_local/private_lib/chezmoi/hermes/tui.sh"
ensure_hermes_tui_status_patch
''')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("unknown layout", result.stdout)
        self.assertEqual((app.read_bytes(), chrome.read_bytes()), before)

    def test_hermes_sync_failure_is_visible_and_does_not_mark_ready(self):
        self.env.update(INSTALL_DIR=str(self.home), VENV_DIR=str(self.home / ".venv"),
                        PYTHON_VERSION="3.12", HERMES_EXTRAS_KEY="messaging",
                        HERMES_ENV_STATE="hermes-env-test")
        setup = f'''set -euo pipefail
. "{self.helper}"
. "{ROOT}/dot_local/private_lib/chezmoi/hermes/install.sh"
HERMES_EXTRAS=(messaging)
require_trust_for_remote_download() {{ return 0; }}
'''
        executable(self.bin / "uv", '#!/bin/sh\necho "fixture uv failure" >&2\nexit 2\n')
        result = self.run_bash(setup + "\nif sync_hermes_environment; then exit 0; else exit $?; fi\n")
        self.assertEqual(result.returncode, 2)
        self.assertIn("fixture uv failure", result.stderr)
        self.assertFalse((self.state / "hermes-env-test.done").exists())
        executable(self.bin / "uv", '#!/bin/sh\nexit 0\n')
        result = self.run_bash(setup + "\nsync_hermes_environment\n")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.state / "hermes-env-test.done").exists())

    def test_hermes_version_alone_cannot_mark_environment_ready(self):
        executable(self.bin / "hermes", '#!/bin/sh\nexit 0\n')
        self.env.update(HERMES_ENV_STATE="hermes-env-test", HERMES_REF="fixture",
                        HERMES_BIN=str(self.bin / "hermes"), HERMES_HOME_DIR=str(self.home))
        setup = f'''set -euo pipefail
. "{self.helper}"
. "{ROOT}/dot_local/private_lib/chezmoi/hermes/install.sh"
hermes_current_ref() {{ echo fixture; }}
'''
        result = self.run_bash(setup + "\nhermes_ready\n")
        self.assertNotEqual(result.returncode, 0)
        self.state.mkdir()
        (self.state / "hermes-env-test.done").touch()
        self.assertEqual(self.run_bash(setup + "\nhermes_ready\n").returncode, 0)

    def test_hermes_extras_exclude_removed_cli_extra(self):
        extras = self.hermes.split("HERMES_EXTRAS=(", 1)[1].split(")", 1)[0]
        self.assertNotIn('"cli"', extras)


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


if __name__ == "__main__":
    unittest.main()
