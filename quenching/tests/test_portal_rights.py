"""The rights a portal read answers (spec 3028): `denied` lists the writes the write's own role check
refuses, each with who may, so a screen hides only what the server would answer 403 to."""
import contextlib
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
from quenching.portal import server as srv
from quenching.specs import backends as backends_mod
from quenching.specs import roles, store_loan
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.schema import canonical_headings

TOKEN, PORT = "t0ken", 4321
AUTH = {"Host": f"127.0.0.1:{PORT}", "X-Quenching-Token": TOKEN}
JSON = {**AUTH, "Origin": f"http://127.0.0.1:{PORT}", "Content-Type": "application/json"}
PEOPLE = [{"id": "ana", "name": "Ana", "roles": ["po"]}, {"id": "bruno", "name": "Bruno", "roles": ["dev"]}]
#: What a dev may not do under the default policy.
FOR_PO = {"tarefas/approve", "tarefas/rank", "tarefas/child-new", "tarefas/milestone-link",
          "portfolio/milestone-new", "portfolio/milestone-date", "portfolio/milestone-order",
          "portfolio/milestone-link", "portfolio/epic-link", "portfolio/epic-team", "portfolio/rank",
          "okrs/objective", "okrs/result", "revisao/place"}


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
        spec = "---\ntitle: Beta\ndate: 2026-01-01\n---\n\n" + "".join(
            f"## {h}\n\n{'- [ ] 1.1 build it' if h == 'Tasks' else h + ' text.'}\n\n"
            for h in canonical_headings())
        backends_mod._BACKEND_CACHE[self.root].create_spec("plans", spec)
        for who, offered in (("ana", True), ("bruno", False)):
            with self.subTest(who):
                self.actor(who)
                store_loan._ANSWERS.clear()
                found = [i for i in self.get("/api/shell")["inbox"] if i["kind"] == "approval"]
                self.assertEqual(1, len(found))
                self.assertEqual(offered, bool(found[0]["action"]))


if __name__ == "__main__":
    unittest.main()
