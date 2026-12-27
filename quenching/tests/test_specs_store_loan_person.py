"""The verbs of a request a host answers for (`store_loan.acting`, spec 3078): they read as that person, keep nothing
across people, write nothing, and take into their answer no output of another thread."""
import ast
import contextlib
import io
import os
import pathlib
import sys
import threading
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import _ready
from test_specs_notes import Store
from test_specs_store_loan import StoreCase
from quenching.common.output import NoAbbrevParser, say
from quenching.specs import directory, roles, store_loan
from quenching.specs.backends import base
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands import cli, notes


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
        with mock.patch("sys.stdin", io.StringIO(_ready.markdown())), \
                contextlib.redirect_stdout(io.StringIO()):   # ready, so the store is what refuses
            self.assertEqual(0, cli.main(["--root", self.a, "section", "1",
                                          ",".join(_ready.headings()), "--write"]))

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
            for argv in (["note", "--subject=risk", "1", "x"], ["discover", "1", "decision: x"],
                         ["record", "1", "approved", "--set=by=human"], ["milestone-set", "m9", "--name=x"]):
                with self.subTest(argv=argv):
                    code, data = store_loan.verb(self.a, argv)
                    self.assertEqual((2, "sp-read-only"), (code, data["code"]), data)
            self.assertEqual(0, store_loan.verb(self.a, ["show", "1", "--full"])[0])
        self.assertEqual("", store_loan.writes_blocked())
        code, data = store_loan.verb(self.a, ["notes"])
        self.assertEqual(["first"], [n["text"] for n in data["notes"]])


class Trail(Kept, Store):
    """A write of the store made while a host answers for a person, in a process that runs as Ana."""

    def write(self, person, host="Portal"):
        backend = GitBackend(self.a)
        backend.host_name = host
        token = directory.ACTING.set(person)
        try:
            info = backend.read_spec(1)[0]
            backend.write_spec(info, info["text"] + f"\n<!-- {person} -->\n")
            events = backend.list_events()[0]
            return events[-1], backend.author()
        finally:
            directory.ACTING.reset(token)

    def test_the_event_and_the_history_name_the_person_of_the_request_and_the_host(self):
        event, author = self.write("bruno")
        self.assertEqual(("bruno", "host", "Portal", "bruno"),
                         (event["actor"], event["via"], event["host"], author))

    def test_a_person_the_directory_does_not_know_is_nobody_and_never_the_process(self):
        for person in ("", "nobody"):
            with self.subTest(person=person):
                event, author = self.write(person)
                self.assertEqual((None, None, None), (event["actor"], event["via"], author))

    def test_one_instance_never_keeps_one_person_for_the_next(self):
        backend = GitBackend(self.a)
        seen = []
        for person in ("bruno", "ana", "bruno"):
            token = directory.ACTING.set(person)
            try:
                seen.append(backend.author())
            finally:
                directory.ACTING.reset(token)
        self.assertEqual(["bruno", "ana", "bruno"], seen)
        self.assertEqual("ana", backend.author(), "outside a request the process answers again")

    def test_a_write_outside_a_request_names_no_host(self):
        backend = GitBackend(self.a)
        info = backend.read_spec(1)[0]
        backend.write_spec(info, info["text"] + "\n<!-- mine -->\n")
        event = backend.list_events()[0][-1]
        self.assertEqual(("ana", False), (event["actor"], "host" in event))

    def test_an_unreadable_or_empty_directory_has_no_reader_under_a_host(self):
        unread = {"people": [{"id": "ana", "name": "Ana"}], "policyUnread": {"code": "sp-role-policy-unread"}}
        with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "ana"}):
            for cfg in (unread, {**unread, "policyUnread": None, "configUnread": {"code": "x"}}, {"people": []}):
                with self.subTest(cfg=cfg), store_loan.acting("a@x", "ana"):
                    self.assertEqual((None, False), notes._reader(self.a, cfg))
            self.assertEqual(True, notes._reader(self.a, {"people": []})[1], "outside a host: the store's one reader")


class Answers(Kept, StoreCase):
    def test_no_verb_answers_one_caller_from_what_another_was_answered(self):
        with mock.patch.object(store_loan, "_signature", return_value=("same",)), \
                mock.patch.object(cli, "main", side_effect=lambda argv: say('{"ok": true}') or 0) as ran:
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

    def test_a_thread_that_takes_the_streams_of_the_process_takes_no_answer(self):
        """A host that captures its own output while a verb runs: `redirect_stdout` changes `sys` for every thread."""
        real, inside, taken, done = cli.main, threading.Event(), threading.Event(), threading.Event()
        before, mine, warned = (sys.stdin, sys.stdout, sys.stderr), io.StringIO(), io.StringIO()

        def slow(argv):
            inside.set()
            taken.wait(5)
            parser = NoAbbrevParser(prog="x")
            with contextlib.suppress(SystemExit):
                parser.error("a refusal of this person")
            return real(argv)

        def host():
            inside.wait(5)
            with contextlib.redirect_stdout(mine), contextlib.redirect_stderr(warned):
                taken.set()
                done.wait(5)
        thread = threading.Thread(target=host)
        with mock.patch.object(cli, "main", slow):
            thread.start()
            code, data = store_loan.verb(self.root, ["list"])
            done.set()
            thread.join()
        self.assertEqual((0, True), (code, data["ok"]))
        self.assertEqual(("", ""), (mine.getvalue(), warned.getvalue()))
        self.assertEqual(before, (sys.stdin, sys.stdout, sys.stderr))

    def test_a_verb_never_changes_the_streams_of_the_process(self):
        before, seen, real = (sys.stdin, sys.stdout, sys.stderr), [], cli.main
        with mock.patch.object(cli, "main", lambda argv: seen.append((sys.stdin, sys.stdout, sys.stderr)) or real(argv)), \
                mock.patch.object(sys, "stdout", mock.Mock(wraps=sys.stdout)) as out:
            store_loan.verb(self.root, ["list"])
        self.assertEqual([(before[0], out, before[2])], seen)
        out.reconfigure.assert_not_called()

    def test_the_specs_pillar_writes_only_to_the_streams_of_its_verb(self):
        """A `print` or a `sys.stdout` of the process would leave the answer of a server's verb out."""
        root = pathlib.Path(store_loan.__file__).parent
        broken = []
        for file in sorted(root.rglob("*.py")):
            if file.name in ("mcp.py", "store_loan.py"):        # the protocol's own process, and the refresh thread
                continue
            tree = ast.parse(file.read_text("utf-8"))
            shim = any(isinstance(n, ast.ImportFrom) and n.module == "quenching.common.output"
                       and any(a.name == "say" and a.asname == "print" for a in n.names) for n in tree.body)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "print" and not shim:
                    broken.append(f"{file.relative_to(root)}:{node.lineno} print")
                if isinstance(node, ast.Attribute) and node.attr in ("stdin", "stdout", "stderr", "redirect_stdout") \
                        and getattr(node.value, "id", "") in ("sys", "contextlib") and file.name != "cli.py":
                    broken.append(f"{file.relative_to(root)}:{node.lineno} {node.attr}")
        self.assertEqual([], broken)

    def test_the_hold_of_a_command_answers_what_any_stream_does_to_any_thread(self):
        from quenching.specs.commands.output import _HeldStdout
        others, seen = io.StringIO(), []
        held = _HeldStdout(others, self.root)
        held.write("mine")
        thread = threading.Thread(target=lambda: (held.write("theirs"), held.flush(), seen.append(held.isatty())))
        thread.start()
        thread.join()
        self.assertEqual(("theirs", "mine", [False]), (others.getvalue(), held.held.getvalue(), seen))
        self.assertFalse(held.isatty())


if __name__ == "__main__":
    unittest.main()
