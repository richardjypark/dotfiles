#!/usr/bin/env python3
"""Check CI Go, action, binary pins, permissions, and Dependabot action groups."""

import hashlib
import importlib.util
import io
from pathlib import Path
import re
import tarfile
import tomllib
import unittest

from lib.temp import temporary_directory

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("install_ci_binary", ROOT / "scripts/install-ci-binary.py")
installer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(installer)
TRUSTED_OWNERS = {"actions", "github"}


def workflow_values(key):
    return sorted((path.name, value) for path in (ROOT / ".github/workflows").glob("*.yml")
                  for value in re.findall(rf"(?m)^\s+{key}:\s*'?([^'\s#]+)'?", path.read_text()))


class CiVersionTest(unittest.TestCase):
    def test_workflows_use_the_pinned_go_minor_line(self):
        pinned = tomllib.loads((ROOT / ".chezmoidata.toml").read_text())["pinned"]["go"]["version"]
        minor = re.fullmatch(r"go(\d+\.\d+)\.\d+", pinned).group(1)
        values = workflow_values("go-version")
        self.assertTrue(values)
        self.assertEqual({value for _, value in values}, {minor}, values)

    def test_bootstrap_installs_the_pinned_chezmoi_version(self):
        pinned = tomllib.loads((ROOT / ".chezmoidata.toml").read_text())["pinned"]["chezmoi"]["version"]
        self.assertIn(f"PINNED_CHEZMOI_VERSION:-{pinned}}}", (ROOT / "bootstrap-vps.sh").read_text())

    def test_workflows_share_one_mise_action_commit(self):
        uses = [line.strip() for path in (ROOT / ".github/workflows").glob("*.yml")
                for line in path.read_text().splitlines() if "jdx/mise-action@" in line]
        self.assertGreaterEqual(len(uses), 1)
        self.assertEqual(len(set(uses)), 1, uses)
        self.assertRegex(uses[0], r"jdx/mise-action@[0-9a-f]{40} # v\d")

    def test_all_workflows_deny_top_level_permissions(self):
        workflows = sorted((ROOT / ".github/workflows").glob("*.yml"))
        self.assertTrue(workflows)
        for path in workflows:
            text = path.read_text()
            self.assertRegex(text, r"(?m)^permissions:\s*\{\}\s*$", path.name)

    def test_secret_bearing_workflows_use_only_github_owned_actions(self):
        for path in sorted((ROOT / ".github/workflows").glob("*.yml")):
            text = path.read_text()
            if "secrets." not in text:
                continue
            for action in re.findall(r"(?m)^\s*(?:-\s+)?uses:\s+([A-Za-z0-9-]+/[A-Za-z0-9._/-]+)@", text):
                owner = action.split("/", 1)[0]
                self.assertIn(owner, TRUSTED_OWNERS, f"{path.name} uses third-party action {action} near secrets")

    def test_go_build_caches_stay_separate_and_away_from_secrets(self):
        workflows = ROOT / ".github/workflows"
        for path in sorted(workflows.glob("*.yml")):
            text = path.read_text()
            if "secrets." in text:
                self.assertEqual(text.count("actions/setup-go@"), text.count("cache: false"), path.name)
        self.assertRegex((workflows / "secret-scan.yml").read_text(),
                         r"cache-dependency-path: \|\n\s+\.github/tools/go\.sum\n\s+\.github/workflows/secret-scan\.yml\n")

    def test_pull_requests_use_intel_macos_and_pushes_use_apple_silicon(self):
        text = (ROOT / ".github/workflows/repository-validation.yml").read_text()
        self.assertIn("os: [ubuntu-24.04, macos-26]\n", text)
        self.assertIn("matrix.os == 'macos-26' && github.event_name != 'push' && 'macos-26-intel' || matrix.os", text)

    def test_dependabot_separates_github_owned_and_third_party_actions(self):
        config = (ROOT / ".github/dependabot.yml").read_text()
        self.assertIn("github-owned-actions:", config)
        self.assertIn("third-party-actions:", config)
        self.assertIn("exclude-patterns:", config)
        self.assertEqual(config.count("'actions/*'"), 2)
        self.assertEqual(config.count("'github/*'"), 2)

    def test_ci_binaries_manifest_and_offline_installer(self):
        manifest = ROOT / ".github/tools/ci-binaries.toml"
        data = tomllib.loads(manifest.read_text())
        for tool in ("mise", "zizmor"):
            entry = installer.load_entry(manifest, tool, "linux_x86_64")
            self.assertIn(data[tool]["version"], entry["url"])
        with temporary_directory() as directory:
            root = Path(directory)
            archive = root / "tool.tar.gz"
            payload = b"#!/bin/sh\necho ok\n"
            with tarfile.open(archive, "w:gz") as tar:
                info = tarfile.TarInfo("pkg/bin/demo")
                info.size = len(payload)
                tar.addfile(info, io.BytesIO(payload))
                link = tarfile.TarInfo("pkg/bin/link")
                link.type = tarfile.SYMTYPE
                link.linkname = "/etc/passwd"
                tar.addfile(link)
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            synthetic = root / "ci-binaries.toml"
            synthetic.write_text(
                '[demo]\n'
                'version = "1.0.0"\n'
                'binary = "demo"\n'
                'linux_x86_64_url = "https://example.invalid/demo.tar.gz"\n'
                f'linux_x86_64_sha256 = "{digest}"\n'
                'linux_x86_64_member = "pkg/bin/demo"\n'
                '[badlink]\n'
                'version = "1.0.0"\n'
                'binary = "badlink"\n'
                'linux_x86_64_url = "https://example.invalid/demo.tar.gz"\n'
                f'linux_x86_64_sha256 = "{digest}"\n'
                'linux_x86_64_member = "pkg/bin/link"\n'
            )
            installed = installer.install_binary(synthetic, "demo", "linux_x86_64", root / "out", archive_path=archive)
            self.assertEqual(installed.read_bytes(), payload)
            self.assertEqual(installed.stat().st_mode & 0o111, 0o111)
            with self.assertRaisesRegex(ValueError, "regular file"):
                installer.install_binary(synthetic, "badlink", "linux_x86_64", root / "out", archive_path=archive)
            bad_manifest = root / "bad.toml"
            bad_manifest.write_text(synthetic.read_text().replace(digest, "0" * 64))
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                installer.install_binary(bad_manifest, "demo", "linux_x86_64", root / "out", archive_path=archive)


if __name__ == "__main__":
    unittest.main()
