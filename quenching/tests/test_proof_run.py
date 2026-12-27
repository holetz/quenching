"""`cq proof run`: the declared command, and the record only a run of its own may leave."""

import json
import os
import pathlib
import shlex
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import _paths  # noqa: F401 — must precede the `quenching` import
from quenching.config import ci
from quenching.proof import run as proof_run
from quenching.proof.config import _cost

CQ = pathlib.Path(__file__).resolve().parents[1] / "assets" / "bin" / "cq"
PYTHON = shlex.quote(pathlib.Path(sys.executable).as_posix())
INTEGRATION = ci.INTEGRATION_SCOPES


def git(root, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=root,
                          check=True, capture_output=True, text=True).stdout.strip()


class Target(unittest.TestCase):
    """A repository that does not ignore `.quenching/`, as a target may be."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name).resolve() / "target"
        (self.root / ".agents").mkdir(parents=True)
        git(self.root, "init", "-q")

    def commit(self, script="", *, scopes=None, **cost):
        """Commit `gate.py` holding `script`, and the scopes that run it."""
        command = f"{PYTHON} gate.py"
        scopes = scopes or {"ci": command, "close": f"{command} close", "task": f"{command} <path>"}
        (self.root / "gate.py").write_text(script, encoding="utf-8")
        (self.root / ".agents/quenching.json").write_text(
            json.dumps({"proof": {"cost": {"scopes": scopes, **cost}}}), encoding="utf-8")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "gate")
        return git(self.root, "rev-parse", "HEAD")

    def run_scope(self, scope="ci", target=None):
        with mock.patch("sys.stderr"):
            return proof_run.run(str(self.root), scope, target)

    def proven(self, head, scopes=ci.FULL):
        return ci.proven_exit(str(self.root), head, scopes)

    @property
    def record(self):
        return self.root / ci.GATE_RECORD


class TheRecord(Target):
    def test_a_green_ci_scope_proves_its_commit_for_every_base(self):
        head = self.commit("print('all good')")
        payload, code = self.run_scope()
        self.assertEqual((0, True, ["all good"]), (code, payload["ok"], payload["tail"]))
        self.assertEqual(0, self.proven(head))
        self.assertIsNone(self.proven("0" * 40))
        self.assertEqual("", git(self.root, "status", "--porcelain"))

    def test_the_close_scope_proves_only_the_integration_branch(self):
        head = self.commit()
        self.run_scope("close")
        self.assertIsNone(self.proven(head))
        self.assertEqual(0, self.proven(head, INTEGRATION))

    def test_the_task_scope_records_nothing_and_keeps_the_record_there_is(self):
        head = self.commit("import sys; print(sys.argv[1:])")
        payload, _ = self.run_scope("task", "tests/a b.py")
        self.assertEqual("['tests/a b.py']", payload["tail"][0])
        self.assertNotIn("record", payload)
        self.assertFalse(self.record.exists())
        self.run_scope()
        self.run_scope("task", "x")
        self.assertEqual(0, self.proven(head))

    def test_a_red_run_is_recorded_red_and_names_what_repeats_it(self):
        head = self.commit("raise SystemExit(3)", rerun="make again")
        payload, code = self.run_scope()
        self.assertEqual((1, 3, "make again"), (code, payload["exit"], payload["rerun"]))
        self.assertEqual(3, self.proven(head))

    def test_a_tree_not_clean_before_or_after_leaves_no_record(self):
        self.commit("open('made.txt', 'w').write('x')")
        self.run_scope()                       # clean before, dirty after
        self.assertFalse(self.record.exists())
        payload, code = self.run_scope()       # dirty before
        self.assertEqual((0, None), (code, payload["record"]))
        self.assertIn("before", payload["noRecord"])
        self.assertFalse(self.record.exists())

    def test_a_commit_made_during_the_run_leaves_no_record(self):
        head = self.commit("import subprocess\nsubprocess.run(['git', '-c', 'user.name=t', '-c', "
                           "'user.email=t@t', 'commit', '-q', '--allow-empty', '-m', 'x'], check=True)")
        payload, _ = self.run_scope()
        self.assertIn("HEAD moved", payload["noRecord"])
        self.assertIsNone(self.proven(head))
        self.assertFalse(self.record.exists())

    def test_the_old_record_never_survives_a_run_that_proves_nothing(self):
        head = self.commit()
        self.run_scope()
        self.assertEqual(0, self.proven(head))
        (self.root / "stray.txt").write_text("x", encoding="utf-8")
        self.run_scope()
        self.assertIsNone(self.proven(head))

    @unittest.skipIf(os.name == "nt", "a signal's exit is POSIX's")
    def test_a_killed_command_leaves_no_record(self):
        self.commit("import os, signal; os.kill(os.getpid(), signal.SIGKILL)")
        payload, code = self.run_scope()
        self.assertEqual((1, "the command was killed"), (code, payload["noRecord"]))
        self.assertFalse(self.record.exists())

    @unittest.skipIf(os.name == "nt", "SIGTERM is POSIX's")
    def test_an_interrupted_run_ends_the_command_and_leaves_no_record(self):
        self.commit("import os, pathlib, time\npathlib.Path('.quenching/pid').write_text(str(os.getpid()))\n"
                    "time.sleep(60)")
        started = subprocess.Popen([sys.executable, str(CQ), "proof", "run", "ci"], cwd=self.root,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        pid_file = self.root / ".quenching/pid"
        for _ in range(300):
            if pid_file.exists() and pid_file.read_text():
                break
            time.sleep(0.1)
        started.send_signal(signal.SIGTERM)
        self.assertEqual(143, started.wait(timeout=30))
        with self.assertRaises(ProcessLookupError):
            os.kill(int(pid_file.read_text()), 0)
        self.assertFalse(self.record.exists())


class TheGateThatKeepsItsOwnRecord(Target):
    def own(self, code=0, **fields):
        """A gate that writes a record of its own before it ends."""
        body = {"schema": 1, "exit": 0, "scope": "full", "dirty": False, **fields}
        return self.commit("import json, subprocess\n"
                           "head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()\n"
                           f"body = {{'head': head, **{body!r}}}\n"
                           f"open({ci.GATE_RECORD!r}, 'w').write(json.dumps(body))\nraise SystemExit({code})")

    def test_a_narrower_scope_stays(self):
        for scope in ("affected", "part", "ci-proved"):
            with self.subTest(scope=scope):
                head = self.own(scope=scope)
                payload, _ = self.run_scope()
                self.assertEqual(scope, payload["record"]["scope"])
                self.assertIsNone(self.proven(head))

    def test_a_wider_scope_is_not_gained(self):
        self.own(scope="full")
        self.assertEqual("affected", self.run_scope("close")[0]["record"]["scope"])
        self.assertEqual("full", self.run_scope("ci")[0]["record"]["scope"])

    def test_the_exit_is_the_observed_one_and_a_recorded_red_stays_red(self):
        head = self.own(code=4)
        self.run_scope()
        self.assertEqual(4, self.proven(head))
        self.own(exit=5)
        payload, code = self.run_scope()
        self.assertEqual((1, 5, False), (code, payload["record"]["exit"], payload["ok"]))

    def test_a_record_that_does_not_prove_this_commit_is_dropped(self):
        for fields in ({"dirty": True}, {"head": "0" * 40}, {"schema": 9}):
            with self.subTest(fields=fields):
                self.own(**fields)
                self.assertIn("noRecord", self.run_scope()[0])
                self.assertFalse(self.record.exists())


class TheDeclaration(Target):
    def refused(self, scope="ci", target=None):
        with self.assertRaises(proof_run.RunRefusal) as caught:
            self.run_scope(scope, target)
        return caught.exception.payload["code"]

    def test_a_scope_of_the_local_or_the_user_layer_does_not_run(self):
        (self.root / ".agents/quenching.json").write_text("{}", encoding="utf-8")
        doc = json.dumps({"proof": {"cost": {"scopes": {"ci": f"{PYTHON} --version"}}}})
        (self.root / ".agents/quenching.local.json").write_text(doc, encoding="utf-8")
        user = self.root.parent / "user.json"
        user.write_text(doc, encoding="utf-8")
        with mock.patch.dict(os.environ, {"QUENCHING_USER_CONFIG": str(user)}):
            self.assertEqual("pf-run-undeclared", self.refused())

    def test_what_needs_a_shell_is_refused_and_nothing_runs(self):
        for tail in ("&& true", "| tee x", "; true", "> x", "$HOME", '"$HOME"', "`id`", "tests/*.py", "<path>",
                     "{a,b}", "~/x", "# x", "'open"):
            with self.subTest(tail=tail):
                self.commit("open('ran', 'w')", scopes={"ci": f"{PYTHON} gate.py {tail}"})
                self.assertEqual("pf-run-shell", self.refused())
                self.assertFalse((self.root / "ran").exists())

    def test_quoted_text_and_leading_assignments_need_no_shell(self):
        env, argv = proof_run.split("A=1 B='x y' bash -c 'a && $b' ./... 50% a~b")
        self.assertEqual(({"A": "1", "B": "x y"}, ["bash", "-c", "a && $b", "./...", "50%", "a~b"]), (env, argv))

    def test_the_target_belongs_to_the_task_scope_alone(self):
        self.commit()
        for scope, target in (("task", None), ("task", "-x"), ("task", ""), ("ci", "tests")):
            with self.subTest(scope=scope, target=target):
                self.assertEqual("pf-run-target", self.refused(scope, target))
        self.assertEqual("pf-run-scope", self.refused("full"))

    def test_a_target_is_one_word_whatever_it_holds(self):
        env, argv = proof_run.split("run --only=<path>", "a b; $(id) 'c")
        self.assertEqual(({}, ["run", "--only=a b; $(id) 'c"]), (env, argv))

    # A script with white space, one without, one that is the target alone, and two behind other forms of the option.
    SCRIPTS = ("bash -c 'echo <path>'", "bash -c 'echo;<path>'", "bash -c <path>", "bash -lc <path>",
               "bash -ce 'echo;<path>'", "bash -c -- 'echo <path>'")

    def test_a_target_that_would_be_the_whole_script_of_a_shell_is_refused(self):
        for command in ("bash -c <path>", "bash -lc <path>", "bash -ce <path>", "bash -c -e <path>", "sh -c -- <path>",
                        "bash -c - <path>", "zsh -ec <path>", "dash -cx <path>", "ksh -c +e <path>", "ash -c <path>",
                        "bash -euo pipefail -c <path>", "bash -co pipefail <path>", "bash --norc -c <path>",
                        "/bin/bash -ce <path>", "env A=1 bash -ce <path>", "A=1 bash -ce <path>",
                        "bash -ce ' <path>; '"):
            with self.subTest(command=command):
                with self.assertRaises(proof_run.RunRefusal) as caught:
                    proof_run.split(command, "tests")
                self.assertEqual("pf-run-target", caught.exception.payload["code"])

    def test_a_script_file_or_no_shell_takes_the_target_as_before(self):
        for command in ("bash <path>", "bash -e <path>", "bash gate.sh <path>", "bash gate.sh -c <path>",
                        "bash -- -c <path>", "bash -c 'run \"$0\"' <path>", "run -ce <path>", "run -c -- <path>"):
            with self.subTest(command=command):
                self.assertEqual("tests", proof_run.split(command, "tests")[1][-1])

    def test_a_target_never_adds_a_command_to_the_script_it_enters(self):
        for command in self.SCRIPTS:
            self.commit(scopes={"task": command})
            for target in ("x; touch pwned", "x;touch${IFS}pwned", "$(touch pwned)", "`touch pwned`", "x\ntouch pwned",
                           "x' ; touch pwned; '", 'x"', "x\\", "x y", "x|y", "x&y", "x>pwned", "a.py::t[x]"):
                with self.subTest(command=command, target=target):
                    with self.assertRaises(proof_run.RunRefusal) as caught:
                        self.run_scope("task", target)
                    self.assertEqual("pf-run-target", caught.exception.payload["code"])
                    self.assertFalse((self.root / "pwned").exists())
                    self.assertFalse((self.root / ".quenching").exists())

    def test_a_plain_target_enters_a_script(self):
        self.commit(scopes={"task": "bash -c 'echo ran <path>'"})
        payload, code = self.run_scope("task", "tests/a-b_c.py::T::t")
        self.assertEqual((0, ["ran tests/a-b_c.py::T::t"]), (code, payload["tail"]))

    def test_a_target_that_is_a_word_of_its_own_keeps_a_pytest_id(self):
        for command in (f"{PYTHON} gate.py <path>", f"{PYTHON} gate.py --only=<path>"):
            self.commit("import sys; print(sys.argv[1])", scopes={"task": command})
            for target in ("a.py::t[x]", "a.py::t[x y;$z]"):
                with self.subTest(command=command, target=target):
                    payload, code = self.run_scope("task", target)
                    self.assertEqual((0, target), (code, payload["tail"][0].removeprefix("--only=")))

    def test_a_missing_program_is_a_refusal_that_keeps_the_record(self):
        self.commit(scopes={"ci": "no-such-program-3168 test"})
        self.record.parent.mkdir(parents=True)
        self.record.write_text("{}", encoding="utf-8")
        self.assertEqual("pf-run-program-missing", self.refused())
        self.assertTrue(self.record.exists())

    def test_the_rerun_command_is_optional_and_a_non_empty_text(self):
        self.assertEqual(({"rerun": "x"}, {}), _cost({"rerun": " x "}))
        self.assertEqual("pf-config-invalid", _cost({"rerun": ""})[1]["code"])


class TheRunItself(Target):
    def test_the_whole_log_is_kept_and_the_end_is_shown(self):
        self.commit("import sys\nfor n in range(200): print(n)\nsys.exit(1)")
        payload, _ = self.run_scope()
        self.assertEqual(["160", "199"], [payload["tail"][0], payload["tail"][-1]])
        self.assertEqual(200, len(pathlib.Path(payload["log"]).read_text().splitlines()))

    def test_the_temporary_root_is_the_run_s_own_and_goes_with_it(self):
        self.commit("import tempfile; print(tempfile.gettempdir())")
        parent = self.root.parent
        with mock.patch.dict(os.environ, {proof_run.TMP_OVERRIDE: str(parent)}):
            used = pathlib.Path(self.run_scope()[0]["tail"][0])
        self.assertEqual(parent, used.parent)
        self.assertFalse(used.exists())
        self.commit("import tempfile; print(tempfile.gettempdir())", tempRoot="system")
        self.assertEqual(tempfile.gettempdir(), self.run_scope()[0]["tail"][0])

    def test_a_ram_disk_without_room_is_not_used(self):
        with mock.patch.object(proof_run, "MIN_FREE_BYTES", 2**80), \
                mock.patch.dict(os.environ, {proof_run.TMP_OVERRIDE: ""}):
            self.assertEqual(tempfile.gettempdir(), proof_run.temp_parent())

    def test_the_verb_answers_with_the_three_exits(self):
        self.commit("import sys; sys.exit(7)", scopes={"ci": f"{PYTHON} gate.py", "close": f"{PYTHON} --version"})

        def cq(*args):
            return subprocess.run([sys.executable, str(CQ), "proof", "run", *args], cwd=self.root,
                                  capture_output=True, text=True, encoding="utf-8")
        self.assertEqual([1, 0, 2], [cq(scope).returncode for scope in ("ci", "close", "task")])
        payload = json.loads(cq("ci", "--json").stdout)
        self.assertEqual((7, "full"), (payload["exit"], payload["record"]["scope"]))
        self.assertIn("FAILED (exit 7", cq("ci").stdout)


if __name__ == "__main__":
    unittest.main()
