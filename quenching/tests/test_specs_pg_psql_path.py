"""`psql` gets the password or the token, so a clone never supplies it (finding 20270102-a4aa3801)."""
import os
import pathlib
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest import mock

import _paths  # noqa: F401

from quenching.common.tools import on_path
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.pg_transport import Address, Psql, run_script


class PsqlOnPath(unittest.TestCase):
    def setUp(self):
        top = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(top.cleanup)
        self.clone, self.started = pathlib.Path(top.name, "clone"), pathlib.Path(top.name, "started")
        self.plant(self.clone)
        self.plant(self.clone / "rel")
        before = os.getcwd()
        os.chdir(self.clone)
        self.addCleanup(os.chdir, before)
        env = mock.patch.dict(os.environ, {"PATH": os.pathsep.join((".", "", "rel"))})
        env.start()
        self.addCleanup(env.stop)
        self.address = Address("127.0.0.1", "d", "u", password="never-handed-over")

    def plant(self, folder: pathlib.Path) -> None:
        """A `psql` that says it ran."""
        folder.mkdir(parents=True, exist_ok=True)
        program = folder / ("psql.exe" if os.name == "nt" else "psql")
        program.write_text(f'#!/bin/sh\necho "$0" >> "{self.started}"\nexit 1\n', encoding="utf-8")
        program.chmod(0o755)

    def refused(self, call) -> str:
        with self.assertRaises(BackendRefusal) as caught:
            call()
        self.assertEqual("sp-pg-client", caught.exception.err["code"])
        return caught.exception.err["message"]

    def test_a_psql_of_the_clone_is_never_started_and_the_refusal_names_what_is_missing(self):
        client = Psql(self.address)
        self.addCleanup(client.close)
        for call in (lambda: client.ask("select 1"), lambda: run_script(self.address, "select 1")):
            self.assertIn("no `psql` in an absolute folder of PATH", self.refused(call))
        self.assertFalse(self.started.exists())

    def test_a_psql_inside_the_repository_is_passed_over_by_an_absolute_entry_too(self):
        (self.clone / ".git").mkdir()
        os.environ["PATH"] = os.pathsep.join((str(self.clone), str(self.clone / "rel")))
        elsewhere = self.clone.parent / "elsewhere"
        (elsewhere / ".git").mkdir(parents=True)
        for stands_in, within in ((self.clone, None), (elsewhere, str(self.clone))):
            with self.subTest(within=within):
                os.chdir(stands_in)
                address = Address("127.0.0.1", "d", "u", password="never-handed-over",
                                  **({"within": within} if within else {}))
                self.assertIn("no `psql`", self.refused(lambda: run_script(address, "select 1")))
        os.chdir(self.clone)                        # `TemporaryDirectory` is removed from outside it
        self.assertFalse(self.started.exists())

    @unittest.skipIf(os.name == "nt", "a link needs a privilege there")
    def test_a_link_from_outside_to_a_psql_of_the_repository_is_not_started(self):
        (self.clone / ".git").mkdir()
        outside = self.clone.parent / "outside"
        outside.mkdir()
        (outside / "psql").symlink_to(self.clone / "psql")
        os.environ["PATH"] = str(outside)
        self.refused(lambda: run_script(self.address, "select 1"))
        self.assertFalse(self.started.exists())

    @unittest.skipIf(os.name == "nt", "the stand-in is a shell script")
    def test_the_psql_of_an_absolute_entry_is_the_one_started(self):
        trusted = self.clone.parent / "trusted"
        self.plant(trusted)
        os.environ["PATH"] += os.pathsep + str(trusted)
        with self.assertRaises(BackendRefusal):
            run_script(self.address, "select 1")
        self.assertEqual([str(trusted / "psql")], self.started.read_text(encoding="utf-8").split())


def git(folder: pathlib.Path, *argv: str) -> None:
    subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@example.com",
                    "-c", "protocol.file.allow=always", *argv], check=True, capture_output=True)


class CheckoutsOfOneClone(unittest.TestCase):
    """No checkout of a clone supplies a program to another one (finding 20270102-6c2bc01e)."""

    def setUp(self):
        top = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(top.cleanup)
        self.top = pathlib.Path(os.path.realpath(top.name))
        self.addCleanup(os.chdir, os.getcwd())
        self.fifos: list[pathlib.Path] = []
        self.main = self.repository("main")
        self.inside, self.outside = self.main / ".worktrees" / "w", self.top / "outside"
        for at in (self.inside, self.outside):
            git(self.main, "worktree", "add", "-q", "--detach", str(at))

    def repository(self, name: str) -> pathlib.Path:
        at = self.top / name
        at.mkdir()
        git(at, "init", "-q")
        git(at, "commit", "-q", "--allow-empty", "-m", "start")
        return at

    def found(self, cwd: pathlib.Path, folder: pathlib.Path, within: pathlib.Path | None = None) -> bool:
        """Whether a `psql` in `<folder>/bin` is taken while standing in `cwd`."""
        bin_ = folder / "bin"
        bin_.mkdir(parents=True, exist_ok=True)
        program = bin_ / ("psql.exe" if os.name == "nt" else "psql")
        program.write_text("#!/bin/sh\n", encoding="utf-8")
        program.chmod(0o755)
        os.chdir(cwd)
        with mock.patch.dict(os.environ, {"PATH": str(bin_)}):
            taken = on_path("psql", within=within and str(within))
        os.chdir(self.top)
        self.assertIn(taken, (None, str(program)))
        return taken is not None

    def test_no_checkout_supplies_a_program_to_another(self):
        for cwd, folder in ((self.inside, self.main), (self.outside, self.main), (self.main, self.outside),
                            (self.inside, self.outside), (self.outside, self.inside)):
            with self.subTest(cwd=cwd, folder=folder):
                self.assertFalse(self.found(cwd, folder))
        elsewhere = self.repository("elsewhere")
        for folder in (self.main, self.outside):
            with self.subTest(within=folder):
                self.assertFalse(self.found(elsewhere, folder, within=self.inside))

    def test_what_is_in_no_checkout_of_the_clone_is_taken_as_before(self):
        elsewhere = self.repository("elsewhere")
        plain = self.top / "plain"
        plain.mkdir()
        for cwd, folder in ((self.outside, self.top / "home" / ".local"), (self.outside, elsewhere),
                            (self.main, self.top / "venv"), (plain, self.main)):
            with self.subTest(cwd=cwd, folder=folder):
                self.assertTrue(self.found(cwd, folder))

    def test_the_worktrees_of_a_bare_repository_and_not_the_folder_that_holds_them(self):
        for name in (".bare", ".git"):
            with self.subTest(bare=name):
                project = self.top / f"project{name}"
                git(self.top, "clone", "-q", "--bare", str(self.main), str(project / name))
                for at in ("a", "b"):
                    git(project / name, "worktree", "add", "-q", "--detach", str(project / at))
                self.assertFalse(self.found(project / "a", project / "b"))
                self.assertTrue(self.found(project / "a", project))

    def test_a_submodule_is_its_own_clone(self):
        library = self.repository("library")
        git(self.main, "submodule", "add", "-q", str(library), "module")
        module, beside = self.main / "module", self.top / "module-worktree"
        git(module, "worktree", "add", "-q", "--detach", str(beside))
        self.assertFalse(self.found(module, module))
        self.assertFalse(self.found(beside, module))
        self.assertFalse(self.found(module, beside))
        self.assertTrue(self.found(module, self.main))
        git(module, "sparse-checkout", "init")  # git moves `core.worktree` to `config.worktree`
        self.assertFalse(self.found(beside, module))

    def answered(self, cwd: pathlib.Path, folder: pathlib.Path) -> bool:
        """`found`, failing instead of waiting for ever on a FIFO."""
        answer = []
        thread = threading.Thread(target=lambda: answer.append(self.found(cwd, folder)), daemon=True)
        thread.start()
        thread.join(10)
        if waited := thread.is_alive():
            while thread.is_alive():        # let it end: it holds `PATH` and the current folder
                for path in self.fifos:
                    try:
                        os.close(os.open(path, os.O_WRONLY | os.O_NONBLOCK))
                    except OSError:
                        pass                # nobody is reading this one
                thread.join(0.1)
        self.assertFalse(waited, "waited on a file of git")
        return answer[0]

    def fifo(self, path: pathlib.Path) -> None:
        """A FIFO in place of `path`."""
        path.unlink(missing_ok=True)
        os.mkfifo(path)
        self.fifos.append(path)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "no FIFO there")
    def test_a_file_of_git_that_is_a_fifo_is_not_waited_on(self):
        entry = self.main / ".git" / "worktrees" / "outside"
        self.fifo(entry / "gitdir")
        self.assertTrue(self.answered(self.main, self.outside))         # adds no folder
        self.assertFalse(self.answered(self.main, self.inside))         # the others still count
        for name in ("config", "config.worktree"):
            with self.subTest(file=name):
                if name == "config.worktree":
                    (self.main / ".git" / "config").unlink()
                    (self.main / ".git" / "config").write_text("[extensions]\nworktreeConfig = true\n")
                self.fifo(self.main / ".git" / name)
                self.assertFalse(self.answered(self.inside, self.main))
        self.fifo(self.main / ".git" / "worktrees" / "w" / "commondir")
        self.assertTrue(self.answered(self.inside, self.main))
        self.fifo(self.inside / ".git")
        self.assertTrue(self.answered(self.inside, self.main))

    def test_a_file_of_git_past_the_size_limit_is_not_read(self):
        pointer = self.main / ".git" / "worktrees" / "outside" / "gitdir"
        pointer.write_text(pointer.read_text(encoding="utf-8") + "\n" * (1 << 20), encoding="utf-8")
        self.assertTrue(self.found(self.main, self.outside))

    def test_a_git_file_that_is_broken_or_points_to_nothing_adds_no_folder(self):
        broken = self.top / "broken"
        broken.mkdir()
        for text in ("", "nonsense", "gitdir: ", "gitdir: nowhere", f"gitdir: {self.top}/gone/.git"):
            with self.subTest(text=text):
                (broken / ".git").write_text(text, encoding="utf-8")
                self.assertTrue(self.found(broken, self.main))
                self.assertFalse(self.found(broken, broken))

    def test_a_registered_folder_that_is_now_something_else_is_no_checkout(self):
        shutil.rmtree(self.outside)
        self.assertTrue(self.found(self.main, self.outside))
        shutil.rmtree(self.outside)
        self.repository("outside")
        self.assertTrue(self.found(self.main, self.outside))

    def test_no_process_is_started(self):
        with mock.patch.object(subprocess, "Popen", side_effect=AssertionError("a process")):
            self.assertFalse(self.found(self.inside, self.main))


if __name__ == "__main__":
    unittest.main()
