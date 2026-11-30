"""Builds the manifests of a quenching desktop release.

Reads the folder with the artifacts the `desktop-release.yml` matrix produced (installers, the
portable zip, the updater packages' `.sig` signatures) and writes into it:

- `latest.json` — the Tauri updater manifest, only when the build signed the updater packages;
  its URLs are the assets of the tag's GitHub release;
- `SHA256SUMS` — the hash of every file in the folder, in the `sha256sum -c` format, which
  `bootstrap.py --desktop` checks a download against.

Only the installs that replace themselves without an administrator enter `latest.json`: the
per-user NSIS installer and the AppImage. The .deb and the portable zip never update themselves.

Usage:
    python3 integrations/quenching-desktop/scripts/release_manifests.py --artifacts <folder> \
        --version 8.1.0 --repo holetz/quenching [--tag 8.1.0] [--notes "text"]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

SUMS = "SHA256SUMS"
LATEST = "latest.json"

# (updater platform key, kind, file-name suffix): the installs that update themselves.
UPDATABLE = (
    ("windows-x86_64", "nsis", re.compile(r"_x64-setup\.exe$")),
    ("linux-x86_64", "appimage", re.compile(r"_amd64\.AppImage$")),
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def asset_url(repo: str, tag: str, name: str) -> str:
    return f"https://github.com/{repo}/releases/download/{tag}/{name}"


def latest(folder: Path, version: str, repo: str, tag: str, notes: str, now: datetime) -> dict | None:
    """The updater manifest, or None when no updatable package carries a signature."""
    platforms: dict[str, dict[str, str]] = {}
    for file in sorted(p for p in folder.iterdir() if p.is_file()):
        for key, kind, suffix in UPDATABLE:
            signature = file.with_name(file.name + ".sig")
            if not suffix.search(file.name) or not signature.is_file():
                continue
            entry = {"signature": signature.read_text(encoding="utf-8").strip(),
                     "url": asset_url(repo, tag, file.name)}
            platforms[key] = entry
            platforms[f"{key}-{kind}"] = entry
    if not platforms:
        return None
    stamp = now.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    return {"version": version, "notes": notes, "pub_date": stamp,
            "platforms": dict(sorted(platforms.items()))}


def sums(folder: Path) -> str:
    return "".join(f"{sha256(p)}  {p.name}\n" for p in sorted(folder.iterdir())
                   if p.is_file() and p.name != SUMS)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--artifacts", type=Path, required=True, help="folder with the matrix artifacts")
    parser.add_argument("--version", required=True, help="the app version, which is the quenching tag")
    parser.add_argument("--repo", required=True, help="owner/name of the GitHub repository")
    parser.add_argument("--tag", default=None, help="the release tag (default: the version)")
    parser.add_argument("--notes", default="", help="release notes for the updater")
    args = parser.parse_args(argv)
    if not args.artifacts.is_dir():
        sys.stderr.write(f"release_manifests: {args.artifacts} is not a folder\n")
        return 2
    manifest = latest(args.artifacts, args.version, args.repo, args.tag or args.version, args.notes,
                      datetime.now(timezone.utc))
    if manifest is None:
        sys.stdout.write(f"{LATEST}: not written (no signed updater package)\n")
    else:
        (args.artifacts / LATEST).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        sys.stdout.write(f"{LATEST}: {', '.join(manifest['platforms'])}\n")
    (args.artifacts / SUMS).write_text(sums(args.artifacts), encoding="utf-8", newline="\n")
    sys.stdout.write(f"{SUMS}: written\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
