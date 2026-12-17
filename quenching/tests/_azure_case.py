"""The base of the Azure Boards tests that go through the real `cq specs` command line: a
disposable repository, home and cache, and the stateful `az` of `_fake_az`.

Not named `test*.py`, therefore never collected as a test.
"""
import contextlib
import io
import json
import os
import pathlib
import subprocess
import tempfile
import unittest
from unittest import mock

import _fake_az
import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.specs import backends
from quenching.specs.backends import azure as az_mod
from quenching.specs.commands import cli

TAG = "quenching-spec"


class AzureCase(unittest.TestCase):
    SPECS: dict = {}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = pathlib.Path(tmp.name)
        self.repo, self.state = self.tmp / "repo", self.tmp / "az.json"
        for name in ("repo/.agents", "home", "cache"):
            (self.tmp / name).mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        # Only its host is read, to name the provider; `GIT_ALLOW_PROTOCOL` keeps git off it.
        subprocess.run(["git", "-C", str(self.repo), "remote", "add", "origin",
                        "https://dev.azure.com/example/Proj/_git/repo"], check=True)
        self.configure()
        self.env = {"HOME": str(self.tmp / "home"), "XDG_CACHE_HOME": str(self.tmp / "cache"),
                    "XDG_CONFIG_HOME": str(self.tmp / "home" / ".config"),
                    "USERPROFILE": str(self.tmp / "home"), "QUENCHING_SPECS_SYNC": "",
                    "GIT_ALLOW_PROTOCOL": "file",
                    "FAKE_AZ_STATE": str(self.state)}
        for patch in (mock.patch.dict(os.environ, self.env),
                      mock.patch.object(az_mod, "_az_run", self.az)):
            patch.start()
            self.addCleanup(patch.stop)
        self.board()

    def configure(self, **placement):
        (self.repo / ".agents" / "quenching.json").write_text(json.dumps({"specs": {
            "backend": "azure-boards", "azureStates": {"plans": "Active", "archive": "Closed"},
            "azurePlacement": {"areaPath": "Proj\\Area", **placement}, **self.SPECS}}),
            encoding="utf-8")

    def board(self, **faults):
        _fake_az.dump(self.state, _fake_az.new_state(**faults))

    def fault(self, **faults):
        state = self.read_board()
        state["faults"] = faults
        _fake_az.dump(self.state, state)

    def edit(self, number, **fields):
        state = self.read_board()
        item = state["items"][str(number)]
        item["fields"].update({k.replace("_", "."): v for k, v in fields.items()})
        item["rev"] += 1
        _fake_az.dump(self.state, state)

    def read_board(self) -> dict:
        return _fake_az.load(self.state)

    def item(self, number) -> dict:
        return self.read_board()["items"][str(number)]

    def az(self, cwd, *argv, stdin=None):
        return _fake_az.run(self.state, list(argv))

    def specs(self, *argv, stdin="") -> tuple[int, dict]:
        """`(exit code, payload)` of one `cq specs … --json`, in process but with no backend
        left over from the previous one, as a process of its own would start."""
        out = io.StringIO()
        with mock.patch.dict(backends._BACKEND_CACHE, clear=True), \
                mock.patch("sys.stdin", io.StringIO(stdin)), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["--root", str(self.repo), *argv, "--json"])
        return code, json.loads(out.getvalue())
