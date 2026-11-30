"""The quenching desktop release: the updater manifest and the sums the release workflow attaches
to the tag's GitHub release (`integrations/quenching-desktop/scripts/release_manifests.py`)."""

import hashlib
import importlib.util
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone

REPO = pathlib.Path(__file__).resolve().parents[2]
DESKTOP = REPO / "integrations" / "quenching-desktop"
SCRIPT = DESKTOP / "scripts" / "release_manifests.py"


def load_script():
    spec = importlib.util.spec_from_file_location("release_manifests", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TheReleaseManifests(unittest.TestCase):
    def setUp(self):
        self.manifests = load_script()
        self._tmp = tempfile.TemporaryDirectory()
        self.folder = pathlib.Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def put(self, name, text="x"):
        (self.folder / name).write_text(text, encoding="utf-8")

    def full_release(self):
        for name in ("quenching_8.1.0_x64-setup.exe", "quenching_8.1.0_amd64.AppImage",
                     "quenching_8.1.0_amd64.deb", "quenching_8.1.0_x64-portable.zip"):
            self.put(name, name)
        self.put("quenching_8.1.0_x64-setup.exe.sig", "SIGWIN\n")
        self.put("quenching_8.1.0_amd64.AppImage.sig", "SIGLINUX\n")

    def test_the_updater_manifest_maps_only_the_self_updating_installs(self):
        self.full_release()
        now = datetime(2026, 11, 29, 12, 0, 0, tzinfo=timezone.utc)
        got = self.manifests.latest(self.folder, "8.1.0", "holetz/quenching", "8.1.0", "notes", now)
        base = "https://github.com/holetz/quenching/releases/download/8.1.0/"
        self.assertEqual(got["version"], "8.1.0")
        self.assertEqual(got["pub_date"], "2026-11-29T12:00:00Z")
        self.assertEqual(sorted(got["platforms"]), ["linux-x86_64", "linux-x86_64-appimage",
                                                    "windows-x86_64", "windows-x86_64-nsis"])
        self.assertEqual(got["platforms"]["windows-x86_64"],
                         {"signature": "SIGWIN", "url": base + "quenching_8.1.0_x64-setup.exe"})
        self.assertEqual(got["platforms"]["linux-x86_64"],
                         {"signature": "SIGLINUX", "url": base + "quenching_8.1.0_amd64.AppImage"})

    def test_an_unsigned_build_has_no_updater_manifest(self):
        self.put("quenching_8.1.0_x64-setup.exe")
        self.put("quenching_8.1.0_amd64.AppImage")
        now = datetime.now(timezone.utc)
        self.assertIsNone(self.manifests.latest(self.folder, "8.1.0", "o/r", "8.1.0", "", now))

    def test_the_cli_writes_sums_every_file_and_latest_only_when_signed(self):
        self.full_release()
        run = subprocess.run([sys.executable, "-I", str(SCRIPT), "--artifacts", str(self.folder),
                              "--version", "8.1.0", "--repo", "holetz/quenching"],
                             capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(run.returncode, 0, run.stderr)
        latest = json.loads((self.folder / "latest.json").read_text(encoding="utf-8"))
        self.assertIn("windows-x86_64", latest["platforms"])
        lines = (self.folder / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
        names = [line.split("  ", 1)[1] for line in lines]
        self.assertEqual(names, sorted(p.name for p in self.folder.iterdir() if p.name != "SHA256SUMS"))
        for line in lines:
            digest, name = line.split("  ", 1)
            self.assertEqual(digest, hashlib.sha256((self.folder / name).read_bytes()).hexdigest())

    def test_the_cli_refuses_a_missing_folder(self):
        run = subprocess.run([sys.executable, "-I", str(SCRIPT), "--artifacts", str(self.folder / "no"),
                              "--version", "8.1.0", "--repo", "o/r"],
                             capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(run.returncode, 2)


if __name__ == "__main__":
    unittest.main()
