"""`cq git release steps|confirm|step` (spec 3306): what runs once a release or a hotfix is deployed,
over throwaway repositories, a real `origin` and an in-memory store."""
from __future__ import annotations

import json
import os
import pathlib
import sys
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.git import after_deploy
from test_git_inventory import git
from test_git_release_status import INTEGRATION, Release

STAGE = "after-deploy"
ANNOUNCE = {"name": "announce", "preview": "tell --dry-run {sha}", "apply": "tell {kind} {sha}"}


def steps_file(*names: str) -> str:
    return json.dumps({"version": 1, "steps": [
        {"name": name, "preview": f"{name} --dry-run", "apply": f"{name} --for {{id}}"} for name in names]})


class AfterDeploy(Release):
    """The deploy is a file outside the repository: `confirm` ends 0 once it is there."""

    def setUp(self):
        super().setUp()
        self.deployed = pathlib.Path(self.flow.root, "deployed")
        self.results = pathlib.Path(self.flow.root, "results.json")
        self.script = pathlib.Path(self.flow.root, "target.py")
        self.script.write_text(
            "import os, sys\n"
            "if sys.argv[1] == 'confirm':\n"
            f"    sys.exit(0 if os.path.exists({str(self.deployed)!r}) else 'not there yet')\n"
            f"print(open({str(self.results)!r}).read())\n", encoding="utf-8")

    def command(self, what: str) -> str:
        return f"'{sys.executable}' '{self.script}' {what}"

    def declare(self, block: dict | None = None, *, git_flow: dict | None = None, **release) -> None:
        """The configuration as a commit of `develop`, where the release will take it from."""
        after = {"confirm": self.command("confirm {sha}"), "steps": [ANNOUNCE],
                 "specSteps": "ops/{id}.json", **(block or {})}
        self.flow.direct({".agents/quenching.json": json.dumps({
            "shared": {"git": git_flow or INTEGRATION},
            "specs": {"release": {"afterDeploy": after, **release}}})}, "chore: declare the steps")

    def promote(self) -> str:
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "merge", "-q", "--no-ff", "--no-verify", "-m", "Merge branch 'develop'", "develop")
        self.flow.push()
        return self.flow.head("main")

    def verb(self, *argv: str, spec: str | None = None, code: int = 0) -> dict:
        got, payload = self.cq("release", *argv, *(["--spec", spec] if spec else []))
        self.assertEqual(code, got, payload)
        return payload

    def record(self, step: str, *results: str, spec: str | None = None) -> dict:
        payload = {}
        for result in results:
            extra = ["--approved"] if result == "applying" else []
            payload = self.verb("step", "--step", step, "--result", result, *extra, spec=spec)
        return payload

    def states(self, payload: dict) -> dict[str, str]:
        return {row["step"]: row["state"] for row in payload["steps"]}


class Undeclared(AfterDeploy):
    def test_a_target_that_declares_nothing_sees_no_stage(self):
        self.configure(INTEGRATION)
        self.assertEqual(["select", "test", "promote", "publish", "return"],
                         [s["name"] for s in self.status()["stages"]])
        self.assertFalse(self.verb("steps")["declared"])
        self.assertEqual("git-after-deploy-undeclared", self.verb("confirm", code=2)["code"])

    def test_the_declaration_counts_from_the_commit_that_holds_it(self):
        """In the checkout alone it is not reviewed yet, and an older release owes nothing."""
        self.promote()
        self.flow.declare({"shared": {"git": INTEGRATION}, "specs": {"release": {
            "afterDeploy": {"confirm": "true", "steps": [ANNOUNCE]}}}})
        payload = self.status()
        self.assertNotIn(STAGE, [s["name"] for s in payload["stages"]])


    def test_how_a_configuration_is_kept_refuses_only_who_names_the_key(self):
        """A linked configuration folder cannot be read from a commit: no change for who declares none."""
        self.flow.write("kept/quenching.json", json.dumps({"shared": {"git": INTEGRATION}}))
        os.symlink("kept", os.path.join(self.repo, ".agents"))
        git(self.repo, "add", ".agents")
        self.flow.commit("chore: link the configuration")
        self.flow.push()
        self.assertNotIn(STAGE, [s["name"] for s in self.status()["stages"]])
        self.flow.write("kept/quenching.json", json.dumps({"shared": {"git": INTEGRATION}, "specs": {
            "release": {"afterDeploy": {"confirm": "true"}}}}))
        self.flow.commit("chore: declare the steps")
        self.flow.push()
        self.assertEqual("git-after-deploy-unreadable", self.status(code=2)["code"])


class EveryRelease(AfterDeploy):
    """`promotion: merge`, no conducting spec: the target's step runs whatever the release carries."""

    def test_the_whole_way(self):
        self.declare()
        planned = self.signal(self.status(), STAGE)   # what the promotion PR shows
        self.assertEqual((False, ["target/announce"]), (planned["delivered"], planned["pending"]))
        self.assertEqual("not-delivered", self.verb("confirm", code=1)["reason"])
        sha = self.promote()
        self.assertEqual(STAGE, self.status()["next"])

        self.assertEqual("not-deployed", self.verb("confirm", code=1)["reason"])
        refused = self.verb("step", "--step", "target/announce", "--result", "previewed", code=1)
        self.assertEqual("not-confirmed", refused["reason"])

        self.deployed.touch()
        payload = self.verb("confirm")
        self.assertEqual(("target/announce", f"tell release {sha}"),
                         (payload["next"], payload["steps"][0]["apply"]))
        for result, extra in (("applying", ["--approved"]), ("done", [])):   # no preview, no apply
            self.verb("step", "--step", "target/announce", "--result", result, *extra, code=1)
        self.record("target/announce", "previewed")
        refused = self.verb("step", "--step", "target/announce", "--result", "applying", code=1)
        self.assertIn("a person's yes", refused["message"])
        self.assertIsNone(self.record("target/announce", "applying", "done")["next"])
        self.assertEqual("return", self.status()["next"])
        self.verb("step", "--step", "target/announce", "--result", "previewed", code=1)

    def test_a_checkout_without_the_commit_runs_nothing(self):
        self.declare()
        self.promote()
        self.deployed.touch()
        git(self.repo, "checkout", "-q", "develop")
        self.assertEqual("checkout-behind", self.verb("confirm", code=1)["reason"])
        git(self.repo, "checkout", "-q", "main")
        self.verb("confirm")
        git(self.repo, "checkout", "-q", "develop")
        held = self.verb("step", "--step", "target/announce", "--result", "previewed", code=1)
        self.assertEqual("checkout-behind", held["reason"])

    def test_the_next_release_runs_the_step_again(self):
        self.declare()
        self.promote()
        self.deployed.touch()
        self.verb("confirm")
        self.record("target/announce", "previewed", "applying", "done")
        self.flow.direct({"a.txt": "a"}, "feat: a")
        self.promote()
        self.assertEqual((STAGE, {"target/announce": "pending"}),
                         (self.status()["next"], self.states(self.verb("steps"))))

    def test_a_release_under_way_comes_before_what_reached_the_integration_since(self):
        self.declare()
        self.promote()
        self.flow.direct({"a.txt": "a"}, "feat: a")
        self.assertEqual(STAGE, self.status()["next"])


class SpecSteps(AfterDeploy):
    """The steps the carried specs declare, before the target's."""

    def deliver(self) -> None:
        self.declare()
        self.flow.spec("plan/20-b", {"ops/20.json": steps_file("rename", "backfill")})
        self.flow.spec("plan/11-a", {"ops/11.json": steps_file("load")})
        self.promote()
        self.deployed.touch()
        self.verb("confirm")

    def test_they_come_in_the_order_they_entered_the_integration_branch(self):
        self.deliver()
        payload = self.verb("steps")
        self.assertEqual(["20/rename", "20/backfill", "11/load", "target/announce"],
                         [row["step"] for row in payload["steps"]])
        self.assertEqual("rename --for 20", payload["steps"][0]["apply"])

    def test_a_failure_holds_the_next_and_a_resume_starts_from_it(self):
        self.deliver()
        self.record("20/rename", "previewed", "applying", "done")
        self.record("20/backfill", "previewed", "applying")
        self.record("11/load", "previewed")
        self.assertEqual("failed", self.verb("step", "--step", "20/backfill", "--result", "failed",
                                             "--reason", "no space", code=1)["reason"])
        held = self.verb("step", "--step", "11/load", "--result", "applying", "--approved", code=1)
        self.assertIn("20/backfill comes before it", held["message"])
        payload = self.status()
        self.assertEqual((STAGE, ["20/backfill", "11/load", "target/announce"]),
                         (payload["next"], self.signal(payload, STAGE)["pending"]))
        self.record("20/backfill", "previewed", "applying", "done")
        self.assertEqual("11/load", self.verb("steps")["next"])

    def test_a_step_of_unknown_result_is_never_started_again(self):
        self.deliver()
        self.record("20/rename", "previewed", "applying")
        for result in ("applying", "previewed"):
            again = self.verb("step", "--step", "20/rename", "--result", result, "--approved", code=1)
            self.assertIn("a person says whether", again["message"])
        self.record("20/rename", "done")

    def test_only_a_person_skips_a_step(self):
        self.deliver()
        self.verb("step", "--step", "20/rename", "--result", "skipped", code=1)
        payload = self.verb("step", "--step", "20/rename", "--result", "skipped", "--approved",
                            "--reason", "done by hand")
        self.assertEqual("20/backfill", payload["next"])

    def test_a_step_settled_in_one_release_is_not_owed_by_the_next(self):
        self.deliver()
        for step in ("20/rename", "20/backfill"):
            self.record(step, "previewed", "applying", "done")
        self.flow.direct({"a.txt": "a"}, "feat: a")
        self.promote()
        self.assertEqual(["11/load", "target/announce"], [r["step"] for r in self.verb("steps")["steps"]])

    def test_a_malformed_file_and_an_unreadable_record_refuse(self):
        self.declare()
        self.flow.spec("plan/11-a", {"ops/11.json": '{"steps": []}'})
        self.promote()
        self.assertEqual("git-after-deploy-steps-invalid", self.verb("steps", code=2)["code"])
        self.assertEqual("git-after-deploy-steps-invalid", self.status(code=2)["code"])
        self.flow.direct({"ops/11.json": steps_file("load")}, "fix: the steps")
        sha = self.promote()
        git(self.repo, "push", "-q", "origin", f"{sha}:{after_deploy.REFS}/commit-{sha}")
        self.assertEqual("git-after-deploy-record-unreadable", self.verb("steps", code=2)["code"])


class Conducted(AfterDeploy):
    def test_a_release_spec_carries_only_its_members_and_stays_open(self):
        self.declare({"steps": [{**ANNOUNCE, "apply": "tell {id}"}]})
        self.flow.spec("plan/11-a", {"ops/11.json": steps_file("load")})
        self.flow.spec("plan/12-b", {"ops/12.json": steps_file("other")})
        self.promote()
        self.member(11, released="{date: 2026-12-29}")
        self.write_spec(30, "plans", "Release 2026-12-29 — 1", members=(11,))
        payload = self.status("30")
        self.assertEqual((STAGE, ["11/load", "target/announce"]),
                         (payload["next"], self.signal(payload, STAGE)["pending"]))
        self.deployed.touch()
        self.assertEqual("tell 30", self.verb("confirm", spec="30")["steps"][-1]["apply"])
        for step in ("11/load", "target/announce"):
            self.record(step, "previewed", "applying", "done", spec="30")
        self.assertEqual("return", self.status("30")["next"])
        self.assertEqual("return", self.status()["next"])   # the same commit, read with no spec

    def test_a_fix_on_the_primary_is_read_after_a_new_confirm(self):
        self.declare()
        self.flow.spec("plan/11-a", {"ops/11.json": steps_file("load")})
        self.promote()
        self.member(11, released="{date: 2026-12-29}")
        self.deployed.touch()
        self.verb("confirm", spec="11")
        self.record("11/load", "previewed", spec="11")
        self.flow.direct({"ops/11.json": steps_file("load").replace("--for", "--fixed")}, "fix: the step")
        sha = self.promote()
        self.assertEqual("load --for 11", self.verb("steps", spec="11")["steps"][0]["apply"])
        payload = self.verb("confirm", spec="11")
        self.assertEqual((sha, "load --fixed 11", "pending"),
                         (payload["commit"], payload["steps"][0]["apply"], payload["steps"][0]["state"]))


class Hotfix(AfterDeploy):
    def deliver(self, block: dict | None = None) -> str:
        self.declare(block)
        self.promote()
        self.write_spec(40, "archive", "Fix", "outcome: done\nbranch: {base: main, work: hotfix/40-x}\n")
        return self.flow.hotfix({"ops/40.json": steps_file("repair")})

    def test_it_runs_its_own_steps_and_the_targets(self):
        sha = self.deliver()
        self.assertEqual("not-delivered", self.verb("confirm", spec="40", code=1)["reason"])
        self.store.docs[40] = ("archive", self.store.docs[40][1].replace(
            "outcome: done\n", "outcome: done\nreleased: {date: 2026-12-29}\n"))
        self.deployed.touch()
        payload = self.verb("confirm", spec="40")
        self.assertEqual(("hotfix", "hotfix-40", ["40/repair", "target/announce"], f"tell hotfix {sha}"),
                         (payload["kind"], payload["delivery"], payload["pending"],
                          payload["steps"][-1]["apply"]))
        for step in ("40/repair", "target/announce"):
            self.record(step, "previewed", "applying", "done", spec="40")
        self.assertIsNone(self.verb("steps", spec="40")["next"])
        self.assertNotEqual(STAGE, self.status()["next"])   # the hotfix settled the primary's tip

    def test_a_step_of_releases_alone_is_not_the_hotfixs(self):
        self.deliver({"steps": [{**ANNOUNCE, "on": ["release"]}]})
        self.assertEqual(["40/repair"], self.verb("steps", spec="40")["pending"])


class Pipeline(AfterDeploy):
    def test_the_release_only_reads_what_the_pipeline_ran(self):
        self.declare({"runner": "pipeline", "results": self.command("results"),
                      "steps": [{"name": "announce"}, {"name": "warm"}]})
        self.promote()
        self.deployed.touch()
        self.results.write_text("nonsense", encoding="utf-8")
        self.assertEqual("results-unknown", self.verb("confirm", code=1)["reason"])
        rows = [{"step": "target/announce", "state": "done"}, {"step": "target/warm", "state": "failed"}]
        self.results.write_text(json.dumps({"version": 1, "steps": rows}), encoding="utf-8")
        payload = self.verb("confirm", code=1)
        self.assertEqual(("pipeline-pending", ["target/warm"]), (payload["reason"], payload["pending"]))
        self.verb("step", "--step", "target/warm", "--result", "previewed", code=1)
        rows[1]["state"] = "done"
        self.results.write_text(json.dumps({"version": 1, "steps": rows}), encoding="utf-8")
        self.assertIsNone(self.verb("confirm")["next"])


class Race(AfterDeploy):
    def test_of_two_sessions_one_starts_the_step(self):
        self.declare()
        self.promote()
        self.deployed.touch()
        self.verb("confirm")
        self.record("target/announce", "previewed")
        before = os.getcwd()
        os.chdir(self.repo)
        try:
            stale = after_deploy._find(self.repo, "origin", None)
        finally:
            os.chdir(before)
        self.record("target/announce", "applying")
        self.assertFalse(after_deploy._save(self.repo, stale, stale["commit"],
                                            {"target/announce": {"state": "applying"}}, "now"))


if __name__ == "__main__":
    unittest.main()
