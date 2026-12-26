"""Pending-work reminders of this repository: the deploy and the gate left for the end of the turn.

One body, declared in `shared.dispatch.bodies` for `PostToolUse` and `Stop`; it branches on
`hook_event_name`. `PostToolUse` is declared twice: Edit/Write and PowerShell with no `if`, and Bash
with an `if` per command form `DEPLOYED` and `TESTED` clear, so any other shell call starts no
process. The `if` only saves cost: this body still checks the command itself. The state is two empty files under `.quenching/hooks/`,
in the working tree the session edits:

- `deploy-pending`: a source of the deployed surface (`quenching/skills|references|assets`) was
  edited, and no `cq deploy ... --write` finished since.
- `gate-pending`: anything was edited, and no test lane or `verify_repo.sh` finished since.

`PostToolUse` of the shell only fires when the command succeeded, so a command that matches clears
its marker with no exit code to read. `Stop` blocks ONCE: it deletes the markers as it blocks, so
the turn that follows ends without a second block even where `stop_hook_active` is not delivered;
with `stop_hook_active` it answers `{}`. The quiet path costs one `os.path.exists` per marker.

Fails open: any error prints nothing but `{}`.
"""
import json
import os
import re

MARKERS = os.path.join(".quenching", "hooks")
DEPLOY, GATE = "deploy-pending", "gate-pending"
SURFACE = ("quenching/skills/", "quenching/references/", "quenching/assets/")
EDITS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
SHELLS = {"Bash", "PowerShell"}
DEPLOYED = re.compile(r"\bcq\b[^\n;&|]*\bdeploy\b[^\n;&|]*--write\b")
TESTED = re.compile(r"scripts\.toolchain\.test|verify_repo\.sh")
REASONS = {
    DEPLOY: ("a source of the deployed surface changed: run "
             "`python3 quenching/assets/bin/cq deploy --target . --write`"),
    GATE: ("files changed since the last test run: run "
           "`python3 -m scripts.toolchain.test <path>` with the test file of what you touched, or "
           "`--affected` in its place when the turn edited many files"),
}


def _root(event: dict) -> str | None:
    walk = os.path.realpath(event.get("cwd") or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    while True:
        if os.path.exists(os.path.join(walk, ".git")):
            return walk
        parent = os.path.dirname(walk)
        if parent == walk:
            return None
        walk = parent


def _path(root: str, name: str) -> str:
    return os.path.join(root, MARKERS, name)


def _touch(root: str, name: str) -> None:
    os.makedirs(os.path.join(root, MARKERS), exist_ok=True)
    with open(_path(root, name), "a"):
        pass


def _clear(root: str, name: str) -> None:
    try:
        os.remove(_path(root, name))
    except FileNotFoundError:
        pass


def _edited(root: str, event: dict) -> None:
    given = (event.get("tool_input") or {}).get("file_path")
    if not isinstance(given, str) or not given:
        return
    rel = os.path.relpath(os.path.realpath(os.path.join(event.get("cwd") or root, given)),
                          root).replace(os.sep, "/")
    if rel.startswith(("..", ".quenching/", ".git/")):
        return
    _touch(root, GATE)
    if rel.startswith(SURFACE):
        _touch(root, DEPLOY)


def _ran(root: str, event: dict) -> None:
    command = (event.get("tool_input") or {}).get("command")
    if not isinstance(command, str):
        return
    if DEPLOYED.search(command):
        _clear(root, DEPLOY)
    if TESTED.search(command):
        _clear(root, GATE)


def _stop(root: str, event: dict) -> dict:
    if event.get("stop_hook_active"):
        return {}
    pending = [name for name in (DEPLOY, GATE) if os.path.exists(_path(root, name))]
    if not pending:
        return {}
    for name in pending:
        _clear(root, name)
    return {"decision": "block",
            "reason": "Pending before ending the turn: " + "; ".join(REASONS[n] for n in pending)
                      + ". Do it, or say why it does not apply."}


def decide(raw: str) -> dict:
    try:
        event = json.loads(raw)
        root = _root(event)
        if root is None:
            return {}
        name = event.get("hook_event_name")
        if name == "Stop":
            return _stop(root, event)
        if name == "PostToolUse":
            tool = event.get("tool_name")
            if tool in EDITS:
                _edited(root, event)
            elif tool in SHELLS:
                _ran(root, event)
    except Exception:
        pass
    return {}
