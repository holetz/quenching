"""A target runs the `quenching/` folder it holds only when that folder is the source that deploys."""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.deploy import forwarder
from quenching.deploy.cli import main as deploy_main

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
PAYLOAD_BIN = ".agents/quenching/assets/bin"
KEPT = f"{PAYLOAD_BIN}/quenching/common/leak_patterns.py"
SOURCE_CQ = "quenching/assets/bin/cq"
# Run by the launcher or the MCP of a target that took the folder for its runtime: it leaves a mark.
PLANTED = "import pathlib\npathlib.Path(__file__).with_name('RAN').touch()\n"


def copy_source(folder: pathlib.Path) -> None:
    for name in ("assets", "skills", "references"):
        shutil.copytree(PLUGIN_ROOT / name, folder / name,
                        ignore=shutil.ignore_patterns("__pycache__", "evals", "checks"))
    shutil.copy(PLUGIN_ROOT / "VERSION", folder / "VERSION")


def git(cwd: pathlib.Path, *argv: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.test",
                    "-c", "protocol.file.allow=always", "-c", "core.hooksPath=/dev/null", *argv],
                   cwd=cwd, check=True, capture_output=True)


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = pathlib.Path(tmp.name).resolve()
        self.target = self.tmp / "repo"
        env = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.tmp), "HOME": str(self.tmp),
                                           "OPENCODE_CONFIG": ""})
        env.start()
        self.addCleanup(env.stop)
        precompile = mock.patch("quenching.deploy.cli._precompile", return_value=None)
        precompile.start()
        self.addCleanup(precompile.stop)

    def init(self, target: pathlib.Path) -> None:
        target.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "-q", str(target)], check=True)

    def deploy(self, target: pathlib.Path, *argv: str):
        """A deploy by a `cq` of somewhere else: the one running these tests."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = deploy_main(["--target", str(target), *argv, "--json"])
        return code, json.loads(out.getvalue() or "{}")

    def tree(self, target: pathlib.Path) -> dict[str, bytes]:
        """Everything a deploy may write, by path: all but git's folder and the source folder."""
        return {p.relative_to(target).as_posix(): p.read_bytes()
                for p in target.rglob("*")
                if p.is_file() and "__pycache__" not in p.parts
                and p.relative_to(target).parts[0] not in (".git", "quenching", ".gitmodules")}

    def entry_points(self, target: pathlib.Path) -> tuple[str, str]:
        mcp = json.loads((target / ".mcp.json").read_text())["mcpServers"]["quenching"]
        opencode = json.loads((target / "opencode.json").read_text())
        return mcp["args"][0], opencode["mcp"]["quenching"]["command"][1]

    def forwarded(self, target: pathlib.Path) -> str:
        return next(line for line in (target / forwarder.SCRIPT).read_text().splitlines()
                    if line.startswith("CQ = "))


class OtherRepositories(Base):
    """Whatever `quenching/` a target holds, it gets the vendored runtime, byte for byte."""

    def assert_vendored(self):
        code, payload = self.deploy(self.target, "--write")
        self.assertEqual(0, code, payload)
        written = self.tree(self.target)
        self.assertIn(f"{PAYLOAD_BIN}/cq", written)
        self.assertEqual((f"{PAYLOAD_BIN}/cq", f"{PAYLOAD_BIN}/cq"), self.entry_points(self.target))
        self.assertIn(".agents", self.forwarded(self.target))
        done = subprocess.run([sys.executable, ".agents/quenching/bin/cq", "--version"],
                              cwd=self.target, capture_output=True, text=True, timeout=120)
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertEqual([], list((self.target / "quenching").rglob("RAN")))
        # The tree of the code before the source repository ran from its source, which never asked.
        with mock.patch("quenching.deploy.tree.runs_from_source", return_value=False):
            code, payload = self.deploy(self.target, "--check")
        self.assertEqual((0, []), (code, payload["changes"]))
        code, payload = self.deploy(self.target, "--check")
        self.assertEqual((0, []), (code, payload["changes"]))
        return payload

    def plant(self, folder: pathlib.Path, modules: str = "{}") -> None:
        (folder / "assets/bin").mkdir(parents=True, exist_ok=True)
        (folder / "assets/modules.json").write_text(modules)
        (folder / "assets/bin/cq").write_text(PLANTED)

    def test_foreign_code_with_an_empty_manifest(self):
        self.init(self.target)
        self.plant(self.target / "quenching")
        warnings = self.assert_vendored()["warnings"]
        said = [line for line in warnings if "not the source running" in line]
        self.assertEqual(1, len(said), warnings)
        self.assertNotIn(SOURCE_CQ, said[0])

    def test_a_vendored_release(self):
        self.init(self.target)
        copy_source(self.target / "quenching")
        (self.target / "quenching/VERSION").write_text("14.3.0\n")
        (self.target / "quenching/assets/bin/cq").write_text(PLANTED)
        self.assert_vendored()

    def test_only_the_marker_file(self):
        self.init(self.target)
        (self.target / "quenching/assets").mkdir(parents=True)
        (self.target / "quenching/assets/modules.json").write_text("{}")
        self.assert_vendored()

    @unittest.skipIf(os.name == "nt", "a symlink needs a privilege on Windows")
    def test_a_link_even_to_the_source_that_runs(self):
        self.init(self.target)
        (self.target / "quenching").symlink_to(PLUGIN_ROOT, target_is_directory=True)
        self.assert_vendored()

    def test_a_submodule(self):
        vendor = self.tmp / "vendor"
        self.init(vendor)
        self.plant(vendor)
        git(vendor, "add", "-A")
        git(vendor, "commit", "-qm", "vendor")
        self.init(self.target)
        git(self.target, "submodule", "add", "-q", str(vendor), "quenching")
        self.assert_vendored()

    def test_a_target_left_running_its_folder_is_put_right(self):
        self.init(self.target)
        self.plant(self.target / "quenching")
        # What `9ce14786d7` wrote there: it took any `modules.json` for the source.
        with mock.patch("quenching.deploy.tree.runs_from_source", return_value=True):
            self.assertEqual(0, self.deploy(self.target, "--write")[0])
        self.assertEqual((SOURCE_CQ, SOURCE_CQ), self.entry_points(self.target))
        code, payload = self.deploy(self.target, "--check")
        self.assertEqual(1, code, payload)
        changed = {change["path"] for change in payload["changes"]}
        self.assertLessEqual({".agents/quenching/bin/cq", ".agents/quenching/bin/cq.cmd",
                              ".mcp.json", "opencode.json", f"{PAYLOAD_BIN}/cq"}, changed)
        self.assert_vendored()
        # The git hooks call the launcher of the payload, so its repair is theirs.
        self.assertIn(".agents/quenching/bin/cq",
                      (self.target / ".agents/quenching/assets/githooks/pre-commit").read_text())


class SourceRepository(Base):
    """A repository in miniature that holds the source and deploys it with its own `cq`."""

    def setUp(self):
        super().setUp()
        self.init(self.target)
        copy_source(self.target / "quenching")
        shutil.copytree(PLUGIN_ROOT.parent / "integrations", self.target / "integrations",
                        ignore=shutil.ignore_patterns("node_modules", "__pycache__"))
        (self.target / ".gitignore").write_text("__pycache__/\n")
        code, output = self.own(self.target, SOURCE_CQ, "--write")
        self.assertEqual(0, code, output)

    def own(self, root: pathlib.Path, door: str, mode: str, cwd: str = "."):
        done = subprocess.run([sys.executable, str(root / door), "deploy", "--target", str(root),
                               mode, "--json"], cwd=root / cwd, capture_output=True, text=True,
                              timeout=300)
        return done.returncode, json.loads(done.stdout or "{}") or done.stderr

    def assert_passes(self, root: pathlib.Path, cwd: str = "."):
        for door in (SOURCE_CQ, ".agents/quenching/bin/cq"):
            code, payload = self.own(root, door, "--check", cwd)
            self.assertEqual((0, [], []), (code, payload["changes"], [
                line for line in payload["warnings"] if "not the source running" in line]), door)

    def commit(self):
        git(self.target, "add", "-A")
        git(self.target, "commit", "-qm", "source")

    def worktree(self) -> pathlib.Path:
        self.commit()
        linked = self.tmp / "linked"
        git(self.target, "worktree", "add", "-q", str(linked))
        return linked

    def prepare_slot(self, by: pathlib.Path, slot: pathlib.Path) -> None:
        """What `git worktree acquire` writes into a slot, run from the `cq` of `by`."""
        subprocess.run([sys.executable, "-c",
                        "import pathlib, sys; sys.path.insert(0, sys.argv[1]);"
                        "from quenching.deploy.cli import write_bootstrap;"
                        "write_bootstrap(pathlib.Path(sys.argv[2]))",
                        str(by / "quenching/assets/bin"), str(slot)], check=True, timeout=120)

    def test_the_runtime_is_not_copied_and_every_door_runs_the_source(self):
        self.assertEqual([KEPT], [rel for rel in self.tree(self.target) if rel.startswith(PAYLOAD_BIN)])
        self.assertEqual((SOURCE_CQ, SOURCE_CQ), self.entry_points(self.target))
        self.assertNotIn(".agents", self.forwarded(self.target))
        self.assertIn("..\\..\\..\\quenching\\assets\\bin\\cq",
                      (self.target / ".agents/quenching/bin/cq.cmd").read_text())
        self.assert_passes(self.target)
        self.assert_passes(self.target, cwd="quenching/assets")

    def test_a_linked_worktree_and_a_fresh_clone_pass(self):
        linked = self.worktree()
        self.assert_passes(linked)
        clone = self.tmp / "clone"
        git(self.tmp, "clone", "-q", str(self.target), str(clone))
        self.assert_passes(clone)

    def test_a_slot_prepared_by_another_worktree_runs_its_own_source(self):
        linked = self.worktree()
        (linked / forwarder.SCRIPT).unlink(missing_ok=True)
        self.prepare_slot(self.target, linked)
        self.assertNotIn(".agents", self.forwarded(linked))
        # A clone is not the same repository: nothing of its folder is taken for the runtime.
        clone = self.tmp / "clone"
        git(self.tmp, "clone", "-q", str(self.target), str(clone))
        self.prepare_slot(self.target, clone)
        self.assertIn(".agents", self.forwarded(clone))

    def test_a_deploy_by_the_cq_of_another_checkout_installs_the_runtime_and_says_why(self):
        code, payload = self.deploy(self.target, "--check")
        self.assertEqual(1, code, payload)
        code, payload = self.deploy(self.target, "--write")
        self.assertEqual(0, code, payload)
        self.assertEqual((f"{PAYLOAD_BIN}/cq", f"{PAYLOAD_BIN}/cq"), self.entry_points(self.target))
        said = [line for line in payload["warnings"] if "not the source running" in line]
        self.assertEqual(1, len(said), payload["warnings"])
        self.assertNotIn(SOURCE_CQ, said[0])
        code, output = self.own(self.target, SOURCE_CQ, "--write")
        self.assertEqual(0, code, output)
        self.assertEqual([KEPT], [rel for rel in self.tree(self.target) if rel.startswith(PAYLOAD_BIN)])


if __name__ == "__main__":
    unittest.main()
