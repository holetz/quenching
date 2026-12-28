"""What the registry of findings costs (spec 3122): the objects a read asks of `cat-file` and the git
commands it starts, each verb in a process of its own with an empty cache. A closed finding costs its
name in the listing, and `status`, `list` and `next` never ask for one."""

import json
import os
import pathlib
import subprocess
import sys
import unittest

import _paths  # noqa: F401
import test_specs_backends as canonical
from test_specs_git_backend import GitStoreFixture, _sh
from quenching.specs import elements
from quenching.specs.backends.git import GitBackend

AT = "2026-12-26T18:00:00Z"
OPEN, MANY = 3, 50
BIN = str(pathlib.Path(elements.__file__).parents[2])
# Runs one `cq specs` verb and writes, to the file named, the git commands it started and the ids it
# gave to `cat-file`: the one place both are seen, whoever starts them.
RUN = """
import json, os, subprocess, sys
started, asked = [], []
def spawned(event, args):
    if event == "subprocess.Popen" and os.path.basename(str(args[1][0])) == "git":
        rest = list(args[1][1:])
        while rest[0] in ("-C", "--git-dir"):
            rest = rest[2:]
        started.append(rest[0])
sys.addaudithook(spawned)
real = subprocess.run
def run(argv, *args, **kw):
    if "cat-file" in argv:
        asked.extend((kw.get("input") or b"").decode().split())
    return real(argv, *args, **kw)
subprocess.run = run
from quenching.specs.commands.cli import main
code = main(sys.argv[2:])
with open(sys.argv[1], "w") as handle:
    json.dump({"code": code, "started": started, "asked": asked}, handle)
"""


def finding(ident, state):
    status = {"state": state, "at": AT, "by": None, "agent": True,
              **{"dismissed": {"reason": "by design"}, "spec": {"ref": 1}}.get(state, {})}
    return {"title": f"defect {ident}", "severity": "low", "effect": f"{ident} breaks",
            "recommendation": f"repair {ident}", "status": status,
            "source": {"stage": "review", "spec": 1, "commit": "9817bd515", "key": None}}


class Cost(GitStoreFixture):
    def setUp(self):
        super().setUp()
        writer = GitBackend(self.clone("w"))
        writer.create_spec("plans", canonical._case_doc("One"))
        self.writer = writer
        self.reads = 0

    def hold(self, count, kind, state):
        """`count` findings of a kind in the store, and nothing else changed."""
        log = "1." if kind == "finding-log" else ""
        paths = {elements.element_path(kind, f"{log}20261226-{state[0]}{n:07x}"): elements.render(
            finding(f"{state}{n}", state)) for n in range(count)}
        self.writer._store(lambda view: (paths, None), "findings")
        return {self.blob(path) for path in paths}

    def blob(self, path):
        return _sh(self.remote, "rev-parse", f"quenching:{path}").strip()

    def read(self, *argv):
        """One verb in a new clone, a new process and an empty cache."""
        self.reads += 1
        path = self.clone(f"c{self.reads}")
        os.makedirs(os.path.join(path, ".agents"))
        with open(os.path.join(path, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
            json.dump({"backend": "git"}, handle)
        said = os.path.join(self.tmp, "said.json")
        env = {**os.environ, "PYTHONPATH": BIN, "QUENCHING_AGENT": "1",
               "XDG_CACHE_HOME": os.path.join(self.tmp, f"cache{self.reads}")}
        done = subprocess.run([sys.executable, "-c", RUN, said, "--root", path, *argv, "--json"],
                              env=env, capture_output=True, text=True)
        self.assertEqual(0, done.returncode, done.stderr)
        with open(said, encoding="utf-8") as handle:
            got = json.load(handle)
        self.assertEqual(0, got["code"], done.stdout)
        return got, json.loads(done.stdout)

    def test_the_open_ones_are_read_and_the_closed_ones_are_not(self):
        opened = self.hold(OPEN, "finding", "open")
        reads = (("findings",), ("findings", "--spec", "1"), ("findings", "--count"))
        few = {argv: self.read(*argv)[0] for argv in reads}
        closed = self.hold(MANY, "finding-closed", "dismissed")
        for argv in reads:
            with self.subTest(argv=argv):
                got, said = self.read(*argv)
                self.assertEqual(OPEN, said.get("count", said.get("open")))
                self.assertEqual(few[argv]["started"], got["started"])
                for one in (few[argv], got):
                    self.assertEqual(sorted(opened), sorted(set(one["asked"]) & (opened | closed)))
                self.assertEqual(sorted(few[argv]["asked"]), sorted(got["asked"]))
        got, said = self.read("findings", "--closed")
        self.assertEqual(OPEN + MANY, said["count"])
        self.assertEqual(sorted(opened | closed), sorted(set(got["asked"]) & (opened | closed)))
        self.assertEqual(few[reads[0]]["started"], got["started"], "one cat-file for both folders")

    def test_the_log_is_read_for_the_spec_that_took_them_and_for_nobody_else(self):
        opened = self.hold(OPEN, "finding", "open")
        log = self.hold(MANY, "finding-log", "spec")
        for argv in (("findings",), ("findings", "--count"), ("findings", "--spec", "2")):
            with self.subTest(argv=argv):
                if argv[-1] == "2":
                    self.writer.create_spec("plans", canonical._case_doc("Two"))
                self.assertEqual(set(), set(self.read(*argv)[0]["asked"]) & log)
        got, said = self.read("findings", "--spec", "1")
        self.assertEqual((OPEN + MANY, opened | log),
                         (said["count"], set(got["asked"]) & (opened | log)))

    def test_with_none_open_no_object_is_asked_for_them(self):
        closed = self.hold(MANY, "finding-closed", "dismissed")
        none, _ = self.read("findings")
        self.assertFalse(set(none["asked"]) & closed)
        self.hold(1, "finding", "open")
        one, _ = self.read("findings")
        self.assertEqual(none["started"].count("cat-file") + 1, one["started"].count("cat-file"))

    def test_the_other_reads_never_ask_for_a_finding(self):
        reads = (("status", "1"), ("list",), ("list", "--lean"), ("next", "--front"),
                 ("next", "--spec", "1"))
        before = {argv: self.read(*argv)[0] for argv in reads}
        self.hold(OPEN, "finding", "open")
        self.hold(MANY, "finding-closed", "dismissed")
        self.hold(MANY, "finding-log", "spec")
        for argv in reads:
            with self.subTest(argv=argv):
                got, _ = self.read(*argv)
                self.assertEqual((before[argv]["started"], sorted(before[argv]["asked"])),
                                 (got["started"], sorted(got["asked"])))


if __name__ == "__main__":
    unittest.main()
