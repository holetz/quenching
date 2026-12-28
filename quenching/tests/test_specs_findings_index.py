"""The local index of the findings that left the open ones (spec 3289): `finding-new` answers with it
what it answers reading every text. Every finding here is invented."""

import contextlib
import glob
import hashlib
import json
import os
import pathlib
import random
import shutil
import sqlite3
import subprocess
import sys
import time
import unittest
from unittest import mock

import _paths  # noqa: F401
import test_specs_findings as verbs_test
from quenching.specs import activity, elements, findings as model
from quenching.specs.backends import finding_index, git as git_mod
from quenching.specs.backends.git import GitBackend

AT = "2026-12-26T18:00:00Z"
WORDS = [f"{a}{b}" for a in ("alpha", "bravo", "delta", "tango") for b in ("load", "save", "sync")]


def made(rnd, ident):
    """A finding whose texts, places, `about` and key often meet another's."""
    def said(most):
        return " ".join(rnd.choices(WORDS, k=rnd.randint(1, most)))
    out = {"id": ident, **model.new(
        {"title": said(3), "effect": f"breaks {said(8)}", "recommendation": "repair it", "severity": "low",
         "stage": "session", "where": [f"src/{rnd.choice('ab')}.py:{rnd.randint(1, 60)}"
                                       for _ in range(rnd.randint(0, 2))]},
        at=AT, by=None, agent=True)}
    if rnd.random() < .3:
        out["about"] = {"flow": rnd.choice(("specs/one", "specs/two")), "step": None, "defect": "other",
                        "code": rnd.choice(("sp-a", "sp-b")), "version": "1.0.0"}
    return {**out, "status": {"state": "spec", "ref": 2, "at": AT, "by": None, "agent": True}}


class Index(verbs_test.Verbs):
    def hold(self, found):
        paths = {elements.finding_home(f["id"], f, True): elements.render(f) for f in found}
        GitBackend(self.path)._store(lambda _: (paths, None), "findings")

    def file(self):
        held = glob.glob(os.path.join(self.path, ".git", "quenching-specs-findings-*.sqlite"))
        self.assertEqual(1, len(held), held)
        return held[0]

    def test_it_names_what_reading_every_text_names(self):
        rnd = random.Random(3289)
        self.hold([made(rnd, f"20261226-{n:08x}") for n in range(300)])
        backend, hits = GitBackend(self.path), 0
        every = model.sift(backend.list_findings(closed=True))["closed"]
        self.assertEqual(300, len(every))
        for n in range(60):
            item = made(rnd, f"20261227-{n:08x}")
            near = model.sift(backend.near_findings(item))
            expected = model.similar(item, every)
            hits += bool(expected)
            self.assertEqual(expected, model.similar(item, near["closed"]))
            self.assertLessEqual(len(near["closed"]), len(every))
        self.assertGreater(hits, 20)

    def test_a_repeat_of_one_in_the_log_is_named(self):
        ident = self.new("a defect", "low")
        self.ok("finding-set", ident, "--spec", "2")
        code, said = self.fresh(*self.argv("a defect", "low"))
        self.assertEqual((1, "sp-finding-similar"), (code, said["code"]))
        self.assertEqual([(ident, "spec")], [(c["id"], c["state"]) for c in said["candidates"]])

    def test_a_key_in_the_log_is_known(self):
        ident = self.new("a defect", "low", "review", "1", "--key", "k-1")
        self.ok("finding-set", ident, "--spec", "2")
        said = self.ok(*self.argv("other words", "low"), "--key", "k-1")
        self.assertEqual((True, ident), (said["known"], said["id"]))

    def test_the_second_call_reads_no_text_of_the_log(self):
        self.hold([made(random.Random(n), f"20261226-{n:08x}") for n in range(20)])
        first = self.new("unlike any", "low", "session")
        backend, asked = GitBackend(self.path), []
        real = GitBackend._texts

        def texts(this, blobs, *args, **kw):
            asked.extend(blobs)
            return real(this, blobs, *args, **kw)
        log = {blob for path, blob in backend._view().blobs.items()
               if path.startswith(elements.prefix("finding-log"))}
        with mock.patch.object(GitBackend, "_texts", texts):
            self.new("unlike it too", "low", "session")
        self.assertEqual(set(), log & set(asked), first)

    def test_a_change_in_the_log_is_seen(self):
        ident = self.new("a defect", "low")
        self.ok("finding-set", ident, "--spec", "2")
        self.new("fills it", "low", "session")
        self.ok("finding-set", ident, "--reopen", "again", "--from", "spec:2")
        self.new("empties it", "low", "session")
        with sqlite3.connect(self.file()) as db:
            blobs = db.execute("SELECT count(*) FROM held").fetchone()
        db.close()
        self.assertLessEqual(blobs[0], 1)
        self.assertEqual(1, self.fresh(*self.argv("a defect", "low"))[0])

    def test_a_damaged_file_costs_time_and_no_answer(self):
        ident = self.new("a defect", "low")
        self.ok("finding-set", ident, "--spec", "2")
        self.new("fills it", "low", "session")
        with open(self.file(), "wb") as handle:
            handle.write(b"no database at all, " * 500)
        code, said = self.fresh(*self.argv("a defect", "low"))
        self.assertEqual((1, ident), (code, said["candidates"][0]["id"]))

    def test_a_file_of_another_version_is_built_again(self):
        ident = self.new("a defect", "low")
        self.ok("finding-set", ident, "--spec", "2")
        self.new("fills it", "low", "session")
        with sqlite3.connect(self.file()) as db:
            db.execute("DELETE FROM word")
            db.execute("UPDATE held SET title = 'x'")
            db.execute("UPDATE print SET value = 'older'")
        db.close()
        self.assertEqual(1, self.fresh(*self.argv("a defect", "low"))[0])

    def test_one_nobody_can_read_is_named_every_time(self):
        GitBackend(self.path)._store(lambda _: ({
            f"{elements.prefix('finding-log')}2.20261226-00000001.json": "no json"}, None), "by hand")
        for title in ("first", "second"):
            said = self.ok(*self.argv(title, "low", "session"))
            self.assertEqual(["20261226-00000001"], said["unreadable"])

    def test_the_version_covers_the_code_that_fills_the_rows(self):
        read = []
        real = open

        def opened(path, *args, **kw):
            read.append(os.path.basename(path))
            return real(path, *args, **kw)
        with mock.patch.object(finding_index, "open", opened, create=True):
            finding_index._fingerprint()
        self.assertEqual({"finding_index.py", "findings.py", "elements.py"}, set(read))

    def filled(self):
        """The index over one finding in the log that `repeat` asks about."""
        ident = self.new("a defect", "low", "review", "1", "--where", "src/a.py:7")
        self.ok("finding-set", ident, "--spec", "2")
        self.new("fills it", "low", "session")
        return ident

    def repeated(self, ident):
        """The answer names `ident`, and the file holds what it should again."""
        code, said = self.fresh(*self.argv("a defect", "low", "review", "1", "--where", "src/a.py:9"))
        self.assertEqual((1, [ident], [["path", "title"]]),
                         (code, [c["id"] for c in said["candidates"]],
                          [c["matched"] for c in said["candidates"]]))

    def counts(self):
        with contextlib.closing(sqlite3.connect(self.file())) as db:
            return tuple(db.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                         for t in ("held", "word", "place"))

    def test_an_index_that_misses_rows_is_filled_again(self):
        ident = self.filled()
        whole = self.counts()
        for table in ("held", "word", "place", "print"):
            with self.subTest(table=table):
                with contextlib.closing(sqlite3.connect(self.file())) as db, db:
                    db.execute(f"DELETE FROM {table}")
                self.repeated(ident)
                self.assertEqual(whole, self.counts())

    def test_a_damaged_index_is_built_again(self):
        ident = self.filled()
        whole = self.counts()
        with open(self.file(), "rb") as handle:
            size = len(handle.read())

        def cut(to):
            os.truncate(self.file(), to)

        def garbage():
            with open(self.file(), "wb") as handle:
                handle.write(b"no database at all, " * 500)

        def pages():
            with open(self.file(), "r+b") as handle:
                handle.seek(4096)
                handle.write(b"\xff" * (size - 4096))

        def drop(table):
            with contextlib.closing(sqlite3.connect(self.file())) as db, db:
                db.execute(f"DROP TABLE {table}")
        for name, harm in (("half", lambda: cut(size // 2)), ("odd", lambda: cut(size // 2 + 77)),
                           ("empty", lambda: cut(0)), ("header", lambda: cut(50)), ("garbage", garbage),
                           ("pages", pages), *((t, lambda t=t: drop(t))
                                               for t in ("held", "word", "place", "print"))):
            with self.subTest(harm=name):
                harm()
                self.repeated(ident)
                self.assertEqual(whole, self.counts())

    def test_no_damage_of_the_file_changes_an_answer(self):
        """600 files with bytes changed at random, or cut: `finding-new` and each read answer what they
        answer with no index. A changed byte may break the file, or only one word of one row."""
        rnd = random.Random(1754)
        self.hold([made(rnd, f"20261226-{n:08x}") for n in range(60)])
        asks = [("finding-new", "--title", f["title"], "--severity", "low", "--stage", "session", "--effect",
                 f["effect"], "--recommendation", "repair it", *(("--where", "src/a.py:30") if n % 2 else ()))
                for n, f in enumerate(made(rnd, "20261227-00000001") for _ in range(12))]
        reads = [("findings",), ("findings", "--count"), ("findings", "--closed"), ("findings", "--spec", "2"),
                 ("show", "2")]
        # One fetch and one clock for all: neither is what is damaged here.
        self.enterContext(mock.patch.object(git_mod, "FETCH_TTL_S", 3600))
        self.enterContext(mock.patch.object(activity, "now_utc", return_value=activity.now_utc()))
        with mock.patch.object(finding_index, "search", side_effect=OSError("no index")) as unused:
            expected = {argv: self.fresh(*argv) for argv in asks + reads}
        self.assertEqual(len(asks), unused.call_count)
        self.assertEqual({(1, "sp-finding-similar")}, {(expected[a][0], expected[a][1]["code"]) for a in asks})
        self.assertEqual(expected[asks[0]], self.fresh(*asks[0]))
        path = pathlib.Path(self.file())
        whole = path.read_bytes()
        for n in range(600):
            harmed = bytearray(whole)
            for _ in range(rnd.choice((1, 1, 2, 8, 64, 512))):
                harmed[rnd.randrange(len(harmed))] = rnd.randrange(256)
            path.write_bytes(harmed[:rnd.randrange(len(harmed))] if n % 10 == 0 else harmed)
            for argv in (asks[n % len(asks)], reads[n % len(reads)]):
                with self.subTest(file=n, argv=argv):
                    self.assertEqual(expected[argv], self.fresh(*argv))

    def test_whatever_fails_in_the_index_every_text_is_read(self):
        ident = self.filled()
        for failure in (UnicodeDecodeError("utf-8", b"\xff", 0, 1, "bad"), TypeError("a"), ValueError("b"),
                        MemoryError(), OverflowError("c"), sqlite3.DatabaseError("d"), OSError("e")):
            with self.subTest(failure=type(failure).__name__), \
                    mock.patch.object(finding_index, "_near", side_effect=failure) as asked:
                self.repeated(ident)
                self.assertTrue(asked.called)

    def test_a_file_nobody_can_use_reads_every_text(self):
        ident = self.filled()
        with contextlib.closing(sqlite3.connect(self.file(), isolation_level=None)) as db:
            db.execute("BEGIN EXCLUSIVE")
            self.repeated(ident)
        os.unlink(self.file())
        os.mkdir(os.path.join(self.path, ".git", self.name()))
        self.repeated(ident)

    def name(self):
        digest = hashlib.sha256(b"origin\0quenching").hexdigest()[:32]
        return f"quenching-specs-findings-{digest}.sqlite"

    def test_what_another_clone_moved_or_changed_is_followed(self):
        """The index was filled before; the store then advanced by a fetch."""
        ident = self.filled()
        other = self.clone("other")
        os.makedirs(os.path.join(other, ".agents"))
        shutil.copy(os.path.join(self.path, ".agents", "quenching.json"), os.path.join(other, ".agents"))
        for argv in (("--from", "spec:2", "--dismiss", "no defect"), ("--reopen", "it is one"),
                     ("--spec", "1"), ("--from", "spec:1", "--severity", "medium", "--why", "worse")):
            with self.subTest(argv=argv):
                self.ok("finding-set", ident, *argv, root=other)
                self.repeated(ident)

        def renamed(held, _):
            return {**held, "title": "all other words", "effect": "nothing alike", "where": []}, True
        backend = GitBackend(other)
        backend.update_findings([ident], lambda _, held, *view: renamed(held, view))
        self.assertFalse(self.ok(*self.argv("a defect", "low", "review", "1"))["known"])

    def test_two_processes_with_two_views_share_the_file(self):
        """The first stops when it is about to ask the index; the second, whose view no longer has the
        finding in the log, then makes the index follow its own view."""
        ident, stays = self.new("a defect", "low"), self.new("it stays in the log", "low")
        self.ok("finding-set", f"{ident},{stays}", "--spec", "2")
        self.new("fills it", "low", "session")
        asks, goes = (os.path.join(self.tmp, name) for name in ("asks", "goes"))
        env = {**os.environ, "PYTHONPATH": BIN, "QUENCHING_AGENT": "1"}

        def start(title, *files):
            return subprocess.Popen(
                [sys.executable, "-c", PAUSED, title, *(files or ("", "")), "--root", self.path,
                 *self.argv(title, "low"), "--json"], env=env, stdout=subprocess.PIPE, text=True)
        first = start("a defect", asks, goes)
        self.addCleanup(first.stdout.close)
        self.addCleanup(first.kill)
        for _ in range(600):
            if os.path.exists(asks):
                break
            time.sleep(.05)
        self.assertTrue(os.path.exists(asks), "the first never asked the index")
        other = self.clone("other")
        os.makedirs(os.path.join(other, ".agents"))
        shutil.copy(os.path.join(self.path, ".agents", "quenching.json"), os.path.join(other, ".agents"))
        self.ok("finding-set", ident, "--from", "spec:2", "--reopen", "again", root=other)
        second = start("another thing")
        said, _ = second.communicate(timeout=60)
        self.assertEqual(0, second.returncode, said)
        with open(goes, "w", encoding="utf-8"):
            pass
        said, _ = first.communicate(timeout=60)
        self.assertEqual((1, [ident]), (first.returncode,
                                        [c["id"] for c in json.loads(said).get("candidates", ())]), said)


BIN = str(pathlib.Path(elements.__file__).parents[2])
# One `cq specs` verb that fetches, and that waits for a file before it asks the index about `title`.
PAUSED = """
import os, sys, time
from quenching.specs import findings
from quenching.specs.backends import git
git.FETCH_TTL_S = -1
title, asks, goes, *argv = sys.argv[1:]
real = findings.marks
def marks(finding):
    if asks and "id" not in finding and finding["title"] == title:
        open(asks, "w").close()
        for _ in range(1200):
            if os.path.exists(goes):
                break
            time.sleep(.05)
    return real(finding)
findings.marks = marks
from quenching.specs.commands.cli import main
sys.exit(main(argv))
"""


if __name__ == "__main__":
    unittest.main()
