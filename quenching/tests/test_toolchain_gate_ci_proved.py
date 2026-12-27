"""`verify_repo.sh --ci-proved`: with the CI's proof only the remainder runs, without it everything.

The blocks are cut out of the real script between their markers and run in bash, with `python3`
standing for the proof's exit; a marker that disappears fails the test instead of passing empty.
"""

import _paths  # noqa: F401
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _tools import WINDOWS, bash  # noqa: E402

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
TEXT = (REPO_ROOT / "scripts" / "verify_repo.sh").read_text(encoding="utf-8")
BASH = bash()


def _block(start: str, end: str) -> str:
    assert start in TEXT and end in TEXT, f"{start!r} or {end!r} moved in verify_repo.sh"
    return TEXT[TEXT.index(start) : TEXT.index(end, TEXT.index(start))]


@unittest.skipIf(WINDOWS, "the release gate runs on a POSIX bash")
class TheCiProvedGate(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = pathlib.Path(folder.name, "repo")
        self.tmp = pathlib.Path(folder.name, "tmp")
        self.repo.mkdir()
        self.tmp.mkdir()
        for name in ("CHANGELOG.md", "code.py"):
            (self.repo / name).write_text("a\n", encoding="utf-8")
        for args in (["init", "-q"], ["add", "."],
                     ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c",
                      "core.hooksPath=", "-c", "commit.gpgsign=false", "commit", "-q", "-m", "a"]):
            subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True)

    def proof(self, code: int, asked: int = 1, tests: str = "t.py::A::b\n"):
        script = (
            "set -Eeuo pipefail\n"
            f'python3() {{ if [ {code} = 0 ]; then printf "{tests}" > "$GATE_TMP/skipped-tests"; fi;'
            f" echo READ; return {code}; }}\n"
            f'GATE_TMP="{self.tmp.as_posix()}"\nCI_PROVED_ASKED={asked}\nCI_PROVED=0\n'
            "WITH_COVERAGE=1\nTARGETS=(quenching/tests)\n"
            + _block("# ci proof", "# end ci proof")
            + 'echo "R=$CI_PROVED $WITH_COVERAGE ${TARGETS[*]-}"\n'
        )
        done = subprocess.run([BASH, "-c", script], cwd=self.repo, capture_output=True, text=True,
                              check=False)
        self.assertEqual(0, done.returncode, done.stderr)
        return done.stdout.splitlines()[-1], done.stdout

    def test_a_proof_leaves_only_the_skipped_tests(self):
        self.assertEqual("R=1 0 t.py::A::b", self.proof(0)[0])
        self.assertEqual("R=1 0 ", self.proof(0, tests="")[0])

    def test_without_a_proof_the_whole_gate_runs(self):
        for code in (1, 2, 127):  # not proved, could not tell, no interpreter
            self.assertEqual("R=0 1 quenching/tests", self.proof(code)[0], code)

    def test_an_ordinary_gate_never_asks_the_ci(self):
        result, out = self.proof(0, asked=0)
        self.assertEqual("R=0 1 quenching/tests", result)
        self.assertNotIn("READ", out)

    def test_the_changelog_entry_may_be_dirty_and_nothing_else(self):
        (self.repo / "CHANGELOG.md").write_text("b\n", encoding="utf-8")
        self.assertTrue(self.proof(0)[0].startswith("R=1"))
        (self.repo / "code.py").write_text("b\n", encoding="utf-8")
        result, out = self.proof(0)
        self.assertEqual("R=0 1 quenching/tests", result)
        self.assertNotIn("READ", out)

    def test_an_untracked_file_pytest_could_load_is_named(self):
        for name in ("conftest.py", "sub/mod.so", "ext.pyd", "sub/pytest.ini", "pyproject.toml"):
            path = self.repo / name
            path.parent.mkdir(exist_ok=True)
            path.write_text("", encoding="utf-8")
            result, out = self.proof(0)
            self.assertEqual("R=0 1 quenching/tests", result, name)
            self.assertNotIn("READ", out)
            self.assertIn(f"\n{name}\n", out)
            path.unlink()

    def test_another_untracked_file_or_an_ignored_one_keeps_the_proof(self):
        (self.repo / ".git" / "info" / "exclude").write_text("conftest.py\n", encoding="utf-8")
        (self.repo / "notes.txt").write_text("", encoding="utf-8")
        self.assertTrue(self.proof(0)[0].startswith("R=1"))
        (self.repo / "conftest.py").write_text("", encoding="utf-8")
        self.assertTrue(self.proof(0)[0].startswith("R=0"), "a personal exclude hides nothing")
        (self.repo / ".gitignore").write_text("conftest.py\n", encoding="utf-8")
        self.assertTrue(self.proof(0)[0].startswith("R=1"))

    def rest(self, skipped: str, ran: str) -> str:
        (self.tmp / "skipped-steps").write_text(skipped, encoding="utf-8")
        script = (
            "set -Eeuo pipefail\nFAILED_STEPS=()\n"
            'record_failure() { FAILED_STEPS+=("$1"); }\n'
            f'GATE_TMP="{self.tmp.as_posix()}"\nCI_PROVED=1\nRAN_STEPS=({ran})\n'
            + _block("# ci rest", "# end ci rest")
            + 'echo "F=${FAILED_STEPS[*]-}"\n'
        )
        done = subprocess.run([BASH, "-c", script], capture_output=True, text=True, check=True)
        return done.stdout.splitlines()[-1]

    def test_a_step_the_ci_skipped_must_run_here(self):
        self.assertEqual("F=", self.rest("surface-load checks\n", '"ruff" "surface-load checks"'))
        self.assertIn("surface-load checks (skipped", self.rest("surface-load checks\n", '"ruff"'))

    def test_an_unknown_argument_is_refused_before_anything_runs(self):
        done = subprocess.run([BASH, "scripts/verify_repo.sh", "--ci-proven"], cwd=REPO_ROOT,
                              capture_output=True, text=True, check=False)
        self.assertEqual(2, done.returncode)
        self.assertNotIn("==>", done.stdout)


class TheReleaseRunsWhatTheCiDoesNot(unittest.TestCase):
    """A step that only an opt-in reaches is one the CI never runs: the release must opt in."""

    def test_the_release_sets_every_opt_in_of_the_gate(self):
        opt_ins = set(re.findall(r'"\$\{(QUENCHING_\w+):-\}" != "1"', TEXT))
        self.assertEqual({"QUENCHING_FUNCTIONAL"}, opt_ins)
        workflow = (REPO_ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        commands = re.findall(r"(?m)^[^#\n]*uv run bash scripts/verify_repo\.sh.*$", workflow)
        self.assertEqual(1, len(commands))
        self.assertTrue(commands[0].endswith("verify_repo.sh"), commands[0])
        skill = (REPO_ROOT / ".agents/skills/release/SKILL.md").read_text(encoding="utf-8")
        local = re.findall(r"(?m)^\( cd .*&& (.*scripts/verify_repo\.sh.*) \)$", skill)
        self.assertEqual(1, len(local))
        for name in opt_ins:
            self.assertIn(f"{name}=1", local[0])
            self.assertNotIn(name + ":", workflow)

    def test_the_release_reads_the_check_runs_against_their_total(self):
        for root in (".agents", ".claude"):
            skill = (REPO_ROOT / root / "skills/release/SKILL.md").read_text(encoding="utf-8")
            reading = re.findall(r"(?m)^gh api .*/check-runs.*$", skill)
            self.assertEqual(1, len(reading), root)
            self.assertIn("/check-runs?per_page=100", reading[0])
            self.assertIn("{total_count,", reading[0])
            self.assertIn("must number `total_count`", skill)

    def test_the_skill_and_the_standard_say_the_rule_in_the_same_words(self):
        rules = []
        for path in (".agents/skills/release/SKILL.md",
                     "docs/standards/ci-cd/versioning-release.md"):
            text = (REPO_ROOT / path).read_text(encoding="utf-8")
            found = re.search(r"(?m)^\*\*The CI's proof stands.*(?:\n.+)*", text)
            self.assertIsNotNone(found, path)
            rules.append(found.group(0))
        self.assertEqual(rules[0], rules[1])


if __name__ == "__main__":
    unittest.main()
