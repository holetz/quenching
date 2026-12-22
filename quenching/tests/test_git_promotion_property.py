"""One property of the selective promotion over generated histories (specs 2732 and 2734): a spec
with a revert in its history is never listed, the tree of what is accepted is the primary plus what
the chosen specs wrote, and a second `--resume` changes nothing.

`Story` keeps the history as *writes* (one value on one slot: a file, or a line of `app.txt`), each
alive or not on either branch, and renders every commit's tree from that; it never runs `git revert`
or `git cherry-pick`, and the expected tree reads neither git nor the inventory. The objects are
written by hand into one repository, a pair of remote refs per story, to stay within seconds."""
from __future__ import annotations

import hashlib
import os
import pathlib
import random
import tempfile
import unittest
import zlib
from dataclasses import dataclass

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.git.inventory import build_inventory
from quenching.git.promotion import PromotionStop, promote
from test_git_inventory import FLOW, SELECTIVE, git

# Seeds picked among 152 because each fails when one rule is taken out: the reverts of the primary,
# those of the integration, the record of empty copies. Any range works. A wrong copy order only
# makes a false conflict, a refusal here: `test_git_promotion_reverts.py` holds that one.
STORIES = (26, 28, 43, 82, 85, 105)
LINES = ("line 0", "line 1")   # the slots of app.txt, too far apart to conflict with each other
SPECS = ("10", "20", "30")


@dataclass(eq=False)
class Write:
    spec: str | None
    slot: str
    value: str
    at: int
    under: str | None          # what the slot held below it
    alone: bool = True         # its commit does nothing else, so an equal patch can exist


@dataclass(eq=False)
class Commit:
    sha: str
    before: dict               # the writes it changed on develop -> alive before it
    after: dict
    spec: str | None           # whose branch brought it


class Story:
    def __init__(self, repo: str, name: str, rng: random.Random) -> None:
        self.repo, self.name, self.rng = repo, name, rng
        self.writes: list[Write] = []
        self.alive: dict[Write, bool] = {}            # on develop
        self.reverted: set[str] = set()               # the specs with a revert in their history
        self.commits: list[Commit] = []
        self.primary: dict[str, list[Write]] = {}     # per slot, the live writes, the last on top
        self.brought: set[Write] = set()              # a copy reached the primary, even if undone since
        self.undo_main = None
        self.count = 0
        self.main = self.develop = self.commit(self.render({}), [], "init")
        self.publish()

    # --- objects --------------------------------------------------------------------------------
    def put(self, kind: str, body: bytes) -> str:
        data = f"{kind} {len(body)}\0".encode() + body
        sha = hashlib.sha1(data).hexdigest()
        path = pathlib.Path(self.repo, ".git", "objects", sha[:2], sha[2:])
        if not path.exists():
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(zlib.compress(data, 1))
        return sha

    def commit(self, files: dict[str, str], parents: list[str], message: str) -> str:
        tree = b"".join(f"100644 {path}\0".encode() + bytes.fromhex(self.put("blob", text.encode()))
                        for path, text in sorted(files.items()))
        self.count += 1
        who = f"T <t@example.com> {1700000000 + self.count} +0000"
        return self.put("commit", "".join([
            f"tree {self.put('tree', tree)}\n", *(f"parent {p}\n" for p in parents),
            f"author {who}\ncommitter {who}\n\n{message}\n"]).encode())

    def publish(self) -> None:
        for branch, sha in (("main", self.main), ("develop", self.develop)):
            path = pathlib.Path(self.repo, ".git", "refs", "remotes", self.name, branch)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(sha + "\n", encoding="utf-8")

    @staticmethod
    def render(slots: dict[str, str | None]) -> dict[str, str]:
        text = "\n".join(f"{slots.get(line) or line}\n" + "same\n" * 6 for line in LINES)
        return {"app.txt": text, **{s: v for s, v in slots.items() if s not in LINES and v}}

    # --- the state ------------------------------------------------------------------------------
    def top(self, slot: str, alive: dict | None = None) -> Write | None:
        alive = self.alive if alive is None else alive
        return next((w for w in reversed(self.writes) if w.slot == slot and alive.get(w)), None)

    def value(self, slot: str) -> str | None:
        top = self.top(slot)
        return top.value if top else None

    def develop_tree(self) -> dict[str, str]:
        return self.render({w.slot: self.value(w.slot) for w in self.writes})

    @staticmethod
    def primary_tree(primary: dict[str, list[Write]]) -> dict[str, str]:
        return Story.render({slot: stack[-1].value for slot, stack in primary.items() if stack})

    def expected(self, chosen: set[str]) -> dict[str, list[Write]]:
        """The primary once `chosen` is promoted: each write of theirs ends as develop has it."""
        out = {slot: list(stack) for slot, stack in self.primary.items()}
        for w in self.writes:
            if w.spec in chosen and w not in out.setdefault(w.slot, []):
                out[w.slot].append(w)
        return out

    # --- the steps ------------------------------------------------------------------------------
    def new_write(self, spec: str | None) -> Write:
        slot = self.rng.choice([f"{spec}.txt", f"{spec}.txt", *LINES])
        w = Write(spec, slot, f"{spec} wrote {len(self.writes)}\n".strip(), len(self.writes),
                  self.value(slot))
        self.writes.append(w)
        return w

    def revertible(self) -> list[Commit]:
        """The commits `git revert` undoes with no conflict and some effect."""
        def clean(c: Commit) -> bool:
            for w, was in c.before.items():
                if was == c.after[w] or self.alive[w] != c.after[w]:
                    return False
                top = self.top(w.slot)
                if (top is not w) if self.alive[w] else (
                        (top and top.at > w.at) or self.value(w.slot) != w.under):
                    return False
            return len({w.slot for w in c.before}) == len(c.before) > 0
        return [c for c in self.commits if clean(c)]

    def step(self, spec: str | None, target: Commit | None, parent: str) -> str:
        """One commit on top of `parent`: the revert of `target`, a write of `spec`, or both."""
        before, text = {}, f"plan/{spec}-x: 1.1 work"
        if target:
            before = {w: self.alive[w] for w in target.before}
            self.reverted |= {spec, target.spec} - {None}
            text = f'Revert "work"\n\nThis reverts commit {target.sha}.'
            for w in target.before:
                self.alive[w] = target.before[w]
        if not target or (spec and self.rng.random() < .2):
            w = self.new_write(spec)
            w.alone = not target
            before[w], self.alive[w] = False, True
        sha = self.commit(self.develop_tree(), [parent], text)
        self.commits.append(Commit(sha, before, {w: self.alive[w] for w in before}, spec))
        return sha

    def land(self) -> None:
        """A spec's branch: writes, and sometimes the revert of anything already on develop."""
        spec, was, first = self.rng.choice(SPECS), dict(self.alive), len(self.commits)
        tip = self.develop
        for _ in range(self.rng.choice((1, 2, 2))):
            targets = self.revertible() if self.rng.random() < .15 else []
            tip = self.step(spec, self.rng.choice(targets) if targets else None, tip)
        brought = self.commits[first:]
        self.develop = self.commit(self.develop_tree(), [self.develop, tip],
                                   f"Merge pull request #1 from owner/plan/{spec}-x")
        changed = {w for c in brought for w in c.before if was.get(w, False) != self.alive[w]}
        self.commits.append(Commit(self.develop, {w: was.get(w, False) for w in changed},
                                   {w: self.alive[w] for w in changed}, spec))

    def revert(self) -> None:
        targets = self.revertible()
        if targets:
            self.develop = self.step(None, self.rng.choice(targets[-4:]), self.develop)

    def hotfix(self) -> None:
        """On the primary: a line of its own, or what a spec wrote, alone (an equal patch) or with
        something else (nothing there proves it). Never what a promotion already brought: git cannot
        say whether that is the copy again or a fix of its own."""
        same = [w for w in self.writes if self.top_of_primary(w.slot) == w.under and w not in self.brought
                and w not in self.primary.get(w.slot, [])]
        extra = Write(None, f"hot{self.count}.txt", "hot", -1, None)
        if same and self.rng.random() < .6:
            w = self.rng.choice(same)
            self.primary.setdefault(w.slot, []).append(w)
            if w.alone and self.rng.random() < .5:
                self.brought.add(w)
                extra = None
        elif self.rng.random() < .5:
            extra.slot, extra.value = self.rng.choice(LINES), f"hot {self.count}"
        if extra:
            self.primary.setdefault(extra.slot, []).append(extra)
        self.main = self.commit(self.primary_tree(self.primary), [self.main], "fix: hotfix")
        self.undo_main = None

    def top_of_primary(self, slot: str) -> str | None:
        stack = self.primary.get(slot)
        return stack[-1].value if stack else None

    def merge_promotion(self, chosen: set[str], tip: str) -> None:
        landed = {w for stack in self.primary.values() for w in stack}
        new = {w.spec for w in self.writes if w.spec in chosen and w not in landed}
        was = (self.primary, new, self.main)
        self.primary = self.expected(chosen)
        self.brought |= {w for w in self.writes if w.spec in chosen}
        self.main = self.commit(self.primary_tree(self.primary), [self.main, tip], "promotion")
        self.undo_main = was

    def revert_promotion(self) -> None:
        if self.undo_main:
            merge, (self.primary, specs, before) = self.main, self.undo_main
            self.reverted |= specs
            self.main = self.commit(self.primary_tree(self.primary), [merge], "Revert promotion\n\n"
                                    f"This reverts commit {merge}, reversing\nchanges made to {before}.")
            self.undo_main = None


class Property(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = tmp.name
        git(self.repo, "init", "-q", "-b", "start")
        for key, value in (("user.email", "t@example.com"), ("user.name", "T"),
                           ("commit.gpgsign", "false"), ("core.hooksPath", os.devnull),
                           ("core.fsync", "none")):
            git(self.repo, "config", key, value)

    def tree(self) -> dict[str, str]:
        return {p.name: p.read_text(encoding="utf-8") for p in pathlib.Path(self.repo).iterdir()
                if p.is_file()}

    def check(self, story: Story, chosen: set[str], name: str) -> str | None:
        """The tip of the promotion branch, None when it was refused."""
        def run(resume: bool) -> dict:
            return promote(self.repo, SELECTIVE, FLOW, sorted(chosen), name, story.name, resume)
        try:
            run(False)
        except PromotionStop as stop:
            if stop.err["code"] == "git-promotion-conflict":
                git(self.repo, "cherry-pick", "--abort")
            else:
                self.assertEqual(stop.err["code"], "git-promotion-unknown-spec")
            return None
        self.assertEqual(self.tree(), story.primary_tree(story.expected(chosen)))
        tip = git(self.repo, "rev-parse", "HEAD")
        self.assertEqual(run(True)["applied"], [])
        self.assertEqual((git(self.repo, "rev-parse", "HEAD"), git(self.repo, "status", "--porcelain")),
                         (tip, ""))
        return tip.strip()

    def play(self, seed: int) -> int:
        """How many promotions of one story were accepted."""
        rng = random.Random(seed)
        story, accepted = Story(self.repo, f"s{seed}", rng), 0
        for at in range(8):
            step = rng.choice((story.land, story.land, story.revert, story.hotfix, None, None)
                              if at > 1 else (story.land,))
            if step:
                step()
                continue
            story.publish()
            listed = [r["spec"] for r in build_inventory(self.repo, SELECTIVE, FLOW, story.name)["specs"]]
            self.assertFalse(story.reverted.intersection(listed))
            if not listed:
                continue
            chosen = set(rng.sample(listed, rng.randint(1, len(listed))))
            tip = self.check(story, chosen, f"p{seed}-{at}")
            if tip:
                accepted += 1
                story.merge_promotion(chosen, tip)
                if rng.random() < .5:
                    story.revert_promotion()
        return accepted

    def test_refused_or_the_net_effect_and_a_second_resume_changes_nothing(self):
        accepted = 0
        for seed in STORIES:
            with self.subTest(seed=seed):
                accepted += self.play(seed)
        self.assertGreater(accepted, len(STORIES))   # a property of refusals proves nothing

    def arrive(self, story: Story, how: str, subject: str, undo: str, says: bool) -> None:
        """Spec 10 lands a commit and spec 20 part of it; the part reaches the primary as `how`, has
        `undo` done to it there, and 20 lands more work. `says`: the commit of 20 carries the trailer
        of `cherry-pick -x`."""
        base, seeded = story.main, story.render({})
        part = {**seeded, "part.txt": "p"}
        ten = story.commit({**part, "big.txt": "b"}, [base], "plan/10-w: 1.1 work")
        develop = story.commit({**part, "big.txt": "b"}, [base, ten], "Merge pull request #1 from o/plan/10-w")
        borrowed = f"\n\n(cherry picked from commit {ten})" if says else ""
        twenty = story.commit(part, [base], subject + borrowed)
        develop = merge = story.commit({**part, "big.txt": "b"}, [develop, twenty],
                                       "Merge pull request #2 from o/plan/20-x")
        seed = story.commit({**seeded, "seed.txt": "s"}, [base], "fix: seed")
        there = {**part, "seed.txt": "s"}
        if how == "whole":
            there["big.txt"] = "b"
            story.main = story.commit(there, [seed, develop], "Merge branch 'develop'")
        elif how == "squash":
            story.main = story.commit(there, [seed], f"any title (#3){borrowed}")
        elif how.startswith("copy"):
            own = f"(cherry picked from commit {twenty})" if how == "copy -x" else ""
            story.main = story.commit(there, [seed], f"{subject}{borrowed or chr(10)}\n{own}".strip())
        else:
            story.main = story.commit(there, [seed, twenty], f"Merge pull request #3 from o/{how}")
        if undo != "nothing":
            target = {"what arrived": story.main, "the commit": twenty, "the merge": merge}[undo]
            gone = {"part.txt", "big.txt"} if undo == "what arrived" else {"part.txt"}
            left = {p: v for p, v in there.items() if p not in gone}
            story.main = story.commit(left, [story.main], f"Revert\n\nThis reverts commit {target}.")
        more = {**part, "big.txt": "b", "more.txt": "m"}
        last = story.commit(more, [develop], "more")
        story.develop = story.commit(more, [develop, last], "Merge pull request #4 from o/plan/20-y")
        story.publish()

    def test_what_a_spec_has_on_develop_arrives_or_is_refused(self):
        """Whichever way part of spec 20 had reached the primary (spec 2755)."""
        files = {"10": {"part.txt", "big.txt"}, "20": {"part.txt", "more.txt"}}
        accepted = at = 0
        for how in ("plan/20-x", "hotfix/20-x", "release/1", "fix-login", "squash", "whole", "copy", "copy -x"):
            for subject, says in (("tweak", False), ("plan/20-x: 1.1 work", False), ("tweak", True),
                                  ("plan/20-x: 1.1 work", True), ("plan/10-w: 1.1 work", True)):
                for undo in ("nothing", "what arrived", "the commit", "the merge"):
                    at += 1
                    with self.subTest(how=how, subject=subject, says=says, undo=undo):
                        story = Story(self.repo, f"a{at}", random.Random(at))
                        self.arrive(story, how, subject, undo, says)
                        out = build_inventory(self.repo, SELECTIVE, FLOW, story.name)
                        listed, held = ({r["spec"] for r in out[k]} for k in ("specs", "reverted"))
                        self.assertEqual("20" in held, undo != "nothing")
                        for spec, has in files.items():
                            if spec in held or (spec == "10" and how == "whole" and undo != "nothing"):
                                # `reverted`, or no merge of 10 left in the range
                                with self.assertRaises(PromotionStop):
                                    promote(self.repo, SELECTIVE, FLOW, [spec], "no", story.name)
                                continue
                            ref = f"{story.name}/main"
                            if spec in listed:
                                promote(self.repo, SELECTIVE, FLOW, [spec], f"q{at}-{spec}", story.name)
                                ref, accepted = "HEAD", accepted + 1
                            tree = git(self.repo, "ls-tree", "-r", "--name-only", ref).split()
                            self.assertLessEqual(has, set(tree))
        self.assertGreater(accepted, at // 2)


if __name__ == "__main__":
    unittest.main()
