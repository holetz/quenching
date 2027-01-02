"""A release runs the `cq` that is running, and only where the repository's `quenching/` folder is
that source: one of any other origin is never run."""
from __future__ import annotations

import json
import os
import pathlib
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring

PLUGIN = pathlib.Path(__file__).resolve().parents[1]
MARKER = "quenching/assets/modules.json"
# Leaves a mark outside the repository when something runs it.
PLANTED = "import pathlib\npathlib.Path(__file__).parents[{up}].joinpath('RAN').touch()\n"


def copy_source(folder: pathlib.Path) -> None:
    for name in ("assets", "skills", "references"):
        shutil.copytree(PLUGIN / name, folder / name,
                        ignore=shutil.ignore_patterns("__pycache__", "evals", "checks"))
    shutil.copy(PLUGIN / "VERSION", folder / "VERSION")


class Release(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = pathlib.Path(tmp.name).resolve()
        self.target = self.tmp / "repo"
        self.env = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
                    "HOME": str(self.tmp), "XDG_CONFIG_HOME": str(self.tmp), "OPENCODE_CONFIG": ""}

    def run_in(self, cwd: pathlib.Path, *argv: str) -> subprocess.CompletedProcess:
        return subprocess.run(argv, cwd=cwd, env=self.env, capture_output=True, text=True)

    def git(self, *argv: str) -> str:
        done = self.run_in(self.target, "git", "-c", "user.name=t", "-c", "user.email=t@example.test", *argv)
        self.assertEqual(0, done.returncode, done.stderr)
        return done.stdout

    def write(self, rel: str, text: str) -> None:
        path = self.target / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def repository(self, folder: pathlib.Path) -> str:
        """A target that `cq specs release` accepts, its lockstep read from `folder`; the next version."""
        manifest = json.loads((PLUGIN / "assets/modules.json").read_text(encoding="utf-8"))
        manifest.pop("marketplace", None)
        manifest["plugins"] = []
        manifest["source"] = "quenching"
        version = (PLUGIN / "VERSION").read_text(encoding="utf-8").strip()
        major, minor, patch = version.split(".")
        following = f"{major}.{minor}.{int(patch) + 1}"
        (folder / "assets/bin/quenching/common").mkdir(parents=True, exist_ok=True)
        (folder / "assets/modules.json").write_text(json.dumps(manifest), encoding="utf-8")
        (folder / "VERSION").write_text(version + "\n", encoding="utf-8")
        (folder / "assets/bin/quenching/common/version.py").write_text(
            f'VERSION = "{version}"\n', encoding="utf-8")
        for module in manifest["modules"]:
            for package in [*module["owned"]["packages"], *module["generatedSupport"]["packages"]]:
                (folder / "assets/bin/quenching" / package).mkdir(parents=True, exist_ok=True)
            for reference in module["generatedSupport"]["references"]:
                (folder / "references" / reference).mkdir(parents=True, exist_ok=True)
            for hook in module["owned"].get("hooks", []):
                (folder / "assets/hooks").mkdir(parents=True, exist_ok=True)
                (folder / "assets/hooks" / (hook["name"] + ".py")).touch()
            for skill in module["owned"]["skills"]:
                (folder / "skills" / skill).mkdir(parents=True, exist_ok=True)
                (folder / "skills" / skill / "SKILL.md").touch()
        self.write(".agents/.quenching-deploy.json", "{}\n")
        self.write("CHANGELOG.md", "# Changelog\n")
        self.write(".gitignore", "__pycache__/\n")
        return following

    def commit(self, following: str) -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "--no-verify", "-m", "init")
        self.git("config", "user.name", "t")
        self.git("config", "user.email", "t@example.test")
        self.git("config", "commit.gpgsign", "false")
        self.write("CHANGELOG.md", f"# Changelog\n\n## {following}\n\nNew.\n")

    def init(self) -> None:
        self.target.mkdir()
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.target)], check=True, env=self.env)

    def release(self, following: str, cq: pathlib.Path = PLUGIN / "assets/bin/cq") -> dict:
        done = self.run_in(self.target, sys.executable, str(cq), "specs", "release", following, "--json")
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertIn(following, self.git("tag", "-l"))
        return json.loads(done.stdout)

    def assert_left(self, payload: dict) -> None:
        self.assertFalse(list(self.tmp.rglob("RAN")), "the target's code ran")
        self.assertIn("not refreshed", payload["surfaceLeft"])

    def plant(self, folder: pathlib.Path) -> None:
        (folder / "assets/bin").mkdir(parents=True, exist_ok=True)
        (folder / "assets/bin/cq").write_text(PLANTED.format(up=3), encoding="utf-8")

    def test_foreign_code_is_not_run(self):
        self.init()
        following = self.repository(self.target / "quenching")
        self.plant(self.target / "quenching")
        self.commit(following)
        self.assert_left(self.release(following))

    def test_a_vendored_copy_is_not_run(self):
        self.init()
        copy_source(self.target / "quenching")
        following = self.repository(self.target / "quenching")
        self.plant(self.target / "quenching")
        self.commit(following)
        self.assert_left(self.release(following))

    def test_the_marker_file_alone_releases_and_runs_nothing(self):
        # The lockstep needs its two version files; no `cq` is there to run.
        self.init()
        following = self.repository(self.target / "quenching")
        self.commit(following)
        self.assert_left(self.release(following))

    def test_a_link_to_another_folder_is_not_run(self):
        self.init()
        elsewhere = self.target / "elsewhere"
        following = self.repository(elsewhere)
        self.plant(elsewhere)
        (self.target / "quenching").symlink_to("elsewhere", target_is_directory=True)
        self.commit(following)
        from quenching.specs.release import regenerate_copies, surface_left
        # The lockstep already refuses a linked manifest, and the step itself runs nothing there.
        done = self.run_in(self.target, sys.executable, str(PLUGIN / "assets/bin/cq"), "specs",
                           "release", following, "--json")
        self.assertEqual("sp-release-not-plugin-repo", json.loads(done.stdout)["code"], done.stdout)
        self.assertIsNone(regenerate_copies(str(self.target)))
        self.assertIn("not refreshed", surface_left(str(self.target)))
        self.assertFalse(list(self.tmp.rglob("RAN")), "the target's code ran")

    def test_the_cq_of_another_worktree_releases_nothing_and_names_the_one_that_does(self):
        self.init()
        source = self.target / "quenching"
        copy_source(source)
        following = self.repository(source)
        shutil.copy(PLUGIN / "assets/modules.json", source / "assets/modules.json")
        (self.target / ".agents/.quenching-deploy.json").unlink()
        cq = source / "assets/bin/cq"
        done = self.run_in(self.target, sys.executable, str(cq), "deploy", "--target", ".", "--write")
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.commit(following)
        other = self.tmp / "other"
        self.git("worktree", "add", "-q", "--detach", str(other))
        head = self.git("rev-parse", "HEAD")
        done = self.run_in(self.target, sys.executable, str(other / "quenching/assets/bin/cq"), "specs",
                           "release", following, "--json")
        said = json.loads(done.stdout)
        self.assertEqual((2, "sp-release-other-worktree"), (done.returncode, said.get("code")), said)
        self.assertEqual((head, ""), (self.git("rev-parse", "HEAD"), self.git("tag", "-l")))
        named = shlex.split(said["message"].split("`")[-2], posix=os.name != "nt")
        done = self.run_in(self.target, *(word.strip('"') for word in named), "--json")
        self.assertEqual(following, json.loads(done.stdout).get("newVersion"), done.stdout + done.stderr)
        self.assertEqual(following, (self.target / ".agents/quenching/VERSION").read_text().strip())

    def test_the_running_source_refreshes_its_own_surface(self):
        self.init()
        source = self.target / "quenching"
        copy_source(source)
        following = self.repository(source)
        # The real manifest of the copy, which the deploy reads.
        shutil.copy(PLUGIN / "assets/modules.json", source / "assets/modules.json")
        (self.target / ".agents/.quenching-deploy.json").unlink()
        cq = source / "assets/bin/cq"
        done = self.run_in(self.target, sys.executable, str(cq), "deploy", "--target", ".", "--write")
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.commit(following)
        payload = self.release(following, cq)
        self.assertNotIn("surfaceLeft", payload)
        self.assertEqual(following, (self.target / ".agents/quenching/VERSION").read_text().strip())


if __name__ == "__main__":
    unittest.main()
