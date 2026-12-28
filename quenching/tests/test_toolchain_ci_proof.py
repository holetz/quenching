"""`scripts.toolchain.ci_proof`: what the CI must show for the release to skip the local suite.

The `gh` answers are the recorded shapes of run 51856420908 (the promote of 12.2.0), with the gate in
parts: the job names as the API cuts them and the log lines the read looks for. git is real, over a temporary repository.
"""

from __future__ import annotations

import _paths  # noqa: F401
import io
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
import urllib.parse
import zipfile

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from scripts.toolchain import ci_proof  # noqa: E402

RUN = 51856420908
REPO = "holetz/quenching"
PARTS = 4
SUITE = [f"Full suite 3.13 (part {part} of {PARTS})" for part in range(1, PARTS + 1)]
FLOOR = [f"Full suite 3.11 (part {part} of {PARTS})" for part in range(1, PARTS + 1)]
JOBS = [*SUITE, *FLOOR, "Gate (Python 3.13)", "Gate (Python 3.11)",
        "Windows (focused tests, no administrator rights)",
        "Functional checks (static guards only; the surface-load measurement runs in the opt-in "
        "gate and t...", "Ruff"]
WORKFLOW = (REPO_ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
SKIPPED = "quenching/tests/test_design.py::DesignFront::test_compiles"
MERGE = "5c580db6441e76440e11a21bdb263bcbcf15591d"
STAMP = "2026-12-25T22:19:11.0000000Z "
CUT = "2026-12-25T22:20:00Z"  # when a part of a cancelled run ended
BEFORE, AFTER = "2026-12-25T22:19:00Z", "2026-12-25T22:20:05Z"


def job(name: str, conclusion: str | None, started: str | None = BEFORE, ended: str | None = CUT,
        attempt: int = 1) -> dict:
    return {"name": name, "conclusion": conclusion, "started_at": started, "completed_at": ended,
            "run_attempt": attempt}


def log(head: str, base: str | None, *, part: int = 1, skipped: int = 0) -> str:
    """The log of one part; only part 1 reaches the steps that are not pytest."""
    checkout = [f"HEAD is now at 5c580db Merge {head} into {base}"] if base else []
    checkout += ["[command]/usr/bin/git log -1 --format=%H", MERGE if base else head]
    lines = checkout + [
        "\x1b[36;1m\x1b[0m",
        f"part {part}/{PARTS}: 139 test file(s)",
        "==> unit tests (randomized order, parallel, measured)",
        f"2618 passed, {skipped} skipped, 4 warnings in 207.35s (0:03:27)",
        "==> coverage floor",
        "DEFERRED: the job that sums the parts checks it on their combined data.",
    ]
    if part == 1:
        lines += ["==> surface-load checks",
                  "SKIPPED: set QUENCHING_FUNCTIONAL=1 to measure that the command surface loads.",
                  "Repository verification passed."]
    else:
        lines += ["==> other steps", "DEFERRED: part 1 runs the steps that are not pytest.",
                  f"Repository verification passed (part {part}/{PARTS})."]
    return "".join(f"{STAMP}{line}\n" for line in lines)


class TheProof(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = pathlib.Path(folder.name)
        self.git("init", "-q", "-b", "develop")
        self.base = self.commit(".github/workflows/ci.yml", WORKFLOW)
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
                      "started_at": "2026-12-25T22:18:52Z", "completed_at": "2026-12-25T22:28:35Z"}
                     for number, name in enumerate(JOBS)]
        self.jobs_by_id = dict(enumerate(JOBS))
        self.jobs.append({"id": len(JOBS), "name": "Nightly notice", "conclusion": "skipped",
                          "started_at": "2026-12-25T22:18:52Z"})
        self.read_logs(self.base, skipped={2: 1})
        self.artifacts = [{"id": part, "name": f"junit-3.13-part-{part}", "expired": False,
                           "created_at": "2026-12-25T22:28:30Z"} for part in range(1, PARTS + 1)]
        # The reports by artifact id, which is the part's number.
        self.junit = {part: "<testsuites/>" for part in range(1, PARTS + 1)}
        self.junit[2] = ('<testsuites><testsuite><testcase classname="quenching.tests.test_design.'
                      'DesignFront" name="test_compiles"><skipped type="pytest.skip" message='
                      '"typst is not installed"/></testcase></testsuite></testsuites>')
        self.cancelled_jobs: list[dict] = []
        self.unread = {"check_runs": 0, "jobs": 0, "workflow_runs": 0, "artifacts": 0}
        self.refuse = ""

    def read_logs(self, base: str | None, skipped: dict[int, int]) -> None:
        """The logs by job name: one per part, and the summing job's, which holds the checkout."""
        self.logs = {name: log(self.head, base, part=part, skipped=skipped.get(part, 0))
                     for part, name in enumerate(SUITE, 1)}
        self.logs["Gate (Python 3.13)"] = log(self.head, base).split("==> ")[0]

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

    def gh(self, args: list[str], raw: bool = False) -> tuple[int, str | bytes, str]:
        path = args[-1]
        if self.refuse and self.refuse in " ".join(args):
            return 1, "", "HTTP 502"
        if path.endswith("/zip"):
            self.assertTrue(raw, "a zip read as text is corrupted")
            kept = io.BytesIO()
            with zipfile.ZipFile(kept, "w") as archive:
                archive.writestr("junit.xml", self.junit[int(path.split("/")[-2])])
            return 0, kept.getvalue(), ""
        if path.endswith("/logs"):
            return 0, self.logs[self.jobs_by_id[int(path.split("/")[-2])]], ""
        for part, key, rows in (("/check-runs", "check_runs", self.checks),
                                ("filter=all", "jobs", self.cancelled_jobs)):
            if part in path:
                total = len(rows) + self.unread[key]
                return 0, json.dumps({"total_count": total, key: rows}), ""
        for part, answer in (("/jobs?", {"jobs": self.jobs}),
                             ("/artifacts?", {"artifacts": self.artifacts, "total_count":
                                              len(self.artifacts) + self.unread["artifacts"]})):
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
        self.read_logs(None, skipped={})
        self.artifacts = []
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
        self.read_logs(moved, skipped={})
        self.assertVerdict(1, "which the head lacked")

    def test_a_log_that_does_not_name_the_checkout(self):
        self.logs = {name: text.replace("Merge ", "") for name, text in self.logs.items()}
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

    def job(self, name: str) -> dict:
        return next(job for job in self.jobs if job["name"] == name)

    def test_a_missing_part_or_summing_job(self):
        for name in (SUITE[2], FLOOR[3], "Gate (Python 3.13)", "Gate (Python 3.11)"):
            with self.subTest(name):
                self.setUp()
                self.jobs.remove(self.job(name))
                self.assertVerdict(1, f"partial run: no job {name!r}")

    def test_a_part_or_a_summing_job_that_did_not_end_in_success(self):
        # A skipped required check counts as passed on GitHub; here it proves nothing.
        for name in (SUITE[2], FLOOR[3], "Gate (Python 3.13)", "Gate (Python 3.11)", "Ruff"):
            for conclusion in ("failure", "cancelled", "skipped", None):
                with self.subTest(name, conclusion=conclusion):
                    self.setUp()
                    self.job(name)["conclusion"] = conclusion
                    self.assertVerdict(1, f"job {name!r} ended {conclusion}")

    def test_a_part_that_did_not_measure_its_own_share_and_pass(self):
        name = SUITE[2]
        for old, new in (("parallel, measured", "parallel, affected scope"),
                         ("Repository verification passed", "Repository verification FAILED"),
                         ("part 3/4:", "part 2/4:"), ("part 3/4:", "part 3/3:"),
                         ("part 3/4: ", ""), ("2618 passed", "no tests ran"),
                         ("part 3/4:", "scope: affected against x\n" + STAMP + "part 3/4:")):
            with self.subTest(new):
                self.setUp()
                self.assertIn(old, self.logs[name])
                self.logs[name] = self.logs[name].replace(old, new)
                self.assertVerdict(1, f"{name!r} is not a measured part of the gate that passed")

    def test_a_part_that_ran_another_commit(self):
        self.logs[SUITE[3]] = self.logs[SUITE[3]].replace(MERGE, "0" * 40)
        self.assertVerdict(1, "ran another commit than 'Gate (Python 3.13)'")

    def test_the_skips_of_every_part_add_up(self):
        self.junit[4] = self.junit[2].replace("test_compiles", "test_draws")
        self.read_logs(self.base, skipped={2: 1, 4: 1})
        self.logs[SUITE[3]] = self.logs[SUITE[3]].replace(
            "==> other steps", f"==> a step\n{STAMP}SKIPPED: no tool\n{STAMP}==> other steps")
        proof = self.assertVerdict(0, "skipped tests: 2")
        self.assertEqual(["surface-load checks", "a step"], proof["skippedSteps"])
        self.assertEqual([SKIPPED, SKIPPED.replace("compiles", "draws")],
                         [test for test, _ in proof["skippedTests"]])

    def test_the_legs_come_from_the_workflow_and_a_shape_it_cannot_read_proves_nothing(self):
        names = [job.name for job in ci_proof.expected_jobs(WORKFLOW)]
        self.assertEqual({*map(ci_proof.shown, names)}, {*JOBS, "Nightly notice"})
        five = ci_proof.expected_jobs(WORKFLOW.replace("[1, 2, 3, 4]", "[1, 2, 3, 4, 5]"))
        self.assertIn("Full suite 3.13 (part 5 of 5)", [job.name for job in five])
        for old, new in (("        part: [1, 2, 3, 4]\n", "        part: ${{ fromJSON(x) }}\n"),
                         ("        part: [1, 2, 3, 4]\n", "        part: [1, 2]\n        os: [a, b]\n"),
                         ("strategy.job-total", "inputs.total"),
                         ("needs: suite\n", "needs: [suite, lint]\n"),
                         ("scripts/verify_repo.sh", "scripts/other.sh")):
            with self.subTest(new):
                with self.assertRaises(ci_proof.Refused) as refused:
                    ci_proof.gate_in_parts(ci_proof.expected_jobs(WORKFLOW.replace(old, new)))
                self.assertEqual(2, refused.exception.code)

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

    def test_skipped_tests_that_cannot_be_named(self):
        self.artifacts = []
        proof = self.assertVerdict(2, "kept no junit-3.13-part-2 report")
        self.assertIn(f"on {self.head[:10]}", proof["judged"])
        self.setUp()
        self.artifacts[1]["created_at"] = "2026-12-25T20:00:00Z"  # an earlier attempt's report
        self.assertVerdict(2, "kept no junit-3.13-part-2 report")
        self.setUp()
        self.read_logs(self.base, skipped={2: 2})
        self.assertVerdict(2, "the log counts 2 skipped test(s), the report 1")

    def second_attempt(self) -> None:
        """Part 2 ran twice: attempt 1 was cancelled after it kept a report of the same name, with as
        many skips. The other parts keep the times of attempt 1, as the API lists them."""
        self.run["run_attempt"] = 2
        self.job(SUITE[1]).update(started_at="2026-12-25T22:29:10Z",
                                  completed_at="2026-12-25T22:33:00Z")
        self.artifacts[1]["created_at"] = "2026-12-25T22:32:58Z"
        self.artifacts.insert(0, dict(self.artifacts[1], id=99, created_at="2026-12-25T22:28:30Z"))
        self.junit[99] = self.junit[2].replace("test_compiles", "test_draws")

    def test_a_repeated_part_is_read_from_the_attempt_that_counts(self):
        for newest_first in (False, True):
            with self.subTest(newest_first=newest_first):
                self.setUp()
                self.second_attempt()
                self.junit[4] = self.junit[2].replace("test_compiles", "test_prints")
                self.read_logs(self.base, skipped={2: 1, 4: 1})
                if newest_first:
                    self.artifacts.reverse()
                proof = self.assertVerdict(0, "attempt 2")
                self.assertEqual([SKIPPED, SKIPPED.replace("compiles", "prints")],
                                 [test for test, _ in proof["skippedTests"]])
                self.assertIn("junit-3.13-part-2 = artifact 2, junit-3.13-part-4 = artifact 4",
                              ci_proof.render(proof))

    def test_a_report_whose_attempt_cannot_be_decided_proves_nothing(self):
        def both_in_the_window():
            self.artifacts[0]["created_at"] = "2026-12-25T22:30:00Z"

        def kept_after_the_job():
            self.artifacts[2]["created_at"] = "2026-12-25T22:40:00Z"

        def a_job_without_an_end():
            self.job(SUITE[1])["completed_at"] = None

        def a_report_without_a_time():
            self.artifacts[0]["created_at"] = None

        def a_list_cut_short():
            self.unread["artifacts"] = 1

        def the_right_one_expired():
            self.artifacts[2]["expired"] = True

        for change, reason in ((both_in_the_window, "2 junit-3.13-part-2 reports"),
                               (kept_after_the_job, "kept no junit-3.13-part-2 report"),
                               (a_job_without_an_end, "without a time"),
                               (a_report_without_a_time, "without a time"),
                               (a_list_cut_short, "5 of 6 artifacts read"),
                               (the_right_one_expired, "expired")):
            with self.subTest(change.__name__):
                self.setUp()
                self.second_attempt()
                change()
                self.assertVerdict(2, reason)

    def test_an_unanswered_ci(self):
        for part in ("check-runs", "/runs?", "/jobs?", "/logs", "/artifacts?", "/zip"):
            self.refuse = part
            self.assertEqual(2, self.prove()["code"], part)


if __name__ == "__main__":
    unittest.main()
