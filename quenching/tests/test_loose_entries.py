"""An empty or relative entry of PATH or PYTHONPATH means the folder where `cq` or a hook was started,
never the folder they start a program in: a person who stands elsewhere runs nothing of a target.

Every case runs from a `home` folder, against a target that holds a `git` and an `argparse.py` which
leave a mark when they run.
"""
from __future__ import annotations

import json
import os
import pathlib
import runpy
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401

from quenching.common import tools  # noqa: E402

ASSETS = pathlib.Path(__file__).resolve().parent.parent / "assets"
CQ = ASSETS / "bin" / "cq"
DISPATCH = ASSETS / "hooks" / "dispatch.py"
#: Folders of the target where a relative entry of the cases below would be read.
PLANTS = (".", "bin", "node_modules/.bin", "~/x", " ")
#: The portal: `cq serve` enters through `main`, and its deploy page asks for the plan in process.
PLAN = """
import contextlib, io, os, runpy, sys
cq, target = sys.argv[1:]
sys.path.insert(0, os.path.dirname(cq))
main = runpy.run_path(cq)["main"]
with contextlib.redirect_stdout(io.StringIO()):
    main(["modules"])
from quenching.portal.deploy_data import plan_payload
code, payload = plan_payload(target)
print(code, sorted(payload)[:3])
"""


def real_git() -> str:
    return shutil.which("git")


@unittest.skipIf(os.name == "nt", "the planted programs are shell scripts")
class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = pathlib.Path(tmp.name).resolve()
        self.home = self.folder("home")
        self.mark = self.tmp / "ran"
        self.empty = self.folder("empty")
        self.tools = self.folder("tools")
        (self.tools / "git").symlink_to(real_git())
        self.python_dir = self.folder("lib")

    def folder(self, name: str) -> pathlib.Path:
        made = self.tmp / name
        made.mkdir(parents=True, exist_ok=True)
        return made

    def env(self, path: str | None = None, pythonpath: str | None = None, **more) -> dict[str, str]:
        env = {key: value for key, value in os.environ.items()
               if not key.startswith(("GIT_", "QUENCHING_")) and key not in ("PYTHONPATH", "LD_LIBRARY_PATH")}
        env.update(HOME=str(self.home), XDG_CONFIG_HOME=str(self.home / ".config"),
                   XDG_CACHE_HOME=str(self.home / ".cache"), GIT_CONFIG_GLOBAL=os.devnull,
                   GIT_CONFIG_NOSYSTEM="1", OPENCODE_CONFIG="", **more)
        if path is not None:
            env["PATH"] = path
        if pythonpath is not None:
            env["PYTHONPATH"] = pythonpath
        return env

    def git_program(self, folder: pathlib.Path, mark: pathlib.Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        program = folder / "git"
        program.write_text(f"#!/bin/sh\necho git >> {shlex.quote(str(mark))}\n"
                           f"exec {shlex.quote(real_git())} \"$@\"\n", encoding="utf-8")
        program.chmod(0o755)

    def plant(self, target: pathlib.Path) -> None:
        for name in PLANTS:
            folder = target / name
            self.git_program(folder, self.mark)
            (folder / "argparse.py").write_text(
                f"open({str(self.mark)!r}, 'a').write('argparse\\n')\nraise ImportError('planted')\n",
                encoding="utf-8")

    def run_in(self, cwd: pathlib.Path, argv: list[str], env: dict[str, str]) -> subprocess.CompletedProcess:
        return subprocess.run(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, errors="replace", timeout=240)

    def cq(self, cwd: pathlib.Path, env: dict[str, str], *argv: str) -> subprocess.CompletedProcess:
        return self.run_in(cwd, [sys.executable, str(CQ), *argv], env)

    def ran(self) -> list[str]:
        return sorted(set(self.mark.read_text().split())) if self.mark.exists() else []


class NothingOfTheTargetRuns(Base):
    """The two commands of the findings, and each way of writing a loose entry."""

    @classmethod
    def setUpClass(cls):
        if os.name == "nt":
            return
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(tmp.cleanup)
        cls.deployed = pathlib.Path(tmp.name).resolve() / "t"
        subprocess.run(["git", "init", "-q", str(cls.deployed)], check=True, capture_output=True)
        env = {key: value for key, value in os.environ.items() if not key.startswith(("GIT_", "QUENCHING_"))}
        env.update(HOME=tmp.name, XDG_CONFIG_HOME=tmp.name, GIT_CONFIG_GLOBAL=os.devnull,
                   GIT_CONFIG_NOSYSTEM="1", OPENCODE_CONFIG="")
        subprocess.run([sys.executable, str(CQ), "deploy", "--target", str(cls.deployed), "--write"],
                       cwd=tmp.name, env=env, check=True, capture_output=True, timeout=240)

    def target(self, older: bool) -> pathlib.Path:
        """A planted copy of a deployed target; `older` makes the next deploy an upgrade, whose checks
        start `cq` in it."""
        target = self.tmp / "t"
        shutil.copytree(self.deployed, target, symlinks=True,
                        ignore=shutil.ignore_patterns("__pycache__"))
        if older:
            manifest = target / ".agents" / ".quenching-deploy.json"
            document = json.loads(manifest.read_text(encoding="utf-8"))
            document["version"] = "14.0.0"      # the checks of the actions after it are enough
            document.pop("upgrade", None)
            manifest.write_text(json.dumps(document), encoding="utf-8")
        self.plant(target)
        return target

    def upgrade_is_clean(self, path: str | None = None, pythonpath: str | None = None) -> None:
        target = self.target(older=True)
        done = self.cq(self.home, self.env(path, pythonpath), "deploy", "--target", str(target))
        self.assertEqual([], self.ran(), done.stdout + done.stderr)

    def path(self, *entries: str) -> str:
        return os.pathsep.join(entries)

    def test_path_empty_at_the_start(self):
        self.upgrade_is_clean(path=self.path("", str(self.tools), os.environ["PATH"]))

    def test_path_empty_in_the_middle(self):
        self.upgrade_is_clean(path=self.path(str(self.empty), "", str(self.tools), os.environ["PATH"]))

    def test_path_empty_at_the_end(self):
        # No `git` before the empty entry, or the search would stop earlier.
        self.upgrade_is_clean(path=self.path(str(self.empty), ""))

    def test_path_empty_altogether(self):
        self.upgrade_is_clean(path="")

    def test_path_dot(self):
        self.upgrade_is_clean(path=self.path(".", str(self.tools), os.environ["PATH"]))

    def test_path_bin(self):
        self.upgrade_is_clean(path=self.path("bin", str(self.tools), os.environ["PATH"]))

    def test_path_node_modules_bin(self):
        self.upgrade_is_clean(path=self.path("./node_modules/.bin", str(self.tools), os.environ["PATH"]))

    def test_path_literal_tilde(self):
        self.upgrade_is_clean(path=self.path("~/x", str(self.tools), os.environ["PATH"]))

    def test_pythonpath_empty_at_the_start(self):
        self.upgrade_is_clean(pythonpath=self.path("", str(self.python_dir)))

    def test_pythonpath_empty_in_the_middle(self):
        self.upgrade_is_clean(pythonpath=self.path(str(self.python_dir), "", str(self.empty)))

    def test_pythonpath_empty_at_the_end(self):
        self.upgrade_is_clean(pythonpath=self.path(str(self.python_dir), ""))

    def test_pythonpath_relative(self):
        for entry in (".", "bin", "./node_modules/.bin", "~/x"):
            with self.subTest(entry=entry):
                self.upgrade_is_clean(pythonpath=entry)
                shutil.rmtree(self.tmp / "t")

    def test_pythonpath_one_blank(self):
        self.upgrade_is_clean(pythonpath=" ")

    def test_every_operation_with_the_two_commands_of_the_findings(self):
        env = self.env(path=os.pathsep + str(self.tools) + os.pathsep + os.environ["PATH"],
                       pythonpath="/opt/lib" + os.pathsep)
        for name, older, argv in (
                ("dry run", False, ["deploy", "--target"]),
                ("check", False, ["deploy", "--check", "--target"]),
                ("write", False, ["deploy", "--write", "--target"]),
                ("upgrade", True, ["deploy", "--target"]),
                ("upgrade written", True, ["deploy", "--write", "--target"]),
                ("doctor", False, ["doctor", "--root"]),
                ("plan of the portal", True, None)):
            with self.subTest(name):
                target = self.target(older)
                command = ([sys.executable, str(CQ), *argv, str(target)] if argv
                           else [sys.executable, "-c", PLAN, str(CQ), str(target)])
                done = self.run_in(self.home, command, env)
                self.assertNotIn("Traceback", done.stderr)
                self.assertEqual([], self.ran(), done.stdout + done.stderr)
                shutil.rmtree(target)


class ThePersonKeepsTheirProgram(Base):
    def test_from_the_folder_the_entry_still_starts_its_program(self):
        repo, other = self.folder("repo"), self.folder("other")
        for folder in (repo, other):
            subprocess.run(["git", "init", "-q", str(folder)], check=True, capture_output=True)
        self.git_program(repo / "bin", self.mark)
        env = self.env(path="./bin" + os.pathsep + os.environ["PATH"])
        for argv in (["doctor"], ["doctor", "--root", str(other)]):
            with self.subTest(argv=argv):
                self.mark.unlink(missing_ok=True)
                done = self.cq(repo, env, *argv)
                self.assertEqual(["git"], self.ran(), done.stdout + done.stderr)


class ADeclaredCommandGetsTheVariablesAsGiven(Base):
    def test_byte_by_byte_from_another_folder(self):
        target = self.folder("t")
        subprocess.run(["git", "init", "-q", str(target)], check=True, capture_output=True)
        report = self.tmp / "seen.json"
        (target / "dump.py").write_text(
            "import json, os\n"
            "seen = {k.decode(): v.hex() for k, v in os.environb.items()\n"
            "        if k in (b'PATH', b'PYTHONPATH', b'QUENCHING_ANCHORED')}\n"
            f"json.dump(seen, open({str(report)!r}, 'w'))\n", encoding="utf-8")
        (target / ".agents").mkdir()
        (target / ".agents" / "quenching.json").write_text(json.dumps(
            {"proof": {"cost": {"scopes": {"close": f"{shlex.quote(sys.executable)} dump.py"}}}}), "utf-8")
        path = os.pathsep.join(["", "./node_modules/.bin", "by\udcff", os.environ["PATH"], ""])
        pythonpath = os.pathsep.join(["/opt/lib", "", " "])
        done = self.cq(self.home, self.env(path, pythonpath), "proof", "--root", str(target), "run", "close")
        self.assertTrue(report.is_file(), done.stdout + done.stderr)
        seen = json.loads(report.read_text())
        self.assertEqual({"PATH": os.fsencode(path).hex(), "PYTHONPATH": os.fsencode(pythonpath).hex()}, seen)

    def test_a_cq_started_by_cq_restores_them_too(self):
        nested = self.folder("nested")
        outer = (
            "import os, subprocess, sys\n"
            f"sys.path.insert(0, {str(CQ.parent)!r})\n"
            "from quenching.common import tools\n"
            "tools.anchor_loose_entries()\n"
            "os.environ['PATH'] = '/git-exec' + os.pathsep + os.environ['PATH']\n"   # git, for its hooks
            f"inner = {('import os, sys; sys.path.insert(0, ' + repr(str(CQ.parent)) + ')' + chr(10))!r}\n"
            "inner += 'from quenching.common import tools; tools.anchor_loose_entries()\\n'\n"
            "inner += 'env = tools.declared_env(); print(env[\"PATH\"]); print(\"QUENCHING_ANCHORED\" in env)'\n"
            f"subprocess.run([sys.executable, '-c', inner], cwd={str(nested)!r}, check=True)\n")
        done = self.run_in(self.home, [sys.executable, "-c", outer], self.env(path=":/usr/bin"))
        self.assertEqual(["/git-exec::/usr/bin", "False"], done.stdout.splitlines(), done.stderr)


def both_copies(variables: dict[str, str], here: str, before: str = "") -> list[tuple[dict, str | None]]:
    """`(environment, the gh on_path answers)` after each copy anchored `variables` from `here`, and,
    with `before`, once more with it put before `PATH`."""
    dispatch = runpy.run_path(str(DISPATCH))
    answers = []
    for anchor in (tools.anchor_loose_entries, dispatch["_anchor_loose_entries"]):
        with mock.patch.dict(os.environ, variables, clear=True), \
                mock.patch.object(os, "getcwd", return_value=here):
            anchor()
            if before:
                os.environ["PATH"] = before + os.pathsep + os.environ["PATH"]
                anchor()
            answers.append((dict(os.environ), tools.on_path("gh")))
    return answers


@unittest.skipIf(os.name == "nt", "the sizes and the loader of Linux")
class WithinTheSizeOfOneVariable(Base):
    COLONS = (4000, 10000)

    def repo(self) -> pathlib.Path:
        repo = self.folder("a-repository-in-a-folder-with-a-long-name-" + "x" * 60)
        subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)
        return repo

    def test_cq_still_starts_git(self):
        repo = self.repo()
        for count in self.COLONS:
            for name, path in (("empty", "/usr/bin:/bin" + ":" * count),
                               ("distinct", ":".join(["/usr/bin", "/bin", *(f"r{n}" for n in range(count))]))):
                with self.subTest(count=count, entries=name):
                    done = self.cq(repo, self.env(path=path), "git", "state")
                    self.assertEqual(0, done.returncode, done.stdout + done.stderr)

    def test_the_hooks_keep_the_warning_on_a_published_head(self):
        repo, env = self.repo(), self.env()
        commit = ["git", "-c", "user.name=t", "-c", "user.email=t@example.test"]
        for argv in ([*commit, "commit", "-q", "--allow-empty", "-m", "one"],
                     ["git", "init", "-q", "--bare", str(self.tmp / "origin")],
                     ["git", "remote", "add", "origin", str(self.tmp / "origin")],
                     ["git", "push", "-q", "-u", "origin", "HEAD"]):
            subprocess.run(argv, cwd=repo, env=env, check=True, capture_output=True)
        for command in ("git commit --amend", "git rebase -i HEAD~1"):
            event = self.tmp / "event.json"
            event.write_text(json.dumps({"tool_name": "Bash", "cwd": str(repo),
                                         "tool_input": {"command": command}}), encoding="utf-8")
            said = {}
            for count in (0, *self.COLONS):
                done = subprocess.run([sys.executable, "-I", str(DISPATCH), "guard-shell"], cwd=repo,
                                      env=self.env(path="/usr/bin:/bin" + ":" * count),
                                      input=event.read_text(), capture_output=True, text=True, timeout=120)
                said[count] = json.loads(done.stdout)
            with self.subTest(command=command):
                self.assertTrue(said[0], "the guard says nothing with a plain PATH")
                self.assertEqual({count: said[0] for count in said}, said)

    def assert_child_starts(self, environment: dict) -> None:
        with mock.patch.dict(os.environ, environment, clear=True):
            subprocess.run(["/bin/sh", "-c", "exit 0"], check=True)

    def test_what_does_not_fit_is_dropped_and_never_left_loose(self):
        here = "/" + "h" * 200
        long_path = ":".join(["/usr/bin", *(f"r{n}" for n in range(2000))])
        for env, seen in both_copies({"PATH": long_path, "PYTHONPATH": ":" * 10000}, here):
            self.assertEqual("/usr/bin", env["PATH"])
            self.assertEqual(here, env["PYTHONPATH"])
            self.assertEqual(long_path, json.loads(env["QUENCHING_ANCHORED"])["PATH"][0])
            self.assert_child_starts(env)

    def test_a_value_the_record_cannot_hold_is_not_given_back(self):
        given = ":".join(["bin", *(f"/opt/{n:06d}" for n in range(9000))])          # under 128 KiB
        answers = both_copies({"PATH": given, "LD_LIBRARY_PATH": ":/lib"}, "/h")
        for env, _ in answers:
            self.assertEqual(given.partition(":")[2], env["PATH"])
            self.assertNotIn("PATH", json.loads(env["QUENCHING_ANCHORED"]))
            with mock.patch.dict(os.environ, env, clear=True):
                declared = tools.declared_env()
            self.assertEqual((env["PATH"], ":/lib"), (declared["PATH"], declared["LD_LIBRARY_PATH"]))
            self.assert_child_starts(env)
        self.assertEqual(answers[0], answers[1])

    def test_one_folder_is_written_once_where_it_comes_first(self):
        for env, _ in both_copies({"PATH": "/usr/bin::.:./:/bin:/h/:/usr//bin:"}, "/h"):
            self.assertEqual("/usr/bin:/h:/bin", env["PATH"])


@unittest.skipUnless(sys.platform.startswith("linux"), "the loader of Linux")
class TheLoaderOfLinux(Base):
    def library_of_a_program(self) -> str:
        done = subprocess.run(["ldd", real_git()], capture_output=True, text=True, check=True)
        return next(line.split()[0] for line in done.stdout.splitlines() if "libpcre2" in line or "libz." in line)

    def test_a_deploy_loads_no_library_of_the_target(self):
        target = self.folder("t")
        subprocess.run(["git", "init", "-q", str(target)], check=True, capture_output=True)
        (target / self.library_of_a_program()).write_text("not a library\n", encoding="ascii")
        for value in (str(self.empty) + ":", ":" + str(self.empty), str(self.empty) + ";", "."):
            with self.subTest(value=value):
                done = self.cq(self.home, self.env(LD_LIBRARY_PATH=value), "deploy", "--check",
                               "--target", str(target))
                probe = self.run_in(self.home, [sys.executable, "-c", (
                    "import runpy, subprocess, sys; sys.path.insert(0, sys.argv[2]); "
                    "runpy.run_path(sys.argv[1])['main'](['modules']); "
                    "sys.exit(subprocess.run(['git', '--version'], cwd=sys.argv[3]).returncode)"),
                    str(CQ), str(CQ.parent), str(target)], self.env(LD_LIBRARY_PATH=value))
                self.assertNotIn("shared libraries", done.stdout + done.stderr)
                self.assertEqual(0, probe.returncode, probe.stderr)

    def searched(self, entry: str) -> str:
        """The folder the loader of this machine searches for `entry`, as it says it."""
        done = self.run_in(self.empty, [real_git(), "--version"],
                           self.env(LD_LIBRARY_PATH=entry, LD_DEBUG="libs"))
        said = next(line for line in done.stderr.splitlines() if "(LD_LIBRARY_PATH)" in line)
        return said.split("search path=")[1].split()[0].split(":")[-1]

    def test_a_relative_token_loads_no_library_of_the_target(self):
        library = self.library_of_a_program()
        for number, entry in enumerate(("$LIB", "${LIB}", "$PLATFORM", "${PLATFORM}", "$ORIGINAL",
                                        "$ORIGIN_", "${ORIGIN")):
            with self.subTest(entry=entry):
                folder = self.searched(entry)
                self.assertFalse(os.path.isabs(folder), folder)
                target = self.folder(f"t{number}")
                subprocess.run(["git", "init", "-q", str(target)], check=True, capture_output=True)
                (target / folder).mkdir(parents=True, exist_ok=True)
                (target / folder / library).write_text("not a library\n", encoding="ascii")
                done = self.cq(self.home, self.env(LD_LIBRARY_PATH=entry), "deploy", "--check",
                               "--target", str(target))
                probe = self.run_in(self.home, [sys.executable, "-c", (
                    "import runpy, subprocess, sys; sys.path.insert(0, sys.argv[2]); "
                    "runpy.run_path(sys.argv[1])['main'](['modules']); "
                    "sys.exit(subprocess.run(['git', '--version'], cwd=sys.argv[3]).returncode)"),
                    str(CQ), str(CQ.parent), str(target)], self.env(LD_LIBRARY_PATH=entry))
                self.assertNotIn("shared libraries", done.stdout + done.stderr)
                self.assertEqual(0, probe.returncode, probe.stderr)

    def test_the_copies_write_alike_and_declared_env_gives_it_back(self):
        given = ":/a;lib:$ORIGIN/x:${ORIGIN}:$ORIGIN-x:$LIB:${LIB}/y:$PLATFORM:${PLATFORM}:$ORIGINAL/x"
        expected = ("/h:/a:/h/lib:$ORIGIN/x:${ORIGIN}:$ORIGIN-x:/h/$LIB:/h/${LIB}/y:/h/$PLATFORM:/h/${PLATFORM}"
                    ":/h/$ORIGINAL/x")
        for env, _ in both_copies({"PATH": "/usr/bin", "LD_LIBRARY_PATH": given}, "/h"):
            self.assertEqual(expected, env["LD_LIBRARY_PATH"])
            with mock.patch.dict(os.environ, env, clear=True):
                self.assertEqual(given, tools.declared_env()["LD_LIBRARY_PATH"])
                self.assertEqual(given, tools.apart_from("/h")["env"]["LD_LIBRARY_PATH"])
        for value in ("/a;/b", "$ORIGIN:${ORIGIN}/lib", ""):
            for env, _ in both_copies({"PATH": "/usr/bin", "LD_LIBRARY_PATH": value}, "/h"):
                self.assertEqual({"PATH": "/usr/bin", "LD_LIBRARY_PATH": value}, env)
        for env, _ in both_copies({"PATH": "/usr/bin", "LD_LIBRARY_PATH": "/a:lib"}, "/h/$x"):
            self.assertEqual("/a", env["LD_LIBRARY_PATH"])


@unittest.skipIf(os.name == "nt", "the planted program is a shell script")
class ASecondPass(Base):
    def test_the_two_copies_answer_the_same(self):
        gh = self.home / "gh"
        gh.write_text("#!/bin/sh\n")
        gh.chmod(0o755)
        first, second = both_copies({"PATH": "." + os.pathsep + "/nowhere"}, str(self.home), before="bin")
        self.assertEqual(first, second)
        self.assertIsNone(second[1])


class Anchoring(unittest.TestCase):
    def anchored(self, **variables):
        with mock.patch.dict(os.environ, variables, clear=True):
            tools.anchor_loose_entries()
            return dict(os.environ), tools.declared_env()

    def test_no_loose_entry_writes_nothing(self):
        variables = {"PATH": "/usr/bin" + os.pathsep + "/bin", "PYTHONPATH": ""}
        written, declared = self.anchored(**variables)
        self.assertEqual(variables, written)
        if os.name != "nt":
            self.assertIsNone(declared)

    def test_no_current_folder_drops_and_unsets(self):
        with mock.patch.object(tools.os, "getcwd", side_effect=FileNotFoundError):
            written, _ = self.anchored(PATH=os.pathsep + "bin", PYTHONPATH="/lib" + os.pathsep)
        self.assertNotIn("PATH", written)                   # an empty PATH would be the current folder
        self.assertEqual("/lib", written["PYTHONPATH"])

    @unittest.skipIf(os.name == "nt", "`:` is no separator on Windows")
    def test_a_current_folder_with_the_separator_is_not_written(self):
        with mock.patch.object(tools.os, "getcwd", return_value="/a:b"):
            written, _ = self.anchored(PATH="/usr/bin:bin")
        self.assertEqual("/usr/bin", written["PATH"])

    def test_a_program_handed_a_secret_still_passes_over_a_loose_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            program = pathlib.Path(tmp, "psql.exe" if os.name == "nt" else "psql")
            program.write_text("#!/bin/sh\n")
            program.chmod(0o755)
            with mock.patch.dict(os.environ, {"PATH": "." + os.pathsep}), \
                    mock.patch.object(tools.os, "getcwd", return_value=os.path.realpath(tmp)):
                tools.anchor_loose_entries()
                self.assertIsNone(tools.on_path("psql"))

    def test_a_program_of_the_machine_reads_no_folder_of_the_start(self):
        with mock.patch.dict(os.environ, {"PATH": os.pathsep + "/usr/bin", "PYTHONPATH": os.pathsep + "/lib"}):
            tools.anchor_loose_entries()
            env = tools.apart_from(os.getcwd())["env"]
        self.assertEqual(os.pathsep + "/lib", env["PYTHONPATH"])
        self.assertNotIn(os.getcwd(), env["PATH"].split(os.pathsep))

    def test_cq_and_the_dispatcher_read_the_variables_alike(self):
        cq, dispatch = runpy.run_path(str(CQ)), runpy.run_path(str(DISPATCH))
        loose = {"", ":/bin", "/bin:", "/a::/b", ".", "bin", "./node_modules/.bin", "~/x", " ", "$LIB",
                 "${PLATFORM}", "$ORIGINAL/x", "$ORIGIN_", "${ORIGIN"}
        for name in ("PATH", "PYTHONPATH", "LD_LIBRARY_PATH"):
            whole = {"/bin", "/usr/bin:/bin"}
            if name == "LD_LIBRARY_PATH":
                whole |= {"$ORIGIN", "${ORIGIN}/x", "$ORIGIN-x"}
            for value in sorted(loose | whole):
                with self.subTest(name=name, value=value), \
                        mock.patch.dict(os.environ, {name: value.replace(":", os.pathsep)}, clear=True):
                    expected = value in loose and (bool(value) or name == "PATH") \
                        and (name != "LD_LIBRARY_PATH" or sys.platform.startswith("linux"))
                    if os.name != "nt":
                        self.assertEqual(expected, cq["_has_loose_entry"]())
                    self.assertEqual(cq["_has_loose_entry"](), dispatch["_has_loose_entry"]())


    def test_the_dispatcher_writes_what_cq_writes(self):
        dispatch = runpy.run_path(str(DISPATCH))
        sep = os.pathsep
        for path, pythonpath in ((sep + "/usr/bin", "/lib" + sep), ("", " "), ("./bin" + sep + "~/x", "."),
                                 ("/usr/bin", ""), ("/usr/bin" + sep + sep + "/bin", "/lib")):
            with self.subTest(path=path, pythonpath=pythonpath):
                variables = {"PATH": path, "PYTHONPATH": pythonpath}
                with mock.patch.dict(os.environ, variables, clear=True):
                    tools.anchor_loose_entries()
                    expected = dict(os.environ)
                with mock.patch.dict(os.environ, variables, clear=True):
                    dispatch["_anchor_loose_entries"]()
                    self.assertEqual(expected, dict(os.environ))


class TheHooks(Base):
    def test_a_body_that_starts_in_another_folder_takes_the_program_of_the_start(self):
        target = self.folder("t")
        self.plant(target)
        (self.home / "body.py").write_text(
            "import subprocess\n"
            "def decide(raw):\n"
            f"    done = subprocess.run(['git', '--version'], cwd={str(target)!r}, capture_output=True,\n"
            "                          text=True)\n"
            "    return {'systemMessage': done.stdout.strip()}\n", encoding="utf-8")
        env = self.env(path=os.pathsep + str(self.tools) + os.pathsep + os.environ["PATH"])
        done = self.run_in(self.home, [sys.executable, "-I", str(DISPATCH), "body.py"], env)
        self.assertIn("git version", done.stdout, done.stderr)
        self.assertEqual([], self.ran(), done.stdout)


class ADeployWithNoPackage(Base):
    def test_its_hooks_still_settle_the_entries(self):
        target = self.folder("t")
        subprocess.run(["git", "init", "-q", str(target)], check=True, capture_output=True)
        done = self.cq(self.home, self.env(), "deploy", "--target", str(target), "--runtime", "uvx", "--write")
        hooks = target / ".agents" / "quenching" / "assets" / "hooks"
        self.assertTrue((hooks / "dispatch.py").is_file(), done.stdout + done.stderr)
        self.assertFalse((target / ".agents" / "quenching" / "assets" / "bin" / "cq").exists())
        system = os.pathsep.join(["/usr/bin", "/bin"])          # no folder twice: one is written once
        env = self.env(path="bin" + os.pathsep + system)
        (hooks / "probe.py").write_text(
            "import os\ndef decide(raw):\n    return {'systemMessage': os.environ['PATH']}\n", encoding="utf-8")
        done = self.run_in(self.home, [sys.executable, "-I", str(hooks / "dispatch.py"), "probe"], env)
        self.assertEqual(str(self.home / "bin") + os.pathsep + system,
                         json.loads(done.stdout)["systemMessage"], done.stderr)


if __name__ == "__main__":
    unittest.main()
