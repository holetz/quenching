"""One merge that names several specs (spec 3330): each of them waits for what that merge brought.

The message is the one Azure DevOps wrote on a public repository, `EU-ECDC/episomer` b98de13b3f, with
only the ids changed: the line comes twice."""
from __future__ import annotations

import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common.workref import named_specs
from quenching.git import carried
from quenching.git.inventory import _human, build_inventory, identify, named_in
from test_git_inventory import FLOW, SELECTIVE, Flow, git, ids
from test_git_release_status import ReleaseOfTwo
from test_git_window import WindowRepo
from test_specs_released_stamp import StampRepo

SUBJECT = "Merged PR 24537: Merged PR 24536: Move pipeline files to dev branch"


def azure(*ids: str) -> str:
    line = "Related work items: " + ", ".join(f"#{i}" for i in ids)
    return f"Merged PR 24536: Move pipeline files to dev branch\n\n\n\n{line}\n\n{line}"


class WhatAMergeNames(unittest.TestCase):
    def test_every_id_of_the_line_once_and_the_branch_first(self):
        body = azure("104", "105", "105", "106")
        self.assertEqual(named_specs(SUBJECT, body), ["104", "105", "106"])
        self.assertEqual(named_specs("Merge pull request #1 from o/plan/106-x", body),
                         ["106", "104", "105"])
        self.assertEqual(named_specs(SUBJECT, ""), [])

    def test_the_owner_is_the_one_of_today(self):
        for body, owner in ((azure("104", "105"), "104"), ("Related work items:\n#104", "104"),
                            ("see Related work items: #104", "104"), ("Related work items:\n\nsee #9", None)):
            with self.subTest(body=body):
                self.assertEqual(identify(SUBJECT, body, []), (owner, owner and "workItem"))

    def test_only_the_list_right_after_the_colon(self):
        for line, named in (("none (follow-up of #9)", []), ("see #9", []),
                            ("#104, #105 (follow-up of #9)", ["104", "105"]),
                            ("#104 #105", ["104", "105"]), ("#104\n#9 is a follow-up", ["104"]),
                            ("AB#104", ["104"]), ("AB#104, AB#105", ["104", "105"]),
                            ("#104 and #105", ["104", "105"]), ("#104, and AB#105", ["104", "105"]),
                            ("#104; #105", ["104", "105"]), ("#104 and see #9", ["104"]),
                            ("#104 & #9", ["104"])):
            with self.subTest(line=line):
                self.assertEqual(named_specs(SUBJECT, f"Related work items: {line}"), named)

    def test_a_proof_needs_the_line(self):
        self.assertTrue(carried.names(SUBJECT, azure("104", "105"), "105"))
        self.assertFalse(carried.names(SUBJECT, "see Related work items: #104, #105", "105"))


class Joint(unittest.TestCase):
    def setUp(self):
        self.flow = Flow(self)

    def joint(self, *names: str, branch: str = "users/someone/work", path: str = "joint.txt",
              subject: str = SUBJECT) -> dict:
        return self.flow.spec(branch, {path: "x\n"}, subject=subject, body=azure(*names), task="tweak")


class Rows(Joint):
    def test_the_owner_keeps_the_row_and_says_who_else_waits(self):
        made = self.joint("104", "105", "105", "106")
        out = self.flow.inventory()
        self.assertEqual(ids(out), ["104"])
        self.assertEqual(out["specs"][0]["alsoNames"],
                         [{"id": "105", "merges": [made["merge"]]}, {"id": "106", "merges": [made["merge"]]}])
        self.assertEqual(named_in(out["specs"][0]), ["104", "105", "106"])
        self.assertIn("also named by its merges: #105, #106", _human(out))
        self.flow.copy(made["commit"])
        self.assertEqual(ids(self.flow.inventory()), [])

    def test_only_a_merge_with_something_pending_is_named(self):
        first = self.joint("104", "105")
        self.joint("104", "106", branch="users/someone/more", path="more.txt")
        self.flow.copy(first["commit"])
        self.assertEqual(named_in(self.flow.inventory()["specs"][0]), ["104", "106"])

    def test_the_branch_owns_the_merge_and_the_line_names_the_others(self):
        self.joint("105", "107", branch="plan/107-x", subject="Merge pull request #1 from o/plan/107-x")
        self.assertEqual(named_in(self.flow.inventory()["specs"][0]), ["107", "105"])

    def test_a_doubt_and_a_revert_keep_the_other_waiting(self):
        made = self.joint("104", "105")
        self.flow.hotfix({"h.txt": "h\n"})   # else the copy is the commit itself, same parent and date
        self.flow.copy(made["commit"], trailer=False)
        self.assertEqual([named_in(r) for r in self.flow.inventory()["doubtful"]], [["104", "105"]])
        self.flow.copy(self.joint("108", "109", branch="b2", path="b2.txt")["commit"])
        git(self.flow.repo, "checkout", "-q", "main")
        git(self.flow.repo, "revert", "--no-edit", "HEAD")
        self.flow.push()
        self.assertEqual([named_in(r) for r in self.flow.inventory()["reverted"]], [["108", "109"]])

    def undone(self, promotion: dict) -> dict:
        """The joint merge promoted whole, then its commit reverted on the primary."""
        made = self.joint("104", "105")
        git(self.flow.repo, "checkout", "-q", "main")
        git(self.flow.repo, "merge", "-q", "--no-ff", "-m", "Promote", "develop")
        git(self.flow.repo, "revert", "--no-edit", made["commit"])
        self.flow.push()
        return build_inventory(self.flow.repo, promotion, FLOW)

    def test_an_undone_promote_names_the_other_too(self):
        self.assertEqual([named_in(r) for r in self.undone(SELECTIVE)["undone"]], [["104", "105"]])

    def test_merge_mode_answers_as_before(self):
        self.assertEqual([named_in(r) for r in self.undone({})["undone"]], [["104"]])
        self.joint("108", "109", branch="b2", path="b2.txt")
        self.assertNotIn("alsoNames", build_inventory(self.flow.repo, {}, FLOW)["specs"][0])


class Verbs(StampRepo):
    """The stamp and the promotion through the real `cq`, over real specs of a store."""

    def setUp(self):
        super().setUp()
        self.owner, self.other = self.new("owner"), self.new("other")

    def merged_together(self, *more: str) -> dict:
        return self.flow.spec("users/someone/work", {"joint.txt": "x\n"}, subject=SUBJECT, task="tweak",
                              body=azure(self.owner, self.other, *more))

    def refused(self, spec: str) -> str:
        code, said = self.stamp(spec)
        self.assertEqual((code, said["code"]), (2, "sp-released-not-on-primary"), said)
        self.assertIsNone(self.released(spec))
        return said["remedy"]

    def test_the_second_id_waits_and_the_remedy_followed_delivers_it(self):
        self.flow.copy(self.flow.spec(f"plan/{self.other}-own", {"own.txt": "o\n"})["commit"])
        self.merged_together()
        self.assertTrue(self.refused(self.other).endswith(f"promote spec {self.owner}"))
        said = self.promote(self.owner)
        self.assertEqual([(p["spec"], p["id"]) for p in said["joint"]], [(self.owner, self.other)])
        self.refused(self.other)   # built, not merged
        self.land()
        for spec in (self.owner, self.other):
            self.assertEqual(self.stamp(spec)[0], 0)

    def test_promoting_only_the_other_says_whose_merge_is_left(self):
        self.flow.spec(f"plan/{self.other}-own", {"own.txt": "o\n"})
        self.merged_together()
        said = self.promote(self.other)
        self.assertEqual([a["spec"] for a in said["applied"]], [self.other])
        self.assertIn(f"promote spec {self.owner}", said["joint"][0]["message"])
        self.land()
        self.refused(self.other)

    def test_both_sides_chosen_have_nothing_to_say(self):
        self.flow.spec(f"plan/{self.other}-own", {"own.txt": "o\n"})
        self.merged_together()
        self.assertEqual(self.promote(self.owner, self.other)["joint"], [])

    def test_an_id_with_no_merge_of_its_own_is_never_promoted(self):
        self.merged_together("999999")
        for sid in (self.other, "999999"):
            said = self.promote(self.owner, sid, code=2)
            self.assertEqual((said["code"], said["listed"]), ("git-promotion-unknown-spec", [self.owner]))
            self.assertIn(f"leave {sid} out of this call", said["remedy"])
            self.assertNotIn("already on the primary", said["remedy"])
        self.promote(self.owner)

    def test_the_branch_of_another_spec_holds_it_too(self):
        self.flow.spec(f"plan/{self.owner}-x", {"joint.txt": "x\n"}, body=azure(self.other))
        self.assertIn(f"promote spec {self.owner}", self.refused(self.other))

    def test_an_undone_promote_refuses_the_other(self):
        made = self.merged_together()
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "merge", "-q", "--no-ff", "-m", "Promote", "develop")
        git(self.repo, "revert", "--no-edit", made["commit"])
        self.flow.push()
        self.assertIn("git revert", self.refused(self.other))

    def test_a_rebased_stack_holds_no_spec_already_on_the_primary(self):
        """The branch of `other` is cut from the first version of the two commits of `owner`, which is
        rebased and merged before it: the integration branch keeps both versions."""
        mine, theirs = f"plan/{self.owner}-a", f"plan/{self.other}-b"
        git(self.repo, "checkout", "-q", "-b", mine, "develop")
        for at, text in enumerate(("one\n", "one, better\n"), 1):
            self.flow.write("lib.txt", text)
            self.flow.commit(f"{mine}: 1.{at} work")
        git(self.repo, "checkout", "-q", "-b", theirs)
        self.flow.write("b.txt", "b\n")
        self.flow.commit(f"{theirs}: 1.1 work")
        self.flow.direct({"c.txt": "c\n"}, "chore: move develop")
        git(self.repo, "rebase", "-q", "develop", mine)
        for branch in (mine, theirs):
            git(self.repo, "checkout", "-q", "develop")
            git(self.repo, "merge", "-q", "--no-ff", "-m", f"Merge pull request #1 from o/{branch}", branch)
        self.flow.push()
        self.refused(self.owner)
        self.promote(self.owner)
        self.land()
        self.assertEqual(self.stamp(self.owner)[0], 0)
        self.refused(self.other)


class Window(WindowRepo):
    def test_open_names_the_other_side(self):
        self.declare(SELECTIVE)
        self.flow.spec("users/someone/work", {"joint.txt": "x\n"}, subject=SUBJECT, body=azure("14", "11", "15"),
                       task="tweak")
        code, said = self.open(specs="15")
        self.assertEqual((code, said["code"]), (2, "git-window-not-in-inventory"))
        self.assertIn("promote spec 14", said["remedy"])
        code, said = self.open(specs="11")
        self.assertEqual((code, [(p["spec"], p["id"]) for p in said["joint"]]), (0, [("14", "11")]))
        self.assertIn("promote spec 14", said["note"])


class Status(ReleaseOfTwo):
    def test_a_member_with_a_part_elsewhere_is_still_waiting(self):
        made = self.flow.spec("users/someone/work", {"joint.txt": "x\n"}, subject=SUBJECT,
                              body=azure("14", "11"), task="tweak")
        self.promote_both()
        for spec in (11, 12):
            self.member(spec, released="{date: 2026-12-22}")
        payload = self.status("90")
        seen = self.signal(payload, "promote")
        self.assertEqual((seen["waiting"], [p["spec"] for p in seen["joint"]]), (["11"], ["14"]))
        self.assertFalse(next(s for s in payload["stages"] if s["name"] == "promote")["done"])
        self.flow.copy(made["commit"])
        seen = self.signal(self.status("90"), "promote")
        self.assertEqual((seen["waiting"], "joint" in seen), ([], False))

    def test_an_undone_part_names_the_member_once(self):
        shas = [self.flow.spec(branch, {f"{at}.txt": "x\n"}, subject=SUBJECT, body=azure(*names), task="tweak")
                ["commit"] for at, (branch, names) in enumerate((("w1", ("14", "11")), ("w2", ("15", "11"))))]
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "merge", "-q", "--no-ff", "-m", "Promote", "develop")
        git(self.repo, "revert", "--no-edit", *shas)
        self.flow.push()
        self.assertEqual(self.signal(self.status("90"), "promote")["undone"], ["11"])


if __name__ == "__main__":
    unittest.main()
