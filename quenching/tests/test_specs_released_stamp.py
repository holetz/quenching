"""`released.date` is refused while the promotion inventory still lists the spec (spec 3304), over a
throwaway repository with the real verbs: conflict, discard, resume, merge, stamp."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.specs import mcp
from test_git_inventory import CQ, SELECTIVE, Flow, git

DAY = "2026-07-01"


class StampRepo(unittest.TestCase):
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


class Stamp(StampRepo):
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

    def test_the_remote_of_the_promotion_is_the_one_asked(self):
        spec = self.new("fork")
        fork = self.flow.bare + ".fork"
        subprocess.run(["git", "init", "--quiet", "--bare", fork], check=True)
        git(self.repo, "remote", "add", "fork", fork)
        self.flow.spec(f"plan/{spec}-a", {"a.txt": "a\n"})
        git(self.repo, "push", "-q", "fork", "main", "develop")
        git(self.repo, "push", "-q", "origin", "+develop:main")   # only origin's primary has it
        argv = ("specs", "record", spec, "released", f"--set=date={DAY}")
        code, said = self.cq(*argv, "--remote", "fork")
        self.assertEqual((code, said["code"]), (2, "sp-released-not-on-primary"), said)
        payload, failed = mcp.call_tool("specs_record", {
            "spec": spec, "name": "released", "fields": {"date": DAY}, "remote": "fork"}, self.repo)
        self.assertEqual((failed, payload["code"]), (True, "sp-released-not-on-primary"), payload)
        self.assertIsNone(self.released(spec))
        git(self.repo, "push", "-q", "fork", "develop:main")
        git(self.repo, "push", "-q", "origin", "+develop~1:main")   # now only the fork's has it
        self.assertEqual(self.cq(*argv, "--remote", "fork")[0], 0)

    def test_the_remote_is_refused_on_another_record(self):
        spec = self.new("other")
        code, said = self.cq("specs", "record", spec, "priority", "--set=complexity=low",
                             "--remote", "fork")
        self.assertEqual((code, said["code"]), (2, "sp-record-remote-not-released"), said)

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


if __name__ == "__main__":
    unittest.main()
