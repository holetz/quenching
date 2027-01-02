"""A move that stops after any of its steps, or that somebody writes under, leaves one store in force at
most, and the next run finishes it."""
import contextlib
import os
import subprocess
import sys
import textwrap
import unittest
from unittest import mock

import _paths  # noqa: F401
from _move_repo import MoveRepo
from _pg_repo import CQ

from quenching.common import store_mark
from quenching.specs.backends import git as git_store
from quenching.specs.backends.git import open_git_to_move
from quenching.specs.backends.postgres import PostgresBackend
from quenching.specs.backends.tree import TreeBackend
from quenching.specs.commands import move_store

OTHER = {"git": "postgres", "postgres": "git"}
#: A process that dies, with no cleanup of its own, once the n-th write of a whole store is done.
DIES = textwrap.dedent("""
    import os, sys
    sys.path.insert(0, {path!r})
    from quenching.specs.backends.tree import TreeBackend
    from quenching.specs.commands import cli, move_store
    left, whole = int(sys.argv[1]), TreeBackend.put_once
    def put_once(self, *given):
        global left
        landed = whole(self, *given)
        left -= 1
        if not left:
            os._exit(9)
        return landed
    TreeBackend.put_once = put_once
    def named(*given):
        os._exit(9)
    move_store.write_text = named
    cli.main(["--root", sys.argv[2], "move-store", "--to", sys.argv[3], "--write"])
""")
#: After which write the process dies -> `(the state of the store that is left, of the other)`.
STOPS = {1: ("open", "receiving"), 2: ("moved", "receiving"), 3: ("moved", "open"), 4: ("moved", "open")}


class Stops(MoveRepo):
    def setUp(self):
        super().setUp()
        # A tip memo that never ends: a store kept from before the kill fails this on any machine, fast or slow.
        memo = mock.patch.object(git_store, "TIP_MEMO_S", float("inf"))
        memo.start()
        self.addCleanup(memo.stop)

    def test_a_run_killed_after_each_step_is_finished_by_the_next(self):
        specs = None
        for to in ("postgres", "git"):
            left = OTHER[to]
            for stop, (source, destination) in STOPS.items():
                with self.subTest(to=to, stop=stop):
                    before = self.whole(left)
                    died = subprocess.run([sys.executable, "-c", DIES.format(path=os.path.dirname(CQ)), str(stop),
                                           self.root, to], cwd=self.repo, capture_output=True, text=True)
                    self.assertEqual(9, died.returncode, died.stderr)
                    self.assertEqual({left: source, to: destination}, self.states())
                    self.assertNotEqual(to, self.named())
                    code, said = self.here("list", "--phase", "all")
                    if source == "open":
                        self.assertEqual((0, 4), (code, len(said.get("specs", ()))), said)
                    else:
                        self.assertEqual((2, "sp-store-moved", to), (code, said.get("code"), said.get("other")), said)
                        self.assertIn(f"cq specs move-store --to {to} --write", said["message"])
                    self.assertTrue(self.move(to, "--write")["config"]["applied"])
                    self.assertEqual({left: "moved", to: "open"}, self.states())
                    self.assertEqual(before.files, self.whole(to).files)
                    said = self.here("list", "--phase", "all")[1]
                    self.assertEqual(4, len(said.get("specs", ())), said)
                    specs = specs or before.files
                    self.move(left, "--write")          # back, for the next stop
            self.move(to, "--write")
        self.assertEqual(specs, self.whole("git").files)


class Meanwhile(MoveRepo):
    """Another clone at work while the specs are copied."""

    def setUp(self):
        super().setUp()
        self.written = 0

    def write_source(self, left: str) -> None:
        """One write on the source, as another clone makes it."""
        self.written += 1
        with self.opened_daily(left) as store:
            info, _ = store.read_spec(1)
            store.write_spec(info, f"{info['text']}\nmeanwhile {self.written}\n")
            if left == "git":
                store.push()

    @contextlib.contextmanager
    def opened_daily(self, kind: str):
        if kind == "postgres":
            with self.opened(kind) as store:
                yield store
            return
        other = self.top / "other"
        if not other.exists():
            self.git("clone", "-q", str(self.origin), str(other), cwd=self.top)
            for key, value in (("user.name", "Bia"), ("user.email", "bia@example.com")):
                self.git("config", key, value, cwd=other)
        store, refusal = open_git_to_move(str(other))
        self.assertEqual({}, refusal)
        store.heeds_mark = True
        yield store

    def after_each_copy(self, act, times: int):
        """Run `act` right after the destination took a copy, the first `times`."""
        whole, left = TreeBackend.put_once, [times]

        def put_once(store, held, mark, files=None):
            landed = whole(store, held, mark, files)
            if files is not None and left[0]:
                left[0] -= 1
                act()
            return landed
        return mock.patch.object(TreeBackend, "put_once", put_once)

    def test_a_write_made_during_the_copy_goes_with_it_or_stops_the_move(self):
        for to in ("postgres", "git"):
            left = OTHER[to]
            with self.subTest(to=to):
                with self.after_each_copy(lambda: self.write_source(left), 2):
                    said = self.move(to, "--write", code=2)
                self.assertEqual(("sp-move-busy", ["specs/1.md"]), (said["code"], said["paths"]))
                self.assertIn("spec 1", said["message"])
                self.assertEqual({left: "open", to: "receiving"}, self.states())
                with self.after_each_copy(lambda: self.write_source(left), 1):
                    self.move(to, "--write")
                self.assertIn(f"meanwhile {self.written}".encode(), self.whole(to).files["specs/1.md"])
                self.assertEqual({left: "moved", to: "open"}, self.states())

    def test_a_write_of_an_older_cq_on_the_branch_that_is_coming_back_is_kept(self):
        self.move("postgres", "--write")
        whole, left = TreeBackend.put_once, [2]

        def put_once(store, held, mark, files=None):
            if not left[0]:
                raise KeyboardInterrupt
            left[0] -= 1
            return whole(store, held, mark, files)
        with mock.patch.object(TreeBackend, "put_once", put_once), self.assertRaises(KeyboardInterrupt):
            self.move("git", "--write")
        self.assertEqual({"git": "receiving", "postgres": "moved"}, self.states())
        with self.opened("git") as store:
            held = store.read_whole()
            self.assertTrue(store.put_once(held, held.mark, {**held.files, "specs/9.md": b"late\n"}))
        self.move("git", "--write")
        self.assertEqual({"git": "open", "postgres": "moved"}, self.states())
        self.assertEqual(b"late\n", self.whole("git").files["specs/9.md"])

    def test_two_moves_at_once_end_in_one_store(self):
        before = self.whole("git").files
        with self.after_each_copy(lambda: self.move("postgres", "--write"), 1):
            self.assertEqual("name", self.move("postgres", "--write")["stage"])
        self.assertEqual({"git": "moved", "postgres": "open"}, self.states())
        self.assertEqual(before, self.whole("postgres").files)

    def test_a_build_claimed_during_the_copy_stops_the_cut(self):
        with self.after_each_copy(lambda: self.ok("specs", "claim", "acquire", "2"), 1):
            self.assertEqual("sp-move-claimed", self.move("postgres", "--write", code=2)["code"])
        self.assertEqual({"git": "open", "postgres": "receiving"}, self.states())

    def test_a_destination_that_gives_back_other_bytes_is_never_opened(self):
        whole = PostgresBackend.read_whole

        def read_whole(store, texts=True):
            held = whole(store, texts)
            if held.state == "receiving" and "specs/2.md" in held.files:
                held.files["specs/2.md"] += b"x"
            return held
        with mock.patch.object(PostgresBackend, "read_whole", read_whole):
            said = self.move("postgres", "--write", code=2)
        self.assertEqual(("sp-move-differs", ["specs/2.md"]), (said["code"], said["paths"]))
        self.assertEqual({"git": "open", "postgres": "receiving"}, self.states())

    def test_the_file_that_could_not_be_written_is_said_and_the_next_run_writes_it(self):
        with mock.patch.object(move_store, "write_text", side_effect=PermissionError(13, "Permission denied")):
            said = self.move("postgres", "--write", code=1)
        self.assertEqual("sp-move-config-not-set", said["code"])
        self.assertIsNone(self.named())
        self.move("postgres", "--write")
        self.assertEqual("postgres", self.named())


class OlderBranch(MoveRepo):
    def test_a_worktree_whose_code_still_names_git_is_refused_and_told(self):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "Keep the specs on git")
        older = self.top / "older"
        self.git("worktree", "add", "-q", "-b", "older", str(older))
        self.move("postgres", "--write")
        tip = self.git("rev-parse", "quenching", cwd=self.origin)
        code, said = self.cq("specs", "new", "Late", cwd=older)     # its clone saw the move
        self.assertEqual((2, "sp-store-was-postgres"), (code, said["code"]))
        store_mark.forget(self.root)
        for argv in (("list",), ("discover", "1", "decision: late"), ("new", "Late")):
            with self.subTest(argv):
                code, said = self.cq("specs", *argv, cwd=older)
                self.assertEqual(2, code, said)
                self.assertIn("moved to the `postgres` store", said["message"])
        self.assertEqual(tip, self.git("rev-parse", "quenching", cwd=self.origin))


if __name__ == "__main__":
    unittest.main()
