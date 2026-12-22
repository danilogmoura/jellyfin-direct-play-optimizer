"""Download the portable ffsubsync release binary for this OS (no fixed paths).

Saves under <repo>/tools/ffsubsync/ and prints the FFSUBSYNC_PATH value to use.
Re-run any time; it overwrites the previous download. Python stdlib only.
"""

from __future__ import annotations

import hashlib
import json
import platform
import shutil
import sys
import urllib.request
from pathlib import Path

RELEASE_API = "https://api.github.com/repos/smacke/ffsubsync/releases/latest"
ASSET_BY_OS = {
    "Windows": "windows-x86_64.zip",
    "Linux": "linux-x86_64.tar.gz",
    "Darwin": "macos-x86_64.tar.gz",
}
BIN_BY_OS = {"Windows": "ffsubsync.exe", "Linux": "ffsubsync", "Darwin": "ffsubsync"}


def main() -> int:
    system = platform.system()
    asset_name = ASSET_BY_OS.get(system)
    if asset_name is None:
        print(f"Unsupported OS for portable binaries: {system}", file=sys.stderr)
        return 1

    print(f"Querying latest ffsubsync release for {system} ({asset_name}) ...")
    request = urllib.request.Request(RELEASE_API, headers={"User-Agent": "jellyfin-direct-play-optimizer"})
    with urllib.request.urlopen(request, timeout=30) as response:
        release = json.load(response)

    asset = next((item for item in release["assets"] if item["name"] == asset_name), None)
    if asset is None:
        print(f"Asset {asset_name} not found in release {release['tag_name']}", file=sys.stderr)
        return 1

    repo_root = Path(__file__).resolve().parent.parent
    target_dir = repo_root / "tools" / "ffsubsync"
    target_dir.mkdir(parents=True, exist_ok=True)
    download_path = target_dir / asset_name
    expected_sha = (asset.get("digest") or "").removeprefix("sha256:")

    print(f"Downloading {release['tag_name']} ({asset['size'] / 1_000_000:.1f} MB) ...")
    with urllib.request.urlopen(asset["browser_download_url"], timeout=300) as stream:
        download_path.write_bytes(stream.read())

    if expected_sha:
        actual = hashlib.sha256(download_path.read_bytes()).hexdigest()
        if actual != expected_sha:
            print(f"SHA-256 mismatch: expected {expected_sha}, got {actual}", file=sys.stderr)
            download_path.unlink(missing_ok=True)
            return 1
        print("SHA-256 verified.")
    else:
        print("WARNING: release API returned no digest; integrity not verified.")

    extract_dir = target_dir / "bin"
    if extract_dir.exists():
        shutil.rmtree(extract_dir)
    extract_dir.mkdir(parents=True)
    if asset_name.endswith(".zip"):
        import zipfile

        with zipfile.ZipFile(download_path) as archive:
            members = [item for item in archive.namelist() if not item.endswith("/")]
            if len(members) == 1:
                archive.extract(members[0], extract_dir)
            else:
                archive.extractall(extract_dir)
    else:
        import tarfile

        with tarfile.open(download_path) as archive:
            names = [item for item in archive.getnames() if not item.endswith("/")]
            if len(names) == 1:
                member = archive.getmember(names[0])
                member.name = Path(member.name).name
                archive.extract(member, extract_dir)
            else:
                archive.extractall(extract_dir)
    download_path.unlink(missing_ok=True)

    binary = extract_dir / BIN_BY_OS[system]
    if not binary.is_file():
        # Some archives nest a folder; search one level deep.
        matches = list(extract_dir.rglob(BIN_BY_OS[system]))
        if not matches:
            print("Could not locate the ffsubsync binary after extraction.", file=sys.stderr)
            print(f"Extracted files: {[p.name for p in extract_dir.rglob('*') if p.is_file()]}", file=sys.stderr)
            return 1
        binary = matches[0]
    if system != "Windows":
        binary.chmod(0o755)

    print()
    print("Installed. Point the scripts at it with (PowerShell):")
    print(f'  $env:FFSUBSYNC_PATH = "{binary}"')
    print("Or (bash/WSL):")
    print(f"  export FFSUBSYNC_PATH='{binary}'")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
