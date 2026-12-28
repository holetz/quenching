"""`cq git release proof` (spec 3149): which runs judged the content of a commit, whether they prove it,
and which workflow judged it twice, over throwaway repositories and a host that never leaves the test."""
from __future__ import annotations

import contextlib
import io
import json
import os
import threading
import time
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.git import main as git_main, release_proof
from test_git_inventory import Flow, git

CI = ".github/workflows/ci.yml"
AZURE_URL = "https://dev.azure.com/acme-org/widget/_git/widget-repo"
CUT = "2026-01-01T10:10:00Z"  # when a part of a cancelled run ended
BEFORE, AFTER = "2026-01-01T10:05:00Z", "2026-01-01T10:10:05Z"


class Host:
    """The answers of `gh` and `az`, by the piece of the path each call names."""

    def __init__(self) -> None:
        self.answers: dict[str, object] = {}
        self.calls: list[str] = []
        self.log = "INFO: cli.azure.cli.core.util: Response headers:\n"

    def __call__(self, _cwd: str, *argv: str) -> tuple[int, str, str]:
        asked = next((a for a in argv if a.startswith(("repos/", "--url="))), "")
        self.calls.append(asked)
        for piece, answer in self.answers.items():
            if piece in asked:
                log = self.log if "--debug" in argv else ""
                return answer if isinstance(answer, tuple) else (0, json.dumps(answer), log)
        return 1, "", f"HTTP 404: {asked}"


class Proof(unittest.TestCase):
    provider = "github"

    def setUp(self):
        self.flow = Flow(self)
        self.repo = self.flow.repo
        self.flow.declare({"shared": {"git": {"integrationBranch": "develop", "releaseBranch": "main"}}})
        self.host = Host()
        real = release_proof.load_config
        for patcher in (
                mock.patch.dict(os.environ, {"QUENCHING_USER_CONFIG": os.path.join(self.flow.root, "none.json")}),
                mock.patch.object(release_proof, "load_config",
                                  lambda root: {**real(root), "provider": self.provider}),
                mock.patch.object(release_proof, "origin_remote", lambda _root: AZURE_URL),
                mock.patch.object(release_proof, "_tool", self.host)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def promote(self, subject: str = "Merge pull request #7 from acme/develop", *, behind: bool = False) -> None:
        """`develop` gets a commit and enters `main` by PR 7; `behind`: main had one `develop` lacks."""
        git(self.repo, "checkout", "-q", "develop")
        self.flow.write("feature.txt", "new\n")
        self.head = self.flow.commit("feature")
        git(self.repo, "checkout", "-q", "main")
        if behind:
            self.flow.write("hotfix.txt", "fix\n")
            self.flow.commit("hotfix")
        git(self.repo, "merge", "-q", "--no-ff", "--no-verify", "-m", subject, "develop")
        self.merge = self.flow.head()
        self.flow.push()

    def proof(self, *argv: str, code: int = 0) -> dict:
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repo)
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
            got = git_main(["release", "proof", *argv, "--json"])
        payload = json.loads(out.getvalue())
        self.assertEqual(code, got, payload)
        return payload


def run(rid: int, event: str, conclusion: str | None = "success", path: str = CI, status: str = "completed") -> dict:
    return {"id": rid, "path": path, "event": event, "status": status, "conclusion": conclusion,
            "run_started_at": "2026-01-01T10:00:00Z", "updated_at": "2026-01-01T10:15:00Z"}


def runs(*rows: dict, total: int | None = None) -> dict:
    return {"total_count": len(rows) if total is None else total, "workflow_runs": list(rows)}


def jobs(**named: str) -> dict:
    return {"total_count": len(named),
            "jobs": [{"name": name, "conclusion": conclusion} for name, conclusion in named.items()]}


class OnGitHub(Proof):
    def answer(self, *, merge: dict | None = None, head: dict | None = None, required=("Gate",),
               bases: tuple[str, ...] = ("main",), **more) -> None:
        source = {"sha": self.head, "ref": "develop", "repo": {"owner": {"login": "acme"}}}
        self.host.answers = {
            **more,
            f"head_sha={self.merge}": merge or runs(),
            f"head_sha={self.head}": head or runs(),
            "/pulls/7": {"head": source, "base": {"ref": "main"}},
            "/pulls?": [{"head": source, "base": {"ref": base}} for base in bases],
            "/rules/branches/main": [{"type": "required_status_checks", "parameters": {
                "required_status_checks": [{"context": c} for c in required]}}] if required else [],
            "/branches/main": {"protected": False},
            "/jobs": jobs(Gate="success"),
        }

    def test_the_pr_and_the_push_judged_one_tree_twice(self):
        self.promote()
        self.answer(merge=runs(run(2, "push")), head=runs(run(1, "pull_request")))
        got = self.proof()
        self.assertEqual(("proved", self.merge, self.head), (got["state"], got["commit"], got["head"]))
        self.assertEqual([(CI, [(2, "push", 15.0), (1, "pull_request", 15.0)])],
                         [(r["workflow"], [(x["id"], x["event"], x["minutes"]) for x in r["runs"]])
                          for r in got["repeated"]])

    def test_the_pr_alone_proves_the_merge_before_the_push_run_ends(self):
        self.promote()
        self.answer(merge=runs(run(2, "push", None, status="in_progress")), head=runs(run(1, "pull_request")))
        got = self.proof("--commit", self.merge)
        self.assertEqual(("proved", []), (got["state"], got["repeated"]))

    def test_a_merge_with_new_content_takes_nothing_from_the_pr(self):
        self.promote(behind=True)
        self.answer(head=runs(run(1, "pull_request")))
        got = self.proof(code=1)
        self.assertEqual((None, [], "not-proved"), (got["head"], got["runs"], got["state"]))

    def test_the_primary_ahead_of_the_head_keeps_the_pr_out_though_the_trees_match(self):
        """The PR run may have merged an older base, so its tree is not known to be this one."""
        self.promote()
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "commit", "-q", "--allow-empty", "--no-verify", "-m", "empty")
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "commit", "-q", "--allow-empty", "--no-verify", "-m", "empty too")
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "merge", "-q", "--no-ff", "--no-verify", "-m", "Merge pull request #8 from acme/develop", "develop")
        self.assertIsNone(release_proof.content_of(self.repo, self.flow.head())["head"])

    def test_a_red_run_on_the_content_is_never_proved(self):
        self.promote()
        self.answer(merge=runs(run(2, "push", "failure")), head=runs(run(1, "pull_request")))
        got = self.proof(code=1)
        self.assertEqual(("not-proved", [2]), (got["state"], [r["id"] for r in got["red"]]))

    def cancelled_beside_a_green_one(self, *rows: tuple, total: int | None = None, running: bool = False) -> None:
        """An older green run, and a newer one cancelled, or `running`, with the jobs `rows` (name,
        conclusion, attempt, and where it matters started, ended)."""
        self.promote()
        newer = run(2, "push", None, status="in_progress") if running else run(2, "push", "cancelled")
        self.answer(merge=runs(newer), head=runs(run(1, "pull_request")))
        listed = [dict(zip(("name", "conclusion", "run_attempt", "started_at", "completed_at"), row))
                  for row in rows]
        self.host.answers = {"/runs/2/jobs": {"total_count": len(rows) if total is None else total, "jobs": listed},
                             **self.host.answers}

    def test_a_job_that_ended_red_in_a_cancelled_run_is_never_proved(self):
        self.cancelled_beside_a_green_one(("Gate", "failure", 1), ("Lint", "cancelled", 1))
        got = self.proof(code=1)
        self.assertEqual(("not-proved", [(2, ["Gate"])]), (got["state"], [(r["id"], r["jobs"]) for r in got["red"]]))
        self.assertIn("run 2", got["reasons"][0])
        self.assertIn("Gate", got["reasons"][0])

    def test_a_cancelled_run_with_no_red_job_changes_nothing(self):
        self.cancelled_beside_a_green_one(("Gate", "cancelled", 1), ("Lint", "success", 1))
        got = self.proof()
        self.assertEqual(("proved", []), (got["state"], got["red"]))
        self.assertEqual(1, sum("/runs/2/jobs?filter=all" in call for call in self.host.calls))
        self.assertFalse(any("/runs/1/jobs?filter=all" in call for call in self.host.calls))

    def test_a_job_is_judged_by_the_last_attempt_that_ended_it(self):
        cases = {"the re-run was cancelled before it": ((("Gate", "failure", 1), ("Gate", "cancelled", 2)), "not-proved"),
                 "the re-run ended it green": ((("Gate", "failure", 1), ("Gate", "success", 2)), "proved"),
                 "the re-run ended it red": ((("Gate", "success", 1), ("Gate", "timed_out", 2)), "not-proved")}
        for name, (rows, state) in cases.items():
            with self.subTest(name=name):
                self.setUp()
                self.cancelled_beside_a_green_one(*rows)
                self.assertEqual(state, self.proof(code=0 if state == "proved" else 1)["state"])

    def assertJobs(self, rows: tuple, red: list[str], *, running: bool = False) -> None:
        """A green run beside one holding `rows`: proved, or not proved naming the jobs `red`."""
        self.setUp()
        self.cancelled_beside_a_green_one(*rows, running=running)
        got = self.proof(code=1 if red else 0)
        self.assertEqual(("not-proved" if red else "proved", [(2, red)] if red else []),
                         (got["state"], [(r["id"], r["jobs"]) for r in got["red"]]))

    def test_a_red_job_that_only_told_of_the_cancellation_is_not_counted(self):
        failed = ("Part 1", "failure", 1, BEFORE, BEFORE)
        cut = ("Part 2", "cancelled", 1, BEFORE, CUT)
        summary = ("Summary", "failure", 1, AFTER, AFTER)
        cases = {"a part failed before the run was cancelled": ((failed, cut), ["Part 1"]),
                 "only cancelled parts and a red summary": (
                     (("Part 1", "cancelled", 1, BEFORE, CUT), ("Part 2", "cancelled", 1, BEFORE, AFTER), summary), []),
                 "both at once": ((failed, cut, summary), ["Part 1"]),
                 "a summary with no start": ((cut, ("Summary", "failure", 1, None, AFTER)), ["Summary"]),
                 "no cancelled job with an end": ((("Part 2", "cancelled", 1, BEFORE, None), summary), ["Summary"]),
                 "equal times": ((cut, ("Summary", "failure", 1, CUT, AFTER)), ["Summary"]),
                 "a later attempt": ((cut, ("Summary", "failure", 2, AFTER, AFTER)), ["Summary"]),
                 "an excused red answers no earlier one": (
                     (("Summary", "failure", 1, BEFORE, BEFORE), ("Part 2", "cancelled", 2, BEFORE, CUT),
                      ("Summary", "failure", 2, AFTER, AFTER)), ["Summary"]),
                 "red, repeated green, then cancelled": (
                     (failed, ("Part 1", "success", 2, BEFORE, BEFORE), ("Part 2", "cancelled", 2, BEFORE, CUT)), [])}
        for name, (rows, red) in cases.items():
            with self.subTest(name=name):
                self.assertJobs(rows, red)

    def test_an_unfinished_run_reads_its_red_summary_as_today(self):
        self.assertJobs((("Part 1", "cancelled", 1, BEFORE, CUT), ("Summary", "failure", 1, AFTER, AFTER)),
                        ["Summary"], running=True)

    def test_the_jobs_of_a_cancelled_run_read_in_part_or_not_at_all_are_unknown(self):
        self.cancelled_beside_a_green_one(("Gate", "cancelled", 1), total=2)
        self.assertEqual("unknown", self.proof(code=1)["state"])
        for answer in ((1, "", "HTTP 403"), {"jobs": []}, []):
            with self.subTest(answer=answer):
                self.host.answers["/runs/2/jobs"] = answer
                self.assertEqual("unknown", self.proof(code=1)["state"])

    def test_an_unfinished_run_is_judged_by_the_jobs_that_ended(self):
        cases = {"a red run being re-run": ((("Gate", "failure", 1), ("Gate", None, 2)), "not-proved"),
                 "a first attempt with a red job": ((("Gate", "failure", 1), ("Lint", None, 1)), "not-proved"),
                 "the re-run already ended the job green": (
                     (("Gate", "failure", 1), ("Gate", "success", 2), ("Lint", None, 2)), "proved"),
                 "no job ended red": ((("Gate", None, 1), ("Lint", "success", 1)), "proved")}
        for name, (rows, state) in cases.items():
            with self.subTest(name=name):
                self.setUp()
                self.cancelled_beside_a_green_one(*rows, running=True)
                got = self.proof(code=0 if state == "proved" else 1)
                self.assertEqual((state, [] if state == "proved" else [(2, ["Gate"])]),
                                 (got["state"], [(r["id"], r["jobs"]) for r in got["red"]]))
                if state != "proved":
                    self.assertRegex(got["reasons"][0], "run 2 .*not finished.*Gate")

    def test_the_jobs_of_an_unfinished_run_read_in_part_are_unknown(self):
        self.cancelled_beside_a_green_one(("Gate", None, 1), total=2, running=True)
        self.assertEqual("unknown", self.proof(code=1)["state"])

    def a_green_gate(self, rules: list | None = None, branch: object = None) -> None:
        self.answer(merge=runs(run(2, "push")))
        self.host.answers["/jobs"] = jobs(Gate="success")
        if rules is not None:
            self.host.answers["/rules/branches/main"] = rules
        if branch is not None:
            self.host.answers["/branches/main"] = branch

    def test_required_checks_that_may_not_be_whole_never_prove(self):
        self.promote()
        gate = {"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": "Gate"}]}}
        classic = {"protected": True, "protection": {"required_status_checks": {"contexts": ["Gate"]}}}
        other = {"type": "deletion"}
        cases = {
            "a full page of rules": ([gate, *[other] * 99], None, "may be incomplete"),
            "the protection not answered": ([gate], (1, "", "gh: HTTP 502"), "HTTP 502"),
            "the protection left out": ([gate], {"protected": True}, "did not say"),
            "rules in an unknown shape": ({"message": "x"}, classic, "not understood"),
            "a check with no name": ([gate, {**gate, "parameters": {"required_status_checks": [{}]}}], None, "not understood"),
            "checks in an unknown shape": ([gate, {**gate, "parameters": {}}], None, "not understood"),
        }
        for name, (rules, branch, said) in cases.items():
            with self.subTest(name=name):
                self.a_green_gate(rules, branch)
                got = self.proof(code=1)
                self.assertEqual("unknown", got["state"], got)
                self.assertIn(said, got["reasons"][0])
                self.host.answers["/jobs"] = jobs(Gate="failure")
                self.assertEqual("not-proved", self.proof(code=1)["state"])

    def test_a_page_of_rules_short_of_full_still_proves(self):
        self.promote()
        gate = {"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": "Gate"}]}}
        self.a_green_gate([gate, *[{"type": "deletion"}] * 98])
        self.assertEqual("proved", self.proof()["state"])

    def classic(self, **required: object) -> dict:
        return {"protected": True, "protection": {"required_status_checks": required}}

    def test_a_classic_protection_not_understood_never_proves(self):
        self.promote()
        gate = {"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": "Gate"}]}}
        block = {"protected": True, "protection": {"required_status_checks": "Lint"}}
        cases = {
            "a nameless check": self.classic(contexts=[], checks=[{}]),
            "a check of a non-text name": self.classic(contexts=[], checks=[{"context": 5}]),
            "a check that is no object": self.classic(contexts=[], checks=["Lint"]),
            "an empty context": self.classic(contexts=[""], checks=[]),
            "a context that is no text": self.classic(contexts=[None], checks=[]),
            "a number among the contexts": self.classic(contexts=[5], checks=[]),
            "contexts that are no list": self.classic(contexts="Gate", checks=[]),
            "contexts that are a number": self.classic(contexts=5, checks=[]),
            "checks that are no list": self.classic(contexts=[], checks={}),
            "checks that are null": self.classic(contexts=[], checks=None),
            "a block that is text": block,
            "a block that is a list": {"protected": True, "protection": {"required_status_checks": []}},
            "a protection that is no object": {"protected": False, "protection": "Lint"},
        }
        for name, branch in cases.items():
            with self.subTest(name=name):
                self.a_green_gate([gate], branch)
                got = self.proof(code=1)
                self.assertEqual("unknown", got["state"], got)
                self.assertIn("not understood", got["reasons"][0])
                self.host.answers["/jobs"] = jobs(Gate="failure")
                self.assertEqual("not-proved", self.proof(code=1)["state"])

    def test_a_classic_protection_understood_still_proves(self):
        self.promote()
        gate = {"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": "Gate"}]}}
        cases = {
            "names in both lists": self.classic(contexts=["Gate"], checks=[{"context": "Gate", "app_id": 1}]),
            "no block": {"protected": True, "protection": {"enabled": True}},
            "a null block": {"protected": True, "protection": {"required_status_checks": None}},
            "no protection": {"protected": False},
        }
        for name, branch in cases.items():
            with self.subTest(name=name):
                self.a_green_gate([gate], branch)
                self.assertEqual("proved", self.proof()["state"])

    def test_an_answer_of_no_known_shape_never_proves_with_or_without_other_checks(self):
        self.promote()
        gate = {"context": "Gate", "integration_id": 1}
        def rule(*checks: object, **parameters: object) -> dict:
            return {"type": "required_status_checks",
                    "parameters": {"required_status_checks": list(checks), **parameters}}
        def block(**keys: object) -> dict:
            return {"protected": True, "protection": {"required_status_checks": keys}}
        none = {"protected": False}
        classic = {
            "an empty block": block(),
            "only unknown keys": block(required=["Lint"]),
            "an unknown key beside the names": block(contexts=[], checks=[], required=["Lint"]),
            "no contexts": block(enforcement_level="everyone", checks=[]),
            "an unknown level": block(enforcement_level="some", contexts=[], checks=[]),
            "a nameless check": block(contexts=[], checks=[{}]),
            "a non-text check": block(contexts=[], checks=[{"context": 5}]),
            "an unknown key of a check": block(contexts=[], checks=[{"context": "Lint", "when": 1}]),
        }
        rules = {
            "a nameless rule check": [rule({})],
            "a non-text rule check": [rule({"context": 5})],
            "a list as a rule context": [rule({"context": ["Lint"]})],
            "no parameters": [{"type": "required_status_checks"}],
            "parameters that are text": [{"type": "required_status_checks", "parameters": "Lint"}],
            "an unknown parameter": [rule(workflows=["Lint"])],
            "an unknown key of a rule check": [rule({"context": "Lint", "when": 1})],
            "an unknown key of the rule": [{**rule(), "also": ["Lint"]}],
            "a rule that is text": ["Lint"],
            "a rule with no type": [{"parameters": {}}],
        }
        cases = {f"{name}, alone": ([], branch) for name, branch in classic.items()}
        cases |= {f"{name}, beside a green one": ([rule(gate)], branch) for name, branch in classic.items()}
        cases |= {f"{name}, alone": (rows, none) for name, rows in rules.items()}
        cases |= {f"{name}, beside a green one": ([rule(gate), *rows], none) for name, rows in rules.items()}
        cases["rules that are no list, alone"] = ({"message": "x"}, none)
        cases["a branch that is no object, beside a green one"] = ([rule(gate)], ["x"])
        for name, (rows, branch) in cases.items():
            with self.subTest(name=name):
                self.a_green_gate(rows, branch)
                got = self.proof(code=1)
                self.assertEqual(("unknown", ["the protection of main was not understood"]),
                                 (got["state"], got["reasons"]))

    def test_the_documented_full_shapes_still_prove(self):
        self.promote()
        source = {"ruleset_source_type": "Repository", "ruleset_source": "o/r", "ruleset_id": 1}
        rules = [{"type": "deletion", **source},
                 {"type": "required_status_checks", **source, "parameters": {
                     "strict_required_status_checks_policy": True, "do_not_enforce_on_create": False,
                     "required_status_checks": [{"context": "Gate", "integration_id": 15368}]}}]
        full = {"url": "u", "contexts_url": "u", "strict": True, "enforcement_level": "non_admins",
                "contexts": ["Gate"], "checks": [{"context": "Gate", "app_id": None}]}
        off = {"enforcement_level": "off", "contexts": [], "checks": []}
        for name, block in (("full", full), ("off and empty", off),
                            ("no checks key", {"enforcement_level": "everyone", "contexts": ["Gate"]})):
            with self.subTest(name=name):
                self.a_green_gate(rules, {"protected": True, "protection": {
                    "enabled": True, "required_status_checks": block}})
                self.assertEqual("proved", self.proof()["state"])

    def test_only_the_required_check_proves(self):
        self.promote()
        cases = {"another job": jobs(Lint="success"), "skipped": jobs(Gate="skipped"), "red": jobs(Gate="failure")}
        for name, answer in cases.items():
            with self.subTest(name=name):
                self.answer(merge=runs(run(2, "push")))
                self.host.answers["/jobs"] = answer
                got = self.proof(code=1)
                self.assertEqual("not-proved", got["state"])
                self.assertIn("Gate", got["reasons"][0])

    def test_with_no_required_check_nothing_says_which_run_is_the_gate(self):
        self.promote()
        self.answer(merge=runs(run(2, "push")), head=runs(run(1, "pull_request")), required=())
        self.host.answers["/branches/main"] = {"protected": False, "protection": {}}
        got = self.proof(code=1)
        self.assertEqual(("unknown", 1), (got["state"], len(got["repeated"])))

    def test_a_head_with_a_pr_into_another_base_leaves_its_pr_runs_out(self):
        self.promote()
        self.answer(head=runs(run(1, "pull_request"), run(3, "push")), bases=("main", "other"))
        self.assertEqual([3], [r["id"] for r in self.proof()["runs"]])

    def test_an_event_that_may_check_out_something_else_is_not_counted(self):
        self.promote()
        self.answer(merge=runs(*(run(n, e) for n, e in enumerate(("pull_request_target", "workflow_run", "pull_request")))))
        self.assertEqual([], self.proof(code=1)["runs"])

    def test_a_manual_run_proves_and_is_no_repetition(self):
        self.promote()
        self.answer(merge=runs(run(2, "push"), run(4, "workflow_dispatch")))
        self.assertEqual([], self.proof()["repeated"])

    def test_what_the_host_does_not_answer_is_unknown_with_its_words(self):
        self.promote()
        refused = (1, "", "gh: Bad credentials (HTTP 401)")
        for piece in (f"head_sha={self.merge}", "/pulls/7", "/rules/branches/main", "/jobs"):
            with self.subTest(piece=piece):
                self.answer(merge=runs(run(2, "push")), head=runs(run(1, "pull_request")), required=())
                self.host.answers[piece] = refused
                if piece == "/jobs":
                    self.answer(merge=runs(run(2, "push")))
                    self.host.answers["/jobs"] = refused
                got = self.proof(code=1)
                self.assertEqual("unknown", got["state"])
                self.assertIn("Bad credentials", got["reasons"][0])

    def test_more_runs_than_a_page_is_unknown(self):
        self.promote()
        self.answer(merge=runs(run(2, "push"), total=101))
        self.assertEqual("unknown", self.proof(code=1)["state"])

    def test_a_short_run_list_is_never_proved(self):
        self.promote()
        self.answer(merge=runs(run(2, "push"), total=2), head=runs(run(1, "pull_request")))
        got = self.proof(code=1)
        self.assertEqual("unknown", got["state"])
        self.assertIn("did not come whole", got["reasons"][0])
        self.answer(merge={"workflow_runs": [run(2, "push")]})
        self.assertEqual("unknown", self.proof(code=1)["state"])
        self.answer(merge=runs(run(2, "push", "failure"), total=2))
        self.assertEqual("not-proved", self.proof(code=1)["state"])

    def test_a_short_job_page_of_a_completed_run_is_unknown(self):
        self.promote()
        self.answer(merge=runs(run(2, "push")))
        for named in ({"Gate": "success"}, {"Lint": "success"}):
            with self.subTest(named=named):
                self.host.answers["/jobs"] = {**jobs(**named), "total_count": 2}
                got = self.proof(code=1)
                self.assertEqual("unknown", got["state"])
                self.assertIn("run 2: the list did not come whole", got["reasons"][0])

    def test_each_page_is_asked_once_however_many_checks_are_required(self):
        self.promote()
        self.answer(merge=runs(run(2, "push", "cancelled")), head=runs(run(1, "pull_request"), run(3, "push")),
                    required=("Gate", "Lint", "Docs"))
        self.host.answers = {"/runs/2/jobs": jobs(Gate="cancelled"), "/runs/1/jobs": jobs(Gate="success"),
                             "/runs/3/jobs": jobs(Lint="success", Docs="success"), **self.host.answers}
        self.assertEqual("proved", self.proof()["state"])
        self.assertEqual(sorted(set(self.host.calls)), sorted(self.host.calls))
        self.assertEqual(4, sum("/jobs?" in call for call in self.host.calls))

    def test_the_reads_overlap_within_the_bound_and_none_outlives_the_answer(self):
        self.promote()
        self.answer(merge=runs(*(run(n, "schedule") for n in range(1, 31))), required=("Gate", "Never"))
        lock, now, most = threading.Lock(), 0, 0

        def slow(cwd: str, *argv: str) -> tuple[int, str, str]:
            nonlocal now, most
            with lock:
                now += 1
                most = max(most, now)
            time.sleep(0.01)
            answer = self.host(cwd, *argv)
            with lock:
                now -= 1
            return answer

        with mock.patch.object(release_proof, "_tool", slow):
            self.assertEqual("not-proved", self.proof(code=1)["state"])
            self.assertEqual(0, now)
            self.assertEqual(30, sum("/jobs?" in call for call in self.host.calls))
            self.assertLess(1, most)
            self.assertLessEqual(most, release_proof.READS)

    def test_a_failed_read_counts_only_when_the_verdict_comes_to_it(self):
        self.promote()
        refused, other = (1, "", "HTTP 403: jobs"), (1, "", "HTTP 500: rules")
        two = runs(run(2, "push"), run(3, "push"))
        cancelled = runs(run(2, "push", "cancelled"), run(3, "push"))
        cases = {"the checks were all found before it": (two, {"/runs/3/jobs": refused}, "proved", None),
                 "it comes before the check is found": (two, {"/runs/2/jobs": refused}, "unknown", "403"),
                 "a red run decides without the required checks": (
                     runs(run(2, "push", "failure")), {"/rules/branches/main": other, "/branches/main": other},
                     "not-proved", "run 2"),
                 "the cancelled run comes before the required checks": (
                     cancelled, {"/runs/2/jobs": refused, "/rules/branches/main": other, "/branches/main": other},
                     "unknown", "403")}
        for name, (listed, failing, state, reason) in cases.items():
            with self.subTest(name=name):
                self.answer(merge=listed)
                self.host.answers = {**failing, **{k: v for k, v in self.host.answers.items() if k not in failing}}
                got = self.proof(code=0 if state == "proved" else 1)
                self.assertEqual(state, got["state"])
                self.assertIn(reason or "", "".join(got["reasons"][:1]))

    def test_refusals(self):
        self.assertEqual("git-release-commit-unknown", self.proof("--commit", "nope", code=2)["code"])
        self.assertEqual("git-release-commit-unknown", self.proof("--commit=--all", code=2)["code"])
        self.assertEqual("git-release-remote-unknown", self.proof("--remote", "nowhere", code=2)["code"])
        self.assertEqual([], self.host.calls)


class OnNeitherHost(Proof):
    provider = None

    def test_no_ci_is_asked_and_the_answer_is_unknown(self):
        self.promote()
        got = self.proof(code=1)
        self.assertEqual(("unknown", []), (got["state"], self.host.calls))


class OnAzure(Proof):
    provider = "azure-boards"

    def build(self, bid: int, reason: str, commit: str, *, result: str = "succeeded", definition: int = 5,
              source: str | None = None, branch: str = "refs/heads/main") -> dict:
        return {"id": bid, "reason": reason, "sourceVersion": commit, "status": "completed", "result": result,
                "definition": {"id": definition, "name": "ci"}, "sourceBranch": branch,
                "startTime": "2026-01-01T10:00:00.123Z", "finishTime": "2026-01-01T10:10:00.5Z",
                "triggerInfo": {"pr.sourceSha": source} if source else {}}

    def answer(self, *builds: dict, policies: list | None = None) -> None:
        policy = {"id": 1, "isEnabled": True, "isBlocking": True, "type": {"id": release_proof.build_policy.BUILD_POLICY},
                  "settings": {"buildDefinitionId": 5, "scope": [
                      {"repositoryId": "r-1", "refName": "refs/heads/main", "matchKind": "Exact"}]}}
        listed = [policy] if policies is None else policies
        self.host.answers = {"/policy/configurations?": {"count": len(listed), "value": listed},
                             "/build/builds?": {"value": list(builds)},
                             "/_apis/git/repositories/": {"id": "r-1", "defaultBranch": "refs/heads/main"}}

    def setUp(self):
        super().setUp()
        self.promote("Merged PR 7: feature")
        self.pr = {"branch": "refs/pull/7/merge", "source": self.head}

    def test_the_pr_build_and_the_push_build_repeat_the_proof(self):
        self.answer(self.build(1, "pullRequest", "f" * 40, **self.pr), self.build(2, "individualCI", self.merge))
        got = self.proof()
        self.assertEqual(("proved", ["5"]), (got["state"], got["required"]))
        self.assertEqual([1, 2], [r["id"] for r in got["repeated"][0]["runs"]])

    def test_only_the_pipeline_of_the_policy_proves(self):
        self.answer(self.build(2, "individualCI", self.merge, definition=9))
        self.assertEqual("not-proved", self.proof(code=1)["state"])

    def test_a_failed_build_is_red_and_a_partial_one_is_no_proof(self):
        self.answer(self.build(2, "individualCI", self.merge, result="failed"))
        self.assertEqual([2], [r["id"] for r in self.proof(code=1)["red"]])
        self.answer(self.build(2, "individualCI", self.merge, result="partiallySucceeded"))
        self.assertEqual(("not-proved", []), (lambda g: (g["state"], g["red"]))(self.proof(code=1)))

    def test_a_cancelled_build_is_unknown_because_the_list_names_no_job(self):
        self.answer(self.build(1, "pullRequest", "f" * 40, **self.pr),
                    self.build(2, "individualCI", self.merge, result="canceled"))
        got = self.proof(code=1)
        self.assertEqual("unknown", got["state"])
        self.assertIn("build 2", got["reasons"][0])
        self.assertEqual(1, sum("/build/" in call for call in self.host.calls))

    def test_an_unfinished_build_is_unknown_because_the_list_names_no_job(self):
        self.answer(self.build(1, "pullRequest", "f" * 40, **self.pr),
                    {**self.build(2, "individualCI", self.merge), "status": "inProgress", "result": None})
        got = self.proof(code=1)
        self.assertEqual("unknown", got["state"])
        self.assertIn("build 2", got["reasons"][0])
        self.assertEqual(1, sum("/build/" in call for call in self.host.calls))

    def test_another_pr_or_an_older_push_of_this_one_is_left_out(self):
        self.answer(self.build(1, "pullRequest", "f" * 40, branch="refs/pull/8/merge", source=self.head),
                    self.build(3, "pullRequest", "f" * 40, branch="refs/pull/7/merge", source="a" * 40))
        self.assertEqual([], self.proof(code=1)["runs"])

    def test_a_build_that_names_no_source_and_a_full_list_are_unknown(self):
        self.answer(self.build(1, "pullRequest", "f" * 40, branch="refs/pull/7/merge"))
        self.assertEqual("unknown", self.proof(code=1)["state"])
        self.answer(*(self.build(n, "individualCI", self.merge) for n in range(release_proof.AZURE_TOP)))
        self.assertEqual("unknown", self.proof(code=1)["state"])

    def test_a_list_with_a_continuation_token_or_no_headers_is_never_proved(self):
        token = self.host.log + "INFO: cli.azure.cli.core.util:     'x-ms-continuationtoken': '2026-01-01'\n"
        for log, said in ((token, "continuation token"), ("", "no response headers")):
            with self.subTest(said=said):
                self.host.log = log
                self.answer(self.build(2, "individualCI", self.merge))
                got = self.proof(code=1)
                self.assertEqual("unknown", got["state"])
                self.assertIn(said, got["reasons"][0])
                self.answer(self.build(2, "individualCI", self.merge, result="failed"))
                self.assertEqual("not-proved", self.proof(code=1)["state"])

    def test_policies_that_may_not_be_whole_never_prove(self):
        def policy(definition: object = 5, **over: object) -> dict:
            return {"id": 1, "isEnabled": True, "isBlocking": True,
                    "type": {"id": release_proof.build_policy.BUILD_POLICY},
                    "settings": {"buildDefinitionId": definition, "scope": [
                        {"repositoryId": "r-1", "refName": "refs/heads/main", "matchKind": "Exact"}]}, **over}
        cases = {"a full page": ([policy()] * 100, None), "a count that disagrees": ([policy()], 2),
                 "a malformed one beside": ([policy(), "?"], None),
                 "one naming no pipeline": ([policy(), policy(None)], None)}
        for name, (listed, count) in cases.items():
            with self.subTest(name=name):
                self.answer(self.build(2, "individualCI", self.merge), policies=listed)
                if count:
                    self.host.answers["/policy/configurations?"]["count"] = count
                got = self.proof(code=1)
                self.assertEqual("unknown", got["state"], got)
                self.assertIn("build polic", got["reasons"][0])
                self.host.answers["/build/builds?"] = {"value": []}
                self.assertEqual("not-proved", self.proof(code=1)["state"])

    def test_a_page_of_policies_short_of_full_still_proves(self):
        self.answer(self.build(2, "individualCI", self.merge))
        listed = self.host.answers["/policy/configurations?"]["value"] * 99
        self.answer(self.build(2, "individualCI", self.merge), policies=listed)
        self.assertEqual("proved", self.proof()["state"])

    def test_a_continuation_token_in_any_log_line_shape_is_never_proved(self):
        headers = self.host.log
        for line in ("INFO: cli.azure.cli.core.util:     X-MS-ContinuationToken: s3cret\n",
                     "DEBUG: urllib3:     'x-ms-continuationtoken': 's3cret'\n",
                     "  x-ms-continuationtoken=s3cret\n"):
            with self.subTest(line=line):
                self.host.log = headers + line
                self.answer(self.build(2, "individualCI", self.merge))
                got = self.proof(code=1)
                self.assertEqual("unknown", got["state"], got)
                self.assertIn("continuation token", got["reasons"][0])
                self.assertNotIn("s3cret", json.dumps(got))

    def test_a_count_that_disagrees_is_unknown(self):
        self.answer(self.build(2, "individualCI", self.merge))
        self.host.answers["/build/builds?"]["count"] = 2
        self.assertEqual("unknown", self.proof(code=1)["state"])

    def test_a_failed_read_of_the_builds_keeps_the_words_of_az(self):
        self.answer()
        self.host.answers["/build/builds?"] = (1, "", "ERROR: Forbidden")
        self.assertIn("the builds: ERROR: Forbidden", self.proof(code=1)["reasons"][0])

    def test_no_policy_is_unknown(self):
        self.answer(self.build(2, "individualCI", self.merge), policies=[])
        self.assertEqual("unknown", self.proof(code=1)["state"])


if __name__ == "__main__":
    unittest.main()
