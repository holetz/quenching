"""One merge that names several specs (spec 3330): each of them waits for what that merge brought.

The message is the one Azure DevOps wrote on a public repository, `EU-ECDC/episomer` b98de13b3f, with
only the ids changed: the line comes twice."""
from __future__ import annotations

import shlex
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common.workref import commit_specs, named_specs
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

    def test_only_the_list_right_after_the_colon_names(self):
        for line, named in (("none (follow-up of #9)", []), ("see #9", []), ("Bug #104", []),
                            ("#104, #105 (follow-up of #9)", ["104", "105"]), ("#104; #105 #106", ["104", "105", "106"]),
                            ("#104\n\n#9 is the follow-up", ["104"]), ("none\nRelated work items: #104", ["104"])):
            with self.subTest(line=line):
                self.assertEqual(named_specs(SUBJECT, f"Related work items: {line}"), named)
        commits = [{"subject": "plan/104-x: 1.1 work"}]
        self.assertEqual(identify(SUBJECT, "Related work items: none (follow-up of #9)", commits), ("104", "subject"))

    def test_a_commit_that_is_no_merge_names_by_its_prefix_or_the_line(self):
        for subject, named in (("plan/104-x: 1.1 work", ["104"]), ("plan/104-x: merge (squash)", ["104"]),
                               ("fix/3-way merge", []), ("fix/3-way merge: a bug", []), ("feat(x): 1.1 y", [])):
            with self.subTest(subject=subject):
                self.assertEqual(commit_specs(subject, ""), named)
                self.assertEqual(commit_specs(subject, azure("7")), [*named, "7"])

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


class TwoSpecs(StampRepo):
    """Real specs of a store, stamped and promoted through the real `cq`."""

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


class Verbs(TwoSpecs):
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


class Held(TwoSpecs):
    """A commit the primary lacks holds every spec named by anything that brought it (spec 3331)."""

    def setUp(self):
        super().setUp()
        self.third = self.new("third")
        self.flow.copy(self.flow.spec(f"plan/{self.other}-own", {"own.txt": "o\n"})["commit"])

    def delivered(self, *specs: str) -> None:
        for spec in specs:
            self.assertEqual(self.stamp(spec)[0], 0, spec)

    def branch(self, name: str, onto: str, path: str, task: str = "feat(x): 1.1 work") -> str:
        """`name` cut from `onto` with one commit, whose subject names no spec."""
        git(self.repo, "checkout", "-q", "-b", name, onto)
        self.flow.write(path, f"{path}\n")
        return self.flow.commit(task)

    def merge(self, name: str, into: str, subject: str | None = None, body: str = "") -> str:
        git(self.repo, "checkout", "-q", into)
        git(self.repo, "merge", "-q", "--no-ff", "--no-verify", "-m",
            subject or f"Merge pull request #5 from o/{name}", *(["-m", body] if body else []), name)
        self.flow.push()
        return self.flow.head()

    def revert(self, sha: str, name: str, body: str = "") -> str:
        git(self.repo, "checkout", "-q", "-b", name, "develop")
        git(self.repo, "revert", "--no-edit", sha)
        made = self.flow.head()
        self.merge(name, "develop", body=body)
        return made

    def by_hand(self, remedy: str) -> None:
        """The `git cherry-pick` the text prints, to the letter, on a branch cut from the primary."""
        command = next(c for c in remedy.split("`") if c.startswith("git cherry-pick "))
        git(self.repo, "checkout", "-q", "-B", "hand", "origin/main")
        git(self.repo, *shlex.split(command)[1:])
        git(self.repo, "push", "-q", "origin", "hand:main")
        git(self.repo, "branch", "-f", "main", "hand")

    def test_a_stack_two_levels_deep_holds_each_spec_until_the_outer_one_lands(self):
        outer, middle, inner = f"plan/{self.owner}-a", f"plan/{self.third}-c", f"plan/{self.other}-b"
        self.branch(outer, "develop", "a.txt")
        self.branch(middle, outer, "c.txt")
        self.branch(inner, middle, "b.txt")
        self.merge(inner, middle)
        self.merge(middle, outer)
        self.merge(outer, "develop")
        for spec in (self.other, self.third):
            self.assertTrue(self.refused(spec).endswith(f"promote spec {self.owner}"))
        self.promote(self.owner)
        self.land()
        self.delivered(self.owner, self.other, self.third)

    def test_a_part_already_on_the_primary_holds_nobody(self):
        outer, inner = f"plan/{self.owner}-a", f"plan/{self.other}-b"
        self.branch(outer, "develop", "a.txt")
        part = self.branch(inner, outer, "b.txt")
        self.merge(inner, outer)
        self.merge(outer, "develop")
        self.flow.copy(part)
        self.refused(self.owner)
        self.delivered(self.other)

    def test_a_sync_of_the_integration_brings_nothing_to_the_topic(self):
        self.flow.spec(f"plan/{self.owner}-a", {"a.txt": "a\n"})
        topic = f"plan/{self.other}-b"
        part = self.branch(topic, "main", "b.txt")
        self.merge("develop", topic, SUBJECT, azure(self.other))
        self.merge(topic, "develop")
        self.flow.copy(part)
        self.delivered(self.other)
        self.refused(self.owner)

    def test_a_merge_of_a_part_that_landed_by_itself_holds_only_its_owner(self):
        inner, outer = f"plan/{self.owner}-a", f"plan/{self.other}-b"
        self.branch(inner, "develop", "a.txt")
        part = self.branch(outer, "develop", "b.txt")
        self.merge(inner, outer, SUBJECT, azure(self.other))
        self.merge(inner, "develop")
        self.merge(outer, "develop")
        self.flow.copy(part)
        self.delivered(self.other)
        self.refused(self.owner)

    def reapply(self) -> str:
        """The joint merge and its revert are on the primary; the reapply, of a third spec, is not."""
        made = self.merged_together()["commit"]
        self.flow.copy(made)
        undo = self.revert(made, "undo", azure(self.owner, self.other))
        self.flow.copy(undo)
        self.delivered(self.other)
        git(self.repo, "checkout", "-q", "develop")
        return self.revert(undo, f"plan/{self.third}-again")

    def test_a_reapply_holds_what_it_brings_back(self):
        again = self.reapply()
        self.assertIn(f"promote spec {self.third}", self.refused_day(self.other))
        self.refused(self.owner)
        self.flow.copy(again)
        self.delivered(self.owner, self.third)
        self.assertEqual(self.stamp(self.other, date="2026-08-01")[0], 0)

    def refused_day(self, spec: str) -> str:
        code, said = self.stamp(spec, date="2026-08-01")
        self.assertEqual((code, said["code"]), (2, "sp-released-not-on-primary"), said)
        return said["remedy"]

    def test_a_squash_holds_who_it_names_and_the_text_followed_delivers_it(self):
        self.flow.direct({"sq.txt": "1\n"}, f"Merged PR 9: part two\n\nRelated work items: #{self.other}")
        self.flow.direct({"sq.txt": "2\n"}, f"plan/{self.other}-b: merge (squash)")
        for _ in range(2):   # one text for each commit, in the order they apply
            self.by_hand(self.refused(self.other))
        self.delivered(self.other)

    def test_a_squash_the_primary_may_have_is_a_doubt_with_its_way_out(self):
        sha = self.flow.direct({"sq.txt": "1\n"}, f"Merged PR 9: part two\n\nRelated work items: #{self.other}")
        self.flow.hotfix({"m.txt": "m\n"})
        self.flow.copy(sha, trailer=False)
        remedy = self.refused(self.other)
        self.assertIn("equal patch", remedy)
        self.by_hand(remedy)
        self.delivered(self.other)

    def test_a_squash_inside_the_branch_of_another_spec_holds_too(self):
        outer = f"plan/{self.owner}-a"
        self.branch(outer, "develop", "a.txt")
        self.flow.write("b.txt", "b\n")
        self.flow.commit(f"Merged PR 9: part two\n\nRelated work items: #{self.other}")
        self.merge(outer, "develop")
        self.assertIn(f"promote spec {self.owner}", self.refused(self.other))
        self.promote(self.owner)
        self.land()
        self.delivered(self.other)

    def test_a_squash_that_names_no_id_holds_nobody(self):
        self.flow.direct({"sq.txt": "1\n"}, f"part two of {self.other} (#9)")
        self.delivered(self.other)

    def test_a_squashed_reapply_holds_both_and_the_text_followed_delivers_them(self):
        made = self.merged_together()["commit"]
        self.flow.copy(made)
        self.flow.copy(self.revert(made, "undo", azure(self.owner, self.other)))
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "revert", "--no-edit", "HEAD^2")
        self.flow.push()
        self.refused(self.owner)
        self.refused(self.other)
        self.flow.copy(self.flow.head("develop"))
        self.delivered(self.owner, self.other)

    def test_a_pending_revert_holds_the_owner_only(self):
        made = self.merged_together()["commit"]
        self.flow.copy(made)
        self.revert(made, f"plan/{self.third}-undo")
        self.delivered(self.other)   # the primary has all of it
        self.refused(self.owner)
        self.refused(self.third)

    def test_an_undone_promote_names_the_outer_merge_too(self):
        outer, inner = f"plan/{self.owner}-a", f"plan/{self.other}-b"
        self.branch(outer, "develop", "a.txt")
        part = self.branch(inner, outer, "b.txt")
        self.merge(inner, outer)
        self.merge(outer, "develop")
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "merge", "-q", "--no-ff", "-m", "Promote", "develop")
        git(self.repo, "revert", "--no-edit", part)
        self.flow.push()
        for spec in (self.owner, self.other):
            self.assertIn("git revert", self.refused(spec))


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

    def test_a_member_with_a_squash_on_the_integration_is_still_waiting(self):
        self.promote_both()
        for spec in (11, 12):
            self.member(spec, released="{date: 2026-12-22}")
        sha = self.flow.direct({"sq.txt": "1\n"}, "Merged PR 9: part two\n\nRelated work items: #11")
        seen = self.signal(self.status("90"), "promote")
        self.assertEqual((seen["waiting"], [p["spec"] for p in seen["joint"]]), (["11"], [None]))
        self.assertIn(f"git cherry-pick -x --allow-empty --keep-redundant-commits {sha}", seen["joint"][0]["message"])
        self.flow.copy(sha)
        self.assertEqual(self.signal(self.status("90"), "promote")["waiting"], [])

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
