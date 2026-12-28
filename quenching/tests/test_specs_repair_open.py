"""`repair-set --open` through the real `cq`: which findings enter, one repair for one review, and the
one commit that takes them. Every finding and spec here is invented."""

import os
import unittest
from unittest import mock

import _paths  # noqa: F401
import test_specs_findings as findings_test
from test_specs_git_backend import _sh
from quenching.specs.backends.git import GitBackend

REPRO = ("--repro-command", "run it", "--repro-output", "it broke")
SEEN = findings_test.SEEN


class Opening(findings_test.Verbs):
    """Specs 1 to 4 open; findings are of a review of spec 1 unless a test says otherwise."""

    def setUp(self):
        super().setUp()
        for name in ("three", "four"):
            self.spec(name)
        self.ok("push")

    def seen(self, title, *more, commit=SEEN, spec="1", repro=True, root=None):
        return self.ok("finding-new", "--title", title, "--severity", "low", "--effect",
                       findings_test.effect(title), "--recommendation", f"repair {title}", "--stage",
                       "review", "--spec", spec, "--commit", commit, *(REPRO if repro else ()),
                       *more, root=root)["id"]

    def loose(self, title, *more):
        return self.new(title, "low", "session", None, *REPRO, *more)

    def open(self, spec, *findings, root=None):
        return self.ok("repair-set", spec, "--open", *findings, root=root)

    def ref(self, ident):
        status = self.ok("findings", ident)["findings"][0]["status"]
        return status["state"], status.get("ref")

    def record(self, spec):
        return GitBackend(self.path).read_spec(int(spec))[0]["frontmatter"].get("repair")

    def second(self):
        other = self.clone("b")
        os.makedirs(os.path.join(other, ".agents"))
        with open(os.path.join(self.path, ".agents", "quenching.json"), encoding="utf-8") as src, \
                open(os.path.join(other, ".agents", "quenching.json"), "w", encoding="utf-8") as dst:
            dst.write(src.read())
        return other


class Entering(Opening):
    def test_naming_one_brings_every_one_of_its_review(self):
        named, mate = self.seen("one"), self.seen("two")
        taken = self.seen("three", "--ask", "Which?", "--option", "This", "--option", "That",
                          "--recommended", "1")
        self.ok("push")
        with mock.patch.object(GitBackend, "_push", autospec=True, side_effect=GitBackend._push) as push:
            said = self.open("2", named)
        self.assertEqual(1, push.call_count)
        self.assertEqual({"review": f"1@{SEEN[:7]}", "findings": sorted((named, mate)),
                          "round": "0", "state": "open"}, said["repair"])
        self.assertEqual([("repair", 2)] * 2, [self.ref(i) for i in (named, mate)])
        self.assertEqual([taken], [one["id"] for one in said["left"]])
        self.assertTrue(said["left"][0]["from"].startswith("waiting@"), said)
        self.assertEqual(" ".join(sorted((named, mate))), self.record("2")["findings"])

    def test_one_under_a_name_enters_and_one_under_the_number_of_a_spec_does_not(self):
        free, under, taken = self.seen("one"), self.seen("two"), self.seen("three")
        self.ok("finding-set", under, "--repair", "repair/guard")
        self.ok("finding-set", taken, "--spec", "3")
        said = self.open("2", "repair/guard")
        self.assertEqual(sorted((free, under)), said["repair"]["findings"])
        self.assertEqual([(taken, "spec:3")], [(o["id"], o["from"]) for o in said["left"]])
        self.assertEqual(("spec", 3), self.ref(taken))

    def test_one_with_no_reproduction_is_left_as_it_is(self):
        good, bare = self.seen("one"), self.seen("two", repro=False)
        said = self.open("2", good)
        self.assertEqual(([good], ("open", None)), (said["repair"]["findings"], self.ref(bare)))
        self.assertIn("no reproduction", said["left"][0]["why"])

    def test_two_reviews_are_told_apart_by_the_spec_and_seven_digits(self):
        first, longer = self.seen("one"), self.seen("two", commit=SEEN[:7] + "f" * 33)
        others = [self.seen("three", commit="1234567"), self.seen("four", spec="3")]
        said = self.open("2", first)
        self.assertEqual(sorted((first, longer)), said["repair"]["findings"])
        self.assertEqual([("open", None)] * 2, [self.ref(i) for i in others])
        self.ok("finding-set", others[0], "--repair", "repair/two")
        self.ok("finding-set", others[1], "--repair", "repair/two")
        said = self.refused("sp-repair-mixed", "repair-set", "4", "--open", "repair/two")
        self.assertEqual(2, len(said["groups"]))

    def test_findings_of_no_review_enter_only_when_named(self):
        one, two, of_review = self.loose("one"), self.loose("two"), self.seen("three")
        self.refused("sp-repair-mixed", "repair-set", "2", "--open", one, of_review)
        said = self.open("2", one)
        self.assertEqual(("picked", [one]), (said["repair"]["review"], said["repair"]["findings"]))
        self.assertEqual(("open", None), self.ref(two))
        self.assertEqual(sorted((one, two)), self.open("2", two)["repair"]["findings"])

    def test_what_names_nothing(self):
        self.refused("sp-unknown-finding", "repair-set", "2", "--open", "20261226-00000009")
        self.refused("sp-repair-empty", "repair-set", "2", "--open")
        self.assertIsNone(self.record("2"))


class Again(Opening):
    def test_twice_gives_one_list_and_writes_once(self):
        one = self.seen("one")
        first, tip = self.open("2", one), None
        tip = self.remote_tip()
        for given in ((), (one,)):
            said = self.open("2", *given)
            self.assertEqual((first["repair"], True), (said["repair"], said["already"]))
        self.assertEqual(tip, self.remote_tip())

    def test_a_later_one_joins_until_the_first_review(self):
        one = self.seen("one")
        self.open("2", one)
        late = self.seen("two")
        self.assertEqual(sorted((one, late)), self.open("2")["repair"]["findings"])
        backend = GitBackend(self.path)
        info = backend.read_spec(2)[0]
        backend.write_spec(info, info["text"].replace("state: open", "state: defect"))
        backend.push()
        last = self.seen("three")
        said = self.open("2", last)
        self.assertEqual(sorted((one, late)), said["repair"]["findings"])
        self.assertIn("needs a spec", said["left"][0]["why"])
        self.assertEqual("defect", said["repair"]["state"])

    def test_one_that_left_is_off_the_list_and_the_last_one_empties_it(self):
        one, two = self.seen("one"), self.seen("two")
        self.open("2", one)
        self.ok("finding-set", one, "--from", "repair:2", "--spec", "3")
        self.assertEqual([two], self.open("2")["repair"]["findings"])
        self.ok("finding-set", two, "--from", "repair:2", "--spec", "3")
        self.refused("sp-repair-empty", "repair-set", "2", "--open")

    def test_a_second_repair_of_one_review_is_refused_and_names_the_first(self):
        self.open("2", self.seen("one"))
        late = self.seen("two")
        said = self.refused("sp-repair-second", "repair-set", "3", "--open", late)
        self.assertEqual(2, said["spec"])
        self.assertEqual((("open", None), None), (self.ref(late), self.record("3")))

    def test_a_delivered_first_one_still_counts_by_the_proof_of_its_findings(self):
        one = self.seen("one")
        self.open("2", one)
        self.archive("2")
        self.ok("finding-set", one, "--from", "repair:2", "--resolve", "it was fixed", "--proof",
                "spec:2")
        self.refused("sp-repair-second", "repair-set", "3", "--open", self.seen("two"))

    def test_an_abandoned_first_one_lets_another_open(self):
        one = self.seen("one")
        self.open("2", one)
        self.archive("2", "abandoned")
        self.ok("finding-set", one, "--from", "repair:2", "--reopen", "the repair was dropped")
        self.assertEqual([one], self.open("3", one)["repair"]["findings"])

    def test_a_finding_in_a_full_spec_does_not_block_the_rest(self):
        one, two = self.seen("one"), self.seen("two")
        self.ok("finding-set", one, "--spec", "3")
        self.assertEqual([two], self.open("2", two)["repair"]["findings"])


class TwoClones(Opening):
    def race(self, first, second):
        """The second clone lands between the first one's read and its push."""
        other = self.second()
        real, seen, codes = GitBackend._push, [], []

        def push(this, *args, **kw):
            if not seen:
                seen.append(1)
                with mock.patch.object(GitBackend, "_push", real):
                    codes.append(self.fresh("repair-set", "3", "--open", second, root=other))
            return real(this, *args, **kw)
        with mock.patch.object(GitBackend, "_push", push):
            codes.append(self.fresh("repair-set", "2", "--open", first))
        return codes

    def test_one_review_ends_with_one_repair_that_holds_every_finding(self):
        one, two = self.seen("one"), self.seen("two")
        self.ok("push")
        (won, first), (lost, said) = self.race(one, two)
        self.assertEqual((0, sorted((one, two))), (won, first["repair"]["findings"]), first)
        self.assertEqual((2, "sp-repair-second", 3), (lost, said["code"], said["spec"]), said)
        self.assertEqual([("repair", 3)] * 2, [self.ref(i) for i in (one, two)])
        self.assertIsNone(self.record("2"))

    def test_two_reviews_at_once_open_both(self):
        one, two = self.seen("one"), self.seen("two", spec="4")
        self.ok("push")
        self.assertEqual([0, 0], [code for code, _ in self.race(one, two)])
        self.assertEqual([("repair", 2), ("repair", 3)], [self.ref(i) for i in (one, two)])

    def test_with_no_network_nothing_is_saved(self):
        one = self.seen("one")
        self.ok("push")
        _sh(self.path, "remote", "set-url", "--push", "origin", os.path.join(self.tmp, "gone.git"))
        self.assertEqual(2, self.fresh("repair-set", "2", "--open", one)[0])
        self.assertEqual((("open", None), None), (self.ref(one), self.record("2")))
        self.assertIsNone(GitBackend(self.path).pending_state())


if __name__ == "__main__":
    unittest.main()
