#!/usr/bin/env python3
"""Exercise managed zshenv with errexit, nounset, and a temporary mise path."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
OMARCHY_BOOTSTRAP = Path("/usr/share/omarchy/default/bash/env-bootstrap")


class ZshStartupTest(unittest.TestCase):
    def run_zshenv_omarchy_path(self, home, omarchy_path=None):
        env = {**os.environ, "HOME": str(home), "ZDOTDIR": str(home)}
        env.pop("ZSH_PROFILE_STARTUP", None)
        env.pop("OMARCHY_PATH", None)
        if omarchy_path is not None:
            env["OMARCHY_PATH"] = omarchy_path
        result = subprocess.run(
            ["zsh", "-euc", f'source "{ROOT / "dot_zshenv"}"; print -r -- "${{OMARCHY_PATH:-}}"'],
            env=env, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        return result.stdout.strip()

    def test_zshenv_sets_missing_omarchy_path_only_on_omarchy_hosts(self):
        with tempfile.TemporaryDirectory() as directory:
            omarchy_path = self.run_zshenv_omarchy_path(Path(directory))
        if OMARCHY_BOOTSTRAP.is_file():
            self.assertTrue(omarchy_path.startswith("/"), omarchy_path)
        else:
            self.assertEqual(omarchy_path, "")

    def test_zshenv_keeps_existing_omarchy_path(self):
        with tempfile.TemporaryDirectory() as directory:
            omarchy_path = self.run_zshenv_omarchy_path(Path(directory), "/opt/omarchy-test")
        self.assertEqual(omarchy_path, "/opt/omarchy-test")

    def test_zshenv_succeeds_without_optional_profile_variable(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory) / "home"
            bin_dir = Path(directory) / "bin"
            shims = Path(directory) / "mise/shims"
            home.mkdir()
            bin_dir.mkdir()
            shims.mkdir(parents=True)
            mise = bin_dir / "mise"
            mise.write_text("#!/bin/sh\nexit 0\n")
            mise.chmod(0o755)
            env = {**os.environ, "HOME": str(home), "ZDOTDIR": directory,
                   "MISE_DATA_DIR": str(shims.parent), "PATH": f"{bin_dir}:{os.environ['PATH']}"}
            env.pop("ZSH_PROFILE_STARTUP", None)
            for flags in ("c", "ec", "uc", "euc"):
                for profile in (False, True):
                    with self.subTest(flags=flags, profile=profile):
                        current = {**env}
                        if profile:
                            current["ZSH_PROFILE_STARTUP"] = "1"
                        result = subprocess.run(
                            ["zsh", f"-{flags}", f'source "{ROOT / "dot_zshenv"}"; print -r -- "$PATH"'],
                            env=current, capture_output=True, text=True,
                        )
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual(result.stderr, "")
                        entries = result.stdout.strip().split(":")
                        self.assertEqual(entries[0], str(shims))
                        self.assertEqual(entries.count(str(shims)), 1)
                        self.assertLess(entries.index(str(shims)), entries.index(str(home / ".local/bin")))
                        self.assertLess(entries.index(str(home / ".local/bin")), entries.index(str(home / ".bun/bin")))

    def test_zshrc_init_cache_survives_a_failed_generator(self):
        rendered = subprocess.run(["chezmoi", "--source", str(ROOT), "execute-template"],
                                  input=(ROOT / "dot_zshrc.tmpl").read_text(),
                                  text=True, capture_output=True, check=True).stdout
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory) / "home"
            bin_dir = Path(directory) / "bin"
            home.mkdir()
            bin_dir.mkdir()
            zshrc = Path(directory) / "zshrc"
            zshrc.write_text(rendered)
            starship = bin_dir / "starship"
            starship.write_text('#!/bin/sh\necho "STARSHIP_MARK=$STARSHIP_OUT"\n'
                                '[ "$STARSHIP_OUT" != fail ]\n')
            starship.chmod(0o755)
            cache = home / ".cache/starship-init.zsh"
            env = {**os.environ, "HOME": str(home), "ZDOTDIR": str(home), "ZSH_TEST_MODE": "1",
                   "NOTMUX": "1", "TERM": "xterm-256color", "PATH": f"{bin_dir}:/usr/bin:/bin"}
            for name in ("ZSH_PROFILE_STARTUP", "DOTFILES_MISE_BIN"):
                env.pop(name, None)

            def start(output):
                result = subprocess.run(
                    ["zsh", "-fc", f'source "{zshrc}"; print -r -- "mark=${{STARSHIP_MARK:-}}"'],
                    env={**env, "STARSHIP_OUT": output}, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stderr, "")
                return result.stdout.splitlines()[-1]

            self.assertEqual(start("fail"), "mark=")
            self.assertEqual(list(cache.parent.glob(f"{cache.name}*")), [])
            cache.write_text("")
            self.assertEqual(start("one"), "mark=one")
            self.assertEqual(start("two"), "mark=one")
            newer = cache.stat().st_mtime + 10
            os.utime(starship, (newer, newer))
            self.assertEqual(start("fail"), "mark=one")
            self.assertEqual([path.name for path in cache.parent.glob(f"{cache.name}*")], [cache.name])
            self.assertEqual(start("three"), "mark=three")

    def test_zshrc_init_cache_regenerates_when_binary_path_or_target_changes(self):
        rendered = subprocess.run(["chezmoi", "--source", str(ROOT), "execute-template"],
                                  input=(ROOT / "dot_zshrc.tmpl").read_text(),
                                  text=True, capture_output=True, check=True).stdout
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            home = root / "home"
            bin_one = root / "bin-one"
            bin_two = root / "bin-two"
            links = root / "links"
            for path in (home, bin_one, bin_two, links):
                path.mkdir()
            zshrc = root / "zshrc"
            zshrc.write_text(rendered)
            cache = home / ".cache/starship-init.zsh"
            cache.parent.mkdir(parents=True)
            cache.write_text('STARSHIP_MARK="stale-legacy"\n')

            def make_starship(path, label, mtime):
                path.write_text(f'#!/bin/sh\necho "STARSHIP_MARK={label}-$STARSHIP_RUN"\n')
                path.chmod(0o755)
                os.utime(path, (mtime, mtime))

            older = cache.stat().st_mtime - 86400
            first = bin_one / "starship"
            second = bin_two / "starship"
            make_starship(first, "one", older)
            make_starship(second, "two", older)
            symlink = links / "starship"
            symlink.symlink_to(first)

            def start(path_entry, run):
                env = {**os.environ, "HOME": str(home), "ZDOTDIR": str(home), "ZSH_TEST_MODE": "1",
                       "NOTMUX": "1", "PATH": f"{path_entry}:/usr/bin:/bin", "STARSHIP_RUN": run}
                for name in ("ZSH_PROFILE_STARTUP", "DOTFILES_MISE_BIN"):
                    env.pop(name, None)
                result = subprocess.run(
                    ["zsh", "-fc", f'source "{zshrc}"; print -r -- "mark=${{STARSHIP_MARK:-}}"'],
                    env=env, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stderr, "")
                return result.stdout.splitlines()[-1]

            self.assertEqual(start(bin_one, "a"), "mark=one-a")
            self.assertEqual(start(bin_one, "b"), "mark=one-a")
            self.assertEqual(start(bin_two, "c"), "mark=two-c")
            self.assertEqual(start(bin_two, "d"), "mark=two-c")
            self.assertEqual(start(links, "e"), "mark=one-e")
            symlink.unlink()
            symlink.symlink_to(second)
            self.assertEqual(start(links, "f"), "mark=two-f")
            self.assertEqual(start(links, "g"), "mark=two-f")

    def test_zshrc_starship_prompt_recovers_after_original_binary_is_removed(self):
        rendered = subprocess.run(["chezmoi", "--source", str(ROOT), "execute-template"],
                                  input=(ROOT / "dot_zshrc.tmpl").read_text(),
                                  text=True, capture_output=True, check=True).stdout
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            home = root / "home"
            bin_one = root / "bin-one"
            bin_two = root / "bin-two"
            for path in (home, bin_one, bin_two):
                path.mkdir()
            zshrc = root / "zshrc"
            zshrc.write_text(rendered)
            first = bin_one / "starship"
            second = bin_two / "starship"
            first.write_text(
                '#!/bin/sh\n'
                'if [ "$1" = init ] && [ "$2" = zsh ]; then\n'
                '  printf "setopt promptsubst\\n"\n'
                f'  printf "PROMPT=\x27\\$(\x27%s\x27 prompt --status=0)\x27\\n" "{first}"\n'
                f'  printf "RPROMPT=\x27\\$(\x27%s\x27 prompt --right --status=0)\x27\\n" "{first}"\n'
                '  exit 0\n'
                'fi\n'
                'echo "one:$*"\n'
            )
            second.write_text('#!/bin/sh\necho "two:$*"\n')
            first.chmod(0o755)
            second.chmod(0o755)
            env = {**os.environ, "HOME": str(home), "ZDOTDIR": str(home), "ZSH_TEST_MODE": "1",
                   "NOTMUX": "1", "PATH": f"{bin_one}:{bin_two}:/usr/bin:/bin"}
            for name in ("ZSH_PROFILE_STARTUP", "DOTFILES_MISE_BIN"):
                env.pop(name, None)
            script = (
                f'setopt hashcmds; source "{zshrc}"; '
                'print -P -- "L1=$PROMPT"; print -P -- "R1=$RPROMPT"; '
                f'rm -f "{first}"; '
                'print -P -- "L2=$PROMPT"; print -P -- "R2=$RPROMPT"'
            )
            result = subprocess.run(["zsh", "-fc", script], env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stderr, "")
            self.assertEqual(
                result.stdout.splitlines()[-4:],
                [
                    "L1=one:prompt --status=0",
                    "R1=one:prompt --right --status=0",
                    "L2=two:prompt --status=0",
                    "R2=two:prompt --right --status=0",
                ],
            )

    def test_zshrc_lazy_loads_jj_completion_through_cached_init(self):
        rendered = subprocess.run(["chezmoi", "--source", str(ROOT), "execute-template"],
                                  input=(ROOT / "dot_zshrc.tmpl").read_text(),
                                  text=True, capture_output=True, check=True).stdout
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            home = root / "home"
            bin_dir = root / "bin"
            home.mkdir()
            bin_dir.mkdir()
            zshrc = root / "zshrc"
            zshrc.write_text(rendered)
            jj = bin_dir / "jj"
            jj.write_text(
                '#!/bin/sh\n'
                'if [ "$1" = util ] && [ "$2" = completion ] && [ "$3" = zsh ]; then\n'
                '  echo "JJ_COMP_LOADED=1"\n'
                '  exit 0\n'
                'fi\n'
                'echo "JJ_RAN=$*"\n'
            )
            jj.chmod(0o755)
            cache = home / ".cache/jj-completion.zsh"
            env = {**os.environ, "HOME": str(home), "ZDOTDIR": str(home), "ZSH_TEST_MODE": "1",
                   "NOTMUX": "1", "TERM": "xterm-256color", "PATH": f"{bin_dir}:/usr/bin:/bin"}
            for name in ("ZSH_PROFILE_STARTUP", "DOTFILES_MISE_BIN"):
                env.pop(name, None)

            startup = subprocess.run(
                ["zsh", "-fc", f'source "{zshrc}"; print -r -- "loaded=${{JJ_COMP_LOADED:-0}}"'],
                env=env, capture_output=True, text=True)
            self.assertEqual(startup.returncode, 0, startup.stderr)
            self.assertEqual(startup.stderr, "")
            self.assertEqual(startup.stdout.splitlines()[-1], "loaded=0")
            self.assertFalse(cache.exists())

            first_run = subprocess.run(
                ["zsh", "-fc", f'source "{zshrc}"; jj status; print -r -- "loaded=${{JJ_COMP_LOADED:-0}}"'],
                env=env, capture_output=True, text=True)
            self.assertEqual(first_run.returncode, 0, first_run.stderr)
            self.assertEqual(first_run.stderr, "")
            self.assertEqual(first_run.stdout.splitlines()[-2:], ["JJ_RAN=status", "loaded=1"])
            self.assertTrue(cache.is_file())


if __name__ == "__main__":
    unittest.main()
