"""A `databricks` on PATH that answers the two commands of the credential `databricks`, as the test says.

`FakeDatabricks` writes the program and its state in a folder of the test's own; every call is recorded
with its arguments, its folder and what came on its input. No test calls the CLI of the machine: the
folder is first on PATH, and the folder of a test with no CLI is the whole PATH.

Not named `test*.py`, therefore never collected as a test."""
from __future__ import annotations

import json
import os
import pathlib
import sys

ENDPOINT = "projects/example/branches/production/endpoints/primary"
TOKEN = "not-a-real-token-5f0c9e"

_PROGRAM = '''import datetime, json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(here, "state.json")) as fh:
    state = json.load(fh)
with open(os.path.join(here, "calls.jsonl"), "a") as fh:
    fh.write(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd(), "input": sys.stdin.read(),
                         "env": sorted(k for k in os.environ if k.upper().startswith("DATABRICKS_"))}) + "\\n")
if state["stderr"]:
    sys.stderr.write(state["stderr"])
    sys.exit(1)
if state["stdout"] is not None:
    sys.stdout.write(state["stdout"])
elif sys.argv[1:3] == ["current-user", "me"]:
    print(json.dumps({"userName": state["userName"]}))
else:
    expire = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=state["ttl"])
    print(json.dumps({"token": state["token"], "expire_time": expire.strftime("%Y-%m-%dT%H:%M:%SZ")}))
'''


class FakeDatabricks:
    def __init__(self, folder: pathlib.Path, **state) -> None:
        self.folder = folder
        folder.mkdir()
        (folder / "fake.py").write_text(_PROGRAM, encoding="utf-8")
        if os.name == "nt":
            (folder / "databricks.cmd").write_text(f'@"{sys.executable}" "%~dp0fake.py" %*\n', encoding="utf-8")
        else:
            program = folder / "databricks"
            program.write_text(f"#!{sys.executable}\n" + _PROGRAM, encoding="utf-8")
            program.chmod(0o755)
        self.state = {"token": TOKEN, "ttl": 3600, "userName": "ana@example.com", "stderr": "", "stdout": None}
        self.set(**state)

    @property
    def path(self) -> str:
        """`PATH` with this CLI before any other."""
        return str(self.folder) + os.pathsep + os.environ["PATH"]

    def set(self, **state) -> None:
        self.state.update(state)
        (self.folder / "state.json").write_text(json.dumps(self.state), encoding="utf-8")

    def calls(self) -> list[dict]:
        log = self.folder / "calls.jsonl"
        return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []

    def minted(self) -> int:
        return sum(call["argv"][:1] == ["postgres"] for call in self.calls())
