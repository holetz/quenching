"""The quenching desktop release: the updater manifest and the sums the release workflow attaches
to the tag's GitHub release (`integrations/quenching-desktop/scripts/release_manifests.py`), the
per-user bundle configuration, the workflow's publication rules and the no-admin proof script."""

import hashlib
import importlib.util
import json
import pathlib
import re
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


WORKFLOW = REPO / ".github" / "workflows" / "desktop-release.yml"
PROOF = DESKTOP / "scripts" / "prove-no-admin.ps1"
README = DESKTOP / "README.md"
VERSIONING = REPO / "docs" / "standards" / "ci-cd" / "versioning-release.md"


def job_block(text, job):
    """The lines of one top-level job of the workflow, up to the next job."""
    lines = text.splitlines()
    start = lines.index(f"  {job}:")
    end = next((i for i in range(start + 1, len(lines))
                if lines[i].startswith("  ") and not lines[i].startswith("   ") and lines[i].strip()
                and not lines[i].lstrip().startswith("#")), len(lines))
    return "\n".join(lines[start:end])


class TheBundleConfiguration(unittest.TestCase):
    def setUp(self):
        self.conf = json.loads((DESKTOP / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))
        self.bundle = self.conf["bundle"]

    def test_the_four_formats_need_no_administrator(self):
        self.assertTrue(self.bundle["active"])
        self.assertEqual(sorted(self.bundle["targets"]), ["appimage", "deb", "nsis"])
        self.assertEqual(self.bundle["windows"]["nsis"]["installMode"], "currentUser")
        self.assertNotIn("wix", self.bundle["windows"])

    def test_webview2_comes_from_the_per_user_bootstrapper(self):
        self.assertEqual(self.bundle["windows"]["webviewInstallMode"],
                         {"type": "downloadBootstrapper", "silent": True})

    def test_the_updater_block_is_injected_by_the_release_build_never_committed(self):
        self.assertNotIn("updater", self.conf.get("plugins", {}))
        self.assertNotIn("createUpdaterArtifacts", self.bundle)


class TheReleaseWorkflow(unittest.TestCase):
    def setUp(self):
        self.text = WORKFLOW.read_text(encoding="utf-8")

    def test_every_action_is_pinned_by_a_full_sha(self):
        uses = re.findall(r"^\s*-?\s*uses:\s*(\S+)", self.text, re.M)
        self.assertTrue(uses)
        for ref in uses:
            self.assertRegex(ref, r"^[\w.-]+/[\w.-]+@[0-9a-f]{40}$")

    def test_only_a_tag_publishes_and_only_the_publish_job_writes(self):
        self.assertIn("tags: ['[0-9]+.[0-9]+.[0-9]+']", self.text)
        self.assertEqual(self.text.count("contents: write"), 1)
        publish = job_block(self.text, "publish")
        self.assertIn("contents: write", publish)
        self.assertIn("if: needs.plan.outputs.publish == 'true'", publish)
        self.assertIn("publish=true", job_block(self.text, "plan").split("else")[0])

    def test_publishing_is_off_unless_the_maintainer_sets_the_variable(self):
        publish = job_block(self.text, "publish")
        self.assertIn("if: needs.plan.outputs.publish == 'true' && vars.QUENCHING_DESKTOP_PUBLISH == 'true'",
                      publish)
        for doc in (README, VERSIONING):
            with self.subTest(doc=doc.name):
                self.assertIn("QUENCHING_DESKTOP_PUBLISH", doc.read_text(encoding="utf-8"))

    def test_windows_builds_the_portable_zip_and_runs_the_proof(self):
        build = job_block(self.text, "build")
        self.assertIn("_x64-portable.zip", build)
        self.assertIn("prove-no-admin.ps1 -Installer", build)
        self.assertNotIn("msi", build)

    def test_the_updater_is_on_only_with_the_maintainer_key(self):
        self.assertIn("QUENCHING_DESKTOP_UPDATER_PUBKEY", self.text)
        self.assertIn("secrets.TAURI_SIGNING_PRIVATE_KEY", self.text)
        self.assertIn("releases/latest/download/latest.json", self.text)


class TheNoAdminProof(unittest.TestCase):
    def test_it_checks_the_manifest_the_hives_and_the_portable_marker(self):
        text = PROOF.read_text(encoding="utf-8")
        for needle in ('requestedExecutionLevel level=', 'Entries "HKLM"', 'Entries "HKCU"',
                       "--check-service", '"portable"', "LOCALAPPDATA"):
            self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
