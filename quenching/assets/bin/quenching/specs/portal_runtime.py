"""The code a running portal holds, compared with the files on disk.

A `cq deploy` (or a `git pull` in the checkout the server runs from) made while a portal is open
rewrites the modules it loaded. A late import would then mix the two versions, so `pin` loads, at
start, every module a route may ask for later (the MCP server's `probe` does the same), and
`changed` tells whether a loaded file moved since. The server only says so: it never restarts
itself.
"""
from __future__ import annotations

import importlib
import os
import sys
import threading
import time
import traceback
from pathlib import Path

# The packages the routes reach, the lazy imports and the parsers the deploy builds included; one
# this copy does not carry is skipped.
PACKAGES = ("common", "components", "config", "deploy", "git", "mcp", "portal", "session", "specs")
CHECK_S = 1.0  # between two looks at the disk: the files' metadata only, never their content
HEADER = "X-Quenching-Restart"
CODE = "sp-portal-restart"

_LOCK = threading.Lock()
_PINNED: dict[str, tuple | None] = {}
_STATE = {"at": 0.0, "changed": False}


def _stamp(path: str) -> tuple | None:
    try:
        stat = os.stat(path)
    except OSError:
        return None
    return stat.st_mtime_ns, stat.st_size


def _modules() -> dict[str, str]:
    """Every module of `PACKAGES` on disk, with its file. Listed from the folders, because
    `pkgutil` skips one with no `__init__.py`."""
    here = Path(__file__).resolve().parents[1]
    found = {}
    for package in PACKAGES:
        for path in sorted((here / package).rglob("*.py")):
            parts = path.relative_to(here).with_suffix("").parts
            if parts[-1] != "__main__":
                parts = parts[:-1] if parts[-1] == "__init__" else parts
                found[".".join(("quenching", *parts))] = str(path)
    return found


def pin() -> None:
    """Load the code of every route and remember its files. A module that does not import is left
    for the request that needs it, whose answer names it."""
    modules = _modules()
    # Stamped before the load, so a deploy that lands during it counts as a change.
    stamps = {name: _stamp(path) for name, path in modules.items()}
    for name in modules:
        try:
            importlib.import_module(name)
        except Exception as exc:  # noqa: BLE001 — named, never swallowed
            print(f"quenching portal: {name} cannot be loaded — {type(exc).__name__}: {exc}",
                  file=sys.stderr)
    files = {name: getattr(module, "__file__", None) for name, module in list(sys.modules.items())
             if name.partition(".")[0] == "quenching"}
    with _LOCK:
        _PINNED.clear()
        _PINNED.update({path: stamps.get(name) or _stamp(path)
                        for name, path in files.items() if path})
        _STATE.update(at=time.monotonic(), changed=False)


def changed(now: bool = False) -> bool:
    """Whether a loaded file is no longer the one on disk; False in a process that pinned nothing.
    Once true it stays true, and the disk is not looked at again."""
    with _LOCK:
        if not _STATE["changed"] and _PINNED and (
                now or time.monotonic() - _STATE["at"] >= CHECK_S):
            _STATE["changed"] = any(_stamp(path) != stamp for path, stamp in _PINNED.items())
            _STATE["at"] = time.monotonic()
        return _STATE["changed"]


def refusal(command: str) -> dict:
    """What a route that reads the surface from disk answers once the code moved."""
    return {"ok": False, "code": CODE, "restart": command,
            "message": "quenching was updated on disk while this portal was open, so nothing was "
                       f"written; stop the portal and start it again (`{command}`)"}


def failure(exc: BaseException, command: str) -> tuple[int, dict]:
    """`(status, body)` of a route that raised: the restart when the code moved or an import broke,
    else the exception by name. The traceback goes to stderr, as the server printed it before."""
    traceback.print_exception(exc, file=sys.stderr)
    named = f"{type(exc).__name__}: {exc}"
    if isinstance(exc, ImportError) or changed(now=True):
        return 409, {"ok": False, "code": CODE, "restart": command, "error": named,
                     "message": "quenching was updated on disk while this portal was open and this "
                                "request did not finish; stop the portal, start it again "
                                f"(`{command}`) and check what was asked"}
    return 500, {"ok": False, "code": "sp-portal-failed",
                 "message": f"the request did not finish: {named}"}
