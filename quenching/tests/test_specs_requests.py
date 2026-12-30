"""A spec can be requested and waits for a triage (spec 3361): the state, the two verbs, and that
no reader of open work sees a pending request. Temporary bare remotes only."""

import json
import pathlib
import unittest
from unittest import mock

import _paths  # noqa: F401
import test_specs_notes as notes_store
from quenching.specs import requests as model
from quenching.specs import roles
from quenching.specs.commands import requests as commands
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.parse import derive_info

PEOPLE = [*notes_store.PEOPLE, {"id": "rita", "name": "Rita", "roles": ["reviewer"]}]
TITLE = "Zebra export for the desk"


def _doc(extra: str = "") -> str:
    return ("---\ntitle: T\ndate: 2026-01-01\nrequested: {by: ana, date: 2026-01-01}\n" + extra
            + "---\n\n# T\n\n## Problem\n\nx\n")


class State(unittest.TestCase):
    def test_stage_and_situation(self):
        pending = derive_info({"phase": "plans"}, _doc())
        self.assertEqual("requested", pending["stage"])
        asked = derive_info({"phase": "plans"}, _doc("requestLog:\n  - 2026-01-02 asked n1 Ana B\n"))
        self.assertEqual("waiting-information", model.view(asked, {"n1"})["situation"])
        self.assertEqual("requested", model.view(asked, set())["situation"])
        self.assertEqual("Ana B", model.view(asked)["log"][0]["by"])
        done = derive_info({"phase": "plans"},
                           _doc("requestLog:\n  - 2026-01-02 accepted - ana\n"))
        self.assertEqual("captured", done["stage"])
        self.assertIsNone(model.view(derive_info({"phase": "plans"}, "---\ntitle: T\n---\n")))

    def test_the_store_leaves_it_out_and_refuses_writes(self):
        backend = MemoryBackend()
        backend.create_spec("plans", _doc())
        self.assertEqual([], backend.list_specs("plans"))
        self.assertEqual(1, len(backend.list_specs(requests=True)))
        info, _ = backend.read_spec(1)
        with self.assertRaises(BackendRefusal) as caught:
            backend.write_spec(info, info["text"] + "more\n")
        self.assertEqual("sp-spec-requested", caught.exception.err["code"])
        with self.assertRaises(BackendRefusal):
            backend.move_spec(info, "archive")

    def test_triage_is_open_to_po_agilist_and_dev(self):
        self.assertEqual(["po", "agilist", "dev"], roles.DEFAULT_POLICY["actions"]["triage"])


class Verbs(notes_store.Store):
    def setUp(self):
        super().setUp()
        self.configure(self.a, PEOPLE)
        path = pathlib.Path(self.a, ".agents", "quenching.json")
        config = json.loads(path.read_text())
        config["specs"].update(teams=[{"id": "core", "name": "Core"}])
        path.write_text(json.dumps(config))
        # The type catalogue is the store branch's, not this file's.
        catalogue = mock.patch.object(commands, "resolve_type_key", lambda cfg, key: (key, {}))
        catalogue.start()
        self.addCleanup(catalogue.stop)

    def ok(self, *argv, **kw):
        code, got = self.run_cli(self.a, *argv, "--json", **kw)
        self.assertEqual(0, code, got)
        return got

    def refused(self, *argv, **kw):
        code, got = self.run_cli(self.a, *argv, "--json", **kw)
        self.assertNotEqual(0, code, got)
        return got

    def ask_for(self, *extra):
        return self.ok("request", TITLE, "--today", "## Tasks\n- [ ] by hand", "--need",
                       "a file, weekly", *extra, actor="bruno")["id"]

    # Every read of open work: a pending request is in none of them.
    READERS = (("list", "--full"), ("list",), ("rank",), ("next", "--front"), ("schedule", "--all"),
               ("forecast", "--dues"), ("forecast", "--by", "2030-01-01"), ("flow",), ("waiting",), ("context",), ("milestones",),
               ("projects",))

    def readers(self) -> dict:
        out = {}
        for argv in self.READERS:
            code, got = self.run_cli(self.a, *argv, "--json")
            self.assertIn(code, (0, 1), (argv, got))
            if isinstance(got, dict):
                got = {k: v for k, v in got.items() if k != "requests"}
            out[argv] = json.dumps(got)
        return out

    def test_requested_is_out_of_every_reader_and_in_them_after_the_accept(self):
        before = self.ok("list", "--full")["count"]
        ident = self.ask_for("--desired", "2030-05-01")
        for argv, text in self.readers().items():
            self.assertNotIn("Zebra", text, argv)
        front = self.ok("list", "--full")
        self.assertEqual(before, front["count"])
        row = front["requests"][0]
        self.assertEqual((ident, "requested", "bruno", "2030-05-01"),
                         (row["id"], row["situation"], row["by"], row["desired"]))
        self.assertEqual([ident], [r["id"] for r in self.ok("list")["requests"]])
        status = self.ok("status", str(ident))
        self.assertEqual("requested", status["stage"])
        self.assertEqual("requested", status["request"]["situation"])
        self.assertEqual("sp-spec-requested", self.refused("next", "--spec", str(ident))["code"])

        got = self.ok("triage", str(ident), "accept", "--type", "bug", "--team", "core",
                      "--owner", "bruno",
                      "--milestone", "m1", actor="bruno")
        self.assertEqual(("captured", "accepted"), (got["stage"], got["situation"]))
        after = self.ok("list", "--full")
        self.assertEqual([], after["requests"])
        accepted = next(r for r in after["specs"] if r["id"] == ident)
        self.assertEqual(("captured", "accepted", "core"),
                         (accepted["stage"], accepted["request"]["situation"], accepted["team"]))
        self.assertIsNone(accepted["records"]["approved"])
        readers = self.readers()
        for argv in (("list", "--full"), ("rank",), ("next", "--front")):
            self.assertIn("Zebra", readers[argv], argv)
        self.assertEqual("sp-request-decided",
                         self.refused("triage", str(ident), "abandon", "--why", "late")["code"])

    def test_no_write_but_the_triage_touches_a_request(self):
        ident = str(self.ask_for())
        before = self.ok("show", ident, "--full")["document"]
        for argv in (("record", ident, "priority", "--set", "complexity=low"),
                     ("title", ident, "other"),
                     ("claim", "acquire", ident),
                     ("link", "add", "1", ident),
                     ("milestone", ident, "m1"),
                     ("promote", ident, "--outcome", "abandoned")):
            got = self.refused(*argv)
            self.assertIn("sp-spec-requested", json.dumps(got), argv)
        self.assertEqual(before, self.ok("show", ident, "--full")["document"])

    def test_a_question_waits_for_the_requester_until_a_reply(self):
        ident = str(self.ask_for())
        note = self.ok("triage", ident, "ask", "--question", "which desk?", actor="ana")["note"]
        row = self.ok("list")["requests"][0]
        self.assertEqual(("waiting-information", "which desk?"),
                         (row["situation"], row["question"]))
        self.assertNotIn("which desk", json.dumps(self.ok("waiting")))
        self.note(self.a, f"spec:{ident}", "the front one", "question", "--reply", note,
                  actor="bruno")
        self.assertEqual("requested", self.ok("list")["requests"][0]["situation"])

    def test_abandon_needs_a_reason_and_a_reviewer_decides_nothing(self):
        ident = str(self.ask_for())
        before = self.ok("show", ident, "--full")["document"]
        self.refused("triage", ident, "abandon")
        self.refused("triage", ident, "abandon", "--why", "  ")
        self.assertEqual("sp-role-forbidden",
                         self.refused("triage", ident, "accept", "--team", "core",
                                      actor="rita")["code"])
        self.assertEqual("sp-request-missing-field",
                         self.refused("triage", ident, "accept")["code"])
        self.assertEqual(before, self.ok("show", ident, "--full")["document"])
        self.ok("triage", ident, "abandon", "--why", "covered by the report, see: menu #2")
        row = self.ok("list")["requests"][0]
        self.assertEqual(("abandoned", "covered by the report, see: menu #2"),
                         (row["situation"], row["reason"]))
        for argv, text in self.readers().items():
            self.assertNotIn("Zebra", text, argv)

    def test_a_request_carries_no_email(self):
        got = self.refused("request", "t", "--today", "mail a@example.com", "--need", "n")
        self.assertEqual("sp-request-email", got["code"])

    def test_a_store_without_requests_reads_as_before(self):
        front = self.ok("list", "--full")
        self.assertEqual([], front["requests"])
        self.assertTrue(all("request" not in r for r in front["specs"]))
        self.assertNotIn("request", self.ok("status", "1"))


if __name__ == "__main__":
    unittest.main()
