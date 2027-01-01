"""One spec store, the `quenching` branch, and what is said when a repository still names or still
keeps another (spec 3131), with the real `cq` over the old stores of `_legacy_store`."""
import json
import subprocess
import sys
import time
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401 — must precede the `quenching` import
except ModuleNotFoundError:
    import pathlib
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from _legacy_store import CQ, DOCS, AzureStore, GitHubStore
from quenching.common import git as common_git
from quenching.common.config import keeps_git_store, store_declaration
from quenching.specs.backends import github as gh_mod

NEW = ("specs", "new", "Uma spec")


class TheDeclaredStore(unittest.TestCase):
    def test_each_document_answers_one_word(self):
        for document, said, kept in (
                (None, "undeclared", True), ({}, "undeclared", True), ({"backend": None}, "undeclared", True),
                ({"backend": "  "}, "undeclared", True), ({"backend": 3}, "undeclared", True),
                ({"backend": "git"}, "git", True), ({"backend": " git "}, "git", True),
                ({"backend": "github"}, "tracker", False), ({"backend": "azure-boards"}, "tracker", False),
                ({"backend": "postgres"}, "postgres", False),
                ({"backend": "files"}, "unknown", False), ({"backend": "gitlab"}, "unknown", False)):
            with self.subTest(json.dumps(document)):
                self.assertEqual((said, kept), (store_declaration(document), keeps_git_store(document)))


class Verbs:
    """What each verb does in each state of the repository."""

    def setUp(self):
        super().setUp()
        self.change(self.others)
        self.hold(DOCS)
        self.before = self.tracker()

    def tearDown(self):
        self.assertEqual(([], self.before), (self.writes(), self.tracker()), "the old store was written to")

    def raw(self, *argv, stdin=None, **env):
        return subprocess.run([sys.executable, CQ, *argv], cwd=self.repo, env={**self.env, **env}, input=stdin,
                              capture_output=True, text=True, encoding="utf-8", timeout=90)

    def mcp(self, tool, arguments):
        """The answer of one tool of a real `cq mcp serve`."""
        said = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                    "protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                 "params": {"name": tool, "arguments": arguments}}]
        done = self.raw("mcp", stdin="".join(json.dumps(line) + "\n" for line in said))
        answers = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
        result = next(a for a in answers if a.get("id") == 2)["result"]
        return bool(result.get("isError")), result["content"][0]["text"]

    def refuses(self, code, *verbs):
        for argv in verbs:
            with self.subTest(argv):
                got, answer = self.cq(*argv)
                self.assertEqual((2, code), (got, answer.get("code")), answer)
                self.assertIn("migrate --to git" if code.endswith("retired") else '"backend": "git"', answer["remedy"])

    def commit(self):
        """A branch `x` and `main` on the remote, for the verbs that publish code."""
        self.git("push", "-q", "origin", "main")
        self.git("branch", "x")

    # -- a file that names the tracker ------------------------------------------------- #
    def test_a_named_tracker_refuses_every_store_verb_and_says_how_to_move(self):
        self.refuses("sp-store-tracker-retired", NEW, ("specs", "list"), ("specs", "status", "11"),
                     ("specs", "show", "11"), ("specs", "next", "--front"), ("specs", "validate"), ("specs", "push"),
                     ("specs", "record", "11", "approved", "--by", "session"))
        self.assertEqual([], self.calls(), "a refusal asks nobody")
        failed, said = self.mcp("specs_read", {"verb": "list"})
        self.assertTrue(failed)
        self.assertIn("sp-store-tracker-retired", said)
        done = self.raw("portal", "serve")
        self.assertEqual(2, done.returncode, done.stderr)
        self.assertIn("migrate --to git", done.stderr + done.stdout)
        self.assertEqual([], self.commits())

    def test_a_named_tracker_does_not_stop_the_verbs_that_read_no_spec(self):
        for argv in (("specs", "config"), ("config", "show"), ("config", "check"), ("specs", "tracker-store"),
                     ("specs", "doctor"), ("doctor",), ("specs", "migrate", "--to", "git")):
            with self.subTest(argv):
                _, answer = self.cq(*argv)
                self.assertNotEqual("sp-store-tracker-retired", answer.get("code"), answer)

    def test_a_git_verb_publishes_code_and_reports_the_store(self):
        self.commit()
        code, answer = self.cq("git", "push", "--branch", "x")
        self.assertEqual((0, False, "sp-store-tracker-retired"),
                         (code, answer["specs"]["ok"], answer["specs"]["code"]), answer)
        self.assertIn("x", self.git("branch", "--format=%(refname:short)", cwd=self.bare).decode().split())

    def test_a_git_verb_that_stamps_a_spec_refuses_before_it_acts(self):
        self.commit()
        for argv in (("pr", "create", "--base", "main", "--head", "x", "--title", "t", "--body", "b", "--spec", "11"),
                     ("worktree", "add", "--path", str(self.base / "cut"), "--branch", "fix/11-x", "--base", "main",
                      "--spec", "11")):
            with self.subTest(argv[:2]):
                code, answer = self.cq("git", *argv)
                self.assertEqual(2, code, answer)
                self.assertIn("quenching keeps specs only on", answer["message"])
        self.assertFalse((self.base / "cut").exists())

    def test_after_the_move_every_verb_works(self):
        code, report = self.migrate("--write")
        self.assertEqual((0, True), (code, report["ok"]), report)
        code, answer = self.cq("specs", "list")
        self.assertEqual((0, {11, 12, 13}), (code, {row["id"] for row in answer["specs"]}))

    # -- a file that names no store ------------------------------------------------------ #
    def undeclared(self):
        self.configure({"specs": self.SPECS})

    def test_specs_still_in_the_tracker_refuse_reads_too(self):
        self.undeclared()
        self.refuses("sp-store-tracker-retired", ("specs", "list"), NEW)
        self.assertIn("4 spec(s)", self.cq("specs", "list")[1]["message"])
        self.assertEqual([], self.commits())

    def test_a_tracker_with_no_spec_opens_the_branch_and_is_asked_once(self):
        self.change(lambda state: [state[self.ITEMS].pop(str(number)) for number in DOCS])
        self.before = self.tracker()
        self.undeclared()
        code, answer = self.cq(*NEW)
        self.assertEqual(0, code, answer)
        self.assertTrue(self.calls())
        asked = len(self.calls())
        self.assertEqual(1, len(self.cq("specs", "list")[1]["specs"]))
        self.assertEqual(asked, len(self.calls()), "the first capture ends the question")

    def test_a_tracker_that_does_not_answer_warns_a_read_and_refuses_a_write(self):
        self.undeclared()
        self.break_tracker()
        done = self.raw("specs", "list")
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertEqual(1, done.stderr.count("did not say whether it still holds specs"), done.stderr)
        self.refuses("sp-store-tracker-unknown", NEW)
        self.configure({"backend": "git", "specs": self.SPECS})
        self.assertEqual(0, self.cq(*NEW)[0])

    def test_the_branch_is_the_store_whatever_the_tracker_holds(self):
        self.configure({"backend": "git", "specs": self.SPECS})
        self.assertEqual(0, self.cq(*NEW)[0])
        self.assertEqual(0, self.cq("specs", "push")[0])
        self.git("update-ref", "-d", "refs/remotes/origin/quenching")
        for document in ({"specs": self.SPECS}, None):
            with self.subTest(document):
                self.config.unlink(missing_ok=True)
                if document:
                    self.configure(document)
                code, answer = self.cq("specs", "list")
                self.assertEqual((0, 1), (code, len(answer.get("specs", ()))), answer)
                self.assertEqual(0, self.cq(*NEW)[0])
                self.git("update-ref", "-d", "refs/quenching/pending/quenching")
        self.assertEqual([], self.calls())


    # -- what `cq specs doctor` says ------------------------------------------------------- #
    def findings(self):
        code, answer = self.cq("specs", "doctor")
        found = {f["code"]: f for f in answer["findings"]}
        self.assertEqual(any(f["severity"] == "error" for f in answer["findings"]), code == 1, answer)
        return found

    def test_doctor_names_the_retired_store_and_the_unknown_one(self):
        found = self.findings()
        self.assertEqual("error", found["sp-store-tracker-retired"]["severity"])
        self.assertIn("migrate --to git", found["sp-store-tracker-retired"]["remedy"])
        self.assertEqual([], self.calls())
        self.undeclared()
        self.assertIn("4 spec(s)", self.findings()["sp-store-tracker-retired"]["message"])
        self.break_tracker()
        self.assertEqual("error", self.findings()["sp-store-tracker-unknown"]["severity"])

    def test_doctor_names_the_specs_a_tracker_still_holds_beside_the_branch(self):
        self.configure({"backend": "git", "specs": self.SPECS})
        self.assertEqual(0, self.cq(*NEW)[0])
        self.assertEqual(0, self.cq("specs", "push")[0])
        for document in ({"backend": "git", "specs": self.SPECS}, {"specs": self.SPECS}):
            with self.subTest(document):
                self.configure(document)
                left = self.findings()["sp-tracker-specs-left"]
                self.assertEqual((sorted(DOCS), "warn"), (left["ids"], left["severity"]))
                self.assertIn(f"--from {self.BACKEND}", left["remedy"])
        self.break_tracker()
        self.assertNotIn("sp-tracker-specs-left", self.findings())

    def test_doctor_tells_that_the_git_key_is_ignored_and_says_nothing_without_it(self):
        self.configure({"backend": "git", "specs": self.SPECS})
        self.assertEqual("info", self.findings()["sp-store-key-ignored"]["severity"])
        self.configure({"specs": self.SPECS})
        self.assertNotIn("sp-store-key-ignored", self.findings())

    def test_doctor_is_silent_about_the_tracker_after_the_move(self):
        self.assertEqual(0, self.migrate("--write")[0])
        asked = len(self.calls())
        self.assertFalse({"sp-tracker-specs-left", "sp-store-tracker-retired"} & set(self.findings()))
        self.assertEqual(asked, len(self.calls()))


class OnGitHub(Verbs, GitHubStore):
    ITEMS = "issues"

    def break_tracker(self):
        self.change(lambda state: state.update(faults={"index": "HTTP 401: Bad credentials"}))

    def test_doctor_names_a_card_nobody_decided_about(self):
        self.change(lambda state: state["issues"].clear())
        self.before = self.tracker()
        self.configure({"backend": "git"})
        self.assertEqual(0, self.cq(*NEW)[0])
        self.assertNotIn("sp-card-undeclared", self.findings())
        self.assertEqual(0, self.cq("specs", "record", "1", "card", "--set", "number=1", "--set",
                                    "provider=github")[0])
        self.assertEqual(1, self.findings()["sp-card-undeclared"]["count"])
        for provider in ("none", "github"):
            self.configure({"backend": "git", "specs": {"card": {"provider": provider}}})
            self.assertNotIn("sp-card-undeclared", self.findings())

    def test_a_host_that_is_no_tracker_gains_the_store(self):
        self.config.unlink()
        self.git("config", "remote.origin.url", "git@gitlab.example.test:org/repo.git")
        self.assertEqual(0, self.cq(*NEW)[0])
        self.assertEqual([1], [row["id"] for row in self.cq("specs", "list")[1]["specs"]])
        self.assertEqual([], self.calls())

    def test_a_tool_that_hangs_waits_no_longer_than_what_is_left(self):
        self.script("gh", f"#!{sys.executable}\nimport time\ntime.sleep(30)\n")
        started = time.monotonic()
        with mock.patch.dict("os.environ", self.env), common_git.deadline(1):
            code = gh_mod._gh_run(str(self.repo), "repo", "view")[0]
        self.assertEqual(gh_mod.GH_TIMEOUT, code)
        self.assertLess(time.monotonic() - started, 10)


class OnAzure(Verbs, AzureStore):
    ITEMS = "items"

    def break_tracker(self):
        self.script("az", "#!/bin/sh\necho 'ERROR: Please run az login' >&2\nexit 1\n")

    def test_azure_is_not_asked_where_its_place_was_never_declared(self):
        self.configure({"specs": {}})
        self.assertEqual(0, self.cq(*NEW)[0])
        self.assertEqual([], self.calls())


if __name__ == "__main__":
    unittest.main()
