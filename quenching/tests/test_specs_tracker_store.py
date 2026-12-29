"""`cq specs tracker-store`: whether the specs are still in a tracker, for each state a repository
can be in, with the real `cq` over the old stores of `_legacy_store`."""
import pathlib
import tempfile
import unittest

from _legacy_store import DOCS, AzureStore, GitHubStore


class Probe:
    def setUp(self):
        super().setUp()
        self.change(self.others)

    def tearDown(self):
        self.assertEqual([], self.writes(), "the old store was written to")

    def seed(self, files):
        """Give the remote a store branch holding `files`."""
        with tempfile.TemporaryDirectory(dir=self.base) as folder:
            for name, text in files.items():
                path = pathlib.Path(folder, name)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            self.git("init", "-q", cwd=folder)
            self.git("add", ".", cwd=folder)
            self.git("-c", "user.name=t", "-c", "user.email=t@example.test", "commit", "-qm", "x",
                     cwd=folder)
            self.git("push", "-q", str(self.bare), "HEAD:refs/heads/quenching", cwd=folder)

    def undeclared(self):
        self.configure({"specs": self.SPECS})

    def answers(self, code, in_use, reason, count, provider="same"):
        self.assertEqual(
            (code, {"ok": True, "inUse": in_use, "reason": reason, "count": count,
                    "provider": self.BACKEND if provider == "same" else provider}),
            self.cq("specs", "tracker-store"))

    def refuses(self, code):
        exit_code, said = self.cq("specs", "tracker-store")
        self.assertEqual((2, False, code), (exit_code, said["ok"], said["code"]), said)

    def test_a_key_that_names_the_tracker_is_yes_and_asks_nobody(self):
        self.answers(1, True, "declared", None)
        self.assertEqual([], self.calls())

    def test_a_key_that_says_git_is_no_and_asks_nobody(self):
        self.hold(DOCS)
        self.configure({"backend": "git", "specs": self.SPECS})
        self.answers(0, False, "git", None, None)
        self.assertEqual([], self.calls())

    def test_the_record_of_a_migration_is_no_and_asks_no_tracker(self):
        self.hold(DOCS)
        self.undeclared()
        for text in ('{"specs": {}}\n', "{cut"):
            with self.subTest(text):
                self.seed({".migration.json": text})
                self.answers(0, False, "migrated", None)
                self.assertEqual([], self.calls())
                self.git("update-ref", "-d", "refs/heads/quenching", cwd=self.bare)

    def test_specs_in_the_tracker_and_no_branch_are_found(self):
        self.hold(DOCS)
        self.undeclared()
        self.answers(1, True, "found", 4)

    def test_only_the_specs_the_branch_lacks_count(self):
        self.hold(DOCS)
        self.undeclared()
        self.seed({"specs/11.md": DOCS[11][1], "specs/archive/14.md": DOCS[14][1]})
        self.answers(1, True, "found", 2)
        self.git("update-ref", "-d", "refs/heads/quenching", cwd=self.bare)
        self.seed({f"specs/{number}.md": text for number, (_, text) in DOCS.items()})
        self.answers(0, False, "none", 0)

    def test_an_ordinary_item_and_a_card_are_no_spec(self):
        self.undeclared()
        self.answers(0, False, "none", 0)

    def test_a_remote_that_gives_no_answer_is_unknown(self):
        self.undeclared()
        self.git("config", "core.sshCommand", "false")
        self.refuses("sp-git-fetch-failed")

    def test_a_configuration_nobody_can_read_is_unknown(self):
        self.config.write_text("{cut", encoding="utf-8")
        self.refuses("sp-config-unparseable")
        self.configure({"backend": "files"})
        self.refuses("sp-backend-removed")
        self.assertEqual([], self.calls())


class OnGitHub(Probe, GitHubStore):
    def test_a_tracker_that_gives_no_answer_is_unknown(self):
        self.undeclared()
        self.change(lambda state: state.update(faults={"index": "HTTP 401: Bad credentials"}))
        code, said = self.cq("specs", "tracker-store")
        self.assertEqual((2, False), (code, said["ok"]), said)

    def test_no_configuration_file_is_a_key_nobody_declared(self):
        self.hold(DOCS)
        self.config.unlink()
        self.answers(1, True, "found", 4)

    def test_a_host_that_never_held_a_store_is_no(self):
        self.hold(DOCS)
        self.undeclared()
        self.git("config", "remote.origin.url", "git@gitlab.com:org/repo.git")
        self.answers(0, False, "none", 0, None)
        self.git("config", "remote.origin.url", "git@gitlab.example.test:org/repo.git")
        self.refuses("sp-clone-unsure")
        self.git("remote", "remove", "origin")
        self.answers(0, False, "none", 0, None)
        self.assertEqual([], self.calls())


class OnAzure(Probe, AzureStore):
    def test_azure_is_not_asked_where_its_place_was_never_declared(self):
        self.hold(DOCS)
        for missing in self.SPECS:
            with self.subTest(missing):
                self.configure({"specs": {k: v for k, v in self.SPECS.items() if k != missing}})
                self.answers(0, False, "none", 0)
        self.assertEqual([], self.calls())


if __name__ == "__main__":
    unittest.main()
