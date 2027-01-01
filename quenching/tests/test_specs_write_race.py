"""A command that says it wrote has every word of its write in the stored document, or refuses: each command that
changes a document, with a second writer between its read and its write, over each store."""
import base64
import contextlib
import hashlib
import io
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401
import _postgres
from test_specs_git_backend import GitStoreFixture

from quenching.common.frontmatter import parse_frontmatter
from quenching.common.leak import DENYLIST_ENV
from quenching.specs import backends as backends_mod
from quenching.specs import release
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.git import GitBackend
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.backends.pg_rows import split_document
from quenching.specs.backends.pg_transport import Address
from quenching.specs.backends.postgres import PostgresBackend
from quenching.specs.commands import cli
from quenching.specs.requests import TRIAGE

TASKS = """### 1. A

- [ ] 1.1 Do it
      files: a.txt
      verify: true
- [x] 1.2 Done already
      files: a.txt
      verify: true
"""


def document(records: str = "", design: str = "d", extra: str = "") -> str:
    return (f"---\ntitle: One\ndate: 2027-01-01\n{records}---\n\n# One\n\n## Problem\n\np\n\n## Design\n\n{design}\n\n"
            f"## Impact\n\ni\n\n## Tasks\n\n{TASKS}\n## Outcome\n\nNothing yet.\n\n## Handoff\n\nh\n{extra}")


#: What the other writer does, as `(old, new)` over the document.
OTHER = ("\ni\n", "\ntheirs\n")
THEIR_DESIGN = ("\n## Design\n\nd\n", "\n## Design\n\ntheirs\n")
UNTICK = ("- [x] 1.2", "- [ ] 1.2")
#: A section added at the end, which changes the blank lines of the one before.
THEIR_END = ("\n## Tasks\n\n" + TASKS, "\n## Tasks\n\n" + TASKS + "\n## Outcome\n\no\n")
TICK = ("- [ ] 1.1", "- [x] 1.1")

#: A text with the shape of an access key.
KEY = "AKIA" + "ABCDEFGHIJKLMNOP"
KEY_HEADER = "-----BEGIN " + "PRIVATE KEY-----"

#: The frontmatter: a change of it joins with nothing, so a race refuses on every store.
HEAD = "head"

#: `(name, argv, what it states, stdin, the other writer, the document)`.
CASES = [
    ("check", ["task", "--check", "1.1"], ("Tasks",), None, OTHER, document()),
    ("check what was ticked", ["task", "--check", "1.2"], ("Tasks",), None, UNTICK, document()),
    ("uncheck", ["task", "--uncheck", "1.2", "--reason", "r"], ("Tasks",), None, OTHER, document()),
    ("uncheck what was open", ["task", "--uncheck", "1.1", "--reason", "r"], ("Tasks",), None, TICK, document()),
    ("block", ["task", "--block", "1.1", "--reason", "r"], ("Tasks",), None, OTHER, document()),
    ("descope", ["task", "--descope", "1.1", "--reason", "not needed"], ("Tasks", "Outcome"), None, THEIR_DESIGN,
     document()),
    ("replace", ["task", "--descope", "1.1", "--reason", "r", "--replaced-by", "1.2"], ("Tasks", "Outcome"), None,
     OTHER, document()),
    ("add files", ["task", "--add-files", "1.1", "--file", "b.txt", "--reason", "r"], ("Tasks",), None, OTHER,
     document()),
    ("section", ["section", "--heading", "Design", "--write"], ("Design",), "mine\n", OTHER, document()),
    ("section restated", ["section", "--heading", "Design", "--write"], ("Design",), "d\n", THEIR_DESIGN, document()),
    ("sections, one restated", ["section", "--heading", "Design,Impact", "--write"], ("Design", "Impact"),
     "## Design\n\nmine\n\n## Impact\n\ni\n", OTHER, document()),
    ("append", ["section", "--heading", "Design", "--write", "--append"], ("Design",), "more\n", OTHER, document()),
    ("handoff", ["section", "--heading", "Handoff", "--write", "--scope", "global"], ("Handoff",), "mine\n", OTHER,
     document()),
    ("fold", ["section", "--fold", "Notes"], ("Handoff",), None, OTHER, document(extra="\n## Notes\n\nn\n")),
    ("decision", ["discover", "--text", "decision: use x"], ("Design",), None, OTHER, document()),
    ("blocked", ["discover", "--text", "blocked: x"], ("Discoveries",), None, OTHER, document()),
    ("record", ["record", "priority", "--set", "complexity=low"], HEAD, None, OTHER, document()),
    ("verification", ["verification", "per-task"], HEAD, None, OTHER, document()),
    ("level", ["level", "epic"], HEAD, None, OTHER, document()),
    ("title", ["title", "Two"], HEAD, None, OTHER, document()),
    ("tags", ["tags", "a,b"], HEAD, None, OTHER, document()),
    ("due", ["due", "2027-02-01"], HEAD, None, OTHER, document()),
    ("effort", ["effort", "--outside", "5"], HEAD, None, OTHER, document()),
    ("depends", ["depends", "--add", "2"], HEAD, None, OTHER, document()),
    ("link add", ["link", "add", "2"], ("Tasks",), None, OTHER, document()),
    ("type", ["type", "--clear"], HEAD, None, OTHER, document(records="workItemType: story\n")),
    ("owner", ["owner", "--clear"], HEAD, None, OTHER, document(records="owner: someone\n")),
    ("link remove", ["link", "remove", "2"], ("Tasks",), None, OTHER,
     document().replace(TASKS, TASKS + "- [ ] E.1 One — spec: 2\n")),
    ("findings move", ["findings-move"], ("Design", "Discoveries"), None, OTHER,
     document(extra="\n## Discoveries\n\n- decision: x\n")),
    ("triage", ["triage", "abandon", "--why", "x"], HEAD, None, OTHER,
     document(records="requested: {by: a, date: 2027-01-01}\n")),
    ("promote", ["promote", "--to", "archive", "--outcome", "abandoned"], HEAD, None, OTHER, document()),
]
#: The commands that take the id as their first argument and not as `--spec`.
POSITIONAL = {"record", "verification", "level", "title", "tags", "due", "type", "owner", "triage"}


def argv_of(argv) -> list[str]:
    verb, rest = argv[0], argv[1:]
    if verb == "link":
        return [verb, rest[0], "1", *rest[1:]]
    return [verb, "1", *rest] if verb in POSITIONAL else [verb, "--spec", "1", *rest]


def sections(text: str) -> dict[str, str]:
    return {s.heading: s.text.rstrip("\n") for s in split_document(text)[1]}


class Race(GitStoreFixture):
    def setUp(self):
        super().setUp()
        self.opened: list[PostgresBackend] = []

    def root(self) -> str:
        """A clone with a remote of its own, which is where a command looks for claims."""
        top = tempfile.mkdtemp(dir=self.tmp)
        self.addCleanup(shutil.rmtree, top, True)
        self.remote = os.path.join(top, "remote.git")
        shutil.copytree(os.path.join(self.tmp, "remote.git"), self.remote)
        return self.clone(os.path.join(os.path.basename(top), "a"))

    def memory(self):
        store = MemoryBackend()
        return store, store, self.root()

    def postgres(self):
        server, repository = _postgres.server(), _postgres.repository()
        at = Address(server.host, server.database, server.user, server.port, server.password, psql=server.psql)
        stores = [PostgresBackend(at, repository) for _ in range(2)]
        self.opened += stores
        for store in stores:
            self.addCleanup(store.close)
        return stores[0], stores[1], self.root()

    def git(self):
        """Two processes of one clone."""
        root = self.root()
        return GitBackend(root, card=None), GitBackend(root, card=None), root

    def command(self, kind: str, argv: list[str], stdin: str | None, other, held: str) -> tuple[int, str, str]:
        """`(exit, what it printed, the stored document)` of `argv` over a new store, with `other` written by a
        second writer just before the command's own write."""
        a, b, root = getattr(self, kind)()
        a.create_spec("plans", held)
        a.create_spec("plans", document())
        done = []

        def between(write):
            def late(*args, **kwargs):
                if other and not done:
                    done.append(True)
                    info = {**b.read_spec(1)[0], TRIAGE: True}      # writes a pending request too
                    self.assertIn(other[0], info["text"])
                    b.write_spec(info, info["text"].replace(other[0], other[1]))
                return write(*args, **kwargs)
            return late

        out = io.StringIO()
        with mock.patch.dict(backends_mod._BACKEND_CACHE, {root: a}), \
                mock.patch.object(a, "write_specs", between(a.write_specs)), \
                mock.patch.object(a, "move_spec", between(a.move_spec)), \
                mock.patch("sys.stdin", io.StringIO(stdin or "")), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                code = cli.main(["--root", root, *argv_of(argv), "--json"])
            except BackendRefusal as refused:
                code = refused.err["exit"]
                out.write(json.dumps(refused.err))
        if other:
            self.assertEqual([True], done, f"the command wrote nothing: {out.getvalue()}")
        stored = b.read_spec(1)[0]["text"]
        for store in self.opened:           # a server takes so many connections and no more
            store.close()
        return code, out.getvalue(), stored

    def run_race(self, kind: str, name: str) -> tuple[int, str]:
        """The invariant over one case. Answers the exit and the stored document."""
        _, argv, states, stdin, other, held = next(case for case in CASES if case[0] == name)
        code, said, control = self.command(kind, argv, stdin, None, held)
        self.assertEqual(0, code, said)
        code, said, stored = self.command(kind, argv, stdin, other, held)
        theirs = held.replace(*other)
        if code:
            self.assertEqual(theirs, stored, f"refused, and yet written: {said}")
            return code, stored
        if states == HEAD:
            self.assertEqual(parse_frontmatter(control), parse_frontmatter(stored), said)
        else:
            for heading in states:
                self.assertEqual(sections(control).get(heading), sections(stored).get(heading), said)
        changed = [h for h, text in sections(theirs).items() if text != sections(held)[h]]
        for heading in changed:
            if states == HEAD or heading not in states:
                self.assertEqual(sections(theirs)[heading], sections(stored)[heading], said)
        return code, stored

    def joins(self, name: str) -> bool:
        """Whether Postgres lands both: the command states sections, and the other writer changed another."""
        _, _, states, _, other, held = next(case for case in CASES if case[0] == name)
        theirs = sections(held.replace(*other))
        return states != HEAD and not any(theirs[h] != sections(held).get(h) for h in states if h in theirs)

    def every_case(self, kind: str):
        for case in CASES:
            with self.subTest(case=case[0]):
                if kind == "git" and case[0] == "check what was ticked":
                    # Git judges a write that changes nothing on the heads it read a moment ago, and sends none.
                    _, argv, _, stdin, other, held = case
                    code, said, stored = self.command(kind, argv, stdin, other, held)
                    self.assertEqual((0, held.replace(*other)), (code, stored), said)
                    continue
                code, _ = self.run_race(kind, case[0])
                if kind == "postgres" and self.joins(case[0]):
                    self.assertEqual(0, code)
                else:
                    self.assertNotEqual(0, code)

    def test_every_command_on_postgres(self):
        _postgres.server()
        self.every_case("postgres")

    def test_every_command_on_the_memory_store(self):
        self.every_case("memory")

    def test_every_command_on_git(self):
        self.every_case("git")

    def test_a_descoped_task_is_closed_and_said(self):
        code, stored = self.run_race("postgres", "descope")
        self.assertEqual(0, code)
        self.assertIn("- [x] 1.1 Do it", stored)
        self.assertIn("- task 1.1 descoped: not needed", stored)
        self.assertIn("theirs", stored)

    def test_a_restated_tick_that_was_undone_refuses(self):
        self.assertNotEqual(0, self.run_race("postgres", "check what was ticked")[0])

    def test_a_restated_section_that_was_changed_refuses(self):
        self.assertNotEqual(0, self.run_race("postgres", "section restated")[0])

    def test_a_tick_beside_another_section_lands(self):
        self.assertEqual(0, self.run_race("postgres", "check")[0])

    def tick_beside_an_added_section(self, task: str) -> None:
        held = f"---\ntitle: One\ndate: 2027-01-01\n---\n\n# One\n\n## Problem\n\np\n\n## Tasks\n\n{TASKS}"
        code, said, stored = self.command("postgres", ["task", "--check", task], None, THEIR_END, held)
        self.assertEqual(0, code, said)
        self.assertIn(f"- [x] {task}", stored)
        self.assertIn("\n\n## Outcome\n\no\n", stored)

    def test_a_tick_beside_a_section_added_at_the_end_lands(self):
        self.tick_beside_an_added_section("1.1")

    def test_a_restated_tick_beside_a_section_added_at_the_end_lands(self):
        self.tick_beside_an_added_section("1.2")

    def refused_over_a_held_line(self, line: str, *argv: str, stdin: str = "") -> None:
        """`argv` on a spec whose task 1.1 held `line` before the gate knew it: refused, and the document stays."""
        held = document().replace("1.1 Do it", f"1.1 {line}")

        def unjudged(text, *_):
            return text

        for kind in ("postgres", "memory", "git"):
            with self.subTest(store=kind):
                a, b, root = getattr(self, kind)()
                with mock.patch("quenching.specs.backends.tree.guard_store_write", unjudged), \
                        mock.patch("quenching.specs.backends.git.guard_store_write", unjudged):
                    a.create_spec("plans", held)
                out = io.StringIO()
                with mock.patch.dict(backends_mod._BACKEND_CACHE, {root: a}), \
                        mock.patch("sys.stdin", io.StringIO(stdin)), \
                        contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                    code = cli.main(["--root", root, *argv_of(argv), "--json"])
                self.assertEqual(2, code, out.getvalue())
                self.assertIn('"sp-leak"', out.getvalue())
                self.assertEqual(held, b.read_spec(1)[0]["text"])

    def test_a_task_line_that_holds_a_key_is_not_descoped(self):
        self.refused_over_a_held_line(f"Use {KEY}", "task", "--descope", "1.1", "--reason", "not needed")

    def test_a_task_line_that_holds_a_key_is_not_ticked(self):
        self.refused_over_a_held_line(f"Use {KEY}", "task", "--check", "1.1")

    def test_a_reason_that_holds_a_key_is_refused(self):
        self.refused_over_a_held_line(f"Use {KEY}", "task", "--descope", "1.1", "--reason", f"see {KEY}")

    def test_the_body_of_a_private_key_after_a_held_header_is_refused(self):
        body = base64.b64encode(hashlib.sha384(b"a body").digest()).decode()
        self.assertEqual(64, len(body))
        self.refused_over_a_held_line(f"Use {KEY_HEADER}", "task", "--block", "1.1", "--reason", body)

    def test_a_held_term_that_grows_into_a_longer_one_is_refused(self):
        """The list finds the short term in both lines, at the same place."""
        listed = os.path.join(self.tmp, "denylist.txt")
        with open(listed, "w", encoding="utf-8") as file:
            file.write("contoso|contoso-bank\n")
        with mock.patch.dict(os.environ, {DENYLIST_ENV: listed}):
            self.refused_over_a_held_line("Ask contoso", "section", "--heading", "Tasks", "--write",
                                          stdin=TASKS.replace("1.1 Do it", "1.1 Ask contoso-bank"))

    def test_a_release_stamp_over_a_changed_document_writes_none(self):
        for kind in ("postgres", "memory", "git"):
            with self.subTest(store=kind):
                a, b, _ = getattr(self, kind)()
                held = document(records="released: {date: 2027-01-01}\n")
                a.create_spec("plans", held)
                write = a.write_specs

                def late(items):
                    info = b.read_spec(1)[0]
                    write_other = info["text"].replace(*OTHER)
                    with mock.patch.object(a, "write_specs", write):
                        b.write_spec(info, write_other)
                    return write(items)
                with mock.patch.object(a, "write_specs", late):
                    result = release.stamp_released_version(a, "1.0.0")
                self.assertEqual(([], ["1"]), (result["stamped"], [row["id"] for row in result["failed"]]))
                self.assertEqual(held.replace(*OTHER), b.read_spec(1)[0]["text"])


if __name__ == "__main__":
    unittest.main()
