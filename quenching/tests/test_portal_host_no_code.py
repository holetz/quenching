"""A hosted portal where the project's code is not (spec 3380): a folder with no `.git` on a machine with no git. It says
so once and nothing else fails, and what another person writes is on the page at its next request."""
import os
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from test_portal_host_postgres import HostedPg
from test_specs_store_loan_write import Hosted
from quenching.specs import store_loan
from quenching.specs.backends.git import origin_url

#: The reads that take an id of their own, which a store with one story does not have.
ASKED = {("tarefas", "epic"), ("tarefas", "findings"), ("revisao", "cited"), ("portfolio", "marcos"),
         ("portfolio", "projeto"), ("portfolio", "simulate"), ("portfolio", "effort-milestone"),
         ("portfolio", "effort-project")}


class NoCode(HostedPg):
    def setUp(self):
        super().setUp()
        self.epic = str(self.ok_as_clone("specs", "new", "An epic", "--level", "epic")["id"])
        self.ok_as_clone("specs", "link", "add", self.epic, self.story)
        self.ok_as_clone("specs", "record", self.story, "pr", "--set", "number=7", "--set",
                         "url=https://github.com/acme/widgets/pull/7")

    def alone(self):
        """A machine whose PATH holds `psql` and nothing else."""
        folder = self.top / "bin"
        folder.mkdir(exist_ok=True)
        if not (folder / "psql").exists():
            (folder / "psql").symlink_to(self.server.psql)
        return mock.patch.dict(os.environ, {"PATH": str(folder)})

    def test_every_read_answers_with_no_git_binary(self):
        with self.alone():
            self.assertIsNone(origin_url(str(self.repo)), "a clone, with nothing that can read it")
            portal = self.embed()
            for panel in portal.panels:
                for name in panel.reads():
                    with self.subTest(panel=panel.id, read=name):
                        status, read = self.ask(portal, f"/api/panels/{panel.id}/{name}?id={self.story}")
                        if (panel.id, name) in ASKED:
                            self.assertIn(status, (404, 422), read)
                        else:
                            self.assertEqual(200, status, read)
                            self.assertNotIn("storeRead", read)
            shell = self.good(portal, "/api/shell")
            self.assertEqual([], [p["summary"]["reason"] for p in shell["panels"] if p["summary"]["reason"]])
            self.good(portal, "/api/search")
            self.assertEqual({"ok": True}, self.good(portal, "/api/refresh", body={}))
            self.good(portal, f"/api/panels/tarefas/epic?id={self.epic}")
        self.assertNotIn("failed", self.said.getvalue())

    def test_the_page_of_a_spec_says_once_what_is_not_there(self):
        portal = self.embed()
        said = self.good(portal, f"/api/panels/tarefas/spec?id={self.story}")
        self.assertIn("Not available here", said["no_code"])
        self.assertEqual("", said["commit_base"])
        with mock.patch.object(store_loan, "has_code", return_value=True):
            self.assertEqual("", self.good(portal, f"/api/panels/tarefas/spec?id={self.story}")["no_code"])

    def test_what_another_person_writes_is_there_at_the_next_request(self):
        portal = self.embed()

        def titles():
            return {c["title"] for lane in self.good(portal, "/api/panels/tarefas/board")["columns"] for c in lane["cards"]}
        before = titles()
        self.ok_as_clone("specs", "new", "Written elsewhere", "--type", "story")
        self.assertEqual(before | {"Written elsewhere"}, titles())

    def test_an_answer_serves_again_while_the_store_did_not_move(self):
        self.embed()
        root = str(self.app)
        first = store_loan._signature(root)
        self.assertIsNotNone(first)
        self.assertEqual(first, store_loan._signature(root))
        store_loan.verb(root, ["list"])
        self.assertTrue(store_loan._ANSWERS)
        with mock.patch("quenching.specs.commands.cli.main", side_effect=AssertionError("asked again")):
            self.assertEqual(0, store_loan.verb(root, ["list"])[0])
        self.ok_as_clone("specs", "new", "Another", "--type", "story")
        self.assertNotEqual(first, store_loan._signature(root))


class WithAClone(Hosted):
    def test_a_clone_has_its_code_while_there_is_a_git(self):
        self.assertTrue(store_loan.has_code(self.root))
        with mock.patch.dict(os.environ, {"PATH": ""}):
            self.assertFalse(store_loan.has_code(self.root))


if __name__ == "__main__":
    unittest.main()
