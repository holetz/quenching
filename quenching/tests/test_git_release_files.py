"""`cq git release files` (spec 3173): the version files against the last tag, the count of pull
requests that edited the changelog, and the fetches, over throwaway repositories with a local `origin`."""
from __future__ import annotations

import contextlib
import io
import json
import os
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.git import main as git_main, release_files
from test_git_inventory import Flow, git


class Files(unittest.TestCase):
    def setUp(self):
        self.flow = Flow(self)
        self.repo = self.flow.repo
        self.flow.declare({"shared": {"git": {"integrationBranch": "develop", "releaseBranch": "main"}}})
        patcher = mock.patch.dict(os.environ, {"QUENCHING_USER_CONFIG": os.path.join(self.flow.root, "none.json")})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(os.chdir, os.getcwd())

    def commit(self, files: dict[str, str], tag: str | None = None) -> str:
        git(self.repo, "checkout", "-q", "main")
        for path, text in files.items():
            self.flow.write(path, text)
        sha = self.flow.commit("change")
        if tag:
            git(self.repo, "tag", "-a", tag, "-m", tag)
            git(self.repo, "push", "-q", "origin", tag)
        self.flow.push()
        return sha

    def read(self, code: int = 0) -> dict:
        os.chdir(self.repo)
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
            got = git_main(["release", "files", "--json"])
        payload = json.loads(out.getvalue())
        self.assertEqual(code, got, payload)
        return payload

    def states(self, payload: dict) -> dict:
        return {row["path"]: row["state"] for row in payload["versions"]}

    def test_a_file_left_behind_a_tag_it_used_to_follow_is_a_finding(self):
        self.commit({"package.json": '{"version": "1.0.0"}'}, tag="v1.0.0")
        self.commit({"feature": "x"}, tag="v1.1.0")
        payload = self.read(code=1)
        self.assertEqual({"package.json": "behind"}, self.states(payload))
        self.assertEqual("v1.1.0", payload["tag"])

    def test_equal_and_higher_are_silent(self):
        self.commit({"VERSION": "1.0.0\n", "package.json": '{"version": "2.0.0-dev"}'}, tag="1.0.0")
        self.assertEqual({"package.json": "ahead", "VERSION": "agrees"}, self.states(self.read()))

    def test_what_cannot_be_told_is_unknown_with_its_reason(self):
        cases = {
            "package.json": [("{", "parse"), ('{"workspaces": [], "version": "0.1.0"}', "workspace"),
                             ("{}", "no version key"), ('{"version": "0.0.0"}', "0.0.0"),
                             ('{"version": "1.2"}', "X.Y.Z"), ('{"version": "0.9.0"}', "never carried")],
            "pyproject.toml": [('[project]\ndynamic = ["version"]\n', "computed")],
            "Cargo.toml": [("[package]\nversion.workspace = true\n", "inherited"),
                           ('[workspace]\nmembers = ["a"]\n', "workspace root")],
        }
        self.commit({"feature": "x"}, tag="v1.0.0")
        for path, rows in cases.items():
            for text, reason in rows:
                with self.subTest(path=path, text=text):
                    self.commit({path: text})
                    row = next(r for r in self.read()["versions"] if r["path"] == path)
                    self.assertEqual("unknown", row["state"], row)
                    self.assertIn(reason, row["reason"])
            git(self.repo, "rm", "-q", path)
            self.flow.commit("drop")

    def test_an_ill_typed_value_is_unknown_for_its_file_alone(self):
        self.flow.direct({"CHANGELOG.md": "seed\n"}, "seed")
        cases = {
            "package.json": [('{"version": 1}', "not a string"), ("[]", "no version key"),
                             ('{"version": {}}', "not a string"), ("[" * 100000, "parse")],
            "pyproject.toml": [("[project]\ndynamic = 1\n", "`dynamic`"), ('[project]\ndynamic = "version"\n', "`dynamic`"),
                               ("[project]\nversion = 1\n", "not a string"), ("project = 1\ntool = 2\n", "no version key"),
                               ("[tool]\nuv = 1\npoetry = 2\n", "no version key")],
            "Cargo.toml": [("[package]\nversion = 1\n", "not a string"), ("package = 1\n", "no version key"),
                           ("[workspace]\npackage = 1\n", "workspace root"),
                           ("[workspace.package]\nversion = []\n", "not a string")],
        }
        self.commit({"VERSION": "1.0.0\n"}, tag="v1.0.0")
        for path, rows in cases.items():
            for text, reason in rows:
                with self.subTest(path=path, text=text[:40]):
                    self.commit({path: text})
                    payload = self.read()
                    found = {row["path"]: row for row in payload["versions"]}
                    self.assertEqual(("unknown", "agrees"), (found[path]["state"], found["VERSION"]["state"]))
                    self.assertIn(reason, found[path]["reason"])
                    self.assertEqual("unknown", payload["changelog"]["state"])
            git(self.repo, "rm", "-q", path)
            self.flow.commit("drop")

    def test_an_unexpected_error_or_an_oversized_number_costs_its_file_alone(self):
        self.flow.direct({"CHANGELOG.md": "seed\n"}, "seed")
        self.commit({"VERSION": "1.0.0\n", "package.json": '{"version": "1.0.0"}'}, tag="v1.0.0")
        real = release_files._declared

        def broken(name: str, text: str) -> str:
            if name == "package.json":
                raise KeyError("injected")
            return real(name, text)

        with mock.patch.object(release_files, "_declared", broken):
            payload = self.read()
        self.assertEqual({"package.json": "unknown", "VERSION": "agrees"}, self.states(payload))
        self.assertIn("KeyError", payload["versions"][0]["reason"])
        self.assertEqual("unknown", payload["changelog"]["state"])
        self.commit({"package.json": '{"version": "1.0.%s"}' % ("9" * 5000)})
        payload = self.read()
        self.assertEqual({"package.json": "unknown", "VERSION": "agrees"}, self.states(payload))
        self.assertIn("X.Y.Z", payload["versions"][0]["reason"])

    def test_the_declared_shapes_are_read(self):
        self.commit({"pyproject.toml": '[tool.poetry]\nversion = "1.0.0"\n',
                     "Cargo.toml": '[workspace]\nmembers = ["a"]\n[workspace.package]\nversion = "1.0.0"\n'},
                    tag="v1.0.0")
        self.assertEqual({"pyproject.toml": "agrees", "Cargo.toml": "agrees"}, self.states(self.read()))

    def test_no_tag_and_no_file_say_which(self):
        self.assertEqual("no version file", self.read()["versionsReason"])
        self.commit({"VERSION": "1.0.0"})
        payload = self.read()
        self.assertEqual("no version tag", payload["versionsReason"])
        self.assertEqual({"VERSION": "not applicable"}, self.states(payload))

    def pulls(self, total: int, edited: int, *, subject: str = "Merge pull request #{n} from acme/plan/{n}") -> None:
        for n in range(total):
            files = {f"f{n}": "x"} | ({"CHANGELOG.md": f"{n}\n"} if n < edited else {})
            self.flow.spec(f"plan/{n}-{total}{edited}", files, subject=subject.format(n=n))

    def seen(self, code: int = 0) -> tuple:
        log = self.read(code)["changelog"]
        return log["state"], log["edited"], log["examined"]

    def test_the_count_of_pull_requests_that_edited_the_changelog(self):
        self.flow.direct({"CHANGELOG.md": "seed\n"}, "seed")
        self.pulls(9, 9)
        self.assertEqual(("unknown", None, 9), self.seen())
        self.flow.spec("plan/99-last", {"other": "x"}, subject="Merge pull request #99 from acme/plan/99")
        payload = self.read(code=1)
        self.assertEqual("9 of 10 pull requests edited CHANGELOG.md", payload["changelog"]["reason"])
        self.assertNotIn("conflict", json.dumps(payload))

    def test_a_declined_shared_changelog_is_read_and_is_no_finding(self):
        self.flow.direct({"CHANGELOG.md": "seed\n"}, "seed")
        self.pulls(10, 10)
        self.assertFalse(self.read(code=1)["changelog"]["declined"])
        flow = {"integrationBranch": "develop", "releaseBranch": "main"}
        self.flow.declare({"shared": {"git": flow, "align": {"declined": ["flow-changelog-shared"]}}})
        log = self.read()["changelog"]
        self.assertEqual(("shared", True, 10), (log["state"], log["declined"], log["edited"]))

    def test_under_half_and_the_back_merges_are_silent(self):
        self.flow.direct({"CHANGELOG.md": "seed\n"}, "seed")
        self.pulls(11, 5)
        self.flow.spec("back-merge/x", {"CHANGELOG.md": "back\n"}, subject="Merge pull request #50 from acme/main")
        self.assertEqual(("conformant", 5, 11), self.seen())

    def test_no_changelog_a_fragment_folder_and_a_shallow_clone(self):
        self.assertEqual("not applicable", self.seen()[0])
        self.flow.direct({"CHANGELOG.md": "seed\n"}, "seed")
        self.flow.direct({".changeset/config.json": "{}"}, "tool")
        self.assertEqual("conformant", self.seen()[0])
        git(self.repo, "rm", "-q", ".changeset/config.json")
        self.flow.commit("drop")
        self.flow.push()
        shallow = os.path.join(self.flow.root, "shallow")
        git(self.flow.root, "clone", "-q", "--depth", "1", "--no-single-branch",
            "file://" + self.flow.bare, shallow)
        self.flow.repo = self.repo = shallow
        self.flow.declare({"shared": {"git": {"integrationBranch": "develop", "releaseBranch": "main"}}})
        self.assertIn("shallow", self.read()["changelog"]["reason"])

    def advance_elsewhere(self) -> None:
        """Another clone pushes to `main`, so this one lags it."""
        other = os.path.join(self.flow.root, f"other-{len(os.listdir(self.flow.root))}")
        git(self.flow.root, "clone", "-q", self.flow.bare, other)
        git(other, "-c", "user.email=t@example.com", "-c", "user.name=T", "-c", "commit.gpgsign=false",
            "commit", "-q", "--allow-empty", "--no-verify", "-m", "elsewhere")
        git(other, "push", "-q", "origin", "main")

    def fetches(self) -> int:
        real, calls = release_files._git_run, []

        def counted(cwd, *argv, **kwargs):
            calls.extend(a for a in argv if a == "fetch")
            return real(cwd, *argv, **kwargs)

        with mock.patch.object(release_files, "_git_run", counted):
            self.read()
        return len(calls)

    def test_it_fetches_only_when_the_clone_lags_the_remote(self):
        self.assertEqual(0, self.fetches())
        self.advance_elsewhere()
        self.assertEqual(1, self.fetches())
        self.assertEqual(0, self.fetches())

    def test_it_adds_no_fetch_after_release_status(self):
        self.advance_elsewhere()
        os.chdir(self.repo)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(0, git_main(["release", "status", "--json"]))
        self.assertEqual(0, self.fetches())


if __name__ == "__main__":
    unittest.main()
