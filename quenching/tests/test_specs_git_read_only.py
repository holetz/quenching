"""`QUENCHING_SPECS_READ_ONLY` on the git store (spec 2830): every write verb refuses with
`sp-read-only` and no ref moves, locally or on the remote; reads answer and send nothing.

The verbs come from the parser and the MCP catalog, so a new one fails here until it is classified."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import unittest
from unittest import mock

import _paths  # noqa: F401
import test_specs_backends as canonical
from test_specs_git_backend import GitStoreFixture, _sh
from quenching.git import preflight, window
from quenching.mcp import catalog
from quenching.specs import claims, mcp as specs_mcp
from quenching.specs.backends.base import BackendRefusal, SpecBackend
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands import cli

ENV = {"QUENCHING_SPECS_READ_ONLY": "1"}

# verb path -> argv that reaches a write of the store or of its coordination refs.
WRITES = {
    ("new",): ["new", "three", "--title", "Three"],
    ("section",): ["section", "1", "Problem", "--write"],
    ("verification",): ["verification", "1", "end-of-plan"],
    ("title",): ["title", "1", "Renamed"],
    ("tags",): ["tags", "1", "x,y"],
    ("assignee",): ["assignee", "1", "someone"],
    ("start",): ["start", "1", "2026-01-02"],
    ("target",): ["target", "1", "2026-01-03"],
    ("end",): ["end", "1", "2026-01-04"],
    ("level",): ["level", "1", "epic"],
    ("team",): ["team", "1", "core"],
    ("area",): ["area", "1", "app"],
    ("owner",): ["owner", "1", "ana"],
    ("assignees",): ["assignees", "1", "ana"],
    ("milestone",): ["milestone", "1", "m1"],
    ("milestone-set",): ["milestone-set", "m2", "--name", "Two"],
    ("service",): ["service", "1", "expedite"],
    ("due",): ["due", "1", "2026-02-01"],
    ("type",): ["type", "1", "incidente"],
    ("record",): ["record", "1", "priority", "--set", "complexity=low"],
    ("depends",): ["depends", "1", "--add", "2"],
    ("discover",): ["discover", "1", "a finding"],
    ("task",): ["task", "1", "--check", "1.1"],
    ("promote",): ["promote", "1", "--to", "archive", "--outcome", "abandoned", "--force"],
    ("epic", "add"): ["epic", "add", "2", "1"],
    ("link", "add"): ["link", "add", "2", "1"],
    ("link", "remove"): ["link", "remove", "3", "1"],
    ("push",): ["push"],
    ("artifact", "write"): ["artifact", "write", "1", "--name", "new.md", "--from", "{text}"],
    ("artifact", "rm"): ["artifact", "rm", "1", "--name", "note.md"],
    ("handoff", "write"): ["handoff", "write", "--from", "{handoff}", "--spec", "1", "--push"],
    ("claim", "acquire"): ["claim", "acquire", "1"],
    ("claim", "renew"): ["claim", "renew", "2"],
    ("claim", "release"): ["claim", "release", "2"],
    ("claim", "take"): ["claim", "take", "2"],
    ("reconcile",): ["reconcile", "--write"],      # releases the lease of the archived spec 4
}
# Verbs with no argv above: they need local data to reach a write (their store write is one of the
# methods of `test_the_class_flag_...`), or never write the store.
OTHER = {
    "agent-time", "scrub", "migrate",                               # `write_spec`, `import_specs`
    "test-cost", "delegate", "release", "export", "mcp", "serve",   # never write the store
    "sync status", "sync reconcile", "sync apply", "sync serve",    # the Azure cache, local
}
READS = [
    ["list"], ["status", "1"], ["show", "1"], ["section", "1", "Problem"], ["next"],
    ["validate"], ["config"], ["parallel", "1"], ["estimate", "1"], ["schedule"],
    ["artifact", "list", "1"], ["artifact", "read", "1", "--name", "note.md"],
    ["milestones"], ["rank"], ["activity"], ["context"], ["doctor"], ["find", "--branch", "x"],
    ["people"], ["teams"], ["whoami"], ["roles"], ["areas"], ["flow"], ["forecast", "--items", "1"],
    ["handoff", "facts"], ["claim", "list"],
]


def _leaves(parser: argparse.ArgumentParser, path: tuple = ()):
    subs = next((a for a in parser._actions if isinstance(a, argparse._SubParsersAction)), None)
    if subs is None:
        yield path
        return
    for name, child in subs.choices.items():
        yield from _leaves(child, (*path, name))


class ReadOnlyStore(GitStoreFixture):
    def setUp(self):
        super().setUp()
        self.path = self.clone("a")
        os.makedirs(os.path.join(self.path, ".claude"))
        with open(os.path.join(self.path, ".claude", "quenching.json"), "w") as handle:
            json.dump({"backend": "git"}, handle)
        backend = GitBackend(self.path)
        for title in ("One", "Two", "Three", "Four"):
            doc = canonical._case_doc(title).replace("## Problem\n", "## Problem\n\nSomething.\n") \
                + "\n## Tasks\n\n- [ ] 1.1 fixture task\n\n## Outcome\n\n- abandoned\n"
            backend.create_spec("plans", doc)
        backend.write_artifact(1, "note.md", "a note\n")
        backend.write_config({"people": [{"id": "ana", "name": "Ana"}],
                              "teams": [{"id": "core", "name": "Core"}],
                              "areas": [{"id": "app", "globs": ["app/**"]}],
                              "workItemTypes": {"incidente": {"description": "d"}}})
        backend.push()
        for argv in (["milestone-set", "m1", "--name", "One"], ["level", "3", "epic"],
                     ["level", "2", "epic"], ["link", "add", "3", "1"]):
            code, said = self.run_cq(argv)
            self.assertEqual(0, code, said)
        self.run_cq(["claim", "acquire", "2"])
        self.run_cq(["claim", "acquire", "4"])
        self.run_cq(["promote", "4", "--to", "archive", "--outcome", "abandoned", "--force"])
        GitBackend(self.path).push()
        # One write left unsent: a read must neither send it nor add to it.
        info, _ = GitBackend(self.path).read_spec(1)
        GitBackend(self.path).write_spec(info, info["text"] + "\nunsent\n")
        self.files = {"{text}": "text\n", "{handoff}": "".join(
            f"## {h}\n\nx\n\n" for h in ("Last Request", "Next Actions", "Objective", "State", "Decisions",
                                        "Next step"))}
        for key, text in self.files.items():
            path = os.path.join(self.tmp, key.strip("{}") + ".md")
            with open(path, "w") as handle:
                handle.write(text)
            self.files[key] = path

    def run_cq(self, argv: list[str]) -> tuple[int, str]:
        out, err = io.StringIO(), io.StringIO()
        stdin = io.StringIO("## Problem\n\nnew text\n")
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch("sys.stdin", stdin):
            try:
                code = cli.main(["--root", self.path, *argv, "--json"])
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue() + err.getvalue()

    def refs(self) -> tuple[str, str]:
        fmt = "--format=%(refname) %(objectname)"
        local = _sh(self.path, "for-each-ref", fmt, "refs/quenching/pending",
                    "refs/remotes/origin/quenching", "refs/quenching/claims")
        return local, _sh(self.remote, "for-each-ref", fmt)

    def test_every_verb_is_classified(self):
        leaves = {" ".join(path) for path in _leaves(cli.build_parser()[0])}
        known = {" ".join(path) for path in WRITES} | OTHER | {
            " ".join(w for w in argv[:2] if w.isalpha() or "-" in w) for argv in READS
            if argv[0] in ("artifact", "handoff", "claim")} | {argv[0] for argv in READS}
        self.assertEqual(set(), leaves - known, "classify the new verb in WRITES, READS or OTHER")
        declared = {(r.path) for r in catalog.CATALOG.values()
                    if r.pillar == "specs" and r.cls != "read"}
        declared |= {specs_mcp.COVERS[name] for name in (*specs_mcp.WRITES, *specs_mcp.EXTERNAL)}
        missing = {" ".join(p) for p in declared} - {" ".join(p) for p in WRITES} - OTHER
        self.assertEqual(set(), missing)

    def test_every_write_verb_refuses_and_no_ref_moves(self):
        before = self.refs()
        with mock.patch.dict(os.environ, ENV):
            for verb, argv in WRITES.items():
                with self.subTest(verb=" ".join(verb)):
                    code, said = self.run_cq([self.files.get(a, a) for a in argv])
                    self.assertEqual(2, code, said)
                    self.assertIn('"code": "sp-read-only"', said)
                    self.assertEqual(before, self.refs())

    def test_reads_answer_and_send_nothing(self):
        before = self.refs()
        with mock.patch.dict(os.environ, ENV):
            for argv in READS:
                with self.subTest(verb=" ".join(argv)):
                    _, said = self.run_cq(argv)
                    self.assertNotIn('"code": "sp-read-only"', said)
                    self.assertEqual(before, self.refs())

    def test_preflight_skips_the_probe_it_may_not_write(self):
        before = self.refs()
        with mock.patch.dict(os.environ, ENV):
            got = preflight._claims(self.path, "origin")
        self.assertEqual("skipped", got["status"], got)
        self.assertEqual(before, self.refs())

    def test_the_class_flag_refuses_every_store_write_path(self):
        backend = GitBackend(self.path)
        info, _ = backend.read_spec(1)
        before = self.refs()
        writes = {
            "write": lambda: backend.write_spec(info, info["text"] + "\nmore\n"),
            "create": lambda: backend.create_spec("plans", canonical._case_doc("Four")),
            "import": lambda: backend.import_specs([(9, "plans", canonical._case_doc("Nine"))]),
            "config": lambda: backend.write_config({"a": 1}),
            "push": backend.push,
            "claim": lambda: claims.Store(self.path).swap("2", None, None),
            "claim-object": lambda: claims.Store(self.path).make({"spec": "2"}),
            "window": lambda: window._swap(self.path, None, None),
            "window-object": lambda: window._make(self.path, {"spec": "1"}),
        }
        with mock.patch.object(SpecBackend, "read_only", True):
            for name, write in writes.items():
                with self.subTest(path=name), self.assertRaises(BackendRefusal) as caught:
                    write()
                self.assertEqual("sp-read-only", caught.exception.err["code"])
                self.assertEqual(before, self.refs())


if __name__ == "__main__":
    unittest.main()
