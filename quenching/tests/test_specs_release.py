"""The version lockstep — `bump_release_artifacts` proved against a disposable tree standing
in for the real artifacts (`RELEASE_ARTIFACTS`) and its changelog gate, never the plugin's own, so this runs
safely on every test run without ever bumping a real version.

Migrated from the pre-refactor specs script's `release_lockstep_failures`. Both directions
matter: agreeing values all move together, and one already-drifted value refuses before
any artifact is touched — kept as two separate cases below rather than folded into one, so
a failure names which direction broke.
"""
import argparse
import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
import unittest.mock
from pathlib import Path

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common.io import read_text, write_text
from quenching.common.modules import MANIFEST, load_manifest, release_artifacts
from quenching.specs.release import (
    RELEASE_ARTIFACTS as REAL_ARTIFACTS,
    _RELEASE_JSON_VERSION_RE,
    _RELEASE_PY_VERSION_RE,
    bump_release_artifacts,
)

# One value per artifact `kind`, each pre-set to the old version the bump must move away from.
# The repository publishes no marketplace plugin, so the lockstep is proved over a synthetic manifest
# that still declares a catalog and two published plugins.
PUBLISHED = ["plugin-a", "plugin-b"]
CATALOG = ".claude-plugin/marketplace.json"


def synthetic_manifest():
    manifest = load_manifest(Path(__file__).resolve().parents[2])
    manifest["plugins"] = [{"name": name, "path": "plugins/" + name, "marketplace": True} for name in PUBLISHED]
    manifest["marketplace"] = CATALOG
    return manifest


RELEASE_ARTIFACTS = release_artifacts(synthetic_manifest())
KINDS = {
    "plain": "9.9.9\n",
    "json": '{\n  "name": "x",\n  "version": "9.9.9"\n}\n',
    "jsonall": json.dumps({"plugins": [
        {"name": name, "version": "9.9.9"}
        for name in PUBLISHED]}),
    "py": 'VERSION = "9.9.9"  # a comment that must survive the bump\n',
}


class Lockstep(unittest.TestCase):
    def setUp(self):
        tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(tmpdir.cleanup)
        self.tmp = tmpdir.name
        for rel, kind in RELEASE_ARTIFACTS:
            path = os.path.join(self.tmp, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            write_text(path, KINDS[kind])
        manifest = synthetic_manifest()
        source = Path(self.tmp) / manifest["source"] / "assets"
        # Module records name source closures load_manifest checks exist; stand them up empty.
        for module in manifest["modules"]:
            support = module["generatedSupport"]
            for package in [*module["owned"]["packages"], *support["packages"]]:
                (source / "bin/quenching" / package).mkdir(parents=True, exist_ok=True)
            for reference in support["references"]:
                (source.parent / "references" / reference).mkdir(parents=True, exist_ok=True)
            for hook in module["owned"].get("hooks", []):
                (source / "hooks").mkdir(parents=True, exist_ok=True)
                (source / "hooks" / (hook["name"] + ".py")).write_text("print('{}')\n")
            for skill in module["owned"]["skills"]:
                (source.parent / "skills" / skill).mkdir(parents=True, exist_ok=True)
                (source.parent / "skills" / skill / "SKILL.md").write_text("x\n")
        marketplace = [p for p in manifest["plugins"] if p["marketplace"]]
        for plugin in marketplace:
            (Path(self.tmp) / plugin["path"] / ".claude-plugin/plugin.json").write_text(
                json.dumps({"name": plugin["name"], "version": "9.9.9"}))
        market = Path(self.tmp) / manifest["marketplace"]
        market.write_text(json.dumps({"plugins": [
            {"name": p["name"], "source": "./" + p["path"], "version": "9.9.9"}
            for p in marketplace]}))
        self.manifest_path = Path(self.tmp) / MANIFEST
        self.manifest_path.write_text(json.dumps(manifest))
        write_text(os.path.join(self.tmp, "CHANGELOG.md"), "# Changelog\n\n## 9.10.0\n\nNew.\n")
        self.initial = {rel: read_text(os.path.join(self.tmp, rel)) for rel, _ in RELEASE_ARTIFACTS}

    def test_four_agreeing_artifacts_are_reported_moved(self):
        result = bump_release_artifacts(self.tmp, "9.10.0")
        self.assertTrue(result["ok"], result.get("error"))
        self.assertEqual((result["oldVersion"], result["newVersion"]), ("9.9.9", "9.10.0"))

    def test_a_published_plugin_manifest_moves_with_the_lockstep(self):
        bump_release_artifacts(self.tmp, "9.10.0")
        text = read_text(os.path.join(self.tmp, "plugins/plugin-a/.claude-plugin/plugin.json"))
        self.assertEqual(json.loads(text)["version"], "9.10.0")

    def test_a_manifest_without_a_catalog_moves_only_the_version_and_the_constant(self):
        manifest = json.loads(self.manifest_path.read_text())
        del manifest["marketplace"]
        manifest["plugins"] = []
        self.manifest_path.write_text(json.dumps(manifest))
        result = bump_release_artifacts(self.tmp, "9.10.0")
        self.assertTrue(result["ok"], result.get("error"))
        self.assertEqual({"quenching/VERSION", "quenching/assets/bin/quenching/common/version.py"},
                         {a["path"] for a in result["artifacts"]})

    def test_every_artifact_reads_back_the_new_version(self):
        bump_release_artifacts(self.tmp, "9.10.0")
        pattern = {"plain": None, "json": _RELEASE_JSON_VERSION_RE,
                   "jsonall": _RELEASE_JSON_VERSION_RE, "py": _RELEASE_PY_VERSION_RE}
        for rel, kind in RELEASE_ARTIFACTS:
            with self.subTest(artifact=rel):
                text = read_text(os.path.join(self.tmp, rel))
                pat = pattern[kind]
                got = ({text.strip()} if pat is None
                       else {m.group(2) for m in pat.finditer(text)})
                self.assertEqual(got, {"9.10.0"})

    def test_bumping_a_py_artifact_touches_only_the_quoted_value(self):
        # The substitution is a regex on the VERSION line, not a line replacement — a comment
        # riding the same line must survive it.
        bump_release_artifacts(self.tmp, "9.10.0")
        text = read_text(os.path.join(
            self.tmp, "quenching/assets/bin/quenching/common/version.py"))
        self.assertIn("# a comment that must survive the bump", text)

    def test_an_entry_with_no_body_is_refused_before_writes(self):
        write_text(os.path.join(self.tmp, "CHANGELOG.md"), "# Changelog\n\n## 9.10.0\n\n## 9.9.9\n\nx\n")
        result = bump_release_artifacts(self.tmp, "9.10.0")
        self.assertFalse(result["ok"])
        self.assertIn("no body", result["error"])
        self.assertEqual(self.initial, {rel: read_text(os.path.join(self.tmp, rel)) for rel in self.initial})

    def test_a_release_without_a_matching_changelog_entry_is_refused_before_writes(self):
        write_text(os.path.join(self.tmp, "CHANGELOG.md"), "# Changelog\n\n## 9.9.9\n")

        result = bump_release_artifacts(self.tmp, "9.10.0")

        self.assertFalse(result["ok"])
        self.assertIn("CHANGELOG.md", result["error"])
        self.assertIn("9.10.0", result["error"])
        for rel, kind in RELEASE_ARTIFACTS:
            with self.subTest(artifact=rel):
                self.assertEqual(read_text(os.path.join(self.tmp, rel)), self.initial[rel])

    def test_a_lockstep_already_drifted_is_refused_rather_than_compounded(self):
        # Precondition: one artifact disagreeing with the rest BEFORE the bump is a refusal,
        # not a fifth value folded into the compare.
        write_text(os.path.join(self.tmp, "quenching/VERSION"), "9.9.8\n")
        result = bump_release_artifacts(self.tmp, "9.10.0")
        self.assertFalse(result["ok"])

    def test_a_drifted_lockstep_is_refused_before_any_artifact_is_written(self):
        write_text(os.path.join(self.tmp, "quenching/VERSION"), "9.9.8\n")
        bump_release_artifacts(self.tmp, "9.10.0")
        for rel, kind in RELEASE_ARTIFACTS:
            if rel == "quenching/VERSION":
                continue
            with self.subTest(artifact=rel):
                self.assertEqual(read_text(os.path.join(self.tmp, rel)), self.initial[rel])

    def test_a_marketplace_entry_without_a_version_is_refused(self):
        path = os.path.join(self.tmp, ".claude-plugin/marketplace.json")
        write_text(path, '{"plugins": [{"name": "a", "version": "9.9.9"}, {"name": "b"}]}')
        self.assertFalse(bump_release_artifacts(self.tmp, "9.10.0")["ok"])

    def add_published_consumer(self):
        manifest = json.loads(self.manifest_path.read_text())
        manifest["plugins"].append({"name": "quenching-extra", "path": "quenching-extra",
                                    "marketplace": True})
        self.manifest_path.write_text(json.dumps(manifest))
        folder = Path(self.tmp) / "quenching-extra"
        (folder / ".claude-plugin").mkdir(parents=True)
        (folder / ".claude-plugin/plugin.json").write_text(json.dumps({
            "name": "quenching-extra", "version": "9.9.9"}))
        market_path = Path(self.tmp) / ".claude-plugin/marketplace.json"
        market = json.loads(market_path.read_text())
        market["plugins"].append({"name": "quenching-extra", "source": "./quenching-extra",
                                 "version": "9.9.9"})
        market_path.write_text(json.dumps(market))
        return folder

    def test_target_manifest_adds_release_surfaces_without_changing_bundled_export(self):
        folder = self.add_published_consumer()
        result = bump_release_artifacts(self.tmp, "9.10.0")
        self.assertTrue(result["ok"], result.get("error"))
        self.assertEqual("9.10.0", json.loads((folder / ".claude-plugin/plugin.json").read_text())["version"])
        extra = "quenching-extra/.claude-plugin/plugin.json"
        self.assertIn(extra, {a["path"] for a in result["artifacts"]})
        self.assertNotIn((extra, "json"), RELEASE_ARTIFACTS)

    def test_new_target_consumer_drift_refuses_before_any_existing_surface_changes(self):
        folder = self.add_published_consumer()
        (folder / ".claude-plugin/plugin.json").write_text(json.dumps({
            "name": "quenching-extra", "version": "9.9.8"}))
        before = {p: p.read_bytes() for p in Path(self.tmp).rglob("*") if p.is_file()}
        result = bump_release_artifacts(self.tmp, "9.10.0")
        self.assertFalse(result["ok"])
        self.assertIn("lockstep already disagrees", result["error"])
        self.assertEqual(before, {p: p.read_bytes() for p in before})

    def test_missing_manifest_refuses_without_version_writes(self):
        self.manifest_path.unlink()
        before = {p: p.read_bytes() for p in Path(self.tmp).rglob("*") if p.is_file()}
        result = bump_release_artifacts(self.tmp, "9.10.0")
        self.assertFalse(result["ok"])
        self.assertIn("module manifest refused", result["error"])
        self.assertEqual(before, {p: p.read_bytes() for p in before})

    def test_extra_marketplace_entry_refuses_before_any_writes(self):
        path = Path(self.tmp) / ".claude-plugin/marketplace.json"
        market = json.loads(path.read_text())
        market["plugins"].append({"name": "undeclared", "version": "9.9.9"})
        path.write_text(json.dumps(market))
        before = {p: p.read_bytes() for p in Path(self.tmp).rglob("*") if p.is_file()}
        result = bump_release_artifacts(self.tmp, "9.10.0")
        self.assertFalse(result["ok"])
        self.assertIn("marketplace plugins", result["error"])
        self.assertEqual(before, {p: p.read_bytes() for p in before})

    def test_marketplace_failure_refuses_before_any_version_moves(self):
        manifest = json.loads(self.manifest_path.read_text())
        catalog = Path(self.tmp) / manifest["marketplace"]
        original = catalog.read_text()
        for failure in ("missing", "unlisted", "wrong path", "malformed"):
            with self.subTest(failure=failure):
                catalog.write_text(original)
                document = json.loads(original)
                if failure == "missing":
                    catalog.unlink()
                else:
                    if failure == "unlisted":
                        document["plugins"] = []
                    elif failure == "wrong path":
                        document["plugins"][0]["source"] = "./plugins/absent"
                    else:
                        document["plugins"] = None
                    catalog.write_text(json.dumps(document))
                before = {p: p.read_bytes() for p in Path(self.tmp).rglob("*") if p.is_file()}
                result = bump_release_artifacts(self.tmp, "9.10.0")
                self.assertFalse(result["ok"], result)
                self.assertIn(catalog.relative_to(self.tmp).as_posix(), result["error"])
                self.assertEqual(before, {p: p.read_bytes() for p in before})
        catalog.write_text(original)


GENERATOR = (
    "import pathlib, sys\n"
    "v = pathlib.Path('quenching/VERSION').read_text().strip()\n"
    "pathlib.Path('copy.txt').write_text('copy ' + v + '\\n')\n"
)


class CmdReleaseCommit(Lockstep):
    """`cmd_release` in a disposable git repository: the commit is self-contained."""

    def setUp(self):
        super().setUp()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "t")
        self.git("config", "commit.gpgsign", "false")
        write_text(os.path.join(self.tmp, "copy.txt"), "copy\n")
        write_text(os.path.join(self.tmp, "CHANGELOG.md"), "# Changelog\n\n## 9.9.9\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "init")
        # The repository releases from its own source: the `cq` running is its `quenching/` folder.
        source = unittest.mock.patch("quenching.deploy.tree.source_root",
                                     return_value=Path(self.tmp).resolve() / "quenching")
        source.start()
        self.addCleanup(source.stop)
        write_text(os.path.join(self.tmp, "CHANGELOG.md"), "# Changelog\n\n## 9.10.0\n\nNew.\n\n## 9.9.9\n")

    def git(self, *argv):
        return subprocess.run(["git", *argv], cwd=self.tmp, capture_output=True, text=True,
                              check=True).stdout

    def test_a_primary_branch_with_a_slash_is_not_refused_as_the_wrong_branch(self):
        self.git("branch", "-m", "main", "team/main")
        self.git("update-ref", "refs/remotes/origin/team/main", "HEAD")
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/team/main")
        write_text(os.path.join(self.tmp, "stray.txt"), "dirty\n")  # stop before any write
        from quenching.specs.commands.output import Emitter
        from quenching.specs.commands.release import cmd_release
        cwd = os.getcwd()
        os.chdir(self.tmp)
        self.addCleanup(os.chdir, cwd)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cmd_release(argparse.Namespace(new_version="9.10.0", json=True), self.tmp, Emitter())
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload.get("code"), "sp-release-dirty", payload)

    def _declared_flow_payload(self, release: object = "main") -> dict:
        os.makedirs(os.path.join(self.tmp, ".agents"), exist_ok=True)
        write_text(os.path.join(self.tmp, ".agents", "quenching.json"), json.dumps(
            {"backend": "git", "shared": {"git": {"integrationBranch": "develop",
                                                   "releaseBranch": release}}}))
        from quenching.specs.commands.output import Emitter
        from quenching.specs.commands.release import cmd_release
        cwd = os.getcwd()
        os.chdir(self.tmp)
        self.addCleanup(os.chdir, cwd)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cmd_release(argparse.Namespace(new_version="9.10.0", json=True), self.tmp, Emitter())
        return json.loads(buf.getvalue())

    def test_the_integration_branch_is_refused_as_the_wrong_branch(self):
        self.git("checkout", "-q", "-b", "develop")
        payload = self._declared_flow_payload()
        self.assertEqual((payload.get("code"), payload.get("primaryBranch")),
                         ("sp-release-wrong-branch", "main"), payload)

    def test_a_release_branch_of_the_wrong_type_is_refused(self):
        payload = self._declared_flow_payload(["main"])
        self.assertEqual(payload.get("code"), "git-config-value-invalid", payload)

    def test_the_declared_primary_passes_the_branch_check(self):
        payload = self._declared_flow_payload()   # the config file itself dirties the tree
        self.assertEqual(payload.get("code"), "sp-release-dirty", payload)

    def release(self):
        from quenching.specs.commands.output import Emitter
        from quenching.specs.commands.release import cmd_release
        cwd = os.getcwd()
        os.chdir(self.tmp)
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                return cmd_release(argparse.Namespace(new_version="9.10.0", json=True),
                                   self.tmp, Emitter())
        finally:
            os.chdir(cwd)

    def test_the_commit_carries_changelog_bump_and_regenerated_copy(self):
        self.install_deploy_stub(manifest=True, body=GENERATOR)
        self.assertEqual(self.release(), 0)
        files = set(self.git("show", "--name-only", "--format=", "HEAD").split())
        self.assertIn("CHANGELOG.md", files)
        self.assertIn("copy.txt", files)
        self.assertIn("quenching/VERSION", files)
        self.assertEqual(read_text(os.path.join(self.tmp, "copy.txt")), "copy 9.10.0\n")
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual(self.git("rev-list", "-n1", "9.10.0"), self.git("rev-parse", "HEAD"))

    def ship_action(self, name: str, version: str) -> Path:
        path = Path(self.tmp, "quenching", "assets", "upgrades", f"{name}.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        check = '{"cq": ["config", "check"], "yes": 0}'
        path.write_text(f'{{\n  "version": "{version}",\n  "title": "t",\n  "runner": "person",\n'
                        f'  "applies": {check},\n  "done": {check},\n  "do": ["next"]\n}}\n')
        self.git("add", "-f", str(path))
        self.git("commit", "-q", "-m", name, "--", str(path))
        return path

    def test_the_release_stamps_the_actions_still_at_next(self):
        fresh, old = self.ship_action("2-new", "next"), self.ship_action("1-old", "9.0.0")
        kept = old.read_text()
        code, payload = self._release_payload()
        self.assertEqual((code, payload["upgradeActions"]), (0, ["2-new"]), payload)
        self.assertEqual(json.loads(fresh.read_text())["version"], "9.10.0")
        self.assertEqual(json.loads(fresh.read_text())["do"], ["next"])
        self.assertEqual(old.read_text(), kept)
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_a_malformed_action_releases_nothing(self):
        self.ship_action("2-new", "next")
        self.ship_action("3-bad", "soon")
        head = self.git("rev-parse", "HEAD")
        code, payload = self._release_payload()
        self.assertEqual((code, payload["code"], payload["partial"]),
                         (2, "sp-release-upgrade-failed", False), payload)
        self.assertEqual((self.git("rev-parse", "HEAD"), self.git("tag", "-l")), (head, ""))

    def test_the_annotated_tag_carries_the_changelog_entry(self):
        self.install_deploy_stub(manifest=True, body=GENERATOR)
        write_text(os.path.join(self.tmp, "CHANGELOG.md"),
                   "# Changelog\n\n## 9.10.0\n\n# not a comment\n- the change (#7)\n\n## 9.9.9\n")
        self.assertEqual(self.release(), 0)
        self.assertEqual(self.git("tag", "-l", "--format=%(contents)", "9.10.0"),
                         "release: 9.9.9 -> 9.10.0\n\n# not a comment\n- the change (#7)\n\n")  # git adds a newline

    def test_an_entry_with_no_body_releases_nothing(self):
        self.install_deploy_stub(manifest=True, body=GENERATOR)
        write_text(os.path.join(self.tmp, "CHANGELOG.md"), "# Changelog\n\n## 9.10.0\n\n## 9.9.9\n\nx\n")
        head = self.git("rev-parse", "HEAD")
        self.assertEqual(self.release(), 2)
        self.assertEqual((head, ""), (self.git("rev-parse", "HEAD"), self.git("tag", "-l")))

    def test_the_release_commit_declares_itself_to_the_branch_protection(self):
        hook = os.path.join(self.tmp, ".git", "hooks", "pre-commit")
        os.makedirs(os.path.dirname(hook), exist_ok=True)
        write_text(hook, '#!/bin/sh\n[ "${QUENCHING_RELEASE:-}" = 1 ]\n')
        os.chmod(hook, 0o755)
        self.git("config", "core.hooksPath", os.path.dirname(hook))
        self.assertEqual(0, self.release())
        self.assertNotIn("QUENCHING_RELEASE", os.environ)

    def install_deploy_stub(self, *, manifest, body=None):
        """A bundled `cq` that records its argv (or runs `body`); the deploy manifest only when asked for."""
        write_text(os.path.join(self.tmp, "quenching/assets/bin/cq"),
                   body or ("import sys\nfrom pathlib import Path\n"
                            "Path('deployed.txt').write_text(' '.join(sys.argv[1:]) + '\\n')\n"))
        if manifest:
            os.makedirs(os.path.join(self.tmp, ".agents"), exist_ok=True)
            write_text(os.path.join(self.tmp, ".agents/.quenching-deploy.json"), "{}\n")
        self.git("add", "quenching/assets/bin/cq", *([".agents/.quenching-deploy.json"] if manifest else []))
        self.git("commit", "-q", "-m", "deploy stub")

    def test_a_deployed_surface_is_redeployed_into_the_release_commit(self):
        self.install_deploy_stub(manifest=True)
        self.assertEqual(self.release(), 0)
        self.assertEqual(read_text(os.path.join(self.tmp, "deployed.txt")),
                         "deploy --target . --write\n")
        files = set(self.git("show", "--name-only", "--format=", "HEAD").split())
        self.assertIn("deployed.txt", files)

    def test_without_a_deploy_manifest_the_deploy_step_is_skipped(self):
        self.install_deploy_stub(manifest=False)
        self.assertEqual(self.release(), 0)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "deployed.txt")))

    def test_a_tree_dirty_beyond_the_changelog_is_refused_and_nothing_is_written(self):
        write_text(os.path.join(self.tmp, "stray.txt"), "x")
        head = self.git("rev-parse", "HEAD")
        self.assertEqual(self.release(), 2)
        self.assertEqual(self.git("rev-parse", "HEAD"), head)
        self.assertEqual(read_text(os.path.join(self.tmp, "quenching/VERSION")).strip(), "9.9.9")

    def test_a_failing_generator_leaves_the_bump_uncommitted_and_untagged(self):
        self.install_deploy_stub(manifest=True, body="raise SystemExit(3)\n")
        head = self.git("rev-parse", "HEAD")
        self.assertEqual(self.release(), 2)
        self.assertEqual(self.git("rev-parse", "HEAD"), head)
        self.assertEqual(self.git("tag"), "")

    def test_a_generator_that_drops_the_marketplace_cannot_commit_or_tag(self):
        manifest = json.loads(self.manifest_path.read_text())
        catalog = manifest["marketplace"]
        self.install_deploy_stub(manifest=True, body=f"from pathlib import Path\nPath({catalog!r}).unlink()\n")
        head = self.git("rev-parse", "HEAD")
        self.assertEqual(self.release(), 2)
        self.assertEqual(self.git("rev-parse", "HEAD"), head)
        self.assertEqual(self.git("tag"), "")

    def _release_payload(self):
        from quenching.specs.commands.output import Emitter
        from quenching.specs.commands.release import cmd_release
        cwd = os.getcwd()
        os.chdir(self.tmp)
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                code = cmd_release(argparse.Namespace(new_version="9.10.0", json=True),
                                   self.tmp, Emitter())
        finally:
            os.chdir(cwd)
        return code, json.loads(buf.getvalue())

    def test_a_refused_generator_restores_the_entry_state(self):
        self.install_deploy_stub(manifest=True, body="raise SystemExit(3)\n")
        changelog = read_text(os.path.join(self.tmp, "CHANGELOG.md"))
        before = self.git("status", "--porcelain")
        code, payload = self._release_payload()
        self.assertEqual((code, payload["code"], payload["partial"]),
                         (2, "sp-release-regenerate-failed", False), payload)
        self.assertEqual(self.git("status", "--porcelain"), before)
        self.assertEqual(read_text(os.path.join(self.tmp, "CHANGELOG.md")), changelog)
        self.assertEqual(read_text(os.path.join(self.tmp, "quenching/VERSION")).strip(), "9.9.9")
        # the documented recovery works: a second run is not refused as dirty or "already at"
        self.assertEqual(self.release_stubbed_ok(), 0)

    def release_stubbed_ok(self):
        write_text(os.path.join(self.tmp, "quenching/assets/bin/cq"), "pass\n")
        self.git("add", "quenching/assets/bin/cq")
        self.git("commit", "-q", "-m", "fix stub")
        return self.release()

    def test_a_failing_tag_undoes_the_unpublished_release_commit(self):
        self.install_deploy_stub(manifest=False)
        self.git("tag", "-a", "9.10.0", "-m", "preexisting")  # makes `git tag` refuse
        changelog = read_text(os.path.join(self.tmp, "CHANGELOG.md"))
        head = self.git("rev-parse", "HEAD")
        code, payload = self._release_payload()
        self.assertEqual((code, payload["code"], payload["step"], payload["partial"]),
                         (2, "sp-release-git-failed", "tag", False), payload)
        self.assertEqual(self.git("rev-parse", "HEAD"), head)
        self.assertEqual(read_text(os.path.join(self.tmp, "CHANGELOG.md")), changelog)
        self.assertEqual(self.git("status", "--porcelain"), " M CHANGELOG.md\n")
        self.assertEqual(read_text(os.path.join(self.tmp, "quenching/VERSION")).strip(), "9.9.9")

    def test_a_failing_tag_on_a_published_commit_reports_partial(self):
        self.install_deploy_stub(manifest=False)
        self.git("tag", "-a", "9.10.0", "-m", "preexisting")
        # a pre-push stand-in: any remote branch containing the new commit marks it published
        hook = os.path.join(self.tmp, ".git", "hooks", "post-commit")
        os.makedirs(os.path.dirname(hook), exist_ok=True)
        write_text(hook, "#!/bin/sh\ngit update-ref refs/remotes/origin/main HEAD\n")
        os.chmod(hook, 0o755)
        code, payload = self._release_payload()
        self.assertEqual((code, payload["partial"]), (2, True), payload)
        self.assertEqual(self.git("rev-parse", "HEAD").strip(), payload["commit"])


REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


class RealRepoLockstep(unittest.TestCase):
    def test_every_published_version_is_equal(self):
        found = {}
        for rel, kind in REAL_ARTIFACTS:
            text = read_text(os.path.join(REPO, rel))
            self.assertIsNotNone(text, rel)
            if kind == "plain":
                found[rel] = text.strip()
            elif kind == "py":
                found[rel] = _RELEASE_PY_VERSION_RE.search(text).group(2)
            elif kind == "json":
                found[rel] = json.loads(text)["version"]
        self.assertEqual(len(set(found.values())), 1, found)

    def test_the_repository_declares_no_marketplace_and_nothing_to_distribute(self):
        from quenching.common.modules import distribution_findings
        manifest = load_manifest(Path(REPO))
        self.assertNotIn("marketplace", manifest)
        # The plugins declared are opt-in by path: they go to no marketplace and carry no version.
        self.assertEqual([("quenching-quota", False), ("quenching-cache", False)], [(p["name"], p["marketplace"]) for p in manifest["plugins"]])
        self.assertFalse(os.path.exists(os.path.join(REPO, ".claude-plugin/marketplace.json")))
        self.assertEqual([], distribution_findings(Path(REPO), manifest))



class ReleasedVersionStamp(unittest.TestCase):
    """`cq specs release 9.9.9` writes `released.version` only where `released` names none
    (spec 2613): idempotent, and never over a version already written."""

    @staticmethod
    def _doc(title: str, released: str | None) -> str:
        from quenching.specs.schema import canonical_headings
        parts = ["---", f"title: {title}", "date: 2026-12-01", "outcome: done"]
        if released:
            parts.append(f"released: {released}")
        parts += ["---", ""]
        for heading in canonical_headings():
            parts += [f"## {heading}", "", "- none — fixture", ""]
        return "\n".join(parts) + "\n"

    def setUp(self):
        from quenching.specs.backends.memory import MemoryBackend
        self.backend = MemoryBackend()
        self.ids = {}
        for name, released in (("fresh", "{date: 2026-12-10}"),
                               ("kept", "{date: 2026-11-01, version: 8.0.0}"),
                               ("unreleased", None)):
            self.backend.create_spec("archive", self._doc(name, released))
            self.ids[name] = str(max(self.backend.docs))

    def released(self, name):
        return self.backend.read_specs([self.ids[name]])[self.ids[name]]["frontmatter"].get("released")

    def test_only_a_released_without_version_is_stamped(self):
        from quenching.specs.release import stamp_released_version
        result = stamp_released_version(self.backend, "9.9.9")
        self.assertEqual(([self.ids["fresh"]], []), (result["stamped"], result["failed"]), result)
        self.assertEqual({"date": "2026-12-10", "version": "9.9.9"},
                         {k: str(v) for k, v in self.released("fresh").items()})
        self.assertEqual("8.0.0", str(self.released("kept")["version"]))
        self.assertIsNone(self.released("unreleased"))

    def test_a_second_run_stamps_nothing(self):
        from quenching.specs.release import stamp_released_version
        stamp_released_version(self.backend, "9.9.9")
        again = stamp_released_version(self.backend, "9.9.10")
        self.assertEqual([], again["stamped"], again)
        self.assertEqual("9.9.9", str(self.released("fresh")["version"]))

    def test_a_store_that_cannot_be_opened_never_fails_the_release(self):
        from quenching.specs.commands import release as release_cmd
        with unittest.mock.patch("quenching.specs.backends.open_backend",
                                 return_value=(None, {"code": "x", "message": "no store"})):
            got = release_cmd._stamp_version(".", "9.9.9")
        self.assertEqual(("no store", []), (got["skipped"], got["stamped"]), got)


if __name__ == "__main__":
    unittest.main()
