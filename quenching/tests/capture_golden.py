"""Offline capture cases for the provider-derived specs contract.

Each case uses a throwaway Git repository with a real origin URL. No provider CLI is invoked:
configuration is read without opening a backend, while refusal cases prove that a tracker store and
the legacy local one fail before a local store can appear.
"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
PLUGIN_ROOT = HERE.parent
CQ = PLUGIN_ROOT / "assets" / "bin" / "cq"
FIXTURE_DIR = HERE / "fixtures" / "golden"

def strip_messages(value):
    """Drop every `message` key, recursively: the human sentence is wording, and the contract a
    golden freezes is the codes, keys, paths and counts around it."""
    if isinstance(value, dict):
        return {key: strip_messages(item) for key, item in value.items() if key != "message"}
    if isinstance(value, list):
        return [strip_messages(item) for item in value]
    return value


CASES = {
    "provider-github-config": {
        "remote": "git@github.com:owner/repo.git",
        "command": ["config", "--json"],
        "fixture": "provider-github-config.json",
    },
    "provider-azure-config": {
        "remote": "git@ssh.dev.azure.com:v3/org/project/repo",
        "command": ["config", "--json"],
        "fixture": "provider-azure-config.json",
    },
    "tracker-store-refusal": {
        "remote": "https://forge.example.test/org/repo.git",
        "config": {"backend": "github"},
        "command": ["list", "--json"],
        "fixture": "tracker-store-refusal.json",
    },
    "legacy-files-refusal": {
        "remote": "git@github.com:owner/repo.git",
        "config": {"backend": "files"},
        "command": ["list", "--json"],
        "fixture": "legacy-files-refusal.json",
    },
}


#: The ssh of a capture: whatever the host, an empty bare repository answers the fetch.
SSH = """import subprocess, sys
service = "receive-pack" if "receive-pack" in sys.argv[-1] else "upload-pack"
sys.exit(subprocess.call(["git", service, {bare!r}]))
"""


def _git(cwd: pathlib.Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


def build_workspace(dest: pathlib.Path, remote: str, config: dict | None = None) -> pathlib.Path:
    dest.mkdir(parents=True)
    _git(dest, "init", "-q", "-b", "main")
    _git(dest, "remote", "add", "origin", remote)
    bare, ssh = dest.with_suffix(".git"), dest.with_suffix(".py")
    _git(dest, "init", "-q", "--bare", str(bare))
    ssh.write_text(SSH.format(bare=str(bare)), encoding="utf-8")
    _git(dest, "config", "ssh.variant", "simple")
    _git(dest, "config", "core.sshCommand",
         f'"{pathlib.Path(sys.executable).as_posix()}" "{ssh.as_posix()}"')
    if config is not None:
        (dest / ".claude").mkdir()
        (dest / ".claude" / "quenching.json").write_text(
            json.dumps(config) + "\n", encoding="utf-8")
    return dest


def normalize(text: str, workspace: pathlib.Path) -> str:
    for form in (str(workspace), json.dumps(str(workspace))[1:-1], workspace.as_posix()):
        text = text.replace(form, "<WS>")
    return text


def capture_case(name: str, root: pathlib.Path) -> dict:
    case = CASES[name]
    workspace = build_workspace(root / name, case["remote"], case.get("config"))
    proc = subprocess.run(
        [sys.executable, str(CQ), "specs", "--root", str(workspace), *case["command"]],
        cwd=str(PLUGIN_ROOT), capture_output=True, text=True,
        env={**os.environ, "GIT_ALLOW_PROTOCOL": "ssh"})       # served by `SSH`: no case reaches a real host
    return {
        "stdout": normalize(proc.stdout, workspace),
        "stderr": normalize(proc.stderr, workspace),
        "exit": proc.returncode,
        "fixture": case["fixture"],
    }


def capture_all() -> list[dict]:
    with tempfile.TemporaryDirectory(prefix="quenching-provider-capture-") as raw:
        root = pathlib.Path(raw)
        return [capture_case(name, root) for name in CASES]


def main() -> int:
    for result in capture_all():
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
