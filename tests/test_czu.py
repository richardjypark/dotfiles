#!/usr/bin/env python3
"""Behavior tests for czu with real jj repositories and stub system commands."""

import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
from temp import temporary_directory  # noqa: E402

CZU = Path(__file__).resolve().parents[1] / "dot_local/bin/executable_czu"
JJ = shutil.which("jj")
STUB = '''#!/bin/sh
name="${0##*/}"
[ "$name $1" != "chezmoi source-path" ] || { echo "$TEST_SOURCE"; exit 0; }
echo "$name $* trust=${TRUST_ON_FIRST_USE_INSTALLERS:-0} force=${CHEZMOI_FORCE_UPDATE:-0} mac=${CHEZMOI_MACOS_MAINTENANCE_MODE:-0}" >> "$TEST_LOG"
[ "$name" != "${TEST_FAIL:-}" ]
'''


@unittest.skipUnless(JJ, "jj is required")
class CzuTest(unittest.TestCase):
    def setUp(self):
        context = temporary_directory()
        self.temp = Path(context.__enter__()).resolve()
        self.addCleanup(context.__exit__, None, None, None)
        self.bin, self.log, self.seed, self.source = (self.temp / name for name in ("bin", "log", "seed", "source"))
        self.bin.mkdir()
        self.log.touch()
        config = self.temp / "jj.toml"
        config.write_text('[user]\nname = "Test"\nemail = "test@example.invalid"\n[snapshot]\nauto-update-stale = false\n')
        self.env = {"HOME": str(self.temp), "PATH": f"{self.bin}:{Path(JJ).parent}:/usr/bin:/bin",
                    "JJ_CONFIG": str(config), "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                    "TEST_LOG": str(self.log), "TEST_SOURCE": str(self.source),
                    **{f"GIT_{role}_{key}": value for role in ("AUTHOR", "COMMITTER")
                       for key, value in (("NAME", "Test"), ("EMAIL", "test@example.invalid"))}}
        for name in ("chezmoi", "mise", "omarchy", "brew", "sudo", "czclean", "python3"):
            self.stub(name)
        for name in ("czu", "czl", "czm"):
            (self.bin / name).symlink_to(CZU)
        self.seed.mkdir()
        self.git("init", "-q", "-b", "master")
        (self.seed / ".gitignore").write_text("ignored/\n")
        (self.seed / ".chezmoidata.toml").touch()
        self.publish("one\n")
        self.run_ok("jj", "git", "clone", "--quiet", "--colocate", str(self.seed), str(self.source))

    def stub(self, name):
        path = self.bin / name
        path.write_text(STUB)
        path.chmod(0o755)

    def run_ok(self, *command, cwd=None):
        return subprocess.run(command, cwd=cwd or self.temp, env=self.env, check=True, capture_output=True, text=True).stdout

    def git(self, *arguments):
        return self.run_ok("git", *arguments, cwd=self.seed)

    def publish(self, text):
        (self.seed / "file").write_text(text)
        self.git("add", "-A")
        self.git("commit", "-qm", "change")

    def jj(self, *arguments):
        return self.run_ok("jj", *arguments, cwd=self.source)

    def czu(self, *arguments, name="czu", ostype="linux-gnu", **env):
        self.log.write_text("")
        return subprocess.run(["bash", str(self.bin / name), *arguments], cwd=self.temp, stdin=subprocess.DEVNULL,
                              env={**self.env, "OSTYPE": ostype, **env}, capture_output=True, text=True)

    def calls(self):
        return self.log.read_text().splitlines()

    def assert_only_applied(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls(), [f"chezmoi --source {self.source} apply --progress=false trust=0 force=0 mac=0"])

    def test_clean_source_gets_the_new_version(self):
        self.publish("two\n")
        self.assert_only_applied(self.czu())
        self.assertEqual((self.source / "file").read_text(), "two\n")

    def test_local_work_moves_onto_the_new_version(self):
        (self.source / "local").write_text("mine\n")
        self.publish("two\n")
        self.assert_only_applied(self.czu())
        self.assertEqual((self.source / "file").read_text(), "two\n")
        self.assertEqual(self.jj("diff", "--summary"), "A local\n")

    def test_conflict_stops_before_apply(self):
        (self.source / "file").write_text("mine\n")
        self.publish("two\n")
        result = self.czu()
        self.assertEqual(result.returncode, 1)
        self.assertIn("has a conflict", result.stderr)
        self.assertEqual(self.calls(), [])

    def test_failed_fetch_and_unknown_trunk_stop_before_apply(self):
        self.jj("config", "set", "--repo", 'revset-aliases."trunk()"', "root()")
        result = self.czu()
        self.assertEqual((result.returncode, self.calls()), (1, []))
        self.assertIn("cannot find the default branch", result.stderr)
        self.seed.rename(self.temp / "gone")
        self.assertNotEqual(self.czu().returncode, 0)
        self.assertEqual(self.calls(), [])

    def test_rewritten_history_keeps_ignored_files_out(self):
        for stale in ("true", "false"):
            with self.subTest(auto_update_stale=stale):
                self.jj("config", "set", "--repo", "snapshot.auto-update-stale", stale)
                (self.source / "ignored").mkdir(exist_ok=True)
                (self.source / "ignored/private").write_text("private\n")
                (self.source / "local").write_text(f"{stale}\n")
                self.git("checkout", "-q", "--orphan", f"new-{stale}")
                self.git("commit", "-qm", f"rewritten {stale}")
                self.git("branch", "-M", "master")
                result = self.czu()
                self.assert_only_applied(result)
                self.assertIn("was rewritten", result.stderr)
                self.assertEqual(self.jj("diff", "--summary"), "A local\n")
                self.assertTrue((self.source / ".gitignore").is_file())

    def test_plain_git_clone_updates(self):
        shutil.rmtree(self.source)
        self.run_ok("git", "clone", "-q", str(self.seed), str(self.source))
        self.publish("two\n")
        self.assert_only_applied(self.czu())
        self.assertEqual((self.source / "file").read_text(), "two\n")

    def test_arguments(self):
        self.assertEqual(self.czu("--dry-run", "-v").returncode, 0)
        self.assertIn("apply --progress=false --dry-run -v ", self.calls()[0])
        for name, arguments in (("czl", ["--plan"]), ("czm", ["x"]), ("czu", ["--all", "x"])):
            self.assertEqual(self.czu(*arguments, name=name).returncode, 2)
            self.assertEqual(self.calls(), [])
        self.assertEqual(self.czu("--help").returncode, 0)
        self.assertEqual(self.czu(CHEZMOI_SOURCE_DIR=str(self.temp)).returncode, 1)
        self.assertEqual(self.calls(), [])

    def test_all_runs_each_step_in_order(self):
        apply = f"chezmoi --source {self.source} apply --progress=false --refresh-externals --force trust=1 force=1 mac="
        linux = ["omarchy update"]
        mac = ["brew update", "brew upgrade --cask --greedy --yes", "brew upgrade --formula --yes"]
        for name, arguments, ostype, system, flag in (
            ("czu", ["--all"], "linux-gnu", linux, "0"), ("czl", [], "linux-gnu", linux, "0"),
            ("czm", [], "darwin24", mac, "1"),
        ):
            with self.subTest(name=name):
                result = self.czu(*arguments, name=name, ostype=ostype)
                self.assertEqual(result.returncode, 0, result.stderr)
                rest = ["mise install", *system, "czclean --yes",
                        f"python3 {self.source}/scripts/scan-github-text.py --private-names --weekly"]
                self.assertEqual(self.calls(), [apply + flag, *(f"{step} trust=0 force=0 mac={flag}" for step in rest)])

    def test_failed_step_stops_the_later_steps(self):
        for tool, count in (("chezmoi", 1), ("mise", 2), ("omarchy", 3)):
            with self.subTest(tool=tool):
                self.assertNotEqual(self.czu(name="czl", TEST_FAIL=tool).returncode, 0)
                self.assertEqual(len(self.calls()), count)
        for tool in ("czclean", "python3"):
            with self.subTest(tool=tool):
                result = self.czu(name="czl", TEST_FAIL=tool)
                self.assertEqual((result.returncode, len(self.calls())), (0, 5))
                self.assertIn("warning", result.stderr)


if __name__ == "__main__":
    program = unittest.main(exit=False)
    sys.exit(77 if program.result.skipped else not program.result.wasSuccessful())
