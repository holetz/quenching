"""A missing commit stops holding a spec that does not own it when the same work of that spec is on the
primary (spec 3335); in every other case a person brings the commit or declares it, by the text of the
refusal. Each history stands beside its twin, where a part is really missing."""
from __future__ import annotations

import shlex
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.git import inventory
from quenching.git.inventory import named_in
from test_git_inventory import git
from test_specs_released_stamp import StampRepo


class History(StampRepo):
    def setUp(self):
        super().setUp()
        self.mine, self.theirs, self.third = self.new("mine"), self.new("theirs"), self.new("third")
        self.topic, self.other = f"plan/{self.mine}-a", f"plan/{self.theirs}-b"
        self.lines = "".join(f"line {n}\n" for n in range(1, 41))
        for branch in ("main", "develop"):
            git(self.repo, "checkout", "-q", branch)
            if branch == "main":
                self.flow.write("app.txt", self.lines)
                self.flow.commit("seed app")
            else:
                git(self.repo, "merge", "-q", "--ff-only", "main")
        self.flow.push()

    def edited(self, *edits: tuple[str, str], of: str | None = None) -> str:
        text = of or self.lines
        for old, new in edits:
            self.assertIn(old, text)
            text = text.replace(old, new, 1)
        return text

    def on(self, branch: str, files: dict[str, str], subject: str, cut: str | None = None) -> str:
        """One commit on `branch`, cut from `cut` when given."""
        git(self.repo, "checkout", "-q", *(["-b", branch, cut] if cut else [branch]))
        for path, text in files.items():
            self.flow.write(path, text)
        return self.flow.commit(subject)

    def merge(self, branch: str, subject: str | None = None, body: str = "") -> str:
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "merge", "-q", "--no-ff", "--no-verify", "-m",
            subject or f"Merge pull request #5 from o/{branch}", *(["-m", body] if body else []), branch)
        self.flow.push()
        return self.flow.head()

    def deliver(self, spec: str) -> None:
        self.promote(spec)
        self.land()
        git(self.repo, "fetch", "-q", "origin")
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "branch", "-f", "main", "origin/main")
        git(self.repo, "branch", "-D", "promo/1")

    def delivered(self, spec: str) -> None:
        code, said = self.stamp(spec)
        self.assertEqual(code, 0, said)

    def held(self, spec: str) -> str:
        code, said = self.stamp(spec)
        self.assertEqual((code, said.get("code")), (2, "sp-released-not-on-primary"), said)
        return said["remedy"]

    def follow(self, text: str, way: str = "git ") -> int:
        """Run every command `text` prints that starts with `way`, to the letter and in order, on a
        branch cut from the primary, and land it; how many there were."""
        commands = [c for c in text.split("`") if c.startswith(way)]
        git(self.repo, "checkout", "-q", "-B", "hand", "origin/main")
        for command in commands:
            git(self.repo, *shlex.split(command)[1:])
        git(self.repo, "push", "-q", "origin", "hand:main")
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "branch", "-f", "main", "hand")
        git(self.repo, "fetch", "-q", "origin")
        return len(commands)

    def declared(self, spec: str) -> str:
        """The refusal of `spec`, its declaration followed to the stamp, the primary's files the same."""
        text = self.held(spec)
        before = git(self.repo, "rev-parse", "origin/main^{tree}")
        self.assertGreater(self.follow(text, "git commit "), 0)
        self.assertEqual(git(self.repo, "rev-parse", "origin/main^{tree}"), before)
        self.delivered(spec)
        return text

    def differ(self) -> list[str]:
        """The paths whose content is not the same on the two branches."""
        return git(self.repo, "diff", "--name-only", "origin/main", "origin/develop").split()

    def names(self) -> list[str]:
        out = self.flow.inventory()
        return sorted({i for key in ("specs", "doubtful", "reverted", "unowned", "unownedDoubtful")
                       for row in out[key] for i in (a["id"] for a in row["alsoNames"])})

    def squash(self, files: dict[str, str], spec: str | None = None, title: str = "part two") -> str:
        return self.flow.direct(files, f"Merged PR 9: {title}\n\nRelated work items: #{spec or self.mine}")


class SameWork(History):
    """The duplicate of a commit, on the branch of another spec."""

    def stacked(self, *, extra: str = "", later: bool = True) -> None:
        """`other` cut from `topic`; `topic` rebased, so its commit reaches develop twice."""
        self.on(self.topic, {"app.txt": self.edited(("line 20\n", "line 20\nmine\n"))},
                f"{self.topic}: 1.1 work", cut="develop")
        git(self.repo, "checkout", "-q", "-b", self.other)
        if extra:
            self.flow.write("app.txt", self.edited(("line 20\n", "line 20\nmine\n"), ("line 30\n", f"line 30\n{extra}")))
            git(self.repo, "commit", "-q", "--amend", "--no-edit", "--no-verify")
        self.on(self.other, {"b.txt": "b\n"}, f"{self.other}: 1.1 work")
        self.flow.spec(f"plan/{self.third}-z", {"app.txt": self.edited(("line 2\n", "line 2\nshift\n"))})
        git(self.repo, "checkout", "-q", self.topic)
        git(self.repo, "rebase", "-q", "develop")
        self.merge(self.topic)
        self.merge(self.other)
        if later:
            self.flow.spec(f"plan/{self.third}-y", {"app.txt": git(self.repo, "show", "develop:app.txt")
                                                    + "end\n"})

    def test_a_rebased_stack_holds_the_spec_only_with_a_line_more(self):
        self.stacked()
        self.assertIn(self.theirs, self.held(self.mine))   # its own commit is missing: nothing is there yet
        self.deliver(self.mine)
        self.assertIn("app.txt", self.differ())   # another spec's later change is still to come
        self.delivered(self.mine)
        self.assertEqual(self.names(), [])

    def test_a_rebased_stack_with_a_line_more_holds(self):
        self.stacked(extra="and more\n")
        self.deliver(self.mine)
        self.held(self.mine)
        self.deliver(self.theirs)   # half of that commit was there, so its copy is in part: a doubt
        self.declared(self.mine)
        self.assertIn("and more", git(self.repo, "show", "origin/main:app.txt"))

    def picked(self, change=None) -> None:
        sha = self.on(self.topic, {"lib.txt": "one\n"}, f"{self.topic}: 1.1 work", cut="develop")
        self.on(self.other, {"b.txt": "b\n"}, f"{self.other}: 1.1 work", cut="develop")
        git(self.repo, "cherry-pick", sha)
        if change:
            change()
        self.merge(self.topic)
        self.merge(self.other)

    def test_a_pick_between_branches_holds_nobody_once_the_work_is_there(self):
        self.picked()
        self.flow.spec(f"plan/{self.third}-z", {"lib.txt": "one\nlater\n"})
        self.deliver(self.mine)
        self.assertEqual(self.differ(), ["b.txt", "lib.txt"])
        self.delivered(self.mine)

    def test_a_pick_with_one_more_commit_of_the_spec_holds(self):
        self.picked(lambda: self.on(self.other, {"more.txt": "more\n"}, f"{self.topic}: 1.2 more"))
        self.deliver(self.mine)
        self.assertIn(f"promote spec {self.theirs}", self.held(self.mine))
        self.deliver(self.theirs)
        self.delivered(self.mine)
        self.assertEqual(self.differ(), [])

    def test_a_release_branch_merged_back_holds_nobody(self):
        a = self.flow.spec(self.topic, {"a.txt": "a\n"})["commit"]
        b = self.flow.spec(self.other, {"b.txt": "b\n"})["commit"]
        git(self.repo, "checkout", "-q", "-b", "release/1.0", "main")
        git(self.repo, "cherry-pick", "-x", a, b)
        self.merge("release/1.0", "Merge branch 'release/1.0' into develop")
        self.flow.spec(f"plan/{self.third}-z", {"b.txt": "b\nlater\n"})
        self.deliver(self.theirs)
        self.delivered(self.theirs)
        self.held(self.mine)

    def test_a_release_branch_merged_back_with_a_late_fix_holds(self):
        a = self.flow.spec(self.topic, {"a.txt": "a\n"})["commit"]
        b = self.flow.spec(self.other, {"b.txt": "b\n"})["commit"]
        git(self.repo, "checkout", "-q", "-b", "release/1.0", "main")
        git(self.repo, "cherry-pick", "-x", a, b)
        self.on("release/1.0", {"fix.txt": "f\n"}, f"{self.other}: 1.2 fix")
        self.merge("release/1.0", "Merge branch 'release/1.0' into develop")
        self.deliver(self.theirs)
        self.assertIn(f"promote spec {self.mine}", self.held(self.theirs))
        self.deliver(self.mine)
        self.delivered(self.theirs)
        self.assertEqual(self.differ(), [])

    def test_the_same_lines_added_twice_are_two_works(self):
        block = "[a]\nx\ny\nz\nend\n"
        base = "".join(f"{block}" for _ in range(6))
        for branch in ("main", "develop"):
            git(self.repo, "checkout", "-q", branch)
            if branch == "main":
                self.flow.write("conf.txt", base)
                self.flow.commit("seed conf")
            else:
                git(self.repo, "merge", "-q", "--ff-only", "main")
        self.flow.push()
        first = block * 1 + "[a]\nx\ny\nnew\nz\nend\n" + block * 4
        second = block * 4 + "[a]\nx\ny\nnew\nz\nend\n" + block
        self.on(self.topic, {"conf.txt": first}, f"{self.topic}: 1.1 work", cut="develop")
        self.on(self.other, {"conf.txt": second}, f"{self.topic}: 1.2 the other block", cut="develop")
        self.merge(self.topic)
        self.merge(self.other)
        self.deliver(self.mine)
        self.held(self.mine)
        self.deliver(self.theirs)
        self.delivered(self.mine)
        self.assertEqual(self.differ(), [])

    def test_a_hotfix_picked_into_another_branch_holds_nobody_until_undone(self):
        fix = self.on(f"hotfix/{self.mine}-h", {"h.txt": "h\n"}, f"hotfix/{self.mine}-h: 1.1 fix", cut="main")
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "merge", "-q", "--no-ff", "-m", f"Merge pull request #7 from o/hotfix/{self.mine}-h",
            f"hotfix/{self.mine}-h")
        self.on(self.other, {"b.txt": "b\n"}, f"{self.other}: 1.1 work", cut="develop")
        git(self.repo, "cherry-pick", fix)
        self.merge(self.other)
        self.assertEqual(self.names(), [])
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "revert", "--no-edit", fix)
        self.flow.push()
        self.assertEqual(self.names(), [self.mine])
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "revert", "--no-edit", "HEAD")
        self.flow.push()
        self.assertEqual(self.names(), [])

    def test_a_git_that_cannot_compare_holds(self):
        self.picked()
        self.flow.spec(f"plan/{self.third}-z", {"lib.txt": "one\nlater\n"})
        self.deliver(self.mine)
        real = inventory._git_run
        with mock.patch.object(inventory, "_git_run", lambda repo, *argv, **kw: (
                (129, "", "usage") if argv[0] == "merge-tree" else real(repo, *argv, **kw))):
            self.assertEqual(self.names(), [self.mine])


class Reverting(History):
    def revert(self, *shas: str, options: tuple = ()) -> str:
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "revert", "--no-edit", *options, *shas)
        self.flow.push()
        return self.flow.head()

    def texts(self) -> list[str]:
        out = self.flow.inventory()
        return [row["remedy"] for row in out["unowned"] + out["unownedDoubtful"]]


class StillMissing(Reverting):
    """The primary lacks the work, though the paths or a revert say otherwise."""

    WORK = "".join(f"work {n}\n" for n in range(9))

    def bring(self) -> None:
        for text in self.texts():
            self.follow(text, "git cherry-pick ")
        self.assertEqual(self.differ(), [])
        self.delivered(self.mine)

    def test_work_extracted_to_another_file(self):
        self.squash({"app.txt": self.lines + self.WORK})
        self.flow.direct({"app.txt": self.lines, "lib.txt": "header\n" + self.WORK}, "chore: extract")
        self.held(self.mine)
        self.bring()

    def test_work_split_into_several_files(self):
        self.squash({"mod.txt": self.WORK})
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "rm", "-q", "mod.txt")
        for at in range(3):
            self.flow.write(f"mod/{at}.txt", "".join(f"work {n}\n" for n in range(at * 3, at * 3 + 3)))
        self.flow.commit("chore: split")
        self.flow.push()
        self.held(self.mine)
        self.bring()

    def test_a_merge_that_keeps_the_file_after_the_revert(self):
        sha = self.squash({"feature.txt": "one\ntwo\n"})
        self.on(self.other, {"feature.txt": "one\ntwo\nthree\n"}, f"{self.other}: 1.1 three", cut="develop")
        undo = self.revert(sha)
        git(self.repo, "merge", "--no-ff", "--no-commit", self.other, check=False)
        self.flow.write("feature.txt", "one\ntwo\nthree\n")
        git(self.repo, "commit", "-q", "--no-verify", "-m", f"Merge pull request #6 from o/{self.other}")
        self.flow.push()
        text = self.held(self.mine)
        self.assertIn(undo[:9], text)
        self.assertNotIn("cherry-pick", text)
        self.flow.copy(sha)   # by hand, as the text says
        self.delivered(self.mine)

    def test_a_revert_the_primary_needs(self):
        self.flow.hotfix({"app.txt": self.edited(("line 22\n", "line 22 fixed\n"))})
        sha = self.squash({"app.txt": self.edited(("line 20\n", "line 20\nbad\n"))})
        self.flow.hotfix({"app.txt": self.edited(
            ("line 20\n", "line 20\nbad\n"), ("line 22\n", "line 22 fixed\n"))}, "fix: copied by hand")
        undo = self.revert(sha)
        for text in self.texts():
            self.assertIn("If something of it is still wanted there", text)
            self.assertNotIn("never", text)
        self.held(self.mine)
        self.flow.copy(undo)
        self.assertNotIn("bad", git(self.repo, "show", "origin/main:app.txt"))
        self.declared(self.mine)


class Declared(Reverting):
    """What the primary does not need is a person's to declare."""

    def test_a_squash_reverted_and_redone_in_another_file(self):
        undo = self.revert(self.squash({"bad.txt": "bad\n"}))
        self.flow.spec(self.topic, {"good.txt": "good\n"})
        self.deliver(self.mine)
        text = self.declared(self.mine)
        self.assertIn(f"reverted it in {undo[:9]}", text)
        self.assertNotIn("cherry-pick", text)
        self.assertEqual(self.differ(), [])
        self.assertEqual([self.follow(t) for t in self.texts()], [1])   # the revert, declared too
        self.assertEqual((self.texts(), self.differ()), ([], []))

    def test_a_squash_reverted_and_redone_in_the_same_file(self):
        self.revert(self.squash({"sq.txt": "bad\n"}))
        self.squash({"sq.txt": "good\n"}, title="part two again")
        self.assertEqual(self.follow(self.texts()[2], "git cherry-pick "), 1)
        self.declared(self.mine)
        self.assertEqual(self.differ(), [])

    def test_a_revert_that_was_itself_reverted(self):
        """The work is alive again, so its text brings it; undone once more, it no longer does."""
        sha = self.squash({"sq.txt": "bad\n"})
        self.revert(self.revert(sha))
        text = self.held(self.mine)
        self.assertEqual(self.follow(text, "git cherry-pick "), 2)   # the squash and the reapply
        self.assertEqual(self.differ(), [])
        self.delivered(self.mine)

    def test_a_reapply_undone_once_more(self):
        sha = self.squash({"sq.txt": "bad\n"})
        self.revert(self.revert(sha))
        self.revert(sha)
        self.assertNotIn("git cherry-pick", " ".join(self.texts()))
        self.declared(self.mine)
        self.assertEqual(self.differ(), [])

    def test_a_merge_undone_whole(self):
        made = self.flow.spec(self.other, {"b.txt": "b\n"}, body=f"Related work items: #{self.mine}")
        undo = self.revert(made["merge"], options=("-m", "1"))
        text = self.declared(self.mine)
        self.assertIn(undo[:9], text)
        self.assertLess(text.index("git commit"), text.index("promote spec"))

    def test_a_part_in_the_branch_of_another_spec(self):
        self.flow.spec(self.other, {"b.txt": "b\n"}, body=f"Related work items: #{self.mine}, #{self.third}")
        self.on(f"{self.other}-2", {"c.txt": "c\n"}, f"{self.other}: 1.2 more", cut="develop")
        self.merge(f"{self.other}-2")
        self.declared(self.mine)
        row, = self.flow.inventory()["specs"]   # only the part that names the spec was declared
        self.assertEqual((row["spec"], len(row["commits"]), row["paths"]), (self.theirs, 1, ["c.txt"]))

    def test_a_squash_never_brought(self):
        self.squash({"sq.txt": "1\n"})
        self.assertIn("git cherry-pick -x", self.declared(self.mine))

    def test_a_squash_brought_without_its_trailer(self):
        sha = self.squash({"sq.txt": "1\n"})
        self.flow.hotfix({"m.txt": "m\n"})
        self.flow.copy(sha, trailer=False)
        self.declared(self.mine)


class Promotions(History):
    def test_a_promotion_undone_and_redone(self):
        made = self.flow.spec(self.other, {"b.txt": "b\n"}, body=f"Related work items: #{self.mine}")
        copy = self.flow.copy(made["commit"])
        self.delivered(self.mine)
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "revert", "--no-edit", copy)
        self.flow.push()
        row, = self.flow.inventory()["reverted"]
        self.assertEqual(named_in(row), [self.theirs, self.mine])
        self.flow.copy(made["commit"])
        self.assertEqual((self.names(), self.differ()), ([], []))


if __name__ == "__main__":
    unittest.main()
