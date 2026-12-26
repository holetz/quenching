"""The verbs of a request a host answers for (`store_loan.acting`, spec 3078): they read as that person, keep nothing
across people, write nothing, and take into their answer no output of another thread."""
import contextlib
import io
import os
import sys
import threading
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from test_specs_notes import Store
from test_specs_store_loan import StoreCase
from quenching.common.output import OwnThread
from quenching.specs import directory, roles, store_loan
from quenching.specs.backends import base
from quenching.specs.commands import cli


class Kept(unittest.TestCase):
    def setUp(self):
        super().setUp()
        store_loan._ANSWERS.clear()
        self.addCleanup(store_loan._ANSWERS.clear)


class Notes(Kept, Store):
    """A real git store with a directory of two people; the process itself runs as Ana."""

    def setUp(self):
        super().setUp()
        self.note(self.a, "1", "first")

    def notes(self, caller, person):
        with store_loan.acting(caller, person):
            code, data = store_loan.verb(self.a, ["notes"])
        self.assertEqual(0, code, data)
        return data["reader"]

    def test_the_reader_is_the_person_of_the_request_never_of_the_process(self):
        self.assertEqual("bruno", self.notes("b@x", "bruno")["id"])
        self.assertEqual("ana", self.notes("a@x", "ana")["id"])
        with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "ana"}):
            self.assertIsNone(self.notes("c@x", "")["id"])
        self.assertEqual("bruno", self.notes("c@x", "bruno")["id"], "a login the host has since tied to a person")
        code, mine = store_loan.verb(self.a, ["notes"])
        self.assertEqual((0, "ana"), (code, mine["reader"]["id"]), "outside a request the process answers again")

    def test_a_write_is_refused_under_the_store_and_a_read_before_and_after_answers(self):
        with store_loan.acting("a@x", "ana"):
            self.assertTrue(store_loan.writes_blocked())
            for argv in (["note", "--subject=risk", "1", "x"], ["discover", "1", "x"],
                         ["record", "1", "approved", "--set=by=human"], ["milestone-set", "m9", "--name=x"]):
                with self.subTest(argv=argv):
                    code, data = store_loan.verb(self.a, argv)
                    self.assertEqual((2, "sp-read-only"), (code, data["code"]), data)
            self.assertEqual(0, store_loan.verb(self.a, ["show", "1", "--full"])[0])
        self.assertEqual("", store_loan.writes_blocked())
        code, data = store_loan.verb(self.a, ["notes"])
        self.assertEqual(["first"], [n["text"] for n in data["notes"]])


class Answers(Kept, StoreCase):
    def test_no_verb_answers_one_caller_from_what_another_was_answered(self):
        with mock.patch.object(store_loan, "_signature", return_value=("same",)), \
                mock.patch.object(cli, "main", side_effect=lambda argv: print('{"ok": true}') or 0) as ran:
            for caller, runs in (("a", 1), ("a", 1), ("b", 2), ("a", 2), (None, 3), ("a", 3)):
                with store_loan.acting(caller) if caller else contextlib.nullcontext():
                    store_loan.verb(self.root, ["list"])
                self.assertEqual(runs, ran.call_count, caller)

    def test_the_role_policy_judges_the_person_of_the_request(self):
        cfg = {"people": [{"id": "ana", "name": "Ana", "roles": ["po"]}, {"id": "bia", "name": "Bia", "roles": ["dev"]}],
               "rolePolicy": roles.read_role_policy({"rolePolicy": {"mode": "enforce"}})[0]}
        seen = {}
        with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "ana"}):
            for person in ("ana", "bia", ""):
                with store_loan.acting("x", person):
                    seen[person] = (directory.resolve_actor(self.root, cfg)["actor"] or {}).get("id")
        self.assertEqual({"ana": "ana", "bia": "bia", "": None}, seen)

    def test_the_person_holds_for_one_thread_and_ends_with_the_request(self):
        seen = []
        with store_loan.acting("a", "ana"):
            thread = threading.Thread(target=lambda: seen.append((directory.ACTING.get(), base.transport_read_only())))
            thread.start()
            thread.join()
        self.assertEqual([(None, False)], seen)
        with contextlib.suppress(RuntimeError), store_loan.acting("a", "ana"):
            raise RuntimeError
        self.assertEqual((None, False), (directory.ACTING.get(), base.transport_read_only()))

    def test_what_another_thread_prints_never_enters_an_answer(self):
        real, inside, printed = cli.main, threading.Event(), threading.Event()

        def slow(argv):
            inside.set()
            printed.wait(5)
            return real(argv)

        def host():
            inside.wait(5)
            print("token of another request")
            print("and its log", file=sys.stderr)
            printed.set()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), mock.patch.object(cli, "main", slow):
            thread = threading.Thread(target=host)
            thread.start()
            code, data = store_loan.verb(self.root, ["list"])
            thread.join()
        self.assertEqual((0, True), (code, data["ok"]))
        self.assertEqual(("token of another request\n", "and its log\n"), (out.getvalue(), err.getvalue()))

    def test_the_verbs_own_hold_on_stdout_passes_other_threads_on_too(self):
        from quenching.specs.commands.output import _HeldStdout
        mine, others = io.StringIO(), io.StringIO()
        held = _HeldStdout(OwnThread(mine, others), self.root)
        held.write("mine")
        thread = threading.Thread(target=lambda: (held.write("theirs"), held.flush()))
        thread.start()
        thread.join()
        self.assertEqual(("", "theirs", "mine"), (mine.getvalue(), others.getvalue(), held.held.getvalue()))


if __name__ == "__main__":
    unittest.main()
