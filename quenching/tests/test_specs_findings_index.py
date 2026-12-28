"""The local index of the findings that left the open ones (spec 3289): `finding-new` answers with it
what it answers reading every text. Every finding here is invented."""

import glob
import os
import random
import sqlite3
import unittest
from unittest import mock

import _paths  # noqa: F401
import test_specs_findings as verbs_test
from quenching.specs import elements, findings as model
from quenching.specs.backends import finding_index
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

    def test_the_rows_of_the_file_come_from_the_loaded_code(self):
        self.assertRegex(finding_index._fingerprint(), r"^[0-9a-f]{64}$")


if __name__ == "__main__":
    unittest.main()
