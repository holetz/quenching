"""`released.date` is refused while the promotion inventory still lists the spec (spec 3304), over a
throwaway repository with the real verbs: conflict, discard, resume, merge, stamp."""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.specs import mcp
from test_git_inventory import CQ, SELECTIVE, Flow, git

DAY = "2026-07-01"


class Store(unittest.TestCase):
    def setUp(self):
        self.flow = Flow(self)
        self.repo = self.flow.repo
        self.declare(SELECTIVE)

    def declare(self, cfg: dict) -> None:
        self.flow.declare(cfg)
        git(self.repo, "add", ".agents")
        self.flow.commit("config")
        git(self.repo, "branch", "-f", "develop", "main")
        self.flow.push()

    def cq(self, *argv: str) -> tuple[int, dict]:
        proc = subprocess.run([sys.executable, CQ, *argv, "--json"], cwd=self.repo,
                              capture_output=True, text=True, encoding="utf-8",
                              env={**os.environ, "QUENCHING_AGENT": "1"})
        self.assertTrue(proc.stdout.strip(), proc.stderr)
        return proc.returncode, json.loads(proc.stdout)

    def new(self, name: str) -> str:
        code, said = self.cq("specs", "new", name, "--title", name)
        self.assertEqual(code, 0, said)
        return str(said["id"])

    def stamp(self, spec: str, **fields) -> tuple[int, dict]:
        return self.cq("specs", "record", spec, "released",
                       *(f"--set={k}={v}" for k, v in {"date": DAY, **fields}.items()))

    def released(self, spec: str):
        return self.cq("specs", "record", spec, "released")[1]["value"]

    def promote(self, *specs: str, extra: tuple = (), code: int = 0) -> dict:
        got, said = self.cq("git", "promotion-branch", "--specs", ",".join(specs),
                            "--name", "promo/1", *extra)
        self.assertEqual(got, code, said)
        return said

    def land(self) -> None:
        """The promotion branch reaches the primary, as its merged PR would."""
        git(self.repo, "push", "-q", "origin", "promo/1:main")

    def discard(self) -> tuple[str, str]:
        """A spec stopped on a conflict with a hotfix and resolved to nothing, promoted beside
        another; the branch merged. Returns `(discarded, beside)`."""
        gone, beside = self.new("gone"), self.new("beside")
        self.flow.spec(f"plan/{gone}-a", {"app.txt": "one\nfeature\n"})
        self.flow.spec(f"plan/{beside}-b", {"b.txt": "b\n"})
        self.flow.hotfix({"app.txt": "one\nhotfix\n"})
        self.promote(gone, beside, code=2)
        git(self.repo, "checkout", "--ours", "--", "app.txt")
        git(self.repo, "add", "app.txt")
        self.assertEqual(self.promote(gone, beside, extra=("--resume",))["discarded"], [gone])
        self.land()
        return gone, beside


class Stamp(Store):
    def test_a_discarded_spec_is_refused_and_nothing_is_written(self):
        gone, beside = self.discard()
        code, said = self.stamp(gone)
        self.assertEqual((code, said["code"]), (2, "sp-released-not-on-primary"), said)
        self.assertIn(gone, said["message"])
        self.assertIsNone(self.released(gone))
        payload, failed = mcp.call_tool(
            "specs_record", {"spec": gone, "name": "released", "fields": {"date": DAY}}, self.repo)
        self.assertEqual((failed, payload["code"]), (True, "sp-released-not-on-primary"), payload)
        self.assertEqual(self.stamp(beside)[0], 0)   # promoted beside the discarded one
        self.promote(gone, extra=("--resume", "--delivered", gone, "--by", "human-in-context"))
        self.land()
        self.assertEqual(self.stamp(gone)[0], 0)
        self.assertEqual(self.released(gone)["date"], DAY)

    def test_a_version_is_added_with_a_leftover_listed_and_a_new_date_is_refused(self):
        spec = self.new("leftover")
        first = self.flow.spec(f"plan/{spec}-a", {"a.txt": "a\n"})
        self.flow.copy(first["commit"])
        self.assertEqual(self.stamp(spec)[0], 0)
        self.flow.spec(f"plan/{spec}-b", {"later.txt": "later\n"})
        self.assertEqual(self.stamp(spec, version="1.0.0")[0], 0)
        self.assertEqual(self.stamp(spec, date="2026-08-01")[1]["code"], "sp-released-not-on-primary")
        self.assertEqual(self.released(spec), {"date": DAY, "version": "1.0.0"})

    def test_an_empty_commit_under_a_14_0_0_record_opens_no_way_to_the_stamp(self):
        spec = self.new("older")
        self.flow.spec(f"plan/{spec}-a", {"app.txt": "one\nfeature\n"})
        self.flow.hotfix({"app.txt": "one\nhotfix\n"})
        self.promote(spec, code=2)
        record = os.path.join(self.repo, ".git", "quenching-promotion", "promo%2F1")
        with open(record, encoding="utf-8") as fh:
            cut = json.load(fh)["cut"]
        with open(record, "w", encoding="utf-8") as fh:   # as release 14.0.0 writes it
            json.dump({"cut": cut, "empty": [], "unfinished": None}, fh)
        git(self.repo, "checkout", "--ours", "--", "app.txt")
        git(self.repo, "add", "app.txt")
        git(self.repo, "commit", "-q", "--no-verify", "--allow-empty", "--no-edit")
        said = self.promote(spec, extra=("--resume",), code=2)
        self.assertEqual(said["code"], "git-promotion-discarded", said)
        self.assertEqual(self.stamp(spec)[1]["code"], "sp-released-not-on-primary")
        self.assertIsNone(self.released(spec))
        self.promote(spec, extra=("--resume", "--delivered", spec, "--by", "human-in-context"))
        self.land()
        self.assertEqual(self.stamp(spec)[0], 0)

    def test_selective_with_no_integration_branch_is_unread(self):
        self.declare({"shared": {"git": {"releaseBranch": "main", "promotion": "selective"}}})
        spec = self.new("misdeclared")
        code, said = self.stamp(spec)
        self.assertEqual((code, said["code"], said["cause"]),
                         (2, "sp-released-unread", "git-promotion-needs-integration"), said)
        self.assertIsNone(self.released(spec))

    def test_what_cannot_be_read_refuses(self):
        spec = self.new("unread")
        os.rename(self.flow.bare, self.flow.bare + ".away")
        code, said = self.stamp(spec)
        self.assertEqual((code, said["code"]), (2, "sp-released-unread"), said)

    def test_a_hotfix_stamps(self):
        spec = self.new("hotfix")
        self.flow.hotfix({"a.txt": "a\n"}, f"hotfix/{spec}-a: fix")
        self.assertEqual(self.stamp(spec)[0], 0)

    def test_the_merge_promotion_and_the_trunk_flow_stamp(self):
        for cfg in ({"shared": {"git": {"integrationBranch": "develop", "releaseBranch": "main"}}},
                    {}):
            with self.subTest(cfg=cfg):
                self.setUp()
                self.declare(cfg)
                spec = self.new("merge")
                self.flow.spec(f"plan/{spec}-a", {"a.txt": "a\n"})   # not on the primary
                self.assertEqual(self.stamp(spec)[0], 0)


class Named(Store):
    """The stamp asked of the remote the caller names (spec 3316). `up` is a second remote; the ten
    inputs that failed on repair 3308 are the tests marked r1 and r2."""

    def up(self, *branches: str) -> None:
        git(self.repo, "push", "-q", "-f", "up", *(branches or ("main", "develop")))
        git(self.repo, "fetch", "-q", "up")

    def upstream(self, files: dict[str, str] | None = None) -> str:
        """A spec merged on the integration branch of `origin` and of `up`, on no primary."""
        bare = os.path.join(self.flow.root, "up.git")
        git(self.flow.root, "init", "-q", "--bare", "-b", "main", bare)
        git(self.repo, "remote", "add", "up", bare)
        spec = self.new("upstream")
        self.source = self.flow.spec(f"plan/{spec}-a", files or {"a.txt": "a\n"})["commit"]
        self.up()
        return spec

    def two(self, publish: bool = True) -> tuple[str, str]:
        """`a` carried by `promo/up`, not merged; `b` merged later, on `up` too with `publish`."""
        a, b = self.upstream(), self.new("b")
        self.flow.spec(f"plan/{b}-b", {"b.txt": "b\n"})
        if publish:
            self.up("develop")
        self.promote_on(a, "up", merged=False)
        return a, b

    def branch(self, specs: str, remote: str, name: str = "promo/up", *extra: str) -> tuple[int, dict]:
        return self.cq("git", "promotion-branch", "--specs", specs, "--name", name,
                       "--remote", remote, *extra)

    def promote_on(self, spec: str, remote: str, name: str = "promo/up", merged: bool = True) -> None:
        code, said = self.branch(spec, remote, name)
        self.assertEqual(code, 0, said)
        if merged:
            self.land_on(remote, name)

    def land_on(self, remote: str, name: str = "promo/up") -> None:
        git(self.repo, "push", "-q", remote, f"{name}:main")

    def ask(self, spec: str, remote: str | None = "up") -> tuple[int, dict]:
        return self.cq("specs", "record", spec, "released", f"--set=date={DAY}",
                       *([f"--remote={remote}"] if remote is not None else []))

    def stamped(self, spec: str, remote: str | None = "up") -> None:
        code, said = self.ask(spec, remote)
        self.assertEqual(code, 0, said)
        self.assertEqual(self.released(spec)["date"], DAY)

    def refused(self, spec: str, remote: str | None = "up",
                code: str = "sp-released-not-on-primary") -> dict:
        got, said = self.ask(spec, remote)
        self.assertEqual((got, said.get("code")), (2, code), said)
        self.assertIsNone(self.released(spec))
        return said

    def on_up(self, *argv: str) -> None:
        """One git command on a checkout of `up/main`, pushed back there."""
        git(self.repo, "checkout", "-q", "--detach", "up/main")
        git(self.repo, *argv)
        git(self.repo, "push", "-q", "up", "HEAD:main")
        git(self.repo, "fetch", "-q", "up")

    def test_the_named_remote_is_asked_and_origin_without_it(self):
        spec = self.upstream()
        self.promote_on(spec, "up")
        for remote in (None, "origin"):
            said = self.refused(spec, remote)
            self.assertNotIn("remote", said)
            self.assertIn("--remote <name>", said["message"])
        self.stamped(spec)

    def test_the_tool_takes_the_remote_for_released_alone(self):
        spec = self.upstream()
        self.promote_on(spec, "up")

        def call(name: str, **more):
            return mcp.call_tool("specs_record", {"spec": spec, "name": name, **more}, self.repo)

        day = {"date": DAY}
        self.assertEqual(call("released", fields=day)[0]["code"], "sp-released-not-on-primary")
        for name, more in (("reviewed", {"fields": day}), ("approved", {"by": "session"}),
                           ("approved", {"revoke": "why"})):
            payload, failed = call(name, remote="up", **more)
            self.assertTrue(failed, payload)
            self.assertIn("`remote` goes only with `released`", json.dumps(payload))
        payload, failed = call("released", fields=day, remote="up")
        self.assertFalse(failed, payload)

    def test_the_remote_with_another_record_or_nothing_to_set_is_refused(self):
        spec = self.new("flag")
        for argv in (("reviewed", f"--set=date={DAY}"), ("released",)):
            code, said = self.cq("specs", "record", spec, *argv, "--remote=up")
            self.assertEqual((code, said["code"]), (2, "sp-record-remote"), said)

    def test_a_remote_that_lacks_the_spec_refuses_though_origin_has_it(self):
        spec = self.upstream()
        self.promote_on(spec, "origin", "promo/origin")
        said = self.refused(spec)
        self.assertEqual(said["remote"], "up")
        self.assertIn("`up/main`", said["message"])
        self.assertIn("--remote <name>", said["remedy"])
        self.stamped(spec, None)

    def test_a_name_this_clone_has_no_remote_for_is_unread(self):
        spec = self.upstream()
        self.promote_on(spec, "up")
        git(self.repo, "remote", "remove", "up")
        for name in ("up", "", "--all", os.path.join(self.flow.root, "up.git")):
            with self.subTest(name=name):
                self.assertIn("--remote <name>", self.refused(spec, name, "sp-released-unread")["remedy"])

    def test_a_remote_that_cannot_be_read_is_unread(self):
        spec = self.upstream()
        self.promote_on(spec, "up")
        bare = os.path.join(self.flow.root, "up.git")
        os.rename(bare, bare + ".away")
        self.assertIn("git fetch up failed", self.refused(spec, "up", "sp-released-unread")["message"])
        os.rename(bare + ".away", bare)
        git(self.repo, "update-ref", "-d", "refs/remotes/up/develop")
        said = self.refused(spec, "up", "sp-released-unread")
        self.assertNotIn("origin", said["message"])
        self.assertIn("git fetch up", said["remedy"])

    def test_the_suggested_commands_quote_the_name_of_the_remote(self):
        spec = self.upstream()
        git(self.repo, "remote", "rename", "up", "u$(id)")
        self.assertIn("cq git inventory --remote 'u$(id)'", self.refused(spec, "u$(id)")["message"])
        git(self.repo, "update-ref", "-d", "refs/remotes/u$(id)/develop")
        self.assertIn("git fetch 'u$(id)'", self.refused(spec, "u$(id)", "sp-released-unread")["remedy"])

    def test_r1_1_a_spec_up_never_had_is_refused_on_both(self):
        _a, b = self.two(publish=False)
        self.branch(b, "origin", "promo/up", "--resume")
        self.land_on("up")
        self.refused(b)
        self.refused(b, None)

    def test_r1_2_a_refused_resume_with_another_spec_changes_nothing(self):
        a, b = self.two()
        self.branch(b, "up", "promo/up", "--resume")
        self.refused(a)
        self.land_on("up")
        self.stamped(a)
        self.refused(b)

    def test_r1_3_a_resume_naming_fewer_specs_keeps_the_others(self):
        self.upstream()
        gone, beside = self.new("gone"), self.new("beside")
        self.flow.spec(f"plan/{gone}-a", {"app.txt": "one\nfeature\n"})
        self.flow.spec(f"plan/{beside}-b", {"b.txt": "b\n"})
        self.flow.hotfix({"app.txt": "one\nhotfix\n"})
        self.up()
        self.branch(f"{gone},{beside}", "up")
        git(self.repo, "checkout", "--ours", "--", "app.txt")
        git(self.repo, "add", "app.txt")
        self.branch(f"{gone},{beside}", "up", "promo/up", "--resume")
        self.land_on("up")
        self.refused(gone)
        self.branch(gone, "up", "promo/up", "--resume", "--delivered", gone, "--by", "human-in-context")
        self.land_on("up")
        self.stamped(beside)
        self.stamped(gone)

    def test_r1_4_and_r2_2_the_remote_of_the_landing_decides_not_the_record(self):
        for landed, other in (("up", None), (None, "up")):
            with self.subTest(landed=landed):
                self.setUp()
                spec = self.upstream()
                self.promote_on(spec, "up", merged=False)
                self.branch(spec, landed or "origin", "promo/up", "--resume")
                self.land_on(landed or "origin")
                self.refused(spec, other)
                self.stamped(spec, landed)

    def test_r1_5_a_cut_that_failed_on_up_leaves_origin_as_it_was(self):
        spec = self.upstream()
        self.promote_on(spec, "origin", "promo/origin")
        self.assertEqual(self.branch(spec, "up", "promo/origin/x")[0], 2)
        self.refused(spec)
        self.stamped(spec, None)

    def test_r1_6_the_name_of_the_branch_does_not_matter(self):
        spec = self.upstream()
        self.promote_on(spec, "up", "promo/up.tmp")
        self.stamped(spec)

    def test_r2_1_a_spec_left_out_on_up_and_copied_to_origin_by_hand(self):
        a, b = self.two()
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "branch", "-q", "-D", "promo/up")
        self.promote_on(b, "up")
        self.flow.copy(self.source)
        self.refused(a)
        self.stamped(a, None)

    def test_r2_3_an_integration_branch_rewritten_and_promoted_again(self):
        spec = self.upstream()
        self.promote_on(spec, "up", merged=False)
        git(self.repo, "checkout", "-q", "-B", "develop", "main")
        self.flow.spec(f"plan/{spec}-c", {"a.txt": "a2\n"})
        self.up("develop")
        git(self.repo, "branch", "-q", "-D", "promo/up")
        self.promote_on(spec, "up")
        self.stamped(spec)

    def test_r2_4_a_landed_copy_is_evidence_after_the_integration_restarts(self):
        spec = self.upstream()
        self.promote_on(spec, "up")
        git(self.repo, "push", "-q", "-f", "up", "promo/up:develop")
        self.stamped(spec)

    def test_a_copy_of_one_commit_is_not_the_whole_spec(self):
        """`up` never merged the spec, so `origin` says it has two commits."""
        spec = self.upstream()
        self.flow.spec(f"plan/{spec}-b", {"b.txt": "b\n"})
        self.up("main:develop")
        self.on_up("cherry-pick", "-x", self.source)
        self.assertIn("`up/main` lacks", self.refused(spec)["message"])
        self.on_up("cherry-pick", "-x", f"plan/{spec}-b")
        self.stamped(spec)

    def commits(self, spec: str, *subjects: str) -> list[str]:
        """The commits of `plan/<spec>-w`, cut from develop, one file each, merged nowhere."""
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "checkout", "-q", "-b", f"plan/{spec}-w")
        shas = []
        for at, subject in enumerate(subjects):
            self.flow.write(f"w{at}.txt", f"{at}\n")
            shas.append(self.flow.commit(subject.format(spec)))
        return shas

    def merge(self, spec: str, what: str | None = None, message: str | None = None) -> str:
        """`what`, else the work branch, merged into develop by a merge that names the spec."""
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "merge", "-q", "--no-ff", "--no-verify", "-m",
            message or f"Merge pull request #1 from owner/plan/{spec}-w", what or f"plan/{spec}-w")
        self.flow.push()
        self.up("develop")
        return self.flow.head()

    def fast_forward(self, spec: str) -> None:
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "merge", "-q", "--ff-only", f"plan/{spec}-w")
        self.flow.push()
        self.up("develop")

    def pick(self, *shas: str) -> None:
        self.on_up("cherry-pick", "-x", "--allow-empty", "--keep-redundant-commits", *shas)

    def begin(self, name: str) -> str:
        self.setUp()
        self.upstream()
        return self.new(name)

    def redone(self, name: str) -> tuple[str, list[str]]:
        """A spec merged with its work, the back-out and an identical redo."""
        spec = self.begin(name)
        one, = self.commits(spec, "plan/{}-w: 1.1 work")
        git(self.repo, "revert", "--no-edit", one)
        back = self.flow.head()
        self.flow.write("w0.txt", "0\n")
        redo = self.flow.commit(f"plan/{spec}-w: 1.1 work")
        self.merge(spec)
        return spec, [one, back, redo]

    def test_a_back_out_without_its_redo_is_refused(self):
        for how in ("copied", "merged", "elsewhere"):
            with self.subTest(how=how):
                spec, (one, back, redo) = self.redone(how)
                if how == "copied":
                    self.pick(one, back)
                else:
                    self.on_up("merge", "-q", "--no-ff", "-m", "bring a part", back)
                if how == "elsewhere":   # only `origin` says what the spec is
                    self.up("main:develop")
                self.refused(spec)
                if how == "copied":   # beside a merge the inventory doubts the redo: it undoes the back-out
                    self.pick(redo)
                    self.stamped(spec)

    def test_a_spec_that_backs_out_its_own_work_is_whole(self):
        for how in ("merged", "copied"):
            with self.subTest(how=how):
                spec, shas = self.redone(how)
                if how == "merged":
                    self.up("develop:main")
                else:
                    self.pick(*shas)
                self.stamped(spec)

    def test_its_back_out_brought_a_second_time_undoes_the_redo(self):
        for how in ("merged", "copied"):
            with self.subTest(how=how):
                spec, shas = self.redone(how)
                if how == "merged":
                    self.up("develop:main")
                else:
                    self.pick(*shas)
                self.pick(shas[1])
                self.refused(spec)

    def test_a_named_merge_that_reverts_an_earlier_one_undoes_it(self):
        """A provider writes the work item on the PR of a revert too."""
        for how in ("merged", "copied"):
            with self.subTest(how=how):
                spec = self.begin(how)
                one, = self.commits(spec, "plan/{}-w: 1.1 work")
                self.merge(spec)
                git(self.repo, "checkout", "-q", "-b", "undo", "develop")
                git(self.repo, "revert", "--no-edit", one)
                back = self.flow.head()
                self.merge(spec, "undo", f"Merged PR 2: undo\n\nRelated work items: #{spec}")
                if how == "merged":
                    self.up("develop:main")
                else:
                    self.pick(one, back)
                self.assertIn(f"lacks {one[:9]}", self.refused(spec)["message"])

    def test_a_fast_forwarded_spec_is_refused_whole_or_not(self):
        for second in ("plan/{}-w: 1.2 more", "a subject of no spec"):
            for kept in (True, False):
                with self.subTest(second=second, kept=kept):
                    spec = self.begin("ff")
                    one, _two = self.commits(spec, "plan/{}-w: 1.1 work", second)
                    self.fast_forward(spec)
                    if not kept:
                        git(self.repo, "branch", "-q", "-D", f"plan/{spec}-w")
                    self.pick(one)
                    self.assertIn("no merge commit that names it", self.refused(spec)["message"])
                    self.up("develop:main")
                    self.refused(spec)

    def test_a_merge_into_the_work_branch_proves_nothing_after_a_fast_forward(self):
        for message in ("Merge branch 'plan/{0}-w' of host:repo into plan/{0}-w", "plan/{0}-w: sync"):
            with self.subTest(message=message):
                spec = self.begin("pulled")
                one, two = self.commits(spec, "plan/{}-w: 1.1 work", "plan/{}-w: 1.2 more")
                git(self.repo, "checkout", "-q", "-b", "far", one)
                self.flow.write("far.txt", "far\n")
                far = self.flow.commit(f"plan/{spec}-w: 1.3 far")
                git(self.repo, "checkout", "-q", f"plan/{spec}-w")
                git(self.repo, "merge", "-q", "--no-ff", "--no-verify", "-m", message.format(spec), far)
                self.fast_forward(spec)
                self.pick(far)
                self.refused(spec)

    def test_a_named_merge_under_one_that_names_nothing_proves_nothing(self):
        spec = self.begin("part")
        one, two = self.commits(spec, "plan/{}-w: 1.1 work", "plan/{}-w: 1.2 more")
        git(self.repo, "checkout", "-q", "-b", "topic", "develop")
        git(self.repo, "merge", "-q", "--no-ff", "-m", f"Merge pull request #1 from owner/plan/{spec}-w", one)
        git(self.repo, "cherry-pick", two)
        self.merge(spec, "topic", "Merge pull request #2 from owner/topic")
        self.up("main:develop")   # only `origin` has it
        self.pick(one)
        self.assertIn("no merge commit that names it", self.refused(spec)["message"])

    def test_a_spec_merged_nowhere_is_refused(self):
        spec = self.begin("loose")
        one, two = self.commits(spec, "plan/{}-w: 1.1 work", "a subject of no spec")
        for sha in (one, two):
            self.pick(sha)
            self.refused(spec)

    def test_one_of_two_merged_commits_is_refused_until_the_other_comes(self):
        for elsewhere in (False, True):
            with self.subTest(elsewhere=elsewhere):
                spec = self.begin("two")
                one, two = self.commits(spec, "plan/{}-w: 1.1 work", "a subject of no spec")
                self.merge(spec)
                if elsewhere:
                    self.up("main:develop")
                self.pick(one)
                self.refused(spec)
                self.pick(two)
                self.stamped(spec)

    def test_the_whole_spec_beside_a_branch_that_never_merged(self):
        for how in ("merged", "copied", "the merge copied"):
            with self.subTest(how=how):
                spec = self.begin("beside")
                shas = self.commits(spec, "plan/{}-w: 1.1 work", "plan/{}-w: 1.2 more")
                merge = self.merge(spec)
                git(self.repo, "checkout", "-q", "-b", f"plan/{spec}-other", "develop")
                self.flow.write("other.txt", "other\n")
                self.flow.commit(f"plan/{spec}-other: 1.3 never merged")
                if how == "merged":
                    self.on_up("merge", "-q", "--no-ff", "--no-verify", "-m",
                               f"Merge pull request #1 from owner/plan/{spec}-w", f"plan/{spec}-w")
                elif how == "copied":
                    self.pick(*shas)
                else:
                    self.on_up("cherry-pick", "-x", "-m", "1", merge)
                self.stamped(spec)

    def test_a_copy_that_left_a_file_out_is_not_the_commit(self):
        for of_merge in (False, True):
            with self.subTest(of_merge=of_merge):
                spec = self.begin("half")
                git(self.repo, "checkout", "-q", "-b", f"plan/{spec}-w", "develop")
                self.flow.write("x.txt", "x\n")
                self.flow.write("y.txt", "y\n")
                sha = self.flow.commit(f"plan/{spec}-w: 1.1 work")
                merge = self.merge(spec)
                self.up("main:develop")   # only `origin` says what the spec is
                self.on_up("cherry-pick", "-x", *(["-m", "1", merge] if of_merge else [sha]))
                git(self.repo, "rm", "-q", "y.txt")
                git(self.repo, "commit", "-q", "--no-verify", "--amend", "--no-edit")
                git(self.repo, "push", "-q", "-f", "up", "HEAD:main")
                self.assertIn(f"lacks {sha[:9]}", self.refused(spec)["message"])

    def test_the_declaration_the_refusal_teaches_settles_it(self):
        spec = self.begin("told")
        one, two = self.commits(spec, "plan/{}-w: 1.1 work", "plan/{}-w: 1.2 more")
        self.merge(spec)
        self.up("main:develop")
        self.pick(one)
        self.on_up("revert", "--no-edit", "HEAD")
        remedy = self.refused(spec)["remedy"]
        self.on_up(*shlex.split(remedy.split("`git ")[1].split("`")[0]))
        self.stamped(spec)

    def test_a_refusal_about_origin_names_the_flag_only_beside_another_remote(self):
        spec = self.new("alone")
        self.flow.spec(f"plan/{spec}-a", {"a.txt": "a\n"})
        alone = self.refused(spec, None)
        self.assertNotIn("--remote", json.dumps(alone))
        git(self.repo, "remote", "add", "up", self.flow.bare)
        beside = self.refused(spec, None)
        self.assertTrue(beside["message"].startswith(alone["message"]))
        self.assertIn("--remote <name>", beside["message"][len(alone["message"]):])
        self.assertEqual({**beside, "message": ""}, {**alone, "message": ""})

    def test_a_copy_reverted_on_up_is_no_evidence_until_the_revert_is_undone(self):
        spec = self.upstream()
        self.flow.back_merge()
        self.promote_on(spec, "up")
        git(self.repo, "fetch", "-q", "up")
        git(self.repo, "push", "-q", "-f", "up", "up/main:develop", "up/main:refs/heads/kept")
        self.on_up("revert", "--no-edit", "up/main")
        self.refused(spec)
        self.on_up("revert", "--no-edit", "up/main")
        self.stamped(spec)

    def test_a_copy_with_another_subject_is_known_by_its_source(self):
        spec = self.upstream()
        self.on_up("cherry-pick", "-n", self.source)
        self.on_up("commit", "-q", "--no-verify", "-m", "bring it",
                   "-m", f"(cherry picked from commit {self.source})")
        self.stamped(spec)

    def test_a_spec_merged_on_the_primary_of_up_is_there(self):
        spec = self.upstream()
        self.on_up("merge", "-q", "--no-ff", "--no-verify", "-m",
                   f"Merge pull request #1 from owner/plan/{spec}-a", f"plan/{spec}-a")
        self.stamped(spec)

    def test_the_whole_branch_promotion_asks_no_remote(self):
        self.declare({"shared": {"git": {"integrationBranch": "develop", "releaseBranch": "main"}}})
        self.stamped(self.new("merge"), "up")


if __name__ == "__main__":
    unittest.main()
