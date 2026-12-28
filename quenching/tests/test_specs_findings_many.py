"""`finding-set` over several findings: one commit, each named with its result, through the real
`cq`. Every finding and spec here is invented. Offline, against a temporary bare remote."""

import unittest
from unittest import mock

import _paths  # noqa: F401
import test_specs_findings as verbs
import test_specs_findings_store as store_test
from test_specs_git_backend import _git_spawns
from quenching.specs.backends.git import GitBackend

UNKNOWN = "20000101-deadbeef"
TITLES = ("the guard lets a push through", "a table renders sideways", "the cache never expires")


class Several(verbs.Verbs):
    def three(self, severity="low"):
        ids = [self.new(title, severity) for title in TITLES]
        self.ok("push")
        return ids

    def many(self, ids, *move):
        return self.fresh("finding-set", ",".join(ids), *move)

    def results(self, said):
        return [(r["id"], r["result"], r.get("code")) for r in said["results"]]

    def where(self, ident):
        return self.ok("findings", ident)["findings"][0]["status"]

    def test_all_go_in_one_push_and_the_same_call_answers_already(self):
        ids = self.three()
        with _git_spawns() as spawns:
            code, said = self.many(ids, "--spec", "1")
        self.assertEqual((0, True, 3, 0, 0), (code, said["ok"], said["written"], said["already"],
                                              said["refused"]), said)
        self.assertEqual(1, spawns.count("push"), spawns)
        self.assertEqual([(i, "written", None) for i in ids], self.results(said))
        self.assertEqual(["spec"] * 3, [self.where(i)["state"] for i in ids])
        tip = self.remote_tip()
        code, again = self.many(ids, "--spec", "1")
        self.assertEqual((0, 3, tip), (code, again["already"], self.remote_tip()), again)

    def test_a_refused_one_does_not_hold_the_others(self):
        low, moved, other = self.three()
        high = self.new("a secret reaches the log", "high")
        self.ok("finding-set", moved, "--spec", "2")
        code, said = self.many([low, moved, UNKNOWN, high, other], "--dismiss", "no defect")
        self.assertEqual((1, False, "sp-finding-partial", 2, 3),
                         (code, said["ok"], said["code"], said["written"], said["refused"]), said)
        self.assertEqual([(low, "written", None), (moved, "refused", "sp-finding-moved"),
                          (UNKNOWN, "refused", "sp-unknown-finding"),
                          (high, "refused", "sp-finding-needs-person"),
                          (other, "written", None)], self.results(said))
        self.assertTrue(said["results"][1]["from"].startswith("spec"), said["results"][1])
        self.assertIsNone(said["results"][2]["from"])
        self.assertEqual(["dismissed", "spec", "open", "dismissed"],
                         [self.where(i)["state"] for i in (low, moved, high, other)])

    def test_each_id_takes_its_own_from_and_the_others_the_flag(self):
        first, second, third = self.three()
        self.ok("finding-set", first, "--repair", "fix/one")
        self.ok("finding-set", second, "--spec", "2")
        froms = {r["id"]: r["findings"][0] for i in (first, second)
                 for r in [{"id": i, **self.ok("findings", i)}]}
        code, said = self.many([first, f"{second}={froms[second]['from']}", third],
                               "--dismiss", "a duplicate", "--from", froms[first]["from"])
        self.assertEqual((1, ["written", "written", "refused"]),
                         (code, [r["result"] for r in said["results"]]), said)

    def test_all_refused_is_exit_2_and_writes_nothing(self):
        ids = self.three("high")
        tip = self.remote_tip()
        code, said = self.many(ids, "--resolve", "fixed")
        self.assertEqual((2, "sp-finding-none-written", 3, tip),
                         (code, said["code"], said["refused"], self.remote_tip()), said)
        self.assertEqual({"sp-finding-no-proof"}, {r["code"] for r in said["results"]})

    def test_a_call_that_is_refused_whole(self):
        ids = self.three()
        tip = self.remote_tip()
        for code, argv in (
                ("sp-scope-conflict", (",".join(ids), "--reopen", "again")),
                ("sp-scope-conflict", (f"{ids[0]}=open", "--severity", "high", "--why", "worse")),
                ("sp-scope-conflict", (f"{ids[0]},{ids[0]}", "--spec", "1")),
                ("sp-finding-invalid", (f"{ids[0]},", "--spec", "1")),
                ("sp-finding-invalid", (f"{ids[0]}=,{ids[1]}", "--spec", "1"))):
            with self.subTest(argv=argv):
                self.refused(code, "finding-set", *argv)
        self.assertEqual(tip, self.remote_tip())

    def test_a_lost_lease_judges_every_finding_again(self):
        ids = self.three()
        real, seen = GitBackend._push, []

        def push_after_the_other(this, *args, **kw):
            if not seen:
                seen.append(1)
                with mock.patch.object(GitBackend, "_push", real):
                    self.ok("finding-set", ids[1], "--dismiss", "no defect")
            return real(this, *args, **kw)
        with mock.patch.object(GitBackend, "_push", push_after_the_other):
            code, said = self.many(ids, "--spec", "1")
        self.assertEqual((1, ["written", "refused", "written"]),
                         (code, [r["result"] for r in said["results"]]), said)
        self.assertEqual(["spec", "dismissed", "spec"], [self.where(i)["state"] for i in ids])

    def test_a_push_with_no_answer_names_the_ids_and_the_same_call_settles_it(self):
        ids = self.three()
        with store_test.Findings.lost_answer(self):
            code, said = self.many(ids, "--spec", "1")
        self.assertEqual((2, "sp-git-push-unanswered", ids), (code, said["code"], said["ids"]),
                         said)
        self.assertIn("run the same call again", said["message"])
        code, again = self.many(ids, "--spec", "1")
        self.assertEqual((0, 3), (code, again["already"]), again)


if __name__ == "__main__":
    unittest.main()
