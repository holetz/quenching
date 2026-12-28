"""`cq git promotion-branch` (spec 2696): the chosen specs copied by `cherry-pick -x` onto a branch
cut from the primary, generated files regenerated in the same commit with the hooks on, a source
conflict stopping for the person promoting, and `--resume` by the trailer. Real repositories."""
from __future__ import annotations

import json
import os
import pathlib
import re
import shlex
import shutil
import stat
import subprocess
import sys
import textwrap
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.git.promotion import PromotionStop, is_generated, promote
from test_git_inventory import CQ, FLOW, SELECTIVE, Flow, git

GEN = {"shared": {"git": {**SELECTIVE["shared"]["git"], "generated": ["gen/**"],
                          "regenerate": f"{sys.executable} regen.py"}}}
# The target's generator: gen/all.txt is the sorted concatenation of src/*.txt.
REGEN = textwrap.dedent("""\
    import pathlib
    lines = sorted(p.read_text().strip() for p in pathlib.Path("src").glob("*.txt"))
    pathlib.Path("gen").mkdir(exist_ok=True)
    pathlib.Path("gen/all.txt").write_text("\\n".join(lines) + "\\n")
    """)


def trailers(repo: str, rng: str) -> list[str]:
    out = git(repo, "log", "--reverse", "--format=%B%x1e", rng)
    return [ln.split()[-1].rstrip(")") for rec in out.split("\x1e") for ln in rec.splitlines()
            if ln.startswith("(cherry picked from commit ")]


class Generated(unittest.TestCase):
    def test_globs(self):
        self.assertTrue(is_generated("gen/a/b.txt", ["gen/**"]))
        self.assertTrue(is_generated("x.lock", ["*.lock"]))
        self.assertFalse(is_generated("src/gen.txt", ["gen/**"]))


class PromotionBranch(unittest.TestCase):
    def setUp(self):
        self.flow = Flow(self)
        self.repo = self.flow.repo

    def promote(self, specs, cfg=None, name="promo/1") -> dict:
        git(self.repo, "checkout", "-q", "develop")
        return promote(self.repo, cfg or SELECTIVE, FLOW, specs, name)

    def test_copies_only_the_chosen_specs_in_entry_order(self):
        a = self.flow.spec("plan/101-a", {"a.txt": "a\n"})
        self.flow.spec("plan/102-b", {"b.txt": "b\n"})
        c = self.flow.spec("plan/103-c", {"c.txt": "c\n"})
        out = self.promote(["103", "101"])
        self.assertEqual(out["specs"], ["101", "103"])
        self.assertEqual(trailers(self.repo, "origin/main..promo/1"), [a["commit"], c["commit"]])
        self.assertEqual(git(self.repo, "rev-parse", "--abbrev-ref", "HEAD").strip(), "promo/1")
        self.assertFalse(pathlib.Path(self.repo, "b.txt").exists())
        self.assertEqual(git(self.repo, "merge-base", "HEAD", "origin/develop").strip(),
                         self.flow.head("origin/main"))

    def test_refusals(self):
        self.flow.spec("plan/101-a", {"a.txt": "a\n"})
        merge_cfg = {"shared": {"git": {"integrationBranch": "develop", "releaseBranch": "main"}}}
        cases = [(["101"], merge_cfg, "git-promotion-not-selective"),
                 (["999"], SELECTIVE, "git-promotion-unknown-spec")]
        for specs, cfg, code in cases:
            with self.subTest(code=code), self.assertRaises(PromotionStop) as ctx:
                self.promote(specs, cfg)
            self.assertEqual(ctx.exception.err["code"], code)
        self.promote(["101"])
        with self.assertRaises(PromotionStop) as ctx:
            self.promote(["101"])
        self.assertEqual(ctx.exception.err["code"], "git-promotion-branch-exists")
        pathlib.Path(self.repo, "README.md").write_text("dirty\n", encoding="utf-8")
        with self.assertRaises(PromotionStop) as ctx:
            self.promote(["101"], name="promo/2")
        self.assertEqual(ctx.exception.err["code"], "git-promotion-dirty")

    def test_the_cli_refuses_a_doubt_and_declares_a_spec_the_primary_already_has(self):
        self.flow.declare(SELECTIVE)
        git(self.repo, "add", ".agents")
        self.flow.commit("config")
        self.flow.push()
        a = self.flow.spec("plan/101-a", {"a.txt": "a\n"})
        self.flow.spec("plan/102-b", {"b.txt": "b\n"})
        self.flow.hotfix({"m.txt": "m\n"})
        self.flow.copy(a["commit"], trailer=False)
        self.flow.hotfix({"b.txt": "b\n", "o.txt": "o\n"})   # 102's content, in another patch
        self.flow.back_merge()
        cases = [("101", "git-promotion-doubtful-spec", "restore what"),
                 ("102", None, None)]
        for spec, code, said in cases:
            with self.subTest(code=code):
                proc = subprocess.run(
                    [sys.executable, CQ, "git", "promotion-branch", "--specs", spec,
                     "--name", f"promo/{spec}", "--json"],
                    cwd=self.repo, capture_output=True, text=True, encoding="utf-8")
                out = json.loads(proc.stdout)
                self.assertEqual((proc.returncode, out.get("code")), (2 if code else 0, code), out)
                if code:
                    self.assertIn(said, out["remedy"])
                else:
                    self.assertEqual([x["reason"] for x in out["skipped"]], ["empty"])
                    self.assertTrue(out["skipped"][0]["declared"])

    def test_a_partial_doubt_goes_on_only_when_it_changes_nothing_on_the_primary(self):
        for undone in (False, True):
            with self.subTest(undone=undone):
                self.flow = Flow(self)
                self.repo = self.flow.repo
                git(self.repo, "checkout", "-q", "-b", "plan/101-a", "develop")
                self.flow.write("a.txt", "a\n")
                first = self.flow.commit("plan/101-a: 1.1 work")
                self.flow.write("b.txt", "b\n")
                second = self.flow.commit("plan/101-a: 1.2 work")
                git(self.repo, "checkout", "-q", "develop")
                git(self.repo, "merge", "-q", "--no-ff", "--no-verify", "-m",
                    "Merge pull request #1 from o/plan/101-a", "plan/101-a")
                self.flow.hotfix({"m.txt": "m\n"})
                self.flow.copy(first, trailer=False)
                if undone:
                    git(self.repo, "rm", "-q", "a.txt")
                    self.flow.commit("fix: remove a")
                    self.flow.push()
                self.flow.back_merge()
                if undone:
                    with self.assertRaises(PromotionStop) as ctx:
                        self.promote(["101"])
                    err = ctx.exception.err
                    self.assertEqual(err["code"], "git-promotion-doubtful-spec")
                    self.assertIn(first[:9], err["remedy"])
                    self.assertEqual(git(self.repo, "branch", "--list", "promo/1"), "")
                else:
                    out = self.promote(["101"])
                    self.assertEqual([d["sha"] for d in out["doubts"]], [first])
                    self.assertEqual([x["source"] for x in out["applied"]], [second])
                    self.assertEqual([(x["source"], x["reason"]) for x in out["skipped"]],
                                     [(first, "empty")])

    def two_commits(self) -> tuple[str, str]:
        git(self.repo, "checkout", "-q", "-b", "plan/101-a", "develop")
        self.flow.write("a.txt", "a\n")
        first = self.flow.commit("plan/101-a: 1.1 work")
        self.flow.write("b.txt", "b\n")
        second = self.flow.commit("plan/101-a: 1.2 work")
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "merge", "-q", "--no-ff", "--no-verify", "-m",
            "Merge pull request #1 from o/plan/101-a", "plan/101-a")
        self.flow.hotfix({"m.txt": "m\n"})
        return first, second

    def follow(self, remedy: str, verb: str) -> None:
        """Run the `git <verb>` command the remedy prints, to the letter, on a branch cut from the
        primary, and merge it there."""
        command = next(c for c in re.findall(r"`([^`]+)`", remedy) if c.startswith(f"git {verb}"))
        git(self.repo, "checkout", "-q", "-B", "out", "origin/main")
        git(self.repo, *shlex.split(command)[1:])
        git(self.repo, "checkout", "-q", "-B", "main", "origin/main")
        git(self.repo, "merge", "-q", "--no-ff", "--no-verify", "-m", "Merge pull request #9 from o/out", "out")
        self.flow.push()

    def test_the_printed_remedy_followed_to_the_letter_loses_nothing(self):
        for partial in (True, False):
            for verb in ("commit", "cherry-pick"):
                with self.subTest(partial=partial, verb=verb):
                    self.flow = Flow(self)
                    self.repo = self.flow.repo
                    first, second = self.two_commits()
                    self.flow.copy(first, trailer=False)
                    if not partial:
                        self.flow.copy(second, trailer=False)
                    out = self.flow.inventory()
                    row = (out["specs"] + out["doubtful"])[0]
                    self.follow(row["remedy"], verb)
                    after = self.flow.inventory()
                    left = [c["sha"] for r in after["specs"] + after["doubtful"] for c in r["commits"]]
                    self.assertEqual(left, [second] if partial and verb == "commit" else [])
                    there = git(self.repo, "ls-tree", "--name-only", "origin/main").split()
                    self.assertEqual("b.txt" in there, not partial or verb == "cherry-pick")

    @unittest.skipIf(os.name == "nt", "the wrapper is a shell script")
    def test_a_git_without_the_newer_options_keeps_the_doubt_and_never_prints_usage(self):
        for undone in (False, True):
            with self.subTest(undone=undone):
                self.flow = Flow(self)
                self.repo = self.flow.repo
                self.flow.declare(SELECTIVE)
                git(self.repo, "add", ".agents")
                self.flow.commit("config")
                self.flow.push()
                first, _ = self.two_commits()
                self.flow.copy(first, trailer=False)
                if undone:
                    git(self.repo, "rm", "-q", "a.txt")
                    self.flow.commit("fix: remove a")
                    self.flow.push()
                shim = pathlib.Path(self.flow.root, "shim", "git")
                shim.parent.mkdir()
                shim.write_text('#!/bin/sh\nfor a in "$@"; do case "$a" in --verbatim|--write-tree|'
                                '--merge-base=*) echo "usage: git wrapper" >&2; exit 129;; esac; done\n'
                                f'exec {shlex.quote(shutil.which("git"))} "$@"\n', encoding="utf-8")
                shim.chmod(0o755)
                env = {**os.environ, "PATH": f"{shim.parent}{os.pathsep}{os.environ['PATH']}"}

                def cq(*argv: str) -> tuple[int, str]:
                    proc = subprocess.run([sys.executable, CQ, "git", *argv, "--json"], cwd=self.repo,
                                          capture_output=True, text=True, encoding="utf-8", env=env)
                    self.assertNotIn("usage:", proc.stdout + proc.stderr)
                    return proc.returncode, proc.stdout

                code, out = cq("inventory")
                self.assertEqual((code, [d["sha"] for d in json.loads(out)["specs"][0]["doubts"]]),
                                 (0, [first]), out)
                code, out = cq("promotion-branch", "--specs", "101", "--name", "promo/1")
                if undone:
                    self.assertEqual((code, json.loads(out)["code"]), (2, "git-promotion-doubtful-spec"))
                    self.assertIn("git 2.40", json.loads(out)["remedy"])
                else:
                    self.assertEqual((code, [d["sha"] for d in json.loads(out)["doubts"]]), (0, [first]), out)

    def test_the_two_ways_out_of_a_doubt(self):
        a = self.flow.spec("plan/101-a", {"a.txt": "a\n"})
        self.flow.hotfix({"m.txt": "m\n"})
        self.flow.copy(a["commit"], trailer=False)
        git(self.repo, "rm", "-q", "a.txt")
        self.flow.commit("fix: remove a")
        self.flow.push()
        self.flow.back_merge()
        with self.assertRaises(PromotionStop) as ctx:
            self.promote(["101"])
        self.assertEqual(ctx.exception.err["code"], "git-promotion-doubtful-spec")
        # on purpose, by hand
        git(self.repo, "checkout", "-q", "-b", "byhand", "origin/main")
        git(self.repo, "cherry-pick", "-x", "--allow-empty", "--keep-redundant-commits", a["commit"])
        self.assertEqual(trailers(self.repo, "origin/main..byhand"), [a["commit"]])
        # declared as already promoted
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "commit", "-q", "--allow-empty", "--no-verify", "-m",
            f"declare 101\n\n(cherry picked from commit {a['commit']})")
        self.flow.push()
        out = self.flow.inventory()
        self.assertEqual((out["specs"], out["doubtful"]), ([], []))

    def test_a_source_conflict_stops_and_resume_keeps_the_hotfix(self):
        a = self.flow.spec("plan/101-a", {"app.txt": "one\nfeature\n"})
        self.flow.hotfix({"app.txt": "one\nhotfix\n"})
        with self.assertRaises(PromotionStop) as ctx:
            self.promote(["101"])
        err = ctx.exception.err
        self.assertEqual((err["code"], err["files"], err["source"]),
                         ("git-promotion-conflict", ["app.txt"], a["commit"]))
        self.assertIn("feature", err["diff"])
        with self.assertRaises(PromotionStop) as ctx:
            promote(self.repo, SELECTIVE, FLOW, ["101"], "promo/1")
        self.assertEqual(ctx.exception.err["code"], "git-promotion-pick-in-progress")
        pathlib.Path(self.repo, "app.txt").write_text("one\nhotfix\nfeature\n", encoding="utf-8")
        git(self.repo, "add", "app.txt")
        out = promote(self.repo, SELECTIVE, FLOW, ["101"], "promo/1", resume=True)
        self.assertEqual([x["source"] for x in out["applied"]], [a["commit"]])
        self.assertIn("hotfix", pathlib.Path(self.repo, "app.txt").read_text(encoding="utf-8"))
        self.assertEqual(trailers(self.repo, "origin/main..promo/1"), [a["commit"]])
        again = promote(self.repo, SELECTIVE, FLOW, ["101"], "promo/1", resume=True)
        self.assertEqual((again["applied"], [s["reason"] for s in again["skipped"]]),
                         ([], ["already-applied"]))

    def test_resume_finishes_when_a_source_already_had_a_trailer(self):
        """Spec 2736: 102 took a commit of 101 with `cherry-pick -x`, and a later copy conflicts."""
        a = self.flow.spec("plan/101-a", {"a.txt": "a\n"})
        git(self.repo, "checkout", "-q", "-b", "plan/102-b", "develop~1")
        git(self.repo, "cherry-pick", "-x", a["commit"])
        self.flow.write("app.txt", "one\nfeature\n")
        self.flow.commit("plan/102-b: 1.2 work")
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "merge", "-q", "--no-ff", "--no-verify", "-m",
            "Merge pull request #2 from owner/plan/102-b", "plan/102-b")
        self.flow.hotfix({"app.txt": "one\nhotfix\n"})
        for n, specs in enumerate((["102"], ["101", "102"])):
            with self.subTest(specs=specs):
                name = f"promo/{n}"
                with self.assertRaises(PromotionStop) as ctx:
                    self.promote(specs, name=name)
                self.assertEqual(ctx.exception.err["code"], "git-promotion-conflict")
                self.flow.write("app.txt", "one\nhotfix\nfeature\n")
                promote(self.repo, SELECTIVE, FLOW, specs, name, resume=True)
                self.assertEqual((git(self.repo, "show", "HEAD:a.txt"), git(self.repo, "show", "HEAD:app.txt")),
                                 ("a\n", "one\nhotfix\nfeature\n"))
                self.assertEqual(promote(self.repo, SELECTIVE, FLOW, specs, name, resume=True)["applied"], [])

    def _generator(self) -> None:
        self.flow.write("regen.py", REGEN)
        self.flow.write("src/base.txt", "base\n")
        self.flow.write("gen/all.txt", "base\n")
        git(self.repo, "checkout", "-q", "main")
        self.flow.commit("add the generator")
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "merge", "-q", "--ff-only", "main")
        self.flow.push()

    def test_a_generated_only_conflict_is_regenerated_in_the_same_commit(self):
        self._generator()
        self.flow.spec("plan/101-a", {"src/a.txt": "alpha\n", "gen/all.txt": "alpha\nbase\n"})
        b = self.flow.spec("plan/102-b", {"src/b.txt": "beta\n",
                                          "gen/all.txt": "alpha\nbase\nbeta\n"})
        out = self.promote(["102"], GEN)
        self.assertEqual([(x["source"], x["regenerated"]) for x in out["applied"]],
                         [(b["commit"], True)])
        self.assertEqual(pathlib.Path(self.repo, "gen/all.txt").read_text(encoding="utf-8"),
                         "base\nbeta\n")
        self.assertEqual(git(self.repo, "status", "--porcelain").strip(), "")
        self.assertEqual(git(self.repo, "rev-list", "--count", "origin/main..HEAD").strip(), "1")
        self.assertIn("gen/all.txt", git(self.repo, "show", "--name-only", "--format=", "HEAD"))
        self.assertEqual(trailers(self.repo, "origin/main..HEAD"), [b["commit"]])

    def test_a_non_ascii_generated_conflict_is_resolved(self):
        self._generator()
        self.flow.write("gen/saída.txt", "base\n")
        git(self.repo, "checkout", "-q", "main")
        self.flow.commit("add a non-ASCII generated file")
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "merge", "-q", "--ff-only", "main")
        self.flow.push()
        a = self.flow.spec("plan/101-a", {"a.txt": "a\n", "gen/saída.txt": "feature\n"})
        self.flow.hotfix({"gen/saída.txt": "hotfix\n"})
        out = self.promote(["101"], GEN)
        self.assertEqual([x["source"] for x in out["applied"]], [a["commit"]])
        self.assertEqual(pathlib.Path(self.repo, "gen/saída.txt").read_text(encoding="utf-8"),
                         "hotfix\n")

    def test_a_generated_file_deleted_on_the_primary_stays_deleted(self):
        self._generator()
        self.flow.write("gen/old.txt", "base\n")
        git(self.repo, "checkout", "-q", "main")
        self.flow.commit("add a second generated file")
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "merge", "-q", "--ff-only", "main")
        self.flow.push()
        self.flow.spec("plan/101-a", {"a.txt": "a\n", "gen/old.txt": "feature\n"})
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "rm", "-q", "gen/old.txt")
        self.flow.commit("delete it on the primary")
        self.flow.push()
        self.promote(["101"], GEN)
        self.assertNotIn("gen/old.txt", git(self.repo, "ls-files"))
        self.assertFalse(pathlib.Path(self.repo, "gen/old.txt").exists())

    def test_a_generated_only_copy_that_regenerates_to_nothing_is_skipped(self):
        self._generator()
        a = self.flow.spec("plan/101-a", {"gen/all.txt": "hand edit\n"})
        out = self.promote(["101"], GEN)
        self.assertEqual((out["applied"], [(s["source"], s["reason"]) for s in out["skipped"]]),
                         ([], [(a["commit"], "empty")]))
        self.assertEqual(trailers(self.repo, "origin/main..HEAD"), [a["commit"]])
        self.assertEqual(out["skipped"][0]["declared"], git(self.repo, "rev-parse", "HEAD").strip())
        self.assertEqual(git(self.repo, "status", "--porcelain").strip(), "")
        again = promote(self.repo, GEN, FLOW, ["101"], "promo/1", resume=True)
        self.assertEqual(git(self.repo, "rev-list", "--count", "origin/main..HEAD").strip(), "1", again)
        # once the declaration reaches the primary, the spec leaves the list
        git(self.repo, "push", "-q", "origin", "promo/1:main")
        git(self.repo, "fetch", "-q", "origin")
        self.assertEqual(self.flow.inventory(GEN)["specs"], [])

    def test_every_resume_says_what_was_declared(self):
        self.flow.spec("plan/101-a", {"a.txt": "a\n"})
        self.flow.hotfix({"a.txt": "a\n", "h.txt": "h\n"})
        first = self.promote(["101"])["skipped"]
        self.assertEqual(first[0]["declared"], self.flow.head())
        for _ in range(2):
            again = promote(self.repo, SELECTIVE, FLOW, ["101"], "promo/1", resume=True)
            self.assertEqual(again["skipped"], first)

    def test_the_remedy_of_a_refused_declaration_resumes_the_promotion(self):
        a = self.flow.spec("plan/101-a", {"a.txt": "a\n"})
        self.flow.hotfix({"a.txt": "a\n", "h.txt": "BAD\n"})
        hook = pathlib.Path(self.repo, ".git", "hooks", "pre-commit")
        hook.write_text("#!/bin/sh\n! git grep --cached -q BAD\n", encoding="utf-8")
        hook.chmod(hook.stat().st_mode | stat.S_IXUSR)
        with self.assertRaises(PromotionStop) as ctx:
            self.promote(["101"])
        self.assertEqual(ctx.exception.err["code"], "git-promotion-hook-refused")
        self.assertIn("commit the fix on this branch", ctx.exception.err["remedy"])
        self.flow.write("h.txt", "good\n")
        git(self.repo, "commit", "-q", "-m", "fix: h")
        out = promote(self.repo, SELECTIVE, FLOW, ["101"], "promo/1", resume=True)
        self.assertEqual((out["skipped"][0]["source"], out["skipped"][0]["declared"]),
                         (a["commit"], self.flow.head()))

    def test_a_clean_copy_touching_generated_is_regenerated_by_amend(self):
        self._generator()
        a = self.flow.spec("plan/101-a", {"src/a.txt": "alpha\n", "gen/all.txt": "stale\n"})
        out = self.promote(["101"], GEN)
        self.assertTrue(out["applied"][0]["regenerated"])
        self.assertEqual(pathlib.Path(self.repo, "gen/all.txt").read_text(encoding="utf-8"),
                         "alpha\nbase\n")
        self.assertEqual(trailers(self.repo, "origin/main..HEAD"), [a["commit"]])

    def test_resume_redoes_a_regeneration_that_failed(self):
        self._generator()
        a = self.flow.spec("plan/101-a", {"src/a.txt": "alpha\n", "gen/all.txt": "stale\n"})
        broken = {"shared": {"git": {**GEN["shared"]["git"],
                                     "regenerate": f"{sys.executable} -c exit(3)"}}}
        for resume in (False, True):
            with self.subTest(resume=resume), self.assertRaises(PromotionStop) as ctx:
                if resume:
                    promote(self.repo, broken, FLOW, ["101"], "promo/1", resume=True)
                else:
                    self.promote(["101"], broken)
            self.assertEqual(ctx.exception.err["code"], "git-promotion-regenerate-failed")
        out = promote(self.repo, GEN, FLOW, ["101"], "promo/1", resume=True)
        self.assertEqual([(x["source"], x["regenerated"]) for x in out["applied"]],
                         [(a["commit"], True)])
        self.assertEqual(git(self.repo, "show", "HEAD:gen/all.txt"), "alpha\nbase\n")
        self.assertEqual(git(self.repo, "rev-list", "--count", "origin/main..HEAD").strip(), "1")
        head = self.flow.head()
        again = promote(self.repo, GEN, FLOW, ["101"], "promo/1", resume=True)
        self.assertEqual((again["applied"], self.flow.head()), ([], head))

    def test_a_target_hook_refusing_the_regenerated_content_stops(self):
        self._generator()
        hook = pathlib.Path(self.repo, ".git", "hooks", "pre-commit")
        hook.write_text("#!/bin/sh\nif git diff --cached -- gen | grep -q '^+alpha'; then\n"
                        "  echo 'pre-commit: alpha is not allowed' >&2; exit 1\nfi\n",
                        encoding="utf-8")
        hook.chmod(hook.stat().st_mode | stat.S_IXUSR)
        self.flow.spec("plan/101-a", {"src/a.txt": "alpha\n", "gen/all.txt": "stale\n"})
        with self.assertRaises(PromotionStop) as ctx:
            self.promote(["101"], GEN)
        err = ctx.exception.err
        self.assertEqual(err["code"], "git-promotion-hook-refused")
        self.assertIn("alpha is not allowed", err["output"])

    def test_resume_takes_the_staged_fix_after_a_hook_refusal_and_nothing_else(self):
        self._generator()
        hook = pathlib.Path(self.repo, ".git", "hooks", "pre-commit")
        hook.write_text("#!/bin/sh\n! git grep --cached -q BAD -- src\n", encoding="utf-8")
        hook.chmod(hook.stat().st_mode | stat.S_IXUSR)
        a = self.flow.spec("plan/101-a", {"src/a.txt": "BAD\n", "gen/all.txt": "stale\n"})
        with self.assertRaises(PromotionStop):
            self.promote(["101"], GEN)

        def refused(code="git-promotion-dirty"):
            with self.assertRaises(PromotionStop) as ctx:
                promote(self.repo, GEN, FLOW, ["101"], "promo/1", resume=True)
            self.assertEqual(ctx.exception.err["code"], code)

        source = pathlib.Path(self.repo, "src/a.txt")
        source.write_text("good\n", encoding="utf-8")
        refused()  # unstaged
        git(self.repo, "add", "src/a.txt")
        self.flow.write("README.md", "unrelated\n")
        refused()  # unrelated, staged
        git(self.repo, "restore", "--staged", "--worktree", "README.md")
        git(self.repo, "rm", "-q", "--cached", "src/a.txt")
        refused()  # a file of the commit left untracked
        source.write_text("BAD again\n", encoding="utf-8")
        git(self.repo, "add", "src/a.txt")
        refused("git-promotion-hook-refused")  # the hook still runs
        source.write_text("good\n", encoding="utf-8")
        git(self.repo, "add", "src/a.txt")
        out = promote(self.repo, GEN, FLOW, ["101"], "promo/1", resume=True)
        self.assertEqual([x["source"] for x in out["applied"]], [a["commit"]])
        self.assertEqual(git(self.repo, "show", "HEAD:src/a.txt"), "good\n")
        self.assertEqual(git(self.repo, "show", "HEAD:gen/all.txt"), "base\ngood\n")
        self.assertEqual(git(self.repo, "rev-list", "--count", "origin/main..HEAD").strip(), "1")
        self.assertEqual(git(self.repo, "status", "--porcelain").strip(), "")


class ResumeKeepsHistory(unittest.TestCase):
    """`--resume` rewrites only its own unpushed, unfinished copy at HEAD."""
    setUp = PromotionBranch.setUp
    promote = PromotionBranch.promote
    _generator = PromotionBranch._generator
    BROKEN = {"shared": {"git": {**GEN["shared"]["git"],
                                 "regenerate": f"{sys.executable} -c exit(3)"}}}

    def resume(self, cfg=GEN) -> dict:
        return promote(self.repo, cfg, FLOW, ["101"], "promo/1", resume=True)

    def build(self, cfg=GEN, files=None) -> None:
        self._generator()
        self.flow.spec("plan/101-a", files or {"src/a.txt": "alpha\n", "gen/all.txt": "stale\n"})
        if cfg is GEN:
            self.promote(["101"], cfg)
        else:
            with self.assertRaises(PromotionStop):
                self.promote(["101"], cfg)

    def on_top(self, path: str, text: str) -> str:
        self.flow.write(path, text)
        return self.flow.commit("human work")

    def push(self) -> None:
        git(self.repo, "push", "-q", "origin", "promo/1")

    def assert_untouched(self, head: str, cfg=GEN) -> None:
        self.assertEqual(self.resume(cfg)["applied"], [])
        self.assertEqual(self.flow.head(), head)

    def assert_refused(self) -> None:
        head = self.flow.head()
        with self.assertRaises(PromotionStop) as ctx:
            self.resume()
        self.assertEqual(ctx.exception.err["code"], "git-promotion-regenerate-unfinished")
        self.assertEqual((self.flow.head(), git(self.repo, "status", "--porcelain")), (head, ""))

    def test_a_finished_copy_survives_a_non_deterministic_generator(self):
        random = {"shared": {"git": {**GEN["shared"]["git"], "regenerate":
                  f"{sys.executable} -c \"import uuid;open('gen/all.txt','w').write(uuid.uuid4().hex)\""}}}
        self._generator()
        self.flow.spec("plan/101-a", {"src/a.txt": "alpha\n", "gen/all.txt": "stale\n"})
        self.promote(["101"], random)
        self.push()
        self.assert_untouched(self.flow.head(), random)

    def test_human_commits_on_a_finished_copy_stay(self):
        for path, pushed in (("src/human.txt", True), ("gen/all.txt", True), ("gen/all.txt", False)):
            with self.subTest(path=path, pushed=pushed):
                self.setUp()
                self.build()
                if pushed:
                    self.push()
                head = self.on_top(path, "by hand\n")
                self.assert_untouched(head)
                self.assertEqual(git(self.repo, "show", f"HEAD:{path}"), "by hand\n")

    def test_an_unfinished_copy_under_a_human_commit_refuses_until_output_is_on_top(self):
        self.build(self.BROKEN)
        head = self.on_top("src/human.txt", "by hand\n")
        self.assert_refused()
        subprocess.run([sys.executable, "regen.py"], cwd=self.repo, check=True)
        git(self.repo, "add", "gen")
        self.flow.commit("regenerate")
        self.assert_untouched(self.flow.head())
        git(self.repo, "merge-base", "--is-ancestor", head, "HEAD")

    def test_a_pushed_unfinished_copy_refuses(self):
        self.build(self.BROKEN)
        self.push()
        self.assert_refused()

    def test_without_the_marker_nothing_is_rewritten(self):
        self.build(self.BROKEN)
        pathlib.Path(self.repo, ".git", "quenching-promotion", "promo%2F1").unlink()
        self.assert_untouched(self.flow.head())

    def test_resume_never_drops_a_copy_that_regenerates_to_nothing(self):
        self.build(self.BROKEN, {"gen/all.txt": "hand edit\n"})
        self.resume()
        self.assertEqual(git(self.repo, "rev-list", "--count", "origin/main..HEAD").strip(), "1")


class Command(unittest.TestCase):
    def test_the_cli_builds_the_branch_and_refuses_with_exit_2(self):
        flow = Flow(self)
        flow.declare(SELECTIVE)
        git(flow.repo, "add", ".agents/quenching.json")
        git(flow.repo, "checkout", "-q", "main")
        flow.commit("declare")
        git(flow.repo, "checkout", "-q", "develop")
        git(flow.repo, "merge", "-q", "--ff-only", "main")
        flow.push()
        a = flow.spec("plan/101-a", {"a.txt": "a\n"})
        git(flow.repo, "checkout", "-q", "develop")

        def run(*argv):
            proc = subprocess.run([sys.executable, CQ, "git", "promotion-branch", *argv, "--json"],
                                  cwd=flow.repo, capture_output=True, text=True, encoding="utf-8")
            return proc.returncode, json.loads(proc.stdout)

        code, out = run("--specs", "101", "--name", "promo/x")
        self.assertEqual((code, [x["source"] for x in out["applied"]]), (0, [a["commit"]]))
        code, out = run("--specs", "101", "--name", "promo/x")
        self.assertEqual((code, out["code"]), (2, "git-promotion-branch-exists"))


if __name__ == "__main__":
    unittest.main()
