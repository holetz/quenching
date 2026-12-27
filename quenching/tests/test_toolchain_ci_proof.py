"""`scripts.toolchain.ci_proof`: what the CI must show for the release to skip the local suite.

The `gh` answers are the recorded shapes of run 51856420908 (the promote of 12.2.0): the job names
as the API cuts them and the log lines the read looks for. git is real, over a temporary repository.
"""

from __future__ import annotations

import _paths  # noqa: F401
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
import urllib.parse

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from scripts.toolchain import ci_proof  # noqa: E402

RUN = 51856420908
REPO = "holetz/quenching"
JOBS = ["Gate (Python 3.11)", "Gate (Python 3.13)",
        "Windows (focused tests, no administrator rights)",
        "Functional checks (static guards only; the surface-load measurement runs in the opt-in "
        "gate and t...", "Ruff"]
SKIPPED = "quenching/tests/test_design.py::DesignFront::test_compiles"
MERGE = "5c580db6441e76440e11a21bdb263bcbcf15591d"
STAMP = "2026-12-25T22:19:11.0000000Z "
CUT = "2026-12-25T22:20:00Z"  # when a part of a cancelled run ended
BEFORE, AFTER = "2026-12-25T22:19:00Z", "2026-12-25T22:20:05Z"


def job(name: str, conclusion: str | None, started: str | None = BEFORE, ended: str | None = CUT,
        attempt: int = 1) -> dict:
    return {"name": name, "conclusion": conclusion, "started_at": started, "completed_at": ended,
            "run_attempt": attempt}


def log(head: str, base: str | None, *, skipped: int = 1, extra: str = "") -> str:
    checkout = [f"HEAD is now at 5c580db Merge {head} into {base}"] if base else []
    checkout += ["[command]/usr/bin/git log -1 --format=%H", MERGE if base else head]
    lines = checkout + [
        f"\x1b[36;1m{extra}\x1b[0m",
        "==> unit tests (randomized order, parallel, measured)",
        f"8618 passed, {skipped} skipped, 4 warnings in 507.35s (0:08:27)",
        "==> surface-load checks",
        "SKIPPED: set QUENCHING_FUNCTIONAL=1 to measure that the command surface loads.",
        "Repository verification passed.",
    ]
    return "".join(f"{STAMP}{line}\n" for line in lines)


class TheProof(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = pathlib.Path(folder.name)
        self.git("init", "-q", "-b", "develop")
        workflow = (REPO_ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        self.base = self.commit(".github/workflows/ci.yml", workflow)
        self.head = self.commit("quenching/tests/test_design.py", "x = 1\n")
        # The commit under the bump: another commit with the same content, as a promote leaves it.
        self.target = self.git("commit-tree", f"{self.head}^{{tree}}", "-p", self.base, "-p",
                               self.head, "-m", "promote")
        self.run = {"id": RUN, "path": ".github/workflows/ci.yml", "event": "pull_request",
                    "status": "completed", "conclusion": "success", "run_attempt": 1, "head_sha": self.head,
                    "head_repository": {"full_name": REPO},
                    "run_started_at": "2026-12-25T22:18:49Z"}
        self.runs = [self.run]
        self.checks = [{"name": "Ruff", "status": "completed", "conclusion": "success"}]
        self.jobs = [{"id": number, "name": name, "conclusion": "success",
                      "started_at": "2026-12-25T22:18:52Z"} for number, name in enumerate(JOBS)]
        self.jobs.append({"id": len(JOBS), "name": "Nightly notice", "conclusion": "skipped",
                          "started_at": "2026-12-25T22:18:52Z"})
        self.log = log(self.head, self.base)
        self.artifacts = [{"name": "junit-3.13", "expired": False,
                           "created_at": "2026-12-25T22:28:30Z"}]
        self.junit = ('<testsuites><testsuite><testcase classname="quenching.tests.test_design.'
                      'DesignFront" name="test_compiles"><skipped type="pytest.skip" message='
                      '"typst is not installed"/></testcase></testsuite></testsuites>')
        self.cancelled_jobs: list[dict] = []
        self.unread = {"check_runs": 0, "jobs": 0, "workflow_runs": 0}
        self.refuse = ""

    def git(self, *args: str) -> str:
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    "-c", "core.hooksPath=", "-c", "commit.gpgsign=false"]
        return subprocess.run(["git", "-C", str(self.root), *identity, *args], check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, name: str, text: str) -> str:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        self.git("add", name)
        self.git("commit", "-q", "-m", name)
        return self.git("rev-parse", "HEAD")

    def gh(self, args: list[str]) -> tuple[int, str, str]:
        path = args[-1]
        if self.refuse and self.refuse in " ".join(args):
            return 1, "", "HTTP 502"
        if args[0] == "run":
            pathlib.Path(args[-1], "junit.xml").write_text(self.junit, encoding="utf-8")
            return 0, "", ""
        if path.endswith("/logs"):
            return 0, self.log, ""
        for part, key, rows in (("/check-runs", "check_runs", self.checks),
                                ("filter=all", "jobs", self.cancelled_jobs)):
            if part in path:
                total = len(rows) + self.unread[key]
                return 0, json.dumps({"total_count": total, key: rows}), ""
        for part, answer in (("/jobs?", {"jobs": self.jobs}),
                             ("/artifacts?", {"artifacts": self.artifacts})):
            if part in path:
                return 0, json.dumps(answer), ""
        if "/runs?" in path:  # `self.runs` is newest first, and one page holds 100 of them
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(path).query)
            listed = [r for r in self.runs
                      if r["head_sha"] in query.get("head_sha", [r["head_sha"]])]
            total = len(listed) + (self.unread["workflow_runs"] if listed else 0)
            return 0, json.dumps({"total_count": total, "workflow_runs": listed[:100]}), ""
        return 0, json.dumps({"full_name": REPO}), ""

    def prove(self, revision: str | None = None) -> dict:
        return ci_proof.prove(ci_proof.Reader(self.root, self.gh), revision or self.target)

    def assertVerdict(self, code: int, reason: str, revision: str | None = None) -> dict:
        proof = self.prove(revision)
        self.assertEqual(code, proof["code"], ci_proof.render(proof))
        self.assertIn(reason, ci_proof.render(proof))
        return proof

    def test_a_merge_with_an_ancestor_proves_a_commit_of_the_same_tree(self):
        proof = self.assertVerdict(0, f"run {RUN} (pull_request, attempt 1, Gate (Python 3.13)) "
                                      f"on {self.head[:10]}")
        self.assertEqual(["surface-load checks"], proof["skippedSteps"])
        self.assertEqual([(SKIPPED, "typst is not installed")], proof["skippedTests"])

    def test_a_run_of_the_head_itself_proves_it_and_needs_no_report_without_skips(self):
        self.run["event"] = "push"
        self.log, self.artifacts = log(self.head, None, skipped=0), []
        self.assertVerdict(0, "the head itself", self.head)

    def test_the_files_the_gate_reads(self):
        with tempfile.TemporaryDirectory() as out:
            code = ci_proof.main(["--root", str(self.root), "--commit", self.target,
                                  "--write", out], gh=self.gh)
            self.assertEqual(0, code)
            self.assertEqual(SKIPPED + "\n", pathlib.Path(out, "skipped-tests").read_text("utf-8"))
            self.assertEqual("surface-load checks\n",
                             pathlib.Path(out, "skipped-steps").read_text("utf-8"))

    def test_one_file_of_difference_is_another_content(self):
        self.assertVerdict(1, "no completed green run", self.commit("other.txt", "y\n"))

    def test_a_merge_with_a_base_the_head_lacked(self):
        moved = self.git("commit-tree", f"{self.base}^{{tree}}", "-p", self.base, "-m", "moved")
        self.log = log(self.head, moved)
        self.assertVerdict(1, "which the head lacked")

    def test_a_log_that_does_not_name_the_checkout(self):
        self.log = self.log.replace("Merge ", "")
        self.assertVerdict(2, "which commit the run checked out")

    def test_the_light_gate_is_not_the_full_one(self):
        self.run["path"] = ".github/workflows/ci-develop.yml"
        self.assertVerdict(1, "no completed green run")

    def test_a_run_of_a_fork_is_not_this_repository(self):
        self.run["head_repository"] = {"full_name": "other/quenching"}
        self.assertVerdict(1, "no completed green run")

    def test_no_completed_run(self):
        self.runs = []
        self.assertVerdict(1, "no completed green run")

    def test_a_missing_leg_and_a_cancelled_job(self):
        self.jobs.pop(0)
        self.assertVerdict(1, "partial run: no job 'Gate (Python 3.11)'")
        self.setUp()
        self.jobs[2]["conclusion"] = "cancelled"
        self.assertVerdict(1, "ended cancelled")

    def test_a_red_later_attempt_or_a_red_run_of_the_same_tree(self):
        self.run.update(conclusion="failure", run_attempt=2)
        self.assertVerdict(1, f"run {RUN} of the same tree ended failure")
        self.setUp()
        self.runs.append(dict(self.run, id=RUN + 1, conclusion="timed_out"))
        self.assertVerdict(1, "of the same tree ended timed_out")

    def test_an_old_red_run_of_the_same_tree_is_read_past_the_newest_hundred(self):
        other = self.git("rev-parse", self.base)
        newer = [dict(self.run, id=RUN + 1 + n, head_sha=other) for n in range(100)]
        # On the head of the green run, and on another commit with the same content.
        for head in (self.head, self.target):
            with self.subTest(head=head):
                self.runs = [self.run, *newer,
                             dict(self.run, id=RUN - 1, head_sha=head, conclusion="failure")]
                self.assertVerdict(1, f"run {RUN - 1} of the same tree ended failure")

    def test_runs_beyond_the_page_read(self):
        self.unread["workflow_runs"] = 1
        self.assertVerdict(2, "1 of 2 runs read of")

    def test_a_red_check_on_the_commit_and_one_still_running(self):
        self.checks[0]["conclusion"] = "failure"
        self.assertVerdict(1, "red on the commit: Ruff")
        self.checks[0].update(status="in_progress", conclusion=None)
        self.assertVerdict(0, "proved")

    def test_check_runs_beyond_the_page_read(self):
        self.unread["check_runs"] = 1
        self.assertVerdict(2, "1 of 2 check_runs read on the commit")
        self.checks[0]["conclusion"] = "failure"
        self.assertVerdict(1, "red on the commit: Ruff")

    def test_a_cancelled_run_of_the_same_tree_is_judged_by_its_jobs(self):
        self.runs.append(dict(self.run, id=RUN + 1, conclusion="cancelled"))
        self.cancelled_jobs = [{"name": "Ruff", "conclusion": "success"},
                               {"name": "Windows", "conclusion": "cancelled"}]
        self.assertVerdict(0, "proved")
        self.unread["jobs"] = 1
        self.assertVerdict(2, f"2 of 3 jobs read in cancelled run {RUN + 1}")
        self.cancelled_jobs[0]["conclusion"] = "failure"
        self.assertVerdict(1, f"red in cancelled run {RUN + 1} of the same tree: Ruff")

    def cancelled_run(self, *jobs: dict) -> None:
        self.runs = [self.run, dict(self.run, id=RUN + 1, conclusion="cancelled")]
        self.cancelled_jobs = list(jobs)

    def assertRed(self, names: str) -> None:
        proof = self.assertVerdict(1, f"of the same tree: {names}")
        self.assertEqual([f"red in cancelled run {RUN + 1} of the same tree: {names}"],
                         proof["reasons"])

    def test_a_part_that_failed_before_the_run_was_cancelled_stays_red(self):
        self.cancelled_run(job("Part 1", "failure", ended=BEFORE), job("Part 2", "cancelled"))
        self.assertRed("Part 1")

    def test_a_summary_that_only_told_of_the_cancellation_is_not_red(self):
        self.cancelled_run(job("Part 1", "cancelled"), job("Part 2", "cancelled", ended=AFTER),
                           job("Summary", "failure", started=AFTER))
        self.assertVerdict(0, "proved")

    def test_a_failed_part_beside_a_red_summary_names_the_part_alone(self):
        self.cancelled_run(job("Part 1", "failure", ended=BEFORE), job("Part 2", "cancelled"),
                           job("Summary", "failure", started=AFTER))
        self.assertRed("Part 1")

    def test_a_red_stays_when_the_times_do_not_show_it_started_later(self):
        for started, ended in ((None, CUT), (AFTER, None), (CUT, CUT)):
            with self.subTest(started=started, ended=ended):
                self.cancelled_run(job("Part 1", "cancelled", ended=ended),
                                   job("Summary", "failure", started=started))
                self.assertRed("Summary")

    def test_a_later_attempt_is_not_excused_by_an_earlier_cancellation(self):
        self.cancelled_run(job("Part 1", "cancelled"),
                           job("Summary", "failure", started=AFTER, attempt=2))
        self.assertRed("Summary")

    def unfinished_run(self, *jobs: dict, status: str = "in_progress") -> None:
        self.runs = [self.run, dict(self.run, id=RUN + 1, status=status, conclusion=None,
                                    run_attempt=2)]
        self.cancelled_jobs = list(jobs)

    def test_a_red_run_being_repeated_is_not_hidden_by_an_older_green_one(self):
        self.unfinished_run(job("Part 1", "failure"),
                            job("Part 1", None, ended=None, attempt=2))
        self.assertVerdict(1, f"red in unfinished run {RUN + 1} of the same tree: Part 1")

    def test_an_unfinished_run_without_a_red_changes_nothing(self):
        for status in ("queued", "in_progress"):
            with self.subTest(status=status):
                self.unfinished_run(job("Part 1", None, ended=None), status=status)
                self.assertVerdict(0, "proved")
        self.runs.pop(0)
        self.assertVerdict(1, "no completed green run")

    def test_a_red_stands_until_a_repeat_of_it_ends_green(self):
        for conclusion in ("cancelled", "skipped"):
            with self.subTest(conclusion=conclusion):
                self.unfinished_run(job("Part 1", "failure"), job("Part 1", conclusion, attempt=2))
                self.assertVerdict(1, f"red in unfinished run {RUN + 1} of the same tree: Part 1")
        self.unfinished_run(job("Part 1", "success", attempt=2), job("Part 1", "failure"))
        self.assertVerdict(0, "proved")

    def test_an_unfinished_run_reads_its_red_summary_as_today(self):
        self.unfinished_run(job("Part 1", "cancelled"), job("Summary", "failure", started=AFTER))
        self.assertVerdict(1, f"red in unfinished run {RUN + 1} of the same tree: Summary")

    def test_a_red_repeated_green_then_cancelled_is_not_red(self):
        self.cancelled_run(job("Part 1", "failure"), job("Part 1", "success", attempt=2),
                           job("Part 2", "cancelled", attempt=2))
        self.assertVerdict(0, "proved")

    def test_an_unfinished_run_with_jobs_beyond_the_page_read(self):
        self.unfinished_run(job("Part 1", None, ended=None))
        self.unread["jobs"] = 1
        self.assertVerdict(2, f"1 of 2 jobs read in unfinished run {RUN + 1}")

    def test_an_excused_red_answers_no_earlier_one(self):
        self.cancelled_run(job("Summary", "failure", ended=BEFORE),
                           job("Part 2", "cancelled", attempt=2),
                           job("Summary", "failure", started=AFTER, attempt=2))
        self.assertRed("Summary")

    def test_a_gate_that_was_not_whole(self):
        self.log = log(self.head, self.base).replace("parallel, measured", "parallel, affected scope")
        self.assertVerdict(1, "no job of the run is a whole, measured gate")

    def test_skipped_tests_that_cannot_be_named(self):
        self.artifacts = []
        proof = self.assertVerdict(2, "kept no junit-3.13 report")
        self.assertIn(f"on {self.head[:10]}", proof["judged"])
        self.setUp()
        self.artifacts[0]["created_at"] = "2026-12-25T20:00:00Z"  # an earlier attempt's report
        self.assertVerdict(2, "kept no junit-3.13 report")
        self.setUp()
        self.log = log(self.head, self.base, skipped=2)
        self.assertVerdict(2, "the log counts 2 skipped test(s), the report 1")

    def test_an_unanswered_ci(self):
        for part in ("check-runs", "/runs?", "/jobs?", "/logs", "run download"):
            self.refuse = part
            self.assertEqual(2, self.prove()["code"], part)


if __name__ == "__main__":
    unittest.main()
