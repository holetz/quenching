"""A finding a spec took leaves the open ones and stays in the log (spec 3289): where its file is,
who reads it, and what the end of that spec does to it. Every finding and spec here is invented."""

import unittest
from unittest import mock

import _paths  # noqa: F401
import test_specs_findings as findings_test
from quenching.specs import elements
from quenching.specs.backends.git import GitBackend
from quenching.specs.schema import canonical_headings

OPEN, LOG, CLOSED = (elements.prefix(k) for k in ("finding", "finding-log", "finding-closed"))


class LogVerbs(findings_test.Verbs):
    def places(self, ident):
        """Where the store holds `ident`, off the branch itself."""
        return [p for p in GitBackend(self.path)._view()
                if p.startswith(elements.ELEMENTS_ROOT + "/_findings") and ident in p]

    def ids(self, *argv):
        return {f["id"] for f in self.ok("findings", *argv)["findings"]}

    def one(self, ident):
        return self.ok("findings", ident)["findings"][0]

    def taken(self, title="taken", severity="low", spec="2"):
        ident = self.new(title, severity)
        self.ok("finding-set", ident, "--spec", spec)
        return ident

    def by_hand(self, ident, status):
        """The state an older `cq` wrote: the file stays in the folder of the open ones."""
        backend = GitBackend(self.path)
        path = elements.element_path("finding", ident)

        def apply(snapshot):
            held = elements.parse(snapshot[path][1], ident)
            return {path: elements.render({**held, "status": {**held["status"], **status}})}, None
        backend._store(apply, "an older cq")


class Taking(LogVerbs):
    def test_a_spec_takes_it_and_no_list_of_the_open_ones_shows_it(self):
        ident, other = self.taken(), self.new("other", "low")
        self.assertEqual([f"{LOG}2.{ident}.json"], self.places(ident))
        self.assertEqual({other}, self.ids())
        self.assertEqual(1, self.ok("findings", "--count")["open"])
        for argv in ((ident,), ("--spec", "2"), ("--closed",), ("--state", "spec")):
            with self.subTest(argv=argv):
                self.assertIn(ident, self.ids(*argv))
        row = self.one(ident)
        self.assertEqual(("spec", 2), (row["status"]["state"], row["status"]["ref"]))
        self.assertEqual("taken", row["reported"]["title"])

    def test_a_file_not_moved_yet_reads_the_same(self):
        ident = self.new("old", "low")
        self.by_hand(ident, {"state": "spec", "ref": 2})
        self.assertEqual([f"{OPEN}{ident}.json"], self.places(ident))
        self.assertEqual(set(), self.ids())
        self.assertEqual(0, self.ok("findings", "--count")["open"])
        for argv in ((ident,), ("--spec", "2"), ("--closed",), ("--state", "spec")):
            with self.subTest(argv=argv):
                self.assertEqual({ident}, self.ids(*argv))
        self.ok("finding-set", ident, "--severity", "medium", "--why", "it is worse")
        self.assertEqual([f"{LOG}2.{ident}.json"], self.places(ident))

    def test_the_outcome_is_written_in_the_log_and_reopening_leaves_it(self):
        ident = self.taken()
        self.archive("2")
        self.assertEqual("resolved", self.state(ident))
        self.assertEqual([f"{LOG}2.{ident}.json"], self.places(ident))
        self.assertEqual({ident}, self.ids("--spec", "2"))
        self.ok("finding-set", ident, "--reopen", "it came back")
        self.assertEqual([f"{OPEN}{ident}.json"], self.places(ident))
        self.assertEqual({ident}, self.ids())

    def test_one_closed_with_no_spec_stays_out_of_the_log(self):
        ident = self.new("no", "low", "session")
        self.ok("finding-set", ident, "--dismiss", "not a defect", *findings_test.WORD)
        self.assertEqual([f"{CLOSED}{ident}.json"], self.places(ident))

    def test_the_spec_it_was_seen_in_names_no_one_another_spec_took(self):
        ident = self.taken(spec="2")       # seen in spec 1
        self.assertEqual(set(), self.ids("--spec", "1"))
        self.assertEqual({ident}, self.ids("--spec", "2"))


class Ending(LogVerbs):
    def promote(self, spec, outcome="done", *more):
        return self.ok("promote", spec, "--to", "archive", "--outcome", outcome, *more)

    def ready(self, spec):
        """`spec` with every section an archive asks for and no task open."""
        backend = GitBackend(self.path)
        info = backend.read_spec(int(spec))[0]
        head = info["text"].split("---\n", 2)[1]
        body = "".join(f"## {h}\n\n- none — invented\n\n" for h in canonical_headings())
        backend.write_spec(info, f"---\n{head}---\n\n# Spec {spec}\n\n{body}")

    def setUp(self):
        super().setUp()
        self.ready("2")

    def test_the_delivery_resolves_what_the_spec_took_in_the_commit_that_archives_it(self):
        ident, high = self.taken(), self.taken("grave", "high")
        other, repair = self.new("other", "low"), self.new("in repair", "low")
        self.ok("finding-set", repair, "--repair", "2")
        self.ok("push")
        pushed, real = [], GitBackend._push

        def push(this, *args, **kw):
            pushed.append(1)
            return real(this, *args, **kw)
        with mock.patch.object(GitBackend, "_push", push):
            said = self.promote("2")
        self.assertEqual({(ident, "resolved"), (high, "resolved")},
                         {(f["id"], f["state"]) for f in said["findings"]})
        self.assertEqual([1], pushed)
        for one in (ident, high):
            row = self.one(one)
            self.assertEqual({"spec": 2}, row["status"]["proof"])
            self.assertEqual([f"{LOG}2.{one}.json"], self.places(one))
        self.assertEqual({other, repair}, self.ids())
        self.assertEqual("repair", self.state(repair))

    def test_a_spec_given_up_gives_them_back(self):
        ident = self.taken()
        said = self.promote("2", "abandoned")
        self.assertEqual([{"id": ident, "state": "open"}], said["findings"])
        self.assertEqual([f"{OPEN}{ident}.json"], self.places(ident))
        self.assertEqual({ident}, self.ids())
        self.assertIn("abandoned", self.one(ident)["reported"]["reason"])

    def test_a_spec_back_from_the_archive_has_them_again(self):
        ident = self.taken()
        self.promote("2")
        self.ok("promote", "2", "--to", "plans")
        row = self.one(ident)
        self.assertEqual(("spec", 2), (row["status"]["state"], row["status"]["ref"]))
        self.promote("2")
        self.assertEqual("resolved", self.state(ident))

    def test_one_a_person_resolved_does_not_come_back(self):
        ident = self.taken()
        self.ok("finding-set", ident, "--resolve", "by hand", "--from", "spec:2")
        self.assertNotIn("findings", self.promote("2"))
        self.ok("promote", "2", "--to", "plans")
        self.assertEqual("resolved", self.state(ident))

    def test_the_outcome_that_comes_later_settles_them(self):
        ident = self.taken()
        self.archive("2", None)
        self.assertEqual("spec", self.state(ident))
        said = self.promote("2", "abandoned")
        self.assertEqual([{"id": ident, "state": "open"}], said["findings"])

    def test_one_an_older_cq_left_among_the_open_is_settled_too(self):
        ident = self.new("old", "low")
        self.by_hand(ident, {"state": "spec", "ref": 2})
        self.promote("2")
        self.assertEqual("resolved", self.state(ident))
        self.assertEqual([f"{LOG}2.{ident}.json"], self.places(ident))

    def test_one_given_to_the_spec_it_was_seen_in_is_settled_by_it(self):
        ident = self.new("own", "high", "review", "2")
        self.ok("finding-set", ident, "--spec", "2")
        self.promote("2")
        self.assertEqual("resolved", self.state(ident))

    def test_an_unreadable_one_stops_no_archive(self):
        ident, bad = self.taken(), self.taken("bad")
        backend = GitBackend(self.path)
        backend._store(lambda _: ({f"{LOG}2.{bad}.json": "no json"}, None), "a hand edit")
        self.assertEqual([ident], [f["id"] for f in self.promote("2")["findings"]])


class Paths(unittest.TestCase):
    IDENT = "20261226-00000001"

    def test_only_a_name_of_the_log_is_read_as_one(self):
        self.assertEqual(("finding-log", self.IDENT),
                         elements.finding_at(f"{LOG}12.{self.IDENT}.json"))
        self.assertEqual(("finding", self.IDENT), elements.finding_at(f"{OPEN}{self.IDENT}.json"))
        for path in (f"{LOG}{self.IDENT}.json", f"{LOG}x.{self.IDENT}.json", f"{LOG}12..json",
                     f"{elements.ELEMENTS_ROOT}/_findings-other/{self.IDENT}.json", "specs/plans/1.md"):
            with self.subTest(path=path):
                self.assertIsNone(elements.finding_at(path))

    def test_the_file_that_left_the_open_ones_is_the_finding(self):
        paths = [f"{LOG}2.{self.IDENT}.json", f"{OPEN}{self.IDENT}.json",
                 f"{CLOSED}{self.IDENT}.json"]
        self.assertEqual({self.IDENT: [paths[1], paths[2], paths[0]]}, elements.finding_files(paths))


if __name__ == "__main__":
    unittest.main()
