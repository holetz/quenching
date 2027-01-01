"""`QUENCHING_SPECS_READ_ONLY` on the git store (spec 2830): every write verb refuses with
`sp-read-only` and no ref moves, locally or on the remote; reads answer and send nothing.

The verbs come from the parser and the MCP catalog, so a new one fails here until it is classified."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import subprocess
import unittest
from unittest import mock

import _paths  # noqa: F401
import test_specs_backends as canonical
from test_specs_git_backend import GitStoreFixture, _sh
from quenching import git as git_pillar
from quenching.git import preflight, window
from quenching.mcp import catalog
from quenching.specs import claims, mcp as specs_mcp
from quenching.specs.backends.base import BackendRefusal, SpecBackend
from quenching.specs.backends import tree as tree_mod
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands import agent_time, cli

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
    ("okr-set",): ["okr-set", "o2", "--name", "Two"],
    ("okr-link",): ["okr-link", "1", "o2", "r1", "--why", "w"],
    ("project-set",): ["project-set", "p2", "--name", "Two"],
    ("service",): ["service", "1", "expedite"],
    ("due",): ["due", "1", "2026-02-01"],
    ("milestone-order",): ["milestone-order", "m1"],
    ("step-set",): ["step-set", "s1", "--name", "One", "--add", "1"],
    ("finding-new",): ["finding-new", "--title", "One", "--severity", "low", "--effect", "it breaks",
                       "--recommendation", "repair it", "--stage", "session"],
    ("finding-set",): ["finding-set", "20261226-00000001", "--reopen", "again"],
    ("finding-return",): ["finding-return", "--write", "--plan", "x", "--by", "human-in-context"],
    ("repair-set",): ["repair-set", "1", "--open", "20261226-00000001"],
    ("findings-mark",): ["findings-mark", "--held", "0"],
    ("findings-move",): ["findings-move", "1"],
    ("findings-settle",): ["findings-settle"],
    ("place",): ["place", "--batch", '[{"spec": 1, "project": "p1"}]'],
    ("effort",): ["effort", "1", "--agent", "5", "--why", "w", "--by", "human-in-context"],
    ("type",): ["type", "1", "incidente"],
    ("record",): ["record", "1", "priority", "--set", "complexity=low"],
    ("note",): ["note", "1", "--subject", "risk", "a note"],
    ("note-read",): ["note-read", "{note}"],
    ("request",): ["request", "Four", "--today", "a", "--need", "b"],
    ("triage",): ["triage", "1", "abandon", "--why", "w"],
    ("depends",): ["depends", "1", "--add", "2"],
    ("discover",): ["discover", "1", "decision: a choice"],
    ("task",): ["task", "1", "--check", "1.1"],
    ("promote",): ["promote", "1", "--to", "archive", "--outcome", "abandoned", "--force"],
    ("epic", "add"): ["epic", "add", "2", "1"],
    ("link", "add"): ["link", "add", "2", "1"],
    ("link", "remove"): ["link", "remove", "3", "1"],
    ("link", "move"): ["link", "move", "1", "--from", "3"],
    ("push",): ["push"],
    ("artifact", "write"): ["artifact", "write", "1", "--name", "new.md", "--from", "{text}"],
    ("artifact", "rm"): ["artifact", "rm", "1", "--name", "note.md"],
    ("handoff", "write"): ["handoff", "write", "--from", "{handoff}", "--spec", "1", "--push"],
    ("claim", "acquire"): ["claim", "acquire", "1"],
    ("claim", "renew"): ["claim", "renew", "2"],
    ("claim", "release"): ["claim", "release", "2"],
    ("claim", "take"): ["claim", "take", "2"],
    ("reconcile",): ["reconcile", "--write"],      # releases the lease of the archived spec 4
    ("release",): ["release", "9.9.9"],            # stamps `released.version` after the tag
    ("scrub",): ["scrub", "--apply"],              # spec 2 carries a machine path, planted below
    ("agent-time",): ["agent-time", "1", "--write"],   # one measured session, faked below
}
# Specs verbs that are no store write: each with its reason, and the argv that proves it where one
# can run here (None: it would not return, or needs a provider that is not faked).
OTHER = {
    "migrate": ("refused before acting: this store is already git", ["migrate", "--to", "git", "--write"]),
    "move-store": ("writes both stores; refused here, which declares no database",
                   ["move-store", "--to", "postgres", "--write"]),
    "database status": ("reads a database; refused here, which declares none", ["database", "status"]),
    "database prepare": ("writes a database and no git store; refused here, which declares none",
                         ["database", "prepare", "--write"]),
    "database rename-repository": ("renames a repository of a database; refused here, which declares none",
                                   ["database", "rename-repository", "a/b", "c/d", "--write"]),
    "database rebuild": ("writes the derived rows of a database; refused here, which declares none",
                         ["database", "rebuild", "--write"]),
    "test-cost": ("reads: runs the estimator, writes nothing", ["test-cost", "1", "--check", "--specs", "1"]),
    "delegate": ("writes no record: the task is a fact of the provider", ["delegate", "1"]),
    "export": ("reads: writes a local directory", ["export", "--all", "--out", "{out}"]),
    "mcp": ("server: each tool is a verb above", None),
    "serve": ("server: the portal refuses through store_loan", None),
    "verify-ran": ("filters a shell stream: opens no repository and no store", None),
}
READS = [
    ["list"], ["status", "1"], ["show", "1"], ["section", "1", "Problem"], ["next"],
    ["validate"], ["config"], ["parallel", "1"], ["estimate", "1"], ["schedule"],
    ["artifact", "list", "1"], ["artifact", "read", "1", "--name", "note.md"],
    ["milestones"], ["okrs"], ["projects"], ["steps"], ["findings"], ["findings-log"], ["findings-backlog"], ["notes"], ["rank"], ["waiting"], ["activity"], ["context"], ["doctor"], ["tracker-store"],
    ["find", "--branch", "x"],
    ["effort", "1"], ["people"], ["teams"], ["whoami"], ["roles"], ["areas"], ["flow"], ["forecast", "--items", "1"],
    ["handoff", "facts"], ["claim", "list"],
    ["card-choice"],
]


URL = "https://github.com/o/r/pull/7"
AZURE_URL = "https://dev.azure.com/o/p/_git/r/pullrequest/7"
# Git verbs that act and then stamp the store (or write its refs): refused before acting.
STAMPS = {
    "worktree add": [["worktree", "add", "--path", "{wt}", "--branch", "plan/1-x", "--base", "main",
                      "--spec", "1"]],
    "worktree acquire": [["worktree", "acquire", "--branch", "plan/1-x", "--base", "main",
                          "--spec", "1"]],
    "pr create": [["pr", "create", "--base", "main", "--head", "plan/1-x", "--title", "t",
                   "--body", "b", "--spec", "1"]],
    "pr merge": [["pr", "merge", "--url", URL, "--spec", "1"],
                 ["pr", "merge", "--url", AZURE_URL, "--spec", "1"]],
    "pr record": [["pr", "record", "--spec", "1", "--head", "plan/1-x", "--number", "7",
                   "--url", URL]],
    "commit": [["commit", "--subject", "x", "--spec", "1", "--task", "1.1"]],
    "window open": [["window", "open", "--spec", "1", "--specs", "2"]],
    "release confirm": [["release", "confirm"]],
    "release step": [["release", "step", "--step", "target/x", "--result", "previewed"]],
    "window close": [["window", "close", "--spec", "1"],
                     ["window", "close", "--abandon", "--reason", "r"]],
}
# Git verbs that stamp nothing: the reason, and the argv that shows the store's refs stay put.
READ = "reads"
CODE = "writes the checkout, code refs or the provider, never the store"
LOCAL = "writes machine-local files or git config only"
GIT_OTHER = {
    "base": (READ, ["base"]), "inventory": (READ, ["inventory"]), "state": (READ, ["state"]),
    "hotfix-checks": (READ, ["hotfix-checks"]), "stale": (READ, ["stale"]),
    "conventions": (READ, ["conventions"]), "audit": (READ, ["audit"]),
    "builds": (READ, ["builds"]),
    "history log": (READ, ["history", "log", "HEAD"]),
    "history show": (READ, ["history", "show", "HEAD"]),
    "history diff": (READ, ["history", "diff", "HEAD"]),
    "pr probe": (READ, ["pr", "probe"]), "pr view": (READ, ["pr", "view", "--number", "7"]),
    "pr checks": (READ, ["pr", "checks", "--url", URL]),
    "release status": (READ, ["release", "status"]), "release proof": (READ, ["release", "proof"]),
    "release files": (READ, ["release", "files"]),
    "release steps": (READ, ["release", "steps"]),
    "window show": (READ, ["window", "show"]),
    "window check": (READ, ["window", "check", "--base", "main", "--head", "HEAD"]),
    "worktree slots": (READ, ["worktree", "slots"]), "identity": (READ, ["identity", "--staged"]),
    "leak": (READ, ["leak", "--staged"]),
    "preflight": ("the claims probe is skipped under the lock", ["preflight", "--probe-claims"]),
    "specs": (LOCAL, ["specs", "main", "--add", "1"]), "hooks": (LOCAL, ["hooks"]),
    "workarea": (LOCAL, ["workarea", "specs", "--spec", "1"]),
    "worktree workspace": (LOCAL, ["worktree", "workspace"]),
    "worktree link": (LOCAL, ["worktree", "link"]), "worktree adopt": (LOCAL, ["worktree", "adopt"]),
    "worktree migrate": (CODE, ["worktree", "migrate"]),
    "worktree release": (CODE, ["worktree", "release", "--path", "{wt}"]),
    "worktree retire": (CODE, ["worktree", "retire", "--path", "{wt}"]),
    "commit": (CODE, ["commit", "--subject", "x"]), "refresh": (CODE, ["refresh"]),
    "prune": (CODE, ["prune", "--branch", "nope"]),
    "push": (CODE + "; the sync after it is refused", ["push", "--branch", "main"]),
    "promotion-branch": (CODE, ["promotion-branch", "--specs", "1", "--name", "p"]),
    "back-merge": (CODE, ["back-merge"]),
    "release draft": (CODE, ["release", "draft", "9.9.9"]),
    "release tag": (CODE, ["release", "tag", "9.9.9"]),
    "release push": (CODE, ["release", "push", "9.9.9"]),
    "release publish": (CODE, ["release", "publish", "9.9.9"]),
}


def _git_leaves() -> set[str]:
    """The git pillar's verbs, a positional's `choices` expanded as verbs."""
    parser = git_pillar.build_parser()
    found = set()
    for path in _leaves(parser):
        node = parser
        for name in path:
            node = next(a for a in node._actions
                        if isinstance(a, argparse._SubParsersAction)).choices[name]
        slot = next((a for a in node._actions if not a.option_strings and a.choices), None)
        found |= {" ".join((*path, c)) for c in slot.choices} if slot else {" ".join(path)}
    return found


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
        _sh(self.path, "checkout", "--quiet", "-b", "main")
        _sh(self.path, "commit", "--quiet", "--allow-empty", "-m", "seed")
        _sh(self.path, "push", "--quiet", "origin", "main")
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
        for argv in (["milestone-set", "m1", "--name", "One"], ["okr-set", "o1", "--name", "One"],
                     ["project-set", "p1", "--name", "One"],
                     ["level", "3", "epic"],
                     ["level", "2", "epic"], ["link", "add", "3", "1"]):
            code, said = self.run_cq(argv)
            self.assertEqual(0, code, said)
        self.run_cq(["claim", "acquire", "2"])
        self.run_cq(["claim", "acquire", "4"])
        self.run_cq(["promote", "4", "--to", "archive", "--outcome", "abandoned", "--force"])
        code, said = self.run_cq(["note", "1", "--subject", "risk", "seeded"])
        self.assertEqual(0, code, said)
        note = json.loads(said)["note"]["id"]
        GitBackend(self.path).push()
        with mock.patch.object(tree_mod, "guard_store_write", lambda text, *_: text):
            info, _ = GitBackend(self.path).read_spec(2)
            GitBackend(self.path).write_spec(info, info["text"] + f"\n{self.path}/README.md\n")
        GitBackend(self.path).push()
        self.calls, self.gh = [], {}
        real = subprocess.run

        def run(argv, *args, **kwargs):
            tool = os.path.splitext(os.path.basename(str(argv[0])))[0]
            if tool not in ("gh", "az"):
                return real(argv, *args, **kwargs)
            self.calls.append(argv[1:])
            code, out = self.gh.get(tuple(argv[1:3]), (1, ""))
            text = kwargs.get("text") or kwargs.get("encoding")
            return subprocess.CompletedProcess(argv, code, out if text else out.encode(),
                                               "" if text else b"")
        sessions = ({"1": [("opencode", "s", [(0, 60000)], True, [(0, 60000)])]}, {})
        for patch in (mock.patch("subprocess.run", run),
                      mock.patch.object(agent_time, "measure", return_value=sessions)):
            patch.start()
            self.addCleanup(patch.stop)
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
        self.files["{note}"] = note
        self.files["{out}"] = os.path.join(self.tmp, "export")
        self.files["{wt}"] = os.path.join(self.tmp, "wt")

    def run_git(self, argv: list[str]) -> tuple[int, str]:
        before, out, err = os.getcwd(), io.StringIO(), io.StringIO()
        os.chdir(self.path)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    code = git_pillar.main([self.files.get(a, a) for a in argv] + ["--json"])
                except SystemExit as exc:
                    code = exc.code
        finally:
            os.chdir(before)
        return code, out.getvalue() + err.getvalue()

    def code_state(self) -> tuple[str, str, str]:
        return (_sh(self.path, "for-each-ref", "refs/heads", "refs/tags"),
                _sh(self.path, "worktree", "list", "--porcelain"), _sh(self.path, "rev-parse", "HEAD"))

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

    def refs(self, store_only: bool = False) -> tuple[str, str]:
        fmt = "--format=%(refname) %(objectname)"
        local = _sh(self.path, "for-each-ref", fmt, "refs/quenching/pending",
                    "refs/remotes/origin/quenching", "refs/quenching/claims")
        only = ["refs/heads/quenching", "refs/quenching"] if store_only else []
        return local, _sh(self.remote, "for-each-ref", fmt, *only)

    def test_every_verb_is_classified(self):
        leaves = {" ".join(path) for path in _leaves(cli.build_parser()[0])}
        known = {" ".join(path) for path in WRITES} | set(OTHER) | {
            " ".join(w for w in argv[:2] if w.isalpha() or "-" in w) for argv in READS
            if argv[0] in ("artifact", "handoff", "claim")} | {argv[0] for argv in READS}
        self.assertEqual(set(), leaves - known, "classify the new verb in WRITES, READS or OTHER")
        declared = {(r.path) for r in catalog.CATALOG.values()
                    if r.pillar == "specs" and r.cls != "read"}
        declared |= {specs_mcp.COVERS[name] for name in (*specs_mcp.WRITES, *specs_mcp.EXTERNAL)}
        missing = {" ".join(p) for p in declared} - {" ".join(p) for p in WRITES} - set(OTHER)
        self.assertEqual(set(), missing)

    def test_every_git_verb_is_classified(self):
        known = set(STAMPS) | set(GIT_OTHER)
        self.assertEqual(set(), _git_leaves() - known, "classify the verb in STAMPS or GIT_OTHER")
        declared = {" ".join(r.path) for r in catalog.CATALOG.values() if r.pillar == "git"}
        self.assertEqual(set(), declared - known)
        self.assertTrue(all(reason for reason, _ in (*GIT_OTHER.values(), *OTHER.values())))

    def test_the_other_verbs_move_no_store_ref(self):
        before = self.refs(store_only=True)
        with mock.patch.dict(os.environ, ENV):
            for name, (_, argv) in OTHER.items():
                if argv:
                    with self.subTest(verb=name):
                        self.run_cq([self.files.get(a, a) for a in argv])
                        self.assertEqual(before, self.refs(store_only=True))
            for name, (_, argv) in GIT_OTHER.items():
                with self.subTest(verb=f"git {name}"):
                    _, said = self.run_git(argv)
                    self.assertNotIn("Traceback", said)
                    self.assertEqual(before, self.refs(store_only=True))

    def test_a_verb_that_stamps_refuses_before_acting(self):
        _sh(self.path, "branch", "plan/1-x")
        before = self.refs(), self.code_state()
        with mock.patch.dict(os.environ, ENV):
            for name, argvs in STAMPS.items():
                for argv in argvs:
                    with self.subTest(verb=name, argv=argv):
                        self.calls.clear()
                        code, said = self.run_git(argv)
                        self.assertEqual(2, code, said)
                        self.assertIn('"code": "sp-read-only"', said)
                        self.assertIn("lock off", said)
                        if "--spec" in argv and argv[0] != "window" and argv[1] != "record":
                            self.assertIn("without `--spec`", said)
                        self.assertEqual([], self.calls)
                        self.assertEqual(before, (self.refs(), self.code_state()))

    def test_without_spec_the_verbs_act_as_before(self):
        head = _sh(self.path, "rev-parse", "HEAD").strip()
        view = {"state": "OPEN", "headRefOid": head, "mergeStateStatus": "CLEAN",
                "baseRefName": "main", "headRefName": "plan/1-x", "isCrossRepository": False,
                "url": URL}
        calls = self.calls

        class MergedOnceMerged(dict):
            def get(self, key, default=None):
                if key == ("pr", "view") and any(tuple(c[:2]) == ("pr", "merge") for c in calls):
                    return 0, json.dumps({**view, "state": "MERGED"})
                return super().get(key, default)

        self.gh = MergedOnceMerged({
            ("pr", "create"): (0, URL + "\n"), ("pr", "merge"): (0, ""),
            ("pr", "checks"): (0, json.dumps([{"name": "g", "bucket": "pass"}])),
            ("pr", "view"): (0, json.dumps(view))})
        _sh(self.path, "push", "--quiet", "origin", "HEAD:refs/heads/plan/1-x")
        store = self.refs(store_only=True)
        with mock.patch.dict(os.environ, ENV):
            for argv in (STAMPS["worktree add"][0][:-2], STAMPS["pr create"][0][:-2],
                         STAMPS["pr merge"][0][:-2]):
                with self.subTest(argv=argv):
                    code, said = self.run_git(argv)
                    self.assertEqual(0, code, said)
        self.assertTrue(os.path.isdir(self.files["{wt}"]))
        self.assertIn(("pr", "merge"), {tuple(c[:2]) for c in self.calls})
        self.assertEqual(store, self.refs(store_only=True))

    def test_every_write_verb_refuses_and_no_ref_moves(self):
        before = self.refs()
        code_before = self.code_state()
        with mock.patch.dict(os.environ, {**ENV, "QUENCHING_ACTOR": "ana"}):   # who `note-read` marks
            for verb, argv in WRITES.items():
                with self.subTest(verb=" ".join(verb)):
                    code, said = self.run_cq([self.files.get(a, a) for a in argv])
                    self.assertEqual(2, code, said)
                    self.assertIn('"code": "sp-read-only"', said)
                    self.assertEqual(before, self.refs())
                    self.assertEqual(code_before, self.code_state())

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
