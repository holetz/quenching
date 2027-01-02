"""On Windows a bare program name is looked for in the current folder before PATH: cq and its hooks
start no program of that folder.

The folder holds a harmless `git.exe` (a copy of `whoami.exe`), `git.cmd` or `py.cmd`, the way a
hostile clone could. Each case prints what it took, so the job's log shows what plain Python does
beside what cq's entry points do. Stdlib only: the Windows job runs it.
"""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401

from quenching.deploy import tree  # noqa: E402

ASSETS = pathlib.Path(__file__).resolve().parent.parent / "assets"
VARIABLE = "NoDefaultCurrentDirectoryInExePath"
#: The entry points: the script, and the arguments its `main` takes (None: it takes none).
ENTRIES = {
    "cq": (ASSETS / "bin" / "cq", ["modules"]),
    "hook dispatcher": (ASSETS / "hooks" / "dispatch.py", None),
    "test-required hook": (ASSETS / "hooks" / "test-required.py", ["no-message-file"]),
}
#: Runs one way of starting, then asks for `git` by its bare name, as the code of quenching does.
CHILD = r"""
import json, os, runpy, shutil, subprocess, sys
way, script, argv, repo, report, assets = json.loads(sys.argv[1])
if way == "variable":
    os.environ["NoDefaultCurrentDirectoryInExePath"] = "1"
elif script:
    sys.path.insert(0, os.path.join(assets, "bin"))
    main = runpy.run_path(script)["main"]
    try:
        main() if argv is None else main(argv)
    except SystemExit:
        pass
done = subprocess.run(["git", "--version"], cwd=repo, capture_output=True, stdin=subprocess.DEVNULL)
found = shutil.which("git")
with open(report, "w", encoding="utf-8") as handle:
    json.dump({"subprocess": "PATH" if done.stdout.startswith(b"git version") else "the folder",
               "which": found}, handle)
"""


#: Runs, as `cq` does, one declared command in each place that resolves its first word.
DECLARED = r"""
import json, os, pathlib, sys
command, repo, report, assets = json.loads(sys.argv[1])
sys.path.insert(0, os.path.join(assets, "bin"))
from quenching.common.tools import skip_current_folder
skip_current_folder()
from quenching.design import genre
from quenching.git import after_deploy, promotion
from quenching.proof import run
from quenching.specs.commands import testcost
said = {}


def regenerate():
    promotion._regenerate(repo, command, [])


def engine():
    target = pathlib.Path(report + ".out")
    genre._render_external(command, {}, "", "html", pathlib.Path(repo), target)
    return target.read_text().strip()


def estimate():
    return testcost.run_contract(command, {"tests": []}, repo, 30)[1]


def proof():
    return run._program(command, repo, os.environ["PATH"])


def confirm():
    found = {"delivery": "d", "kind": "release", "commit": "c", "steps": []}
    out, why = after_deploy._called(repo, command, found, 30)
    if why:
        raise ValueError(why)
    return out.strip()


for place, call in (("regenerate", regenerate), ("engine", engine), ("testCost", estimate), ("proof", proof),
                    ("afterDeploy", confirm)):
    try:
        said[place] = call()
    except Exception as exc:
        said[place] = f"refused: {exc}"
with open(report, "w", encoding="utf-8") as handle:
    json.dump(said, handle)
"""


def environment() -> dict:
    return {key: value for key, value in os.environ.items() if key.upper() != VARIABLE.upper()}


@unittest.skipUnless(os.name == "nt", "the search of Windows")
class ABareNameOnWindows(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = pathlib.Path(tmp.name).resolve()

    def folder(self, name):
        made = self.base / name
        made.mkdir(parents=True)
        return made

    def take(self, planted, way, script=None, argv=None, current=None):
        repo = self.folder(f"{planted} {way}")
        if planted == "git.exe":
            shutil.copy(os.path.join(os.environ["SystemRoot"], "System32", "whoami.exe"), repo / planted)
        else:
            (repo / planted).write_text("@echo planted\r\n", encoding="ascii")
        report = self.base / f"{planted} {way}.json"
        order = [way, script and str(script), argv, str(repo), str(report), str(ASSETS)]
        done = subprocess.run([sys.executable, "-c", CHILD, json.dumps(order)], cwd=current or repo,
                              env=environment(), stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
        self.assertTrue(report.is_file(), done.stderr.decode("utf-8", "replace"))
        taken = json.loads(report.read_text(encoding="utf-8"))
        print(f"[bare-name] Python {sys.version.split()[0]}, {planted} in the folder, {way}: {taken}",
              flush=True)
        return taken

    def declared(self, command, current):
        """What each place said of `command`, declared in a repository that holds `x.cmd` at its top
        and under `tools/`, by a `cq` whose current folder is `current`; and how often it ran."""
        repo = self.base / "declared"
        if not repo.is_dir():
            (self.folder("declared") / "tools").mkdir()
            for file in (repo / "x.cmd", repo / "tools" / "x.cmd"):
                # The variable as the command sees it, and one line of `ran.txt` for each start.
                file.write_text(f"@echo ran>>\"{repo}\\ran.txt\"\r\n@echo [%{VARIABLE}%]\r\n",
                                encoding="ascii")
        (repo / "ran.txt").unlink(missing_ok=True)
        report = self.base / "declared.json"
        done = subprocess.run(
            [sys.executable, "-c", DECLARED, json.dumps([command, str(repo), str(report), str(ASSETS)])],
            cwd=current or repo, env=environment(), stdin=subprocess.DEVNULL, capture_output=True,
            timeout=120)
        self.assertTrue(report.is_file(), done.stderr.decode("utf-8", "replace"))
        said = json.loads(report.read_text(encoding="utf-8"))
        print(f"[bare-name] declared {command!r}: {said}", flush=True)
        ran = repo / "ran.txt"
        return said, len(ran.read_text().split()) if ran.is_file() else 0

    def test_a_declared_path_starts_from_the_root_without_the_variable(self):
        elsewhere = self.folder("elsewhere")
        for command in ("tools/x.cmd", "./x.cmd"):
            with self.subTest(command=command):
                said, ran = self.declared(command, elsewhere)
                self.assertEqual(4, ran, said)
                self.assertIsNone(said["regenerate"])
                self.assertEqual("[]", said["engine"])
                self.assertEqual("[]", said["afterDeploy"])
                self.assertTrue(os.path.isfile(said["proof"]), said["proof"])

    def test_a_declared_bare_name_of_the_top_is_refused_with_the_form_to_write(self):
        said, ran = self.declared("x.cmd", None)
        self.assertEqual(0, ran, said)
        for place, text in said.items():
            with self.subTest(place=place):
                self.assertIn("write `./x.cmd`", text or "")

    def test_what_plain_python_takes(self):
        """Nothing is asserted: this is what the platform does, for the log."""
        print(f"[bare-name] {VARIABLE} set on this machine: {VARIABLE.upper() in map(str.upper, os.environ)}")
        elsewhere = self.folder("elsewhere")
        for planted in ("git.exe", "git.cmd"):
            self.take(planted, "plain")
            self.take(planted, "variable")
            self.take(planted, "current folder elsewhere", current=elsewhere)

    def test_the_entry_points_take_no_program_of_the_folder(self):
        for planted in ("git.exe", "git.cmd"):
            for way, (script, argv) in ENTRIES.items():
                with self.subTest(planted=planted, entry=way):
                    taken = self.take(planted, way, script, argv)
                    self.assertEqual("PATH", taken["subprocess"])
                    self.assertTrue(taken["which"] and os.path.isabs(taken["which"]), taken["which"])

    def test_the_cmd_launcher_takes_no_program_of_the_folder(self):
        payload = self.folder("payload")
        (payload / "bin").mkdir()
        (payload / "assets" / "bin").mkdir(parents=True)
        (payload / "bin" / "cq.cmd").write_bytes(tree._VENDOR_CMD.encode())
        (payload / "assets" / "bin" / "cq").write_text("print('the real cq')\n", encoding="utf-8")
        repo = self.folder("clone")
        (repo / "py.cmd").write_text("@echo planted\r\n", encoding="ascii")
        done = subprocess.run(f'cmd /d /c "{payload / "bin" / "cq.cmd"}"', cwd=repo, env=environment(),
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
        print(f"[bare-name] cq.cmd with py.cmd in the folder: {done.stdout!r}", flush=True)
        self.assertEqual(b"the real cq", done.stdout.strip(), done.stderr)


if __name__ == "__main__":
    unittest.main()
