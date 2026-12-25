"""The fail-closed branches of the `surface-load checks` block in `scripts/verify_repo.sh`.

The block is cut out of the real script between its two markers and run in a scratch tree with a
stub `functional-checks.sh` and a controlled PATH, so the test never bills a `claude -p` session and
never drifts from the script it guards. A marker that disappears fails the test instead of letting
it pass empty.
"""

import _paths  # noqa: F401
import pathlib
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _tools import WINDOWS, bash  # noqa: E402

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
SCRIPT = REPO_ROOT / "scripts" / "verify_repo.sh"
START = "printf '\\n==> surface-load checks\\n'"
END = "printf '\\nRepository verification passed.\\n'"
BASH = bash()
FUNCTIONAL = REPO_ROOT / "quenching" / "assets" / "checks" / "functional-checks.sh"


def _block() -> str:
    text = SCRIPT.read_text(encoding="utf-8")
    assert START in text and END in text, "surface-load markers moved in verify_repo.sh"
    helpers = text[text.index("FAILED_STEPS=()") : text.index("run_check() {")]
    closing = text[text.index('if [ "${#FAILED_STEPS[@]}" -gt 0 ]') : text.index(END)]
    return "set -Eeuo pipefail\n" + helpers + text[text.index(START) : text.index('if [ "${#FAILED_STEPS[@]}" -gt 0 ]')] + closing


class SurfaceLoadBlock(unittest.TestCase):
    def run_block(self, *, functional=None, claude=False, stub_rc=0):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            checks = root / "quenching" / "assets" / "checks"
            checks.mkdir(parents=True)
            (checks / "functional-checks.sh").write_text(f"exit {stub_rc}\n")
            fakebin = root / "fakebin"
            fakebin.mkdir()
            if WINDOWS:
                # No symlink privilege here, and Git Bash runs a shebang script found on PATH:
                # the fake `bash` hands over to the bash of its own root.
                (fakebin / "bash").write_text('#!/bin/sh\nexec /usr/bin/bash "$@"\n')
            else:
                (fakebin / "bash").symlink_to(BASH)
            if claude:
                fake = fakebin / "claude"
                fake.write_text("#!/bin/sh\nexit 0\n")
                fake.chmod(0o755)
            env = {"PATH": str(fakebin)}
            if functional is not None:
                env["QUENCHING_FUNCTIONAL"] = functional
            return subprocess.run(
                [BASH, "-c", _block()], cwd=root, env=env, capture_output=True, text=True,
                encoding="utf-8",
            )

    def test_without_the_opt_in_it_skips_and_stays_green(self):
        run = self.run_block()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("SKIPPED", run.stdout)

    def test_requested_without_claude_on_path_fails(self):
        run = self.run_block(functional="1")
        self.assertEqual(run.returncode, 1, run.stdout)
        self.assertIn("claude", run.stderr)

    def test_an_inconclusive_exit_2_fails(self):
        run = self.run_block(functional="1", claude=True, stub_rc=2)
        self.assertEqual(run.returncode, 1, run.stdout)
        self.assertIn("exit 2", run.stderr)

    def test_a_failing_exit_1_fails(self):
        run = self.run_block(functional="1", claude=True, stub_rc=1)
        self.assertEqual(run.returncode, 1, run.stdout)

    def test_a_passing_measurement_passes(self):
        run = self.run_block(functional="1", claude=True, stub_rc=0)
        self.assertEqual(run.returncode, 0, run.stderr)


class LineEndingsNotice(unittest.TestCase):
    """The gate names a CRLF-over-LF checkout and its fix, and rewrites nothing."""

    def block(self):
        text = SCRIPT.read_text(encoding="utf-8")
        start, end = "# line-endings notice:", "# end line-endings notice"
        assert start in text and end in text, "line-endings markers moved in verify_repo.sh"
        return text[text.index(start) : text.index(end)]

    def run_in_repo(self, content):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            for argv in (["init", "-q"], ["config", "core.autocrlf", "false"]):
                subprocess.run(["git", "-C", str(root), *argv], check=True)
            (root / "a.txt").write_bytes(b"one\ntwo\n")
            subprocess.run(["git", "-C", str(root), "add", "a.txt"], check=True)
            (root / "a.txt").write_bytes(content)
            run = subprocess.run([BASH, "-c", "set -Eeuo pipefail\n" + self.block()], cwd=root,
                                 capture_output=True, text=True, encoding="utf-8")
            return run, (root / "a.txt").read_bytes()

    def test_crlf_over_an_lf_index_is_named_with_the_fix_and_stays_green(self):
        run, after = self.run_in_repo(b"one\r\ntwo\r\n")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("NOTICE: 1 of the first 200", run.stdout)
        self.assertIn("git rm --cached -r -q . && git reset --hard -q", run.stdout)
        self.assertEqual(after, b"one\r\ntwo\r\n")

    def test_a_file_declared_eol_crlf_prints_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            for argv in (["init", "-q"], ["config", "core.autocrlf", "false"]):
                subprocess.run(["git", "-C", str(root), *argv], check=True)
            (root / ".gitattributes").write_bytes(b"*.cmd text eol=crlf\n")
            (root / "a.cmd").write_bytes(b"one\ntwo\n")
            subprocess.run(["git", "-C", str(root), "add", "."], check=True)
            (root / "a.cmd").write_bytes(b"one\r\ntwo\r\n")
            listing = subprocess.run(["git", "-C", str(root), "ls-files", "--eol", "a.cmd"],
                                     capture_output=True, text=True, check=True).stdout
            self.assertIn("eol=crlf", listing)
            run = subprocess.run([BASH, "-c", "set -Eeuo pipefail\n" + self.block()], cwd=root,
                                 capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotIn("NOTICE", run.stdout)

    def test_a_matching_checkout_prints_nothing(self):
        run, _after = self.run_in_repo(b"one\ntwo\n")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotIn("NOTICE", run.stdout)


class DeployedArrangements(unittest.TestCase):
    """functional-checks measures boxes deployed from the source, never the source itself."""

    def run_checks(self, *args, repo=None):
        argv = [BASH, str(FUNCTIONAL), *args]
        if repo is not None:
            argv.append(str(repo))
        return subprocess.run(argv, capture_output=True, text=True, encoding="utf-8")

    def test_guards_pass(self):
        for flag in ("--selfcheck", "--selftest"):
            run = self.run_checks(flag)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertNotIn("FAIL", run.stdout)

    def test_selftest_rejects_the_source_and_another_box(self):
        run = self.run_checks("--selftest")
        self.assertIn("rejected the source tree path", run.stdout)
        self.assertIn("rejected another box payload", run.stdout)

    def test_a_repository_without_the_source_is_inconclusive_before_any_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = self.run_checks(repo=pathlib.Path(tmp))
        self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
        self.assertIn("no quenching source", run.stderr)


if __name__ == "__main__":
    unittest.main()
