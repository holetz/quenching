"""git not answering the `git` store: no write the role policy refuses goes through, reads keep
answering from the pushed tip and say what they could not read, and a handoff says why it stayed."""

import contextlib
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import time
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
import _ready
from test_specs_git_backend import GitStoreFixture, _sh
from test_specs_roles import DOC, PEOPLE
from quenching.common import git as common_git
from quenching.common import lent
from quenching.mcp import catalog
from quenching.portal import server as srv
from quenching.specs import backends as backends_mod
from quenching.specs import claims, contract, roles, store_loan
from quenching.specs import config as config_mod
from quenching.specs import mcp as specs_mcp
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands import cli

NO_ANSWER = (git_mod.GIT_NO_ANSWER, b"", "injected: no answer")


CQ = str(pathlib.Path(__file__).resolve().parents[1] / "assets" / "bin" / "cq")


def _supports(*argv) -> bool:
    """Whether this git takes the option `argv` carries; it leaves what it made in the fixture."""
    return subprocess.run(["git", *argv], capture_output=True).returncode == 0


class Unread(GitStoreFixture):
    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {roles.AGENT_ENV: "0", "QUENCHING_ACTOR": "bruno",
                                           git_mod.NO_FETCH_ENV: "1"})
        env.start()
        self.addCleanup(env.stop)
        self.path = self.clone("a")
        os.makedirs(os.path.join(self.path, ".agents"))
        with open(os.path.join(self.path, ".agents", "quenching.json"), "w") as fh:
            json.dump({"backend": "git"}, fh)
        store = GitBackend(self.path)
        store.create_spec("plans", DOC + "\n" + _ready.markdown("Problem"))
        store.write_config({"people": PEOPLE, "rolePolicy": {"mode": "enforce"}})
        store.push()
        self.addCleanup(mock.patch.stopall)

    def run_cli(self, *argv):
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["--root", self.path, *argv])
        return code, out.getvalue(), err.getvalue()

    def silent(self, matches):
        """git gives no answer to the calls `matches(argv)` picks, in every backend."""
        real = GitBackend._git

        def git(backend, *argv, **kw):
            return NO_ANSWER if matches(argv) else real(backend, *argv, **kw)
        return mock.patch.object(GitBackend, "_git", git)

    FAILURES = {
        "pending": lambda argv: argv[0] in ("for-each-ref", "rev-parse")
        and any(git_mod.PENDING_PREFIX in a for a in argv),
        "config blob": lambda argv: argv[0] == "cat-file",
        "every read": lambda argv: argv[0] in ("for-each-ref", "rev-parse", "ls-tree",
                                               "cat-file", "show", "fetch"),
    }

    def approve(self):
        return self.run_cli("record", "1", "approved", "--by", "session", "--json")

    def publish_config(self, text):
        """Put `text` as the store branch's `quenching.json`, as a commit from another clone would."""
        other = os.path.join(self.tmp, "edit")
        shutil.rmtree(other, ignore_errors=True)
        _sh(self.tmp, "clone", "--quiet", "--branch", git_mod.STORE_BRANCH, self.remote, other)
        with open(os.path.join(other, "quenching.json"), "w", encoding="utf-8") as handle:
            handle.write(text)
        _sh(other, "commit", "--quiet", "-am", "config")
        _sh(other, "push", "--quiet", "origin", git_mod.STORE_BRANCH)
        _sh(self.path, "fetch", "--quiet", "origin",
            f"+refs/heads/{git_mod.STORE_BRANCH}:{GitBackend(self.path).tracking_ref}")

    def test_a_forbidden_write_never_goes_through_while_git_is_silent(self):
        code, out, _ = self.approve()
        self.assertEqual((2, "sp-role-forbidden"), (code, json.loads(out)["code"]), out)
        for name, matches in self.FAILURES.items():
            with self.subTest(name), self.silent(matches):
                code, out, _ = self.approve()
                self.assertEqual(2, code, out)
                self.assertIn(json.loads(out)["code"],
                              ("sp-role-forbidden", "sp-role-policy-unread"), out)
        self.assertNotIn("approved:", GitBackend(self.path).read_spec(1)[0]["text"])

    @contextlib.contextmanager
    def only_while_reading_config(self, matches):
        """The failure hits the config read alone: every call after it is answered."""
        real = GitBackend.read_config

        def read_config(backend):
            with self.silent(matches):
                return real(backend)
        with mock.patch.object(GitBackend, "read_config", read_config):
            yield

    def test_a_failure_of_the_config_read_alone_keeps_the_policy(self):
        for name, matches in self.FAILURES.items():
            with self.subTest(name), self.only_while_reading_config(matches):
                code, out, _ = self.approve()
                self.assertEqual((2, "sp-role-forbidden"), (code, json.loads(out).get("code")), out)

    def test_a_corrupt_config_on_the_store_branch_refuses_the_write(self):
        for text in ("{ruim", "[]", '{"specs": "x"}', '{"specs": []}', '{"specs": {"people": "x"}}',
                     '{"specs": {"people": [{"id": 7, "name": "Bruno", "roles": ["dev"]}]}}'):
            with self.subTest(text):
                backends_mod._BACKEND_CACHE.clear()
                self.publish_config(text)
                code, out, _ = self.approve()
                self.assertEqual((2, "sp-role-policy-unread"), (code, json.loads(out).get("code")), out)

    def held(self, *argv):
        """One verb of a process that keeps the store it opened, as the portal and the MCP server do."""
        out = io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO()), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["--root", self.path, *argv, "--json"])
        return code, json.loads(out.getvalue())

    def new_process(self):
        """Forget what this process holds of the store, as one that starts now."""
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        config_mod._FILE_ROLES.clear()
        config_mod._FILE_UNREAD.clear()

    def open_portal(self):
        """`post(write, body)` of a portal that opened the store while the file was there, in a
        process of its own: nothing the fixture read before its push is remembered."""
        self.new_process()
        lent_store = mock.patch.dict(lent._LENT, {"portal.store": "quenching.specs.store_loan"})
        lent_store.start()
        self.addCleanup(lent_store.stop)
        backend, refusal = store_loan.open_store(self.path)
        self.assertEqual({}, refusal)
        portal = srv.Portal(self.path, "t0ken", store=backend, lender=store_loan, read_only=False,
                            port=4321, nonce="n0nce")
        headers = {"Host": "127.0.0.1:4321", "X-Quenching-Token": "t0ken",
                   "Origin": "http://127.0.0.1:4321", "Content-Type": "application/json"}

        def post(write, body):
            with contextlib.redirect_stderr(None):
                status, _, raw = portal.handle("POST", f"/api/panels/{write}", headers,
                                               json.dumps(body).encode())
            return status, json.loads(raw)
        return post

    def refused_on(self, post, code, surfaces=("portal", "command line", "mcp")):
        """One guarded write of each surface, on its own, answers the refusal `code`."""
        writes = {"portal": lambda: post("portfolio/milestone-new", {"name": "M", "due": "2027-01-01"}),
                  "command line": lambda: self.held("record", "1", "approved", "--by", "session"),
                  "mcp": lambda: specs_mcp.call_tool("specs_create", {"name": "x"}, self.path)[::-1]}
        refused = {"portal": 403, "command line": 2, "mcp": True}
        for surface in surfaces:
            with self.subTest(surface):
                said, answer = writes[surface]()
                self.assertEqual((refused[surface], code), (said, answer.get("code")), answer)

    def rewrite_file(self, text):
        path = os.path.join(self.path, ".agents", "quenching.json")
        if text is None:
            os.remove(path)
        else:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text)

    #: The file no longer names the git store, and declares no policy of its own.
    LEFT = {"gone": None, "no backend": "{}", "another backend": '{"backend": "github"}',
            "no people": '{"specs": {"people": []}}',
            "null roles": '{"specs": {"people": null, "rolePolicy": null}}',
            "a person of nothing": '{"specs": {"people": [{}]}}',
            "a blank id": '{"specs": {"people": [{"id": " ", "name": "Bruno", "roles": ["po"]}]}}',
            "a person with no name": '{"backend": "github", "specs": {"people": [{"id": "bruno"}]}}',
            "an e-mail as the id": '{"specs": {"people": [{"id": "b@x.test", "name": "Bruno"}]}}'}

    def test_a_file_gone_under_an_open_store_keeps_the_policy_of_the_store(self):
        post = self.open_portal()
        for name, text in {**self.LEFT, "policy alone":
                           '{"specs": {"rolePolicy": {"mode": "enforce"}}}'}.items():
            with self.subTest(name):
                self.rewrite_file(text)
                before = _sh(self.path, "for-each-ref", "refs/quenching")
                self.refused_on(post, "sp-role-forbidden", ("portal", "command line"))
                self.assertEqual(before, _sh(self.path, "for-each-ref", "refs/quenching"))

    def test_a_usable_person_in_the_file_still_applies_the_file_s_own_roles(self):
        post = self.open_portal()
        for role, expected in (("po", 200), ("dev", 403)):
            with self.subTest(role):
                self.rewrite_file(json.dumps({"specs": {"people": [
                    {"id": "bruno", "name": "Bruno", "roles": [role]}]}}))
                status, answer = post("portfolio/milestone-new",
                                      {"id": f"m-{role}", "name": role, "due": "2027-01-01"})
                self.assertEqual(expected, status, answer)
        with self.subTest("beside an entry nobody can be matched to"):
            self.rewrite_file(json.dumps({"specs": {"people": [
                {}, {"id": "bruno", "name": "Bruno", "roles": ["po"]}]}}))
            self.refused_on(post, "sp-role-policy-unread")

    #: The file stays, stops naming the store and still lists a person who may write.
    STAYED = json.dumps({"specs": {"people": [{"id": "ana", "name": "Ana", "roles": ["po"]}]}})

    def test_a_permitted_write_ends_in_a_result_when_the_file_stops_naming_the_store(self):
        post = self.open_portal()
        self.rewrite_file(self.STAYED)
        with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "ana"}):
            with self.subTest("portal"):
                status, answer = post("portfolio/milestone-new",
                                      {"name": "M", "due": "2027-01-01"})
                self.assertEqual((200, True), (status, answer.get("ok")), answer)
            with self.subTest("command line"):
                code, answer = self.held("milestone-set", "m2", "--name", "N")
                self.assertEqual((0, "N"), (code, answer["milestone"]["name"]), answer)
                code, answer = self.held("milestone-order", "m2,m")
                self.assertEqual((0, ["m2", "m"]), (code, [r["id"] for r in answer.get("order", [])]), answer)
            with self.subTest("mcp"):
                payload, failed = catalog.call(
                    "specs_milestone_set", {"milestone": "m3", "name": "O"}, self.path)
                self.assertEqual((False, "O"), (failed, payload.get("milestone", {}).get("name")), payload)

    def test_a_file_broken_between_the_write_and_the_answer_still_says_what_was_written(self):
        self.open_portal()
        with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "ana"}):
            for write, argv, said in (
                    ("update_element", ("milestone-set", "m1", "--name", "M"),
                     lambda a: a["milestone"]["name"] == "M"),
                    ("update_elements", ("milestone-order", "m1"),
                     lambda a: a["order"] == [{"id": "m1", "order": 1, "motive": None}])):
                with self.subTest(argv[0]):
                    self.rewrite_file('{"backend": "git"}')
                    real = getattr(GitBackend, write)

                    def broken_after(backend, *args, real=real, **kw):
                        answer = real(backend, *args, **kw)
                        self.rewrite_file("{ruim")
                        return answer
                    with mock.patch.object(GitBackend, write, broken_after):
                        code, answer = self.held(*argv)
                    self.assertEqual((0, True), (code, said(answer)), answer)

    def test_who_the_policy_admits_still_writes_after_the_file_is_gone(self):
        post = self.open_portal()
        self.rewrite_file(None)
        with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "ana"}):
            status, answer = post("portfolio/milestone-new", {"id": "m1", "name": "M", "due": "2027-01-01"})
        self.assertEqual((200, True), (status, answer.get("ok")), answer)

    def test_the_mcp_server_keeps_the_policy_after_the_file_is_gone(self):
        self.publish_config(json.dumps({"specs": {"people": PEOPLE, "rolePolicy": {
            "agents": "enforce", "actions": {"capture": ["po"]}}}}))
        self.open_portal()
        for name, text in self.LEFT.items():
            with self.subTest(name):
                self.rewrite_file(text)
                payload, failed = specs_mcp.call_tool("specs_create", {"name": "x"}, self.path)
                self.assertEqual((True, "sp-role-forbidden"), (failed, payload.get("code")), payload)

    def test_a_broken_store_policy_refuses_after_the_file_is_gone(self):
        self.publish_config('{"specs": {"people": "x"}}')
        self.open_portal()
        for name, text in self.LEFT.items():
            with self.subTest(name):
                self.rewrite_file(text)
                code, answer = self.held("record", "1", "approved", "--by", "session")
                self.assertEqual((2, "sp-role-policy-unread"), (code, answer.get("code")), answer)
                self.assertIn("quenching:quenching.json", answer["message"])

    def test_a_store_with_no_enforced_policy_takes_the_write_after_the_file_is_gone(self):
        for label, specs in (("none", {}), ("warn", {"people": PEOPLE, "rolePolicy": {"mode": "warn"}}),
                             ("off", {"people": PEOPLE, "rolePolicy": {"mode": "off"}})):
            with self.subTest(label):
                self.rewrite_file('{"backend": "git"}')
                self.publish_config(json.dumps({"specs": specs}))
                post = self.open_portal()
                self.rewrite_file(None)
                status, answer = post("portfolio/milestone-new",
                                      {"id": f"m-{label}", "name": label, "due": "2027-01-01"})
                self.assertEqual((200, True), (status, answer.get("ok")), answer)

    #: Each way the policy goes unread: where the text goes, the text, what the answer names.
    BROKEN = (("branch", "{ruim", "quenching.json on branch"),
              ("branch", '{"specs": {"people": [{"id": 7, "name": "Bruno", "roles": ["dev"]}]}}',
               "people[0].id"),
              ("branch", '{"specs": {"people": [{"id": "b", "name": "B", "handles": ["bruno"]}]}}',
               "people[0].handles"),
              ("branch", '{"specs": {"people": [{"id": "b", "name": "B", "handles": {"github": 7}}]}}',
               "people[0].handles.github"),
              ("branch", '{"specs": {"people": [{"id": "bruno", "roles": ["dev"]}]}}', "people[0]"),
              ("file", "{ruim", ".agents/quenching.json"),
              ("file", '{"backend": "git", "specs": "x"}', "`specs`"))

    def break_policy(self, where, text):
        self.rewrite_file(text if where == "file" else '{"backend": "git"}')
        if where == "branch":
            self.publish_config(text)

    def test_doctor_reports_an_unread_policy_as_an_error(self):
        code, out, _ = self.run_cli("doctor", "--json")
        self.assertEqual((0, True), (code, json.loads(out)["ok"]), out)
        for where, text, named in self.BROKEN:
            with self.subTest(where=where, text=text):
                self.break_policy(where, text)
                code, out, _ = self.run_cli("doctor", "--json")
                errors = [f for f in json.loads(out)["findings"] if f["severity"] == "error"]
                self.assertEqual((1, ["sp-role-policy-unread"]), (code, [f["code"] for f in errors]), out)
                self.assertIn(named, errors[0]["message"])
                code, out, _ = self.run_cli("doctor")
                self.assertEqual((1, False), (code, "OK — workspace conforms" in out), out)
                payload, _ = catalog.call("specs_doctor", {}, self.path)
                self.assertFalse(payload["ok"], payload)

    def test_roles_says_the_policy_is_unread_instead_of_allowing(self):
        code, out, _ = self.run_cli("roles", "--json")
        healthy = json.loads(out)
        self.assertNotIn("policyUnread", healthy)
        self.assertTrue(any(row["allowed"] for row in healthy["actions"]), out)
        for where, text, named in self.BROKEN:
            with self.subTest(where=where, text=text):
                self.break_policy(where, text)
                code, out, _ = self.run_cli("roles", "--json", "--contract", contract.DEFAULT)
                answer = json.loads(out)
                self.assertEqual((0, []), (code, contract.validate(answer)), out)
                self.assertEqual("sp-role-policy-unread", answer["policyUnread"]["code"])
                self.assertIn(named, answer["policyUnread"]["message"])
                self.assertEqual({(False, "policy-unread")},
                                 {(row["allowed"], row["why"]) for row in answer["actions"]})
                self.assertEqual({key: type(value) for key, value in healthy.items()},
                                 {key: type(answer[key]) for key in healthy})
                payload, failed = catalog.call("specs_roles", {}, self.path)
                self.assertEqual((False, "sp-role-policy-unread"),
                                 (failed, payload["policyUnread"]["code"]), payload)
                code, out, _ = self.run_cli("roles")
                self.assertIn("role policy: unread", out)
                self.assertNotIn("you: yes", out)
                self.assertNotIn("every write is allowed", out)

    def test_a_role_declaration_repeated_in_any_layer_refuses_the_guarded_write(self):
        """Spec 3098: the last declaration won, and the write went through with no policy."""
        held = json.dumps({"people": PEOPLE, "rolePolicy": {"mode": "enforce"}})
        whole = f'"specs": {held}, "specs": {{}}'
        inside = f'"specs": {held[:-1]}, "people": []}}'
        escaped = whole.replace('"people"', '"\\u0070eople"').replace('"rolePolicy"', '"role\\u0050olicy"')
        user = pathlib.Path(self.tmp, "user.json")
        for where, source in (("store", "quenching:quenching.json"),
                              ("file", ".agents/quenching.json"), ("user", "user.json")):
            if where == "file":
                self.publish_config('{"specs": {}}')
            for text in (whole, inside, escaped):
                with self.subTest(where=where, text=text), \
                        mock.patch.dict(os.environ, {"QUENCHING_USER_CONFIG": str(user)}):
                    user.write_text(f"{{{text}}}" if where == "user" else "{}", encoding="utf-8")
                    if where == "store":
                        self.publish_config(f"{{{text}}}")
                    self.rewrite_file('{"backend": "git"' + (f", {text}}}" if where == "file" else "}"))
                    code, out, _ = self.approve()
                    answer = json.loads(out)
                    self.assertEqual((2, "sp-role-policy-unread"), (code, answer.get("code")), out)
                    self.assertIn("more than once", answer["message"])
                    self.assertIn(source, answer["message"].replace(os.sep, "/"))
                    self.assertEqual(0, self.run_cli("status", "1", "--json")[0])
                    self.assertEqual(0, self.run_cli("list", "--json")[0])

    def test_a_repetition_that_names_no_role_refuses_nothing(self):
        self.publish_config('{"specs": {"areas": []}, "specs": {}}')
        self.rewrite_file('{"backend": "git", "specs": {"okrs": []}, "specs": {}, '
                          '"shared": {"hooks": {}, "hooks": {}}}')
        self.assertEqual(0, self.approve()[0])

    def test_a_repeated_file_does_not_hide_the_policy_the_store_declares(self):
        self.publish_config(json.dumps({"specs": {"people": PEOPLE, "rolePolicy": {}}}))
        self.rewrite_file('{"backend": "git", "specs": {"people": []}, "specs": {}}')
        code, out, _ = self.approve()
        self.assertEqual((2, "sp-role-forbidden"), (code, json.loads(out).get("code")), out)

    def test_a_person_matched_only_by_a_mistyped_handle_does_not_write_as_nobody(self):
        for handles in (["bruno"], "bruno", {"github": ["bruno"]}):
            with self.subTest(handles):
                self.publish_config(json.dumps({"specs": {"people": [
                    {"id": "b1", "name": "B", "roles": ["dev"], "handles": handles}],
                    "rolePolicy": {"mode": "enforce", "agents": "enforce"}}}))
                self.refused_on(self.open_portal(), "sp-role-policy-unread")

    @contextlib.contextmanager
    def file_away_during_the_check(self, text, gone_before, left=None):
        """The configuration file is not there while the role check runs and is back for the write;
        with `gone_before`, it was `left`, nothing by default, when the command started too."""
        real = roles.guard

        def guard(*args, **kw):
            if not gone_before:
                self.rewrite_file(None)
            try:
                return real(*args, **kw)
            finally:
                self.rewrite_file(text)
        self.rewrite_file(text)
        if gone_before:
            self.rewrite_file(left)
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        with mock.patch.object(roles, "guard", guard):
            yield

    def test_a_file_away_only_during_the_check_lets_no_write_through(self):
        policy = {"people": PEOPLE, "rolePolicy": {"agents": "enforce", "actions": {"capture": ["po"]}}}
        in_store = '{"backend": "git"}', json.dumps({"specs": policy})
        in_file = json.dumps({"backend": "git", "specs": policy}), '{"specs": {}}'
        writes = {"command line": lambda: self.held("record", "1", "approved", "--by", "session"),
                  "mcp": lambda: specs_mcp.call_tool("specs_create", {"name": "x"}, self.path)[::-1]}
        for where, (text, published) in (("store", in_store), ("file", in_file)):
            self.publish_config(published)
            for gone_before in (False, True):
                for surface, write in writes.items():
                    with self.subTest(policy=where, gone_before=gone_before, surface=surface):
                        before = _sh(self.path, "for-each-ref", "refs/quenching")
                        with self.file_away_during_the_check(text, gone_before):
                            said, answer = write()
                        self.assertTrue(said, answer)
                        self.assertEqual("sp-role-forbidden", answer.get("code"), answer)
                        self.assertEqual(before, _sh(self.path, "for-each-ref", "refs/quenching"))

    def test_a_store_that_did_not_open_is_asked_again_by_the_next_command(self):
        with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "ana"}):
            with self.file_away_during_the_check('{"backend": "git"}', True, left='{"backend": "github"}'):
                self.assertEqual(2, self.held("milestone-set", "m1", "--name", "M")[0])
            code, answer = self.held("milestone-set", "m1", "--name", "M")
        self.assertEqual((0, True), (code, answer.get("ok")), answer)

    def test_a_policy_of_the_file_stays_while_a_running_process_has_lost_the_file(self):
        self.publish_config('{"specs": {}}')
        declared = json.dumps({"backend": "git", "specs": {"people": PEOPLE, "rolePolicy": {
            "agents": "enforce", "actions": {"capture": ["po"]}}}})
        self.rewrite_file(declared)
        post = self.open_portal()
        self.refused_on(post, "sp-role-forbidden")
        for name, text in self.LEFT.items():
            with self.subTest(name):
                self.rewrite_file(text)
                self.refused_on(post, "sp-role-forbidden")
        with self.subTest("a file that names the store and declares nobody lifts it"):
            self.rewrite_file('{"backend": "git"}')
            code, answer = self.held("record", "1", "approved", "--by", "session")
            self.assertEqual((0, True), (code, answer.get("ok")), answer)

    #: First calls that open the store without loading its configuration, as MCP tool and as verb.
    FIRST = {"show": ("specs_show", {"spec": 1}, ["show", "1"]),
             "section": ("specs_section", {"spec": 1, "headings": "Problem"}, ["section", "1", "Problem"]),
             "activity": ("specs_activity", {}, ["activity"]),
             "claim_acquire": ("specs_claim_acquire", {"claim_id": "1"}, ["claim", "acquire", "1"])}

    def declare_in_the_file_alone(self):
        self.rewrite_file(json.dumps({"backend": "git", "specs": {
            "people": PEOPLE, "rolePolicy": {"agents": "enforce"}}}))

    def test_a_policy_of_the_file_is_kept_by_a_server_whatever_its_first_call(self):
        self.publish_config('{"specs": {}}')
        for name, (tool, args, _) in self.FIRST.items():
            with self.subTest(name):
                self.new_process()
                self.declare_in_the_file_alone()
                surface = catalog if tool in catalog.CATALOG else None
                payload, failed = surface.call(tool, args, self.path) if surface \
                    else specs_mcp.call_tool(tool, args, self.path)
                self.assertFalse(failed, payload)
                self.assertTrue(backends_mod.held_store(self.path))
                self.rewrite_file(None)
                payload, failed = catalog.call(
                    "specs_milestone_set", {"milestone": "m1", "name": "M"}, self.path)
                self.assertEqual((True, "sp-role-forbidden"), (failed, payload.get("code")), payload)

    def test_a_policy_of_the_file_is_kept_by_a_portal_whatever_its_first_read(self):
        self.publish_config('{"specs": {}}')
        for name, argv in {"nothing read": None, **{k: v[2] for k, v in self.FIRST.items()}}.items():
            with self.subTest(name):
                self.declare_in_the_file_alone()
                post = self.open_portal()
                if argv and argv[0] == "claim":
                    self.assertEqual(0, self.held(*argv)[0])
                elif argv:
                    self.assertEqual(0, store_loan.verb(self.path, argv)[0])
                self.rewrite_file(None)
                self.refused_on(post, "sp-role-forbidden", ("portal",))

    def test_a_store_with_no_remote_is_an_unread_policy_and_names_no_absolute_path(self):
        self.path = os.path.join(self.tmp, "alone")
        _sh(self.tmp, "init", "--quiet", self.path)
        os.makedirs(os.path.join(self.path, ".agents"))
        self.rewrite_file('{"backend": "git"}')
        code, out, _ = self.run_cli("doctor", "--json")
        errors = [f for f in json.loads(out)["findings"] if f["severity"] == "error"]
        with self.subTest("doctor exits 1"):
            self.assertEqual((1, 1), (code, len(errors)), out)
        over_mcp = [f for f in catalog.call("specs_doctor", {}, self.path)[0]["findings"]
                    if f["severity"] == "error"]
        said = {}
        for name, answer in (("doctor", errors[0]), ("doctor over mcp", over_mcp[0]),
                             ("roles", json.loads(self.run_cli("roles", "--json")[1])["policyUnread"]),
                             ("roles over mcp", catalog.call("specs_roles", {}, self.path)[0]["policyUnread"]),
                             ("write", json.loads(self.approve()[1])),
                             ("write over mcp", specs_mcp.call_tool("specs_create", {"name": "x"}, self.path)[0])):
            said[name] = answer["message"]
            with self.subTest(name):
                self.assertEqual("sp-role-policy-unread", answer["code"], answer)
        for name, message in said.items():
            with self.subTest(name, message=message):
                self.assertNotIn(os.path.basename(self.tmp), message)
                self.assertIn("origin", message)

    def test_a_remote_that_is_a_local_folder_is_not_named_by_its_path(self):
        _sh(self.path, "update-ref", "-d", GitBackend(self.path).tracking_ref)
        shutil.rmtree(self.remote)
        folder = pathlib.Path(self.tmp, "gone away.git")
        for kind, url in (("plain", str(folder)), ("file://", folder.as_uri()),
                          ("file://, as typed", "file://" + folder.as_posix())):
            _sh(self.path, "config", "remote.origin.url", url)
            common_git._REMOTE_URLS.clear()
            asks = {"write": lambda: json.loads(self.approve()[1]),
                    "roles": lambda: json.loads(self.run_cli("roles", "--json")[1])["policyUnread"],
                    "storeRead": lambda: json.loads(self.run_cli("list", "--json")[1])["storeRead"]}
            for name, ask in asks.items():
                with self.subTest(kind, answer=name), \
                        mock.patch.dict(os.environ, {git_mod.NO_FETCH_ENV: ""}):
                    shutil.rmtree(os.environ["XDG_CACHE_HOME"], True)
                    message = ask()["message"]
                    self.assertIn("<origin>", message)
                    self.assertNotIn(os.path.basename(self.tmp), message)

    def test_a_missing_config_blob_refuses_the_write_and_lets_the_reads_say_so(self):
        store = GitBackend(self.path)
        blob = _sh(self.path, "rev-parse", f"{store.tracking_ref}:quenching.json").strip()
        os.remove(os.path.join(self.path, ".git", "objects", blob[:2], blob[2:]))
        code, out, _ = self.approve()
        self.assertEqual((2, "sp-role-policy-unread"), (code, json.loads(out)["code"]), out)
        for argv in (("status", "1", "--json"), ("config", "--json"), ("list", "--json")):
            with self.subTest(argv[0]):
                code, out, err = self.run_cli(*argv)
                self.assertEqual(0, code, out + err)
                self.assertIn("quenching.json could not be read", err)
                self.assertEqual(1, err.count("quenching.json could not be read"), err)

    def test_reads_answer_from_the_pushed_tip_and_say_pending_is_unknown(self):
        with self.silent(self.FAILURES["pending"]):
            code, out, err = self.run_cli("status", "1", "--json")
            obj = json.loads(out)
            self.assertEqual((0, "unknown"), (code, obj["pending"]), out)
            self.assertIn("injected: no answer", obj["pendingReason"])
            for argv in (("list", "--json"), ("config", "--json"), ("status", "1")):
                code, out, err = self.run_cli(*argv)
                self.assertEqual(0, code, out + err)
            self.assertIn("pending: unknown", out)
            code, out, _ = self.run_cli("push", "--json")
            self.assertEqual((2, "sp-git-pending-unread"), (code, json.loads(out)["code"]), out)

    def test_a_handoff_says_why_it_stayed_and_that_the_spec_is_unknown(self):
        body = os.path.join(self.tmp, "h.md")
        with open(body, "w", encoding="utf-8") as fh:
            fh.write("## Objetivo\nx\n## Estado\nx\n## Próximos passos\nx\n")
        from quenching.specs.commands import find, handoff
        refusal = git_mod._refusal("sp-git-pending-unread", "git did not say; run the push")
        with mock.patch.object(handoff, "missing_sections", return_value=[]), \
                mock.patch.object(GitBackend, "push", side_effect=refusal), \
                mock.patch.object(find, "find_match", side_effect=refusal):
            code, out, err = self.run_cli("handoff", "write", "--from", body, "--focus", "x",
                                          "--push", "--json")
        obj = json.loads(out)
        self.assertEqual((0, False), (code, obj["sent"]), out)
        self.assertIn("git did not say", obj["message"])
        self.assertIn("cq specs push", obj["message"])
        self.assertIn("cq specs push", obj["block"])
        self.assertIsNone(obj["spec"])
        self.assertIn("git did not say", obj["specUnread"])

    def test_an_unread_ref_reaches_the_json_and_never_reads_as_an_empty_store(self):
        tip = GitBackend(self.path).tracking_ref
        unread = {
            "pending": self.FAILURES["pending"],
            "tip": lambda argv: argv[0] == "for-each-ref"
            or (argv[0] == "rev-parse" and any(tip in a for a in argv)),
        }
        for name, matches in unread.items():
            for argv in (("list", "--json"), ("status", "1", "--json"), ("status", "9", "--json")):
                with self.subTest(name, argv=argv), self.silent(matches):
                    _, out, _ = self.run_cli(*argv)
                    notice = json.loads(out)["storeRead"]
                    self.assertEqual("sp-git-ref-unread", notice["refusal"], out)
        self.assertNotIn("storeRead", json.loads(self.run_cli("list", "--json")[1]))

    def test_the_portal_asks_again_after_a_read_that_failed(self):
        with self.silent(self.FAILURES["pending"]):
            self.assertIn("storeRead", store_loan.verb(self.path, ["list"])[1])
        code, payload = store_loan.verb(self.path, ["list"])
        self.assertEqual((0, 1), (code, payload["count"]), payload)
        self.assertNotIn("storeRead", payload)


class NeverRead(GitStoreFixture):
    """A clone with no local ref of the store: only a remote that answered says there is none."""

    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {roles.AGENT_ENV: "0", "QUENCHING_ACTOR": "bruno",
                                           git_mod.NO_FETCH_ENV: ""})
        env.start()
        self.addCleanup(env.stop)

    def checkout(self, name):
        path = self.clone(name)
        os.makedirs(os.path.join(path, ".agents"))
        with open(os.path.join(path, ".agents", "quenching.json"), "w") as fh:
            json.dump({"backend": "git"}, fh)
        return path

    def capture(self, path, name):
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        out = io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO()), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["--root", path, "new", name, "--json"])
        return code, json.loads(out.getvalue())

    def refuse_fetches(self, path):
        _sh(path, "config", "remote.origin.uploadpack", "false")

    def held_clone(self):
        """A store that leaves `capture` to the po, a clone `b` of it with no local ref of the
        store, and the write of a long-lived process whose fetch was refused."""
        seed = self.checkout("seed")
        store = GitBackend(seed)
        store.create_spec("plans", DOC)
        store.write_config({"people": PEOPLE,
                            "rolePolicy": {"mode": "enforce", "actions": {"capture": ["po"]}}})
        store.push()
        _sh(seed, "commit", "--quiet", "--allow-empty", "-m", "seed")
        _sh(seed, "push", "--quiet", "origin", "HEAD:refs/heads/main")
        path = os.path.join(self.tmp, "b")

        def clone():
            shutil.rmtree(path, True)
            _sh(self.tmp, "clone", "--quiet", "--single-branch", "--branch", "main", self.remote,
                path)
            os.makedirs(os.path.join(path, ".agents"))
            shutil.copy(os.path.join(seed, ".agents", "quenching.json"),
                        os.path.join(path, ".agents"))
        clone()
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        return path, clone

    def held_write(self, path, name):
        """`cq specs new` in this process, keeping the store it already opened."""
        out = io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO()), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["--root", path, "new", name, "--json"])
        return code, json.loads(out.getvalue())

    def refused_once(self, path):
        self.refuse_fetches(path)
        code, payload = self.held_write(path, "refused")
        self.assertEqual((2, "sp-role-policy-unread"), (code, payload.get("code")), payload)
        _sh(path, "config", "--unset", "remote.origin.uploadpack")

    def other_cq(self, path):
        code, output = self.run_cq(path, "specs", "list", "--json")
        self.assertEqual(0, code, output)

    def assert_held(self, said, code):
        self.assertEqual((2, code), (said[0], said[1].get("code")), said[1])

    def test_a_lifted_refusal_and_a_new_clone_do_not_read_as_no_policy(self):
        path, clone = self.held_clone()
        self.refused_once(path)
        self.other_cq(path)
        clone()
        self.assert_held(self.held_write(path, "x"), "sp-role-forbidden")

    def test_a_fetch_of_another_process_during_the_policy_read_does_not_open_it(self):
        path, _ = self.held_clone()
        self.refused_once(path)
        self.refuse_fetches(path)
        real_git, real_held, inside = GitBackend._git, GitBackend.held_config, []

        def held_config(backend):
            inside.append(True)
            try:
                return real_held(backend)
            finally:
                inside.clear()

        def git(backend, *argv, **kw):
            answer = real_git(backend, *argv, **kw)
            if inside and argv[0] == "rev-parse" and argv[-1].startswith(backend.pending_ref):
                inside.clear()
                _sh(path, "config", "--unset", "remote.origin.uploadpack")
                self.other_cq(path)
            return answer
        with mock.patch.object(GitBackend, "held_config", held_config), \
                mock.patch.object(GitBackend, "_git", git):
            said = self.held_write(path, "x")
        self.assert_held(said, "sp-role-policy-unread")

    def test_a_refusal_lifted_under_the_decision_does_not_read_as_no_policy(self):
        path, _ = self.held_clone()
        self.refused_once(path)
        self.refuse_fetches(path)
        real = GitBackend._held_ref

        def lifted_meanwhile(backend):                      # as another thread of the portal does
            found = real(backend)
            backend.read_refusal = None
            return found
        with mock.patch.object(GitBackend, "_held_ref", lifted_meanwhile):
            said = self.held_write(path, "x")
        self.assert_held(said, "sp-role-policy-unread")

    def test_a_refusal_lifted_by_another_url_does_not_read_as_no_policy_offline(self):
        path, _ = self.held_clone()
        self.refused_once(path)
        empty = os.path.join(self.tmp, "empty.git")
        _sh(self.tmp, "init", "--quiet", "--bare", empty)
        _sh(path, "config", "remote.origin.url", empty)
        self.other_cq(path)
        self.unreachable(path)
        self.assert_held(self.held_write(path, "x"), "sp-role-policy-unread")

    def test_a_running_portal_does_not_take_a_new_clone_for_a_store_with_no_policy(self):
        path, clone = self.held_clone()
        backend, _ = store_loan.open_store(path)
        store_loan.hold(path, backend)
        self.addCleanup(claims.release, path)
        store_loan.refresh(path)
        clone()
        code, payload = store_loan.verb(path, ["new", "x"])
        self.assert_held((code, payload), "sp-role-forbidden")

    def test_a_refused_fetch_with_no_local_ref_refuses_the_write_and_says_what_was_tried(self):
        seed = self.checkout("seed")
        store = GitBackend(seed)
        store.create_spec("plans", DOC)
        store.write_config({"people": PEOPLE,
                            "rolePolicy": {"mode": "enforce", "actions": {"capture": ["po"]}}})
        store.push()
        _sh(seed, "commit", "--quiet", "--allow-empty", "-m", "seed")
        _sh(seed, "push", "--quiet", "origin", "HEAD:refs/heads/main")
        path = os.path.join(self.tmp, "b")
        _sh(self.tmp, "clone", "--quiet", "--single-branch", "--branch", "main", self.remote, path)
        os.makedirs(os.path.join(path, ".agents"))
        shutil.copy(os.path.join(seed, ".agents", "quenching.json"),
                    os.path.join(path, ".agents"))
        self.refuse_fetches(path)
        code, payload = self.capture(path, "x")
        self.assertEqual((2, "sp-role-policy-unread"), (code, payload["code"]), payload)
        for said in ("holds no copy", "restore access", "could not fetch"):
            self.assertIn(said, payload["message"])
        self.assertEqual("", _sh(path, "for-each-ref", "refs/quenching").strip())

    def test_fetching_off_with_no_local_ref_refuses_the_write_and_says_the_way_out(self):
        path, _ = self.held_clone()
        before = _sh(self.tmp, "ls-remote", self.remote, "refs/heads/quenching")
        with mock.patch.dict(os.environ, {git_mod.NO_FETCH_ENV: "1"}):
            code, payload = self.capture(path, "x")
        self.assertEqual((2, "sp-role-policy-unread"), (code, payload.get("code")), payload)
        self.assertIn("unset QUENCHING_SPECS_NO_FETCH", payload["message"])
        self.assertEqual("", _sh(path, "for-each-ref", "refs/quenching").strip())
        self.assertEqual(before, _sh(self.tmp, "ls-remote", self.remote, "refs/heads/quenching"))

    def test_fetching_off_a_repository_started_here_takes_the_first_spec(self):
        for name, commit in (("off-unborn", False), ("off-committed", True)):
            with self.subTest(name), mock.patch.dict(os.environ, {git_mod.NO_FETCH_ENV: "1"}):
                code, payload = self.capture(self.started(name, commit), "first")
                self.assertEqual(0, code, payload)

    def unreachable(self, path):
        _sh(path, "config", "remote.origin.url", os.path.join(self.tmp, "not-created.git"))

    def started(self, name, commit, *init):
        path = os.path.join(self.tmp, name)
        _sh(self.tmp, "init", "--quiet", "-b", "main", *init, path)
        _sh(path, "remote", "add", "origin", os.path.join(self.tmp, "not-created.git"))
        if commit:
            _sh(path, "commit", "--quiet", "--allow-empty", "-m", "start")
        os.makedirs(os.path.join(path, ".agents"))
        with open(os.path.join(path, ".agents", "quenching.json"), "w") as fh:
            json.dump({"backend": "git"}, fh)
        return path

    def test_a_repository_started_here_goes_on_and_says_the_policy_was_not_read(self):
        for name, commit in (("unborn", False), ("committed", True)):
            with self.subTest(name):
                path = self.started(name, commit)
                for spec in ("first", "second"):
                    code, payload = self.capture(path, spec)
                    self.assertEqual(0, code, payload)
                    for said in ("policy could not be read", "never reached"):
                        self.assertIn(said, payload["storeRead"]["message"])
                    self.assertNotIn("QUENCHING_SPECS_NO_FETCH", json.dumps(payload))

    def test_whatever_may_have_come_from_the_remote_refuses(self):
        seed = self.checkout("seed")
        _sh(seed, "commit", "--quiet", "--allow-empty", "-m", "seed")
        _sh(seed, "push", "--quiet", "origin", "HEAD:refs/heads/main")
        sha = _sh(seed, "rev-parse", "HEAD").strip()
        empty = os.path.join(self.tmp, "empty.git")
        _sh(self.tmp, "init", "--quiet", "--bare", empty)

        def clone(*argv, source=self.remote):
            def make(path):
                _sh(self.tmp, "clone", "--quiet", *argv, source, path)
            return make

        def ci(*fetch, detach=True):
            def make(path):
                _sh(self.tmp, "init", "--quiet", "-b", "main", path)
                _sh(path, "remote", "add", "origin", self.remote)
                _sh(path, "fetch", "--quiet", *fetch)
                if detach:
                    _sh(path, "checkout", "--quiet", "--detach", sha)
            return make

        def renamed(path):
            clone()(path)
            _sh(path, "remote", "rename", "origin", "upstream")
            _sh(path, "remote", "add", "origin", self.remote)

        def packed(path):
            clone("--single-branch", "--branch", "main")(path)
            _sh(path, "pack-refs", "--all")

        def bare_worktree(path):
            clone("--bare")(path + ".git")
            _sh(path + ".git", "worktree", "add", "--quiet", path, "main")

        shapes = {
            "single-branch": clone("--single-branch", "--branch", "main"),
            "shallow": clone("--depth", "1", "--no-local"),
            "empty-repository": clone(source=empty),
            "other-remote-name": clone("-o", "upstream"),
            "renamed": renamed,
            "packed": packed,
            "mirror": clone("--mirror"),
            "bare-worktree": bare_worktree,
            "ci-pull-ref": ci("origin", f"{sha}:refs/remotes/pull/1/merge"),
            "ci-detached": ci("origin", sha),
            "ci-no-fetch-head": ci("--no-write-fetch-head", "origin", sha),
            "ci-into-a-branch": ci("--no-write-fetch-head", "origin", f"{sha}:refs/heads/ci",
                                   detach=False),
        }
        signs = {"single-branch": "refs/remotes/", "shallow": "refs/remotes/",
                 "empty-repository": "branch.", "other-remote-name": "refs/remotes/",
                 "renamed": "refs/remotes/", "packed": "refs/remotes/", "mirror": "mirror",
                 "bare-worktree": "core.bare", "ci-pull-ref": "refs/remotes/",
                 "ci-detached": "FETCH_HEAD", "ci-no-fetch-head": "HEAD history",
                 "ci-into-a-branch": "refs/heads/ci"}
        for name, make in shapes.items():
            with self.subTest(name):
                path = os.path.join(self.tmp, name)
                make(path)
                if name == "other-remote-name":
                    _sh(path, "remote", "add", "origin", self.remote)
                os.makedirs(os.path.join(path, ".agents"), exist_ok=True)
                with open(os.path.join(path, ".agents", "quenching.json"), "w") as fh:
                    json.dump({"backend": "git"}, fh)
                self.unreachable(path)
                code, payload = self.capture(path, "x")
                self.assertEqual((2, "sp-role-policy-unread"), (code, payload.get("code")), payload)
                self.assertIn(signs[name], payload["message"])
                self.assertNotIn("QUENCHING_SPECS_NO_FETCH", json.dumps(payload))

    def run_cq(self, path, *argv):
        """One `cq` process, as a person's shell runs it; `(exit, output)`."""
        run = subprocess.run([sys.executable, CQ, *argv], cwd=path, capture_output=True,
                             text=True, encoding="utf-8", stdin=subprocess.DEVNULL, timeout=60)
        return run.returncode, run.stdout + run.stderr

    def serve_portal(self, path):
        """Start the real portal, wait for its first fetch to leave its trace, stop it."""
        server = subprocess.Popen([sys.executable, CQ, "portal", "serve", "--json"], cwd=path,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  stdin=subprocess.DEVNULL, text=True)
        try:
            server.stdout.readline()
            deadline = time.monotonic() + 20
            while not os.path.exists(os.path.join(path, ".git", "FETCH_HEAD")) \
                    and time.monotonic() < deadline:
                time.sleep(0.1)
        finally:
            server.kill()
            server.communicate()

    def test_a_fetch_that_brought_nothing_does_not_lock_a_new_project_out(self):
        def fetch(path):
            self.assertNotEqual(0, subprocess.run(["git", "fetch", "origin"], cwd=path,
                                                  capture_output=True).returncode)

        sequences = {
            "portal": (False, self.serve_portal),
            "next --front": (False, lambda path: self.run_cq(path, "specs", "next", "--front")),
            "worktree acquire": (True, lambda path: self.run_cq(
                path, "git", "worktree", "acquire", "--branch", "plan/x", "--base", "main")),
            "git fetch before the first commit": (False, fetch),
            "git fetch after the first commit": (True, fetch),
            "git pull": (True, lambda path: subprocess.run(
                ["git", "pull", "origin", "main"], cwd=path, capture_output=True)),
        }
        for number, (name, (commit, act)) in enumerate(sequences.items()):
            with self.subTest(name):
                path = self.started(f"p{number}", commit)
                remote = os.path.join(self.tmp, f"p{number}.git")
                _sh(path, "config", "remote.origin.url", remote)
                act(path)
                self.assertEqual(0, os.path.getsize(os.path.join(path, ".git", "FETCH_HEAD")))
                code, payload = self.capture(path, "first")
                self.assertEqual(0, code, payload)
                _sh(self.tmp, "init", "--quiet", "--bare", remote)     # the remote is created
                code, output = self.run_cq(path, "specs", "push", "--json")
                self.assertEqual(0, code, output)
                self.assertIn("specs/1.md", _sh(remote, "ls-tree", "-r", "--name-only",
                                                "quenching"))

    def test_a_repository_started_here_is_read_through_git(self):
        def linked(path):
            _sh(path, "worktree", "add", "--quiet", "-b", "side", path + "-side")
            shutil.copytree(os.path.join(path, ".agents"), os.path.join(path + "-side", ".agents"))
            return path + "-side"

        with self.subTest("linked worktree"):
            code, payload = self.capture(linked(self.started("main-repo", True)), "x")
            self.assertEqual(0, code, payload)
        for name, commit in (("reftable-unborn", False), ("reftable-committed", True)):
            with self.subTest(name):
                if not _supports("init", "--ref-format=reftable", os.path.join(self.tmp, "probe")):
                    self.skipTest("this git has no reftable")
                path = self.started(name, commit, "--ref-format=reftable")
                code, payload = self.capture(path, "x")
                self.assertEqual(0, code, payload)

    def test_a_detached_checkout_with_no_trace_of_a_fetch_refuses_and_names_the_sign(self):
        seed = self.checkout("seed")
        _sh(seed, "commit", "--quiet", "--allow-empty", "-m", "seed")
        _sh(seed, "push", "--quiet", "origin", "HEAD:refs/heads/main")
        sha = _sh(seed, "rev-parse", "HEAD").strip()
        formats = {"no reflog": []}
        if _supports("init", "--ref-format=reftable", os.path.join(self.tmp, "probe")):
            formats["reftable, no reflog"] = ["--ref-format=reftable"]
        shapes = {}
        for label, argv in formats.items():
            def ci(path, argv=argv):
                _sh(self.tmp, "init", "--quiet", "-b", "main", *argv, path)
                _sh(path, "config", "core.logAllRefUpdates", "false")
                _sh(path, "remote", "add", "origin", self.remote)
                _sh(path, "fetch", "--quiet", "--no-write-fetch-head", "origin", sha)
                _sh(path, "checkout", "--quiet", "--detach", sha)
            shapes[label] = ci
        if _supports("clone", "--quiet", f"--revision={sha}", self.remote,
                     os.path.join(self.tmp, "probe-revision")):
            shapes["clone --revision"] = lambda path: _sh(
                self.tmp, "clone", "--quiet", "-c", "core.logAllRefUpdates=false",
                f"--revision={sha}", self.remote, path)
        for number, (name, make) in enumerate(shapes.items()):
            with self.subTest(name):
                path = os.path.join(self.tmp, f"d{number}")
                make(path)
                os.makedirs(os.path.join(path, ".agents"), exist_ok=True)
                with open(os.path.join(path, ".agents", "quenching.json"), "w") as fh:
                    json.dump({"backend": "git"}, fh)
                self.unreachable(path)
                code, payload = self.capture(path, "x")
                self.assertEqual((2, "sp-role-policy-unread"), (code, payload.get("code")), payload)
                self.assertIn("HEAD has a commit and no reflog", payload["message"])

    def test_a_clone_made_again_at_the_same_path_does_not_trust_the_fetch_cache(self):
        seed = self.checkout("seed")
        store = GitBackend(seed)
        store.create_spec("plans", DOC)
        store.write_config({"people": PEOPLE,
                            "rolePolicy": {"mode": "enforce", "actions": {"capture": ["po"]}}})
        store.push()
        _sh(seed, "commit", "--quiet", "--allow-empty", "-m", "seed")
        _sh(seed, "push", "--quiet", "origin", "HEAD:refs/heads/main")
        path = os.path.join(self.tmp, "b")

        def clone():
            shutil.rmtree(path, True)
            _sh(self.tmp, "clone", "--quiet", "--single-branch", "--branch", "main", self.remote,
                path)
            os.makedirs(os.path.join(path, ".agents"))
            shutil.copy(os.path.join(seed, ".agents", "quenching.json"),
                        os.path.join(path, ".agents"))

        def forbidden(said):
            code, payload = said
            self.assertEqual((2, "sp-role-forbidden"), (code, payload.get("code")), payload)

        clone()
        forbidden(self.capture(path, "x"))                  # leaves a fresh fetch cache
        clone()
        forbidden(self.capture(path, "y"))
        for name, ask in (("portal", lambda: store_loan.verb(path, ["new", "z"])),
                          ("own fetch memo", None)):
            with self.subTest(name):
                if ask is None:                             # a long-lived process, ref gone
                    backend = GitBackend(path)
                    backend.read_config()
                    _sh(path, "update-ref", "-d", backend.tracking_ref)
                    backend._tip_memo = None
                    self.assertIn("rolePolicy", backend.read_config())
                else:
                    clone()
                    forbidden(ask())

    def test_a_fetch_refusal_stands_until_the_remote_answers_after_it(self):
        path = self.checkout("a")
        seed = GitBackend(path)
        seed.create_spec("plans", DOC)
        seed.push()
        held = GitBackend(path)                             # the one a long-lived server keeps

        def refused():
            shutil.rmtree(os.environ["XDG_CACHE_HOME"], True)
            held._fetched_at = held._tip_memo = None
            self.refuse_fetches(path)
            held._touch_cache()                             # older than the refusal below
            time.sleep(0.01)
            held.refresh_remote()
            _sh(path, "config", "--unset", "remote.origin.uploadpack")
            self.assertIsNotNone(held.read_notice())

        with self.subTest("an older cache entry and a local read prove nothing"):
            refused()
            held._tip_memo = None
            held.read_spec(1)
            self.assertIsNotNone(held.read_notice())
            self.assertEqual("sp-git-fetch-failed", held.index_signature()[-1])
        with self.subTest("another process fetched"):
            time.sleep(0.01)
            GitBackend(path).refresh_remote()
            self.assertIsNone(held.index_signature()[-1])
            self.assertIsNone(held.read_notice())
        with self.subTest("its own push"):
            refused()
            with mock.patch.object(held, "_touch_cache"):
                held.create_spec("plans", DOC)
                held.push()
            self.assertIsNone(held.read_notice())
        with self.subTest("a refusal no fetch answers stays"):
            held.read_refusal = {"code": "sp-git-failed", "message": "an object is missing"}
            GitBackend(path).refresh_remote()
            self.assertIsNotNone(held.read_notice())

    def test_reads_with_a_local_ref_and_a_fresh_cache_do_not_fetch(self):
        path = self.checkout("a")
        store = GitBackend(path)
        store.create_spec("plans", DOC)
        store.push()
        real, fetches = GitBackend._git, []

        def git(backend, *argv, **kw):
            fetches.extend(a for a in argv[:1] if a == "fetch")
            return real(backend, *argv, **kw)
        with mock.patch.object(GitBackend, "_git", git):
            GitBackend(path).read_spec(1)
        self.assertEqual([], fetches)

    def test_a_new_repository_and_offline_work_with_a_local_ref_go_on(self):
        path = self.checkout("a")
        code, payload = self.capture(path, "first")          # the remote answers: no store yet
        self.assertEqual(0, code, payload)
        self.refuse_fetches(path)
        code, payload = self.capture(path, "pending-only")   # offline, the pending ref is there
        self.assertEqual(0, code, payload)
        _sh(path, "config", "--unset", "remote.origin.uploadpack")
        GitBackend(path).push()
        self.refuse_fetches(path)
        shutil.rmtree(os.environ["XDG_CACHE_HOME"], True)    # past the fetch window
        code, payload = self.capture(path, "pushed")         # offline, the tracking ref is there
        self.assertEqual(0, code, payload)


if __name__ == "__main__":
    unittest.main()
