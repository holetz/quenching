"""An `origin` with a network address, for the store fixtures whose remote is a folder: a fake ssh runs
the git service on that folder, so no network is reached. The configuration file is tracked, as in a
real repository.

Not named `test*.py`, therefore never collected as a test.
"""
import pathlib
import subprocess
import sys

FAKE_SSH = """import shlex, subprocess, sys
service, folder = shlex.split(sys.argv[-1])
sys.exit(subprocess.call(["git", service.removeprefix("git-"), folder]))
"""


class SshOrigin:
    """Before a `VerbFixture`: each repository it makes reaches `self.remote` over that ssh."""

    def _repo(self, name, *args, **kwargs):
        path = super()._repo(name, *args, **kwargs)
        ssh = pathlib.Path(self.tmp, "ssh.py")
        ssh.write_text(FAKE_SSH, encoding="utf-8")
        for argv in (("config", "ssh.variant", "simple"),
                     ("config", "core.sshCommand", f'"{sys.executable}" "{ssh.as_posix()}"'),
                     ("remote", "set-url", "origin", f"git@store.example.test:{pathlib.Path(self.remote).as_posix()}"),
                     ("add", ".agents/quenching.json")):
            subprocess.run(["git", *argv], cwd=path, check=True, capture_output=True)
        return path
