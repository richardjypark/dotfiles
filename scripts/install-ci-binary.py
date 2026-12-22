#!/usr/bin/env python3
"""Download, verify by SHA-256, and install a pinned CI release binary."""

import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import tomllib

DEFAULT_MANIFEST = Path(__file__).resolve().parents[1] / ".github/tools/ci-binaries.toml"


def load_entry(manifest: Path, tool: str, platform: str) -> dict[str, str]:
    data = tomllib.loads(manifest.read_text(encoding="utf-8"))
    if tool not in data or not isinstance(data[tool], dict):
        raise ValueError(f"Unknown CI binary tool: {tool}")
    entry = data[tool]
    url = entry.get(f"{platform}_url", "")
    sha256 = entry.get(f"{platform}_sha256", "")
    member = entry.get(f"{platform}_member", "")
    binary = entry.get("binary", tool)
    if not url.startswith("https://"):
        raise ValueError(f"{tool} ({platform}): URL must use https://")
    if len(sha256) != 64 or any(ch not in "0123456789abcdef" for ch in sha256):
        raise ValueError(f"{tool} ({platform}): invalid SHA-256 checksum")
    if not member or member.startswith("/") or ".." in Path(member).parts:
        raise ValueError(f"{tool} ({platform}): invalid archive member path")
    if "/" in binary or "\\" in binary or binary in ("", ".", ".."):
        raise ValueError(f"{tool}: invalid binary name")
    return {"url": url, "sha256": sha256, "member": member, "binary": binary}


def verify_sha256(path: Path, expected: str) -> None:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            digest.update(chunk)
    actual = digest.hexdigest()
    if actual != expected:
        raise ValueError(f"SHA-256 mismatch for {path.name}: expected {expected}, got {actual}")


def extract_member(archive: Path, member: str, destination: Path) -> Path:
    with tarfile.open(archive, "r:gz") as tar:
        names = {item.name.lstrip("./"): item for item in tar.getmembers()}
        info = names.get(member)
        if info is None or not info.isfile():
            raise ValueError(f"Archive member not found or not a regular file: {member}")
        extracted = tar.extractfile(info)
        if extracted is None:
            raise ValueError(f"Cannot read archive member: {member}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        with extracted, destination.open("wb") as target:
            shutil.copyfileobj(extracted, target)
    destination.chmod(0o755)
    return destination


def install_binary(manifest: Path, tool: str, platform: str, dest_dir: Path, archive_path: Path | None = None) -> Path:
    entry = load_entry(manifest, tool, platform)
    target = dest_dir / entry["binary"]
    if archive_path is not None:
        verify_sha256(archive_path, entry["sha256"])
        return extract_member(archive_path, entry["member"], target)
    with tempfile.TemporaryDirectory(prefix="ci-binary-") as work:
        downloaded = Path(work) / f"{tool}.tar.gz"
        subprocess.run(
            ["curl", "--fail", "--location", "--silent", "--show-error", "--proto", "=https",
             "--retry", "3", "--retry-all-errors",
             "--output", str(downloaded), entry["url"]],
            check=True,
        )
        verify_sha256(downloaded, entry["sha256"])
        return extract_member(downloaded, entry["member"], target)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tool")
    parser.add_argument("--dest", required=True, type=Path)
    parser.add_argument("--platform", default="linux_x86_64")
    parser.add_argument("--manifest", default=DEFAULT_MANIFEST, type=Path)
    args = parser.parse_args()
    installed = install_binary(args.manifest, args.tool, args.platform, args.dest)
    print(installed)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
