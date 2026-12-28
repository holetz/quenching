"""The rights a portal read answers (spec 3028): `denied` lists the writes the write's own role check
refuses, each with who may, so a screen hides only what the server would answer 403 to."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common import lent
from quenching.common.config import find_repo_root
from quenching.portal import panel as pm
from quenching.portal import server as srv
from quenching.portal.panels import tarefas
from quenching.specs import backends as backends_mod
from quenching.specs import mcp as specs_mcp
from quenching.specs import roles, store_loan
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import cli as specs_cli

TOKEN, PORT = "t0ken", 4321
AUTH = {"Host": f"127.0.0.1:{PORT}", "X-Quenching-Token": TOKEN}
JSON = {**AUTH, "Origin": f"http://127.0.0.1:{PORT}", "Content-Type": "application/json"}
PEOPLE = [{"id": "ana", "name": "Ana", "roles": ["po"]}, {"id": "bruno", "name": "Bruno", "roles": ["dev"]}]
#: What a dev may not do under the default policy.
FOR_PO = {"tarefas/approve", "tarefas/rank", "tarefas/child-new", "tarefas/milestone-link",
          "tarefas/milestone-unlink", "tarefas/owner", "tarefas/due",
          "portfolio/milestone-new", "portfolio/milestone-date", "portfolio/milestone-order",
          "portfolio/milestone-link", "portfolio/epic-link", "portfolio/epic-team", "portfolio/rank",
          "okrs/objective", "okrs/result", "revisao/place",
          "tarefas/project-link", "portfolio/project-new", "portfolio/project-edit", "portfolio/project-link",
          "portfolio/project-remove"}


class Rights(unittest.TestCase):
    def setUp(self):
        loans = mock.patch.dict(lent._LENT, {"portal.store": "quenching.specs.store_loan"})     # as `cq` lends it
        loans.start()
        self.addCleanup(loans.stop)
        store_loan._ANSWERS.clear()
        tmp = tempfile.mkdtemp(prefix="quenching-rights-")
        self.addCleanup(shutil.rmtree, tmp, True)
        subprocess.run(["git", "init", "-q", tmp], check=True)
        self.root = find_repo_root(os.path.realpath(tmp))
        os.makedirs(os.path.join(self.root, ".agents"))
        backends_mod._BACKEND_CACHE.clear()
        backends_mod._BACKEND_CACHE[self.root] = MemoryBackend()
        self.addCleanup(backends_mod._BACKEND_CACHE.clear)
        self.actor("bruno")
        self.configure({"people": PEOPLE})

    def actor(self, who):
        env = mock.patch.dict(os.environ, {roles.AGENT_ENV: "0", "QUENCHING_ACTOR": who})
        env.start()
        self.addCleanup(env.stop)

    def configure(self, specs):
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
            json.dump({"specs": specs}, handle)

    def portal(self, read_only=False):
        return srv.Portal(self.root, TOKEN, store=MemoryBackend(), lender=store_loan, read_only=read_only,
                          port=PORT, nonce="n0nce")

    def get(self, target, **portal):
        status, _, raw = self.portal(**portal).handle("GET", target, AUTH)
        self.assertEqual(200, status, raw)
        return json.loads(raw)

    def post(self, key):
        panel, name = key.split("/")
        with contextlib.redirect_stderr(None):
            status, _, raw = self.portal().handle("POST", f"/api/panels/{panel}/{name}", JSON, b"{}")
        return status, json.loads(raw).get("code")

    def write_text(self, text, encoding="utf-8"):
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding=encoding) as handle:
            handle.write(text)

    def cli(self, *argv):
        out = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO()), contextlib.redirect_stdout(out), contextlib.redirect_stderr(None):
            code = specs_cli.main(["--root", self.root, *argv, "--json"])
        return code, json.loads(out.getvalue())

    def assert_every_write_refused(self, said):
        """Each role-guarded write of the portal answers 403 naming the file, one of the command line and one
        of the MCP server refuse too, and the store is left as it was."""
        store = backends_mod._BACKEND_CACHE[self.root]
        before = store.list_specs()
        denied = self.get("/api/frame")["denied"]
        every = {f"{p.id}/{name}" for p in self.portal().panels for name, w in p.writes().items() if w.action}
        self.assertEqual(every, set(denied))
        for key in every:
            with self.subTest(write=key):
                panel, name = key.split("/")
                with contextlib.redirect_stderr(None):
                    status, _, raw = self.portal().handle("POST", f"/api/panels/{panel}/{name}", JSON, b"{}")
                answer = json.loads(raw)
                self.assertEqual((403, "sp-role-policy-unread"), (status, answer.get("code")))
                self.assertIn(".agents/quenching.json", answer["message"])
                self.assertIn(said, denied[key])
        code, answer = self.cli("new", "a-capture")
        self.assertEqual((2, "sp-role-policy-unread"), (code, answer.get("code")), answer)
        payload, failed = specs_mcp.call_tool("specs_create", {"name": "another"}, self.root)
        self.assertEqual((True, "sp-role-policy-unread"), (failed, payload.get("code")), payload)
        self.assertEqual(before, store.list_specs())

    def test_a_configuration_broken_while_the_portal_runs_refuses_every_write(self):
        self.assertIn("tarefas/approve", self.get("/api/frame")["denied"])
        healthy = json.dumps({"specs": {"people": PEOPLE}})
        for label, text, encoding in (("corrupt", "{ruim", "utf-8"), ("empty", "", "utf-8"),
                                      ("BOM", healthy, "utf-8-sig"), ("top level", "[]", "utf-8")):
            with self.subTest(label):
                self.write_text(text, encoding)
                self.assert_every_write_refused(".agents/quenching.json")

    def test_something_that_is_no_readable_file_refuses_too(self):
        path = os.path.join(self.root, ".agents", "quenching.json")
        os.remove(path)
        os.mkdir(path)
        self.assert_every_write_refused(".agents/quenching.json")
        os.rmdir(path)
        os.symlink(os.path.join(self.root, "gone.json"), path)
        self.assert_every_write_refused(".agents/quenching.json")

    @unittest.skipIf(os.name == "nt" or getattr(os, "geteuid", lambda: 1)() == 0, "permissions do not bind here")
    def test_a_file_without_read_permission_refuses_too(self):
        path = os.path.join(self.root, ".agents", "quenching.json")
        os.chmod(path, 0)
        self.addCleanup(os.chmod, path, 0o600)
        self.assert_every_write_refused(".agents/quenching.json")

    def test_role_declarations_of_the_wrong_type_refuse(self):
        for label, specs in (("specs", "x"), ("people", {"people": {"bruno": "dev"}}),
                             ("person", {"people": ["bruno"]}),
                             ("roles", {"people": [{**PEOPLE[1], "roles": "dev"}]}),
                             ("role", {"people": [{**PEOPLE[1], "roles": [1]}]}),
                             ("id", {"people": [{**PEOPLE[1], "id": 7}]}),
                             ("one id of two", {"people": [PEOPLE[0], {**PEOPLE[1], "id": 7}]}),
                             ("name", {"people": [{**PEOPLE[1], "name": ["Bruno"]}]}),
                             ("handles list", {"people": [{**PEOPLE[1], "handles": ["login"]}]}),
                             ("handles text", {"people": [{**PEOPLE[1], "handles": "login"}]}),
                             ("one handle", {"people": [{**PEOPLE[1], "handles": {"github": 7}}]}),
                             ("policy", {"people": PEOPLE, "rolePolicy": "enforce"}),
                             ("mode", {"people": PEOPLE, "rolePolicy": {"mode": False}}),
                             ("agents", {"people": PEOPLE, "rolePolicy": {"agents": 1}}),
                             ("actions", {"people": PEOPLE, "rolePolicy": {"actions": []}}),
                             ("action", {"people": PEOPLE, "rolePolicy": {"actions": {"approve": "po"}}})):
            with self.subTest(label):
                self.configure(specs)
                self.assert_every_write_refused(".agents/quenching.json")

    def test_a_person_nobody_can_be_matched_to_refuses(self):
        """Spec 3105: the entry was dropped, and its person then wrote as an unknown actor."""
        bruno = PEOPLE[1]
        for label, entry in (("no name", {"id": "bruno", "roles": ["dev"]}), ("blank id", {**bruno, "id": " "}),
                             ("null id", {**bruno, "id": None}), ("e-mail name", {**bruno, "name": "b@x.test"}),
                             ("e-mail handle", {**bruno, "id": "b1", "name": "B", "handles": {"github": "b@x.test"}}),
                             ("used id", {**bruno, "id": "ana"})):
            with self.subTest(label):
                self.configure({"people": [PEOPLE[0], entry]})
                self.assert_every_write_refused(".agents/quenching.json")
                error, = [f for f in self.cli("doctor")[1]["findings"] if f["severity"] == "error"]
                self.assertEqual("sp-role-policy-unread", error["code"])
                self.assertIn("people[1]", error["message"])
                self.assertNotIn("b@x.test", error["message"])

    def test_handles_of_the_right_type_or_absent_change_nothing(self):
        for label, handles in (("none", None), ("empty", {}), ("null handle", {"github": None}),
                               ("blank handle", {"github": ""}), ("login", {"github": "bruno-gh", "azure": "Bruno"})):
            with self.subTest(label):
                self.configure({"people": [PEOPLE[0], {**PEOPLE[1], "handles": handles}]})
                self.assertEqual(FOR_PO, set(self.get("/api/frame")["denied"]))

    def personal(self, specs):
        path = os.path.join(self.root, "user.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"specs": specs}, handle)
        env = mock.patch.dict(os.environ, {"QUENCHING_USER_CONFIG": path})
        env.start()
        self.addCleanup(env.stop)

    def test_a_mistyped_personal_file_does_not_stop_a_repository_with_no_policy(self):
        self.configure({})
        for number, specs in enumerate(({"people": "x"}, {"people": [{"id": 7}]}, {"people": [{"id": "x"}]},
                                        {"rolePolicy": "x"},
                                        {"rolePolicy": {"actions": []}})):
            with self.subTest(specs):
                self.personal(specs)
                self.assertNotIn("denied", self.get("/api/frame"))
                self.assertEqual(0, self.cli("new", f"by-cli-{number}")[0])
                payload, failed = specs_mcp.call_tool("specs_create", {"name": f"by-mcp-{number}"}, self.root)
                self.assertFalse(failed, payload)

    def test_a_mistyped_personal_file_neither_lifts_the_policy_nor_takes_its_blame(self):
        for specs in ({"rolePolicy": "x"}, {"rolePolicy": {"mode": 1}}, {"people": "x"}):
            with self.subTest(specs):
                self.personal(specs)
                self.assertEqual(FOR_PO, set(self.get("/api/frame")["denied"]))
        with self.subTest("people under shared"):
            self.write_text(json.dumps({"shared": {"people": PEOPLE}}))
            self.assertEqual(FOR_PO, set(self.get("/api/frame")["denied"]))
        with self.subTest("both files wrong"):
            self.configure({"people": "y"})
            self.assert_every_write_refused(".agents/quenching.json")

    def test_no_file_or_no_declared_roles_behaves_as_before(self):
        path = os.path.join(self.root, ".agents", "quenching.json")
        for label, specs in (("empty", {}), ("nulls", {"people": None, "rolePolicy": None}), ("no file", None)):
            with self.subTest(label):
                if specs is None:
                    os.remove(path)
                else:
                    self.configure(specs)
                self.assertNotIn("denied", self.get("/api/frame"))
        self.assertEqual(0, self.cli("new", "a-capture")[0])

    def test_the_config_read_carries_no_new_key(self):
        keys = set(self.cli("config")[1])
        self.write_text("{ruim")
        self.assertEqual(keys, set(self.cli("config")[1]))

    def test_a_read_lists_what_the_write_refuses_and_who_may(self):
        denied = self.get("/api/panels/tarefas/board")["denied"]
        self.assertEqual(FOR_PO, set(denied))
        self.assertEqual({"po ou agilist"}, set(denied.values()))
        for key in denied:
            with self.subTest(write=key):
                self.assertEqual((403, "sp-role-forbidden"), self.post(key))

    def test_what_is_not_listed_is_not_refused_for_the_role(self):
        denied = self.get("/api/panels/tarefas/board")["denied"]
        every = {f"{p.id}/{name}" for p in self.portal().panels for name, w in p.writes().items() if w.action}
        for key in every - set(denied):
            with self.subTest(write=key):
                self.assertNotEqual("sp-role-forbidden", self.post(key)[1])

    def test_the_frame_and_the_shell_carry_it_too(self):
        for target in ("/api/frame", "/api/shell"):
            with self.subTest(target=target):
                self.assertEqual(FOR_PO, set(self.get(target)["denied"]))

    def test_who_may_and_who_is_only_warned_gets_no_list(self):
        for label, who, specs in (("po", "ana", {"people": PEOPLE}),
                                  ("no directory", "bruno", {}),
                                  ("warn", "bruno", {"people": PEOPLE, "rolePolicy": {"mode": "warn"}}),
                                  ("unknown actor", "zed", {"people": PEOPLE})):
            with self.subTest(label):
                self.actor(who)
                self.configure(specs)
                self.assertNotIn("denied", self.get("/api/panels/tarefas/board"))

    def test_a_write_needing_two_actions_names_the_one_that_is_missing(self):
        self.configure({"people": PEOPLE, "rolePolicy": {"actions": {"capture": ["po"], "plan": []}}})
        denied = self.get("/api/panels/tarefas/board")["denied"]
        self.assertEqual("po e nenhum papel", denied["tarefas/child-new"])
        self.assertEqual("po", denied["tarefas/capture"])

    def test_a_read_only_portal_lists_nothing(self):
        self.assertNotIn("denied", self.get("/api/panels/tarefas/board", read_only=True))

    def test_the_inbox_offers_no_action_the_role_is_refused(self):
        def offering(panel, ctx):   # the queues of `tarefas` offer no write (spec 3155): another panel's may
            return [pm.InboxItem(panel.id, "1", "Beta", action={"label": "Aprovar", "write": "approve"})]

        for who, offered in (("ana", True), ("bruno", False)):
            with self.subTest(who), mock.patch.object(tarefas.Tarefas, "inbox", offering):
                self.actor(who)
                found = [i for i in self.get("/api/shell")["inbox"] if i["panel"] == "tarefas"]
                self.assertEqual([offered], [bool(i["action"]) for i in found])


if __name__ == "__main__":
    unittest.main()
