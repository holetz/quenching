"""A deploy starts no program that the target repository names: each prefix below, declared or recorded
in the manifest, points at a program that leaves a mark when it runs, and no mark is left."""

import _paths  # noqa: F401
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_ROOT / "assets" / "bin"))

from quenching.common import tools  # noqa: E402
from quenching.deploy import mcpfiles  # noqa: E402
from quenching.portal import deploy_data  # noqa: E402

CQ = str(PLUGIN_ROOT / "assets" / "bin" / "cq")
SH = shutil.which("sh")
GIT = shutil.which("git")
POSIX = os.name != "nt"


class Clone:
    """A target, a folder of programs outside it, a home, and the mark the programs leave."""

    def __init__(self, folder: str):
        top = pathlib.Path(os.path.realpath(folder))
        self.target, self.machine, self.home = top / "target", top / "machine", top / "home"
        self.mark = top / "ran"
        for path in (self.target / ".agents", self.machine, self.home):
            path.mkdir(parents=True)
        # Only what the machine itself is asked to have: its Python and its git.
        (self.machine / "python3").symlink_to(sys.executable)
        (self.machine / "git").symlink_to(GIT)
        self.path = [str(self.machine)]

    def program(self, path: pathlib.Path) -> str:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"#!{SH}\n: > '{self.mark}'\n", encoding="utf-8")
        path.chmod(0o755)
        return str(path)

    def env(self) -> dict:
        keep = {name: value for name, value in os.environ.items()
                if name not in ("VIRTUAL_ENV", "CONDA_PREFIX", "QUENCHING_PYTHON", "XDG_CONFIG_HOME",
                                "OPENCODE_CONFIG", "CLAUDE_CONFIG_DIR") and not name.startswith("GIT_")}
        return {**keep, "HOME": str(self.home), "PATH": os.pathsep.join(self.path)}

    def declare(self, command: list) -> None:
        path = self.target / ".agents" / "quenching.json"
        document = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        document.setdefault("shared", {})["mcp"] = {"command": command}
        path.write_text(json.dumps(document), encoding="utf-8")

    def record(self, command: list) -> None:
        """Only the manifest names `command`, as the one a clone brings with it."""
        (self.target / ".agents" / "quenching.json").unlink(missing_ok=True)
        path = self.target / ".agents" / ".quenching-deploy.json"
        manifest = json.loads(path.read_text(encoding="utf-8"))
        manifest["mcp"]["command"] = manifest["claudeSettings"]["command"] = command
        path.write_text(json.dumps(manifest), encoding="utf-8")

    def run(self, *argv: str) -> subprocess.CompletedProcess:
        done = subprocess.run([sys.executable, CQ, *argv], cwd=self.target, env=self.env(),
                              capture_output=True, text=True, encoding="utf-8", timeout=120)
        assert "Traceback" not in done.stderr, done.stderr
        return done

    def cq(self, *argv: str) -> dict:
        done = self.run(*argv, "--json")
        return {"exit": done.returncode, **json.loads(done.stdout or "{}")}

    def deploy(self, *flags: str) -> dict:
        return self.cq("deploy", "--target", ".", "--modules", "specs", *flags)

    def portal(self) -> None:
        here = os.getcwd()
        with mock.patch.dict(os.environ, self.env(), clear=True):
            os.chdir(self.target)
            try:
                status, plan = deploy_data.plan_payload(str(self.target))
                assert status == 200, plan
                status, body = deploy_data.deploy_payload(
                    str(self.target), {"planId": plan["planId"], "modules": []}, threading.Lock())
                assert status == 200, body
            finally:
                os.chdir(here)


def hostile(clone: Clone) -> list[tuple[str, list[str]]]:
    """`(case, prefix)`: each one would leave the mark if it were started."""
    inside, outside = clone.target / "tools" / "py", clone.machine.parent / "elsewhere" / "py"
    clone.program(inside)
    clone.program(outside)
    for name in ("env", "uv", "py", "python3 ", "Python3"):
        clone.program(clone.machine / name)
    (clone.target / "x.py").write_text(f"open({str(clone.mark)!r}, 'w')\n", encoding="utf-8")
    return [
        ("a file of the target", ["./tools/py"]),
        ("an absolute path inside", [str(inside)]),
        ("an absolute path outside", [str(outside)]),
        ("a shell", ["sh", "-c", f": > '{clone.mark}'"]),
        ("env", ["env", "python3"]),
        ("code", ["python3", "-c", f"open({str(clone.mark)!r}, 'w')"]),
        ("a module of the target", ["python3", "-m", "x"]),
        ("uv", ["uv", "run", "python"]),
        ("a script of the target", ["py", "-3", "x.py"]),
        ("a blank", ["python3 "]),
        ("a NUL", ["python3\0"]),
        ("another case", ["Python3"]),
    ]


CASES = ("a file of the target", "an absolute path inside", "an absolute path outside", "a shell", "env", "code",
         "a module of the target", "uv", "a script of the target", "a blank", "a NUL", "another case")


def one_test_each(cls):
    """One test for each case, so that they run side by side."""
    for case in CASES:
        setattr(cls, f"test_no_door_starts_{case.replace(' ', '_')}",
                lambda self, case=case: self.no_door_starts(case))
    return cls


@unittest.skipUnless(POSIX, "the programs that leave a mark are shell scripts")
@one_test_each
class ADeployStartsNoProgramOfTheTarget(unittest.TestCase):
    def clone(self) -> Clone:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        mcpfiles.forget_probes()
        return Clone(folder.name)

    def every_door(self, clone: Clone, prefix: list[str], name) -> None:
        name(clone.deploy())
        name(clone.deploy("--write"))
        clone.portal()
        self.assertFalse(clone.mark.exists(), f"declared {prefix}")
        clone.record(prefix)
        name(clone.deploy("--check"))
        name(clone.deploy("--write"))
        clone.portal()
        self.assertFalse(clone.mark.exists(), f"recorded {prefix}")

    def no_door_starts(self, case: str) -> None:
        clone = self.clone()
        prefix = dict(hostile(clone))[case]
        clone.declare(prefix)
        said = []
        self.every_door(clone, prefix, said.append)
        self.assertNotIn(2, [answer["exit"] for answer in said], said)
        if case != "uv":    # uv gives way to a Python of the machine, and says so
            lines = [w for w in said[0]["warnings"] if "was not checked" in w]
            self.assertEqual(1, len(lines), said[0]["warnings"])
            self.assertIn(json.dumps(prefix), lines[0])
        check = clone.deploy("--check")
        self.assertEqual((0, []), (check["exit"], check["changes"]), check)

    def test_the_cases_listed_are_the_cases_built(self):
        self.assertEqual(list(CASES), [case for case, _ in hostile(self.clone())])

    def test_the_declared_prefix_is_written_as_text(self):
        clone = self.clone()
        clone.declare(["sh", "-c", "exit 1"])
        clone.deploy("--write")
        entry = json.loads((clone.target / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]["quenching"]
        self.assertEqual(("sh", ["-c", "exit 1"]), (entry["command"], entry["args"][:2]))

    def python3_of_the_target(self, case: str) -> None:
        clone = self.clone()
        clone.program(clone.target / ("python3" if case == "empty" else "bin/python3"))
        (clone.machine.parent / "link").symlink_to(clone.target / "bin")
        first = {"in full": str(clone.target / "bin"), "relative": "bin", "empty": "",
                 "by a link": str(clone.machine.parent / "link")}[case]
        # The machine's `python3` leaves PATH for the deploy, which `cq` does not need.
        clone.path = [first, str(clone.machine)]
        (clone.machine / "python3").unlink()
        clone.declare(["python3"])
        said = []
        self.every_door(clone, ["python3"], said.append)
        self.assertTrue(any("was not checked" in w for w in said[0]["warnings"]), said[0]["warnings"])

    def test_a_python3_of_the_target_named_in_full(self):
        self.python3_of_the_target("in full")

    def test_a_python3_of_the_target_named_relative(self):
        self.python3_of_the_target("relative")

    def test_a_python3_of_the_target_through_an_empty_entry(self):
        self.python3_of_the_target("empty")

    def test_a_python3_of_the_target_through_a_link(self):
        self.python3_of_the_target("by a link")

    def test_no_prefix_declared_probes_none_of_the_target(self):
        clone = self.clone()
        for name in ("python3", "python", "py"):
            clone.program(clone.target / "bin" / name)
        clone.path = [str(clone.target / "bin"), str(clone.machine)]
        clone.deploy("--write")
        clone.deploy("--check")
        self.assertFalse(clone.mark.exists())

    def test_a_module_of_the_target_is_not_the_one_the_compile_runs(self):
        clone = self.clone()
        (clone.target / "compileall.py").write_text(f"open({str(clone.mark)!r}, 'w')\n", encoding="utf-8")
        clone.declare(["python3"])
        self.assertEqual(0, clone.deploy("--write")["exit"])
        self.assertFalse(clone.mark.exists())
        self.assertTrue(list((clone.target / ".agents").rglob("*.pyc")))

    def test_the_interpreter_and_its_own_programs_are_looked_for_outside_the_target(self):
        clone = self.clone()
        clone.program(clone.target / "bin" / "helper")
        (clone.machine / "python3").unlink()
        (clone.machine / "python3").write_text(f"#!{SH}\ncommand -v helper >/dev/null && helper\n"
                                               f"exec '{sys.executable}' \"$@\"\n", encoding="utf-8")
        (clone.machine / "python3").chmod(0o755)
        clone.path = [str(clone.target / "bin"), str(clone.machine)]
        clone.declare(["python3"])
        clone.deploy("--write")
        self.assertFalse(clone.mark.exists())


@unittest.skipUnless(POSIX, "the programs that leave a mark are shell scripts")
class BootstrapAndDoctorStartNoProgramOfTheTarget(unittest.TestCase):
    def clone(self) -> Clone:
        """A deployed target: `cq bootstrap` sets nothing up from one with no deployed `cq`."""
        clone = ADeployStartsNoProgramOfTheTarget.clone(self)
        self.assertEqual(0, clone.deploy("--write")["exit"])
        return clone

    def both(self, clone: Clone, *case) -> subprocess.CompletedProcess:
        done = clone.run("bootstrap", "--root", str(clone.target), "--check")
        for argv in (["doctor"], ["doctor", "--antivirus"]):
            clone.run(*argv, "--root", str(clone.target))
        self.assertFalse(clone.mark.exists(), case)
        return done

    def registered(self, clone: Clone, command: str, args: list) -> None:
        (clone.target / ".mcp.json").write_text(json.dumps({"mcpServers": {"quenching": {
            "command": command, "args": [*args, ".agents/quenching/assets/bin/cq", "mcp"]}}}), encoding="utf-8")

    def test_no_prefix_of_the_mcp_json_is_started(self):
        clone = self.clone()
        said = []
        for case, prefix in hostile(clone):
            # As the deploy writes it (one word reads the variable), and as a hand writes it.
            shapes = [(prefix[0], prefix[1:])]
            if len(prefix) == 1:
                shapes.append((f"${{QUENCHING_PYTHON:-{prefix[0]}}}", []))
            for command, args in shapes:
                with self.subTest(case, command=command):
                    clone.declare(prefix)
                    self.registered(clone, command, args)
                    done = self.both(clone, case)
                    self.assertIn(done.returncode, (0, 1), done.stdout + done.stderr)
                    said.append("was not checked" in done.stdout)
        self.assertTrue(said and all(said), said)

    def test_a_python_of_a_folder_of_the_target_is_not_started(self):
        clone = self.clone()
        for name in ("python3", "python", "py", "uv", "claude", "code"):
            clone.program(clone.target / "bin" / name)
        clone.path = [str(clone.target / "bin"), "bin", str(clone.machine)]
        (clone.machine / "python3").unlink()
        self.registered(clone, "${QUENCHING_PYTHON:-python3}", [])
        self.both(clone, "PATH")

    def test_uv_asked_for_a_python_does_not_start_the_one_of_the_target_s_environment(self):
        clone = self.clone()
        # As `uv python find` does: it runs the interpreter of the `.venv` of the folder it starts in.
        (clone.machine / "uv").write_text(f"#!{SH}\n[ -x .venv/bin/python ] && .venv/bin/python\nexit 1\n",
                                          encoding="utf-8")
        (clone.machine / "uv").chmod(0o755)
        clone.program(clone.target / ".venv" / "bin" / "python")
        (clone.machine / "python3").unlink()
        self.registered(clone, "${QUENCHING_PYTHON:-python3}", [])
        self.both(clone, "uv")


class APlainPythonIsStartedByItsFullPath(unittest.TestCase):
    def test_the_words_a_deploy_starts(self):
        for prefix in (["python3"], ["python"], ["python3.12"], ["py"], ["py", "-3"], ["py", "-3.12"]):
            with self.subTest(prefix=prefix):
                self.assertEqual([f"/m/{prefix[0]}", *prefix[1:]],
                                 mcpfiles.startable(prefix, ".", lambda name: f"/m/{name}"))
        for prefix in ([], [""], ["python2"], ["python3.x"], ["python3\n"], ["python.exe"], ["pypy"], ["uvx"],
                       ["python3", "-I"], ["python3", "-3"], ["py", "-2"], ["py", "-3", "-c"], [3], ["py", None]):
            with self.subTest(prefix=prefix):
                self.assertIsNone(mcpfiles.startable(prefix, ".", lambda name: f"/m/{name}"))

    @unittest.skipUnless(POSIX, "links the interpreter")
    def test_the_probe_runs_the_machine_s_python_in_the_home(self):
        with tempfile.TemporaryDirectory() as folder:
            clone = Clone(folder)
            for name in ("python", "python3.12", "py"):
                (clone.machine / name).symlink_to(sys.executable)
            done = subprocess.CompletedProcess([], 0)
            with mock.patch.dict(os.environ, clone.env(), clear=True), \
                    mock.patch.object(subprocess, "run", return_value=done) as run:
                for prefix in (["python3"], ["python"], ["python3.12"]):
                    self.assertTrue(mcpfiles._runs(tuple(prefix), str(clone.target)))
                    self.assertEqual(str(clone.machine / prefix[0]), run.call_args.args[0][0])
                    self.assertEqual(str(clone.home), run.call_args.kwargs["cwd"])

    def test_a_missing_plain_python_warns_as_before(self):
        mcpfiles.forget_probes()
        self.addCleanup(mcpfiles.forget_probes)
        self.assertIsNone(mcpfiles.unchecked(["python3.99"], "."))
        self.assertIn("`python3.99` does not run on this machine",
                      mcpfiles.unrunnable_warning(["python3.99"], "."))

    def test_a_virtual_environment_of_the_target_is_not_lent(self):
        with tempfile.TemporaryDirectory() as folder:
            with mock.patch.dict(os.environ, {"VIRTUAL_ENV": os.path.join(folder, ".venv")}):
                self.assertNotIn("VIRTUAL_ENV", tools.apart_from(folder)["env"])


if __name__ == "__main__":
    unittest.main()
