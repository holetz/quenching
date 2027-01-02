"""`cq bootstrap`: the per-user setup that `cq deploy` cannot do inside the repository. A person
starts it; nothing here runs on its own.

    cq bootstrap --check    read-only: report each item (default); exit 0 all done, 1 pending or
                            manual, 2 error
    cq bootstrap --write    list every write outside the repository, back up each file it changes
                            into the per-user `quenching/backups/<date-time>/`, then apply
    --without-plugin NAME   leave one OpenCode plugin out; with --write, for good
    --with-plugin NAME      turn one that was left out or removed on again

With no `cq` on the `PATH` yet, the deployed launcher runs it: `.agents/quenching/bin/cq bootstrap`
(`cq.cmd` on Windows).

Idempotent: a second `--write` with everything done writes nothing. An OpenCode configuration with
comments is edited in place with every comment kept; one that cannot be, or any other JSON file
carrying comments, is left alone: its item is `manual` and prints the exact snippet to paste.
"""
from __future__ import annotations

import argparse
import errno
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import unquote

from quenching.common import access
from quenching.common.config import config_name_for
from quenching.common.jsonc import jsonc_loads
from quenching.common.output import CQArgumentParser, shell_line
from quenching.common.tools import apart_from, on_path
from quenching.common.version import VERSION
from quenching.deploy.keep import keep_json
from quenching.deploy.mcpfiles import plain
from quenching.deploy.opencode_rules import (allow_directories, extendable, external_access,
                                             external_allowed)

DEPTH = 4
MAX_REQUESTS = 100
LOCK_WAIT = 60  # seconds a `--write` waits for another one
# The marketplace and the plugins this repository published before it retired them:
# `--cleanup-plugins` unregisters what is still there.
MARKETPLACE = "quenching"
RETIRED_FOR_CLAUDE = ("quenching-hud", "quenching-vitrine", "quenching-cache")
RETIRED_FOR_OPENCODE = ("integrations/opencode-vitrine",)
# GitHub.copilot is deprecated and folded into Copilot Chat; installing it drags an old
# copilot-chat that a VS Code shipping the chat built in refuses to downgrade to.
VSCODE_EXTENSIONS = ("GitHub.copilot-chat",)
OPENCODE_NAMES = ("opencode.json", "opencode.jsonc", "config.json")
# The OpenCode plugins the bootstrap installs, by plugin id: their folder in the deploy payload, their
# package name and what the person reads before `--write` turns one on.
PLUGINS = {
    "quenching-cache": {
        "source": "opencode-cache", "package": "quenching-cache-opencode",
        "does": "reads the size, time and model of the chat's last reply in OpenCode and shows how "
                "long its prompt cache stays warm and what the next message costs; no network of "
                "its own"},
    "quenching-quota": {
        "source": "opencode-quota", "package": "quenching-quota-opencode",
        "does": "reads your Claude subscription token (OpenCode's auth.json, else Claude Code's "
                ".credentials.json), sends it only to its own provider, Anthropic "
                "(api.anthropic.com), and shows how much of the 5-hour and weekly windows is used"},
}

# The repository being set up and what it declares (`version`, `harnesses`, `vscode`): `main` fills both.
REPO = Path()
CONFIG: dict = {}
WINDOWS = os.name == "nt"

POSIX_LAUNCHER = """#!/bin/sh
# cq launcher installed by the quenching bootstrap: the nearest repository's own launcher wins,
# this checkout's is the fallback.
dir=$PWD
while :; do
  if [ -x "$dir/.agents/quenching/bin/cq" ]; then exec "$dir/.agents/quenching/bin/cq" "$@"; fi
  parent=$(dirname "$dir")
  [ "$parent" = "$dir" ] && break
  dir=$parent
done
exec "@REPO@/.agents/quenching/bin/cq" "$@"
"""

WINDOWS_LAUNCHER = """@echo off\r
rem cq launcher installed by the quenching bootstrap: the nearest repository's own launcher wins,\r
rem this checkout's is the fallback.\r
setlocal\r
set "dir=%CD%"\r
:up\r
if exist "%dir%\\.agents\\quenching\\bin\\cq.cmd" goto run\r
for %%I in ("%dir%\\..") do set "parent=%%~fI"\r
if /i "%parent%"=="%dir%" goto fallback\r
set "dir=%parent%"\r
goto up\r
:fallback\r
set "dir=@REPO@"\r
:run\r
endlocal & "%dir%\\.agents\\quenching\\bin\\cq.cmd" %*\r
"""


def home() -> Path:
    return Path(os.path.expanduser("~"))


def launcher_path() -> Path:
    return home() / ".local" / "bin" / ("cq.cmd" if WINDOWS else "cq")


def launcher_text(checkout: str | None = None) -> str:
    return (WINDOWS_LAUNCHER if WINDOWS else POSIX_LAUNCHER).replace("@REPO@", checkout or str(REPO))


def launcher_fallback(text: str) -> str | None:
    """The checkout a launcher the bootstrap wrote falls back to, while that checkout still has a `cq`:
    one that works for another repository of this person is kept."""
    if "launcher installed by the quenching bootstrap" not in text:
        return None
    pattern = (r'^set "dir=([^%\r\n]+)"\r?$' if WINDOWS
               else r'^exec "([^$\n]+)/\.agents/quenching/bin/cq" "\$@"$')
    found = re.findall(pattern, text, re.M)
    name = "cq.cmd" if WINDOWS else "cq"
    return found[-1] if found and (Path(found[-1]) / ".agents/quenching/bin" / name).is_file() else None


def read_document(path: Path):
    """`(document, strict, error)`: `strict` is False when only the comment-tolerant read worked."""
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return None, False, "not valid UTF-8; save it as UTF-8"
    except OSError as exc:
        return None, False, str(exc)
    try:
        return json.loads(text), True, None
    except ValueError:
        pass
    try:
        return jsonc_loads(text), False, None
    except ValueError as exc:
        return None, False, f"not JSON: {exc}"


def editable(path: Path) -> dict:
    """The document of `path` to change, empty for a file not there yet. `ValueError` when it cannot be
    read now: what the plan read may have changed since."""
    document, _strict, error = read_document(path) if path.is_file() else ({}, True, None)
    if error or not isinstance(document, dict):
        raise ValueError(f"{path} could not be read ({error or 'the root must be an object'})")
    return document


def dump(document) -> str:
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


def document_text(path: Path, document) -> str:
    """The text of `path` holding `document`: a file already there keeps its comments and every line
    that did not change. `ValueError` when it cannot."""
    text = dump(document)
    if path.is_file():
        # OpenCode reads `permission` in the order of its keys: what a merge reorders there stays so.
        text = keep_json(path.read_bytes().decode("utf-8"), text, "permission")
        if jsonc_loads(text) != document:
            raise ValueError("the edited text does not read back as the intended document")
    return text


def write_document(path: Path, document) -> None:
    path.write_bytes(document_text(path, document).encode("utf-8"))


def action(item: str, state: str, detail: str, writes=(), apply=None, snippet: str | None = None,
           file: Path | None = None) -> dict:
    """`file`: the one `snippet` is pasted into, so what is pending in it prints together."""
    return {"item": item, "state": state, "detail": detail, "writes": [str(w) for w in writes],
            "apply": apply, "snippet": snippet, "file": file}


# ---- launcher -------------------------------------------------------------------------------

def path_entries(value: str) -> list[str]:
    return [part for part in value.split(os.pathsep) if part]


def with_path_entry(value: str, entry: str) -> str:
    """`value` with `entry` appended unless it is already a (case-folded, slash-folded) member."""
    def fold(part: str) -> str:
        return part.replace("/", "\\").rstrip("\\").lower()

    if any(fold(part) == fold(entry) for part in path_entries(value)):
        return value
    return os.pathsep.join([*path_entries(value), entry])


def _write_launcher(text: str) -> None:
    target = launcher_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(text.encode("utf-8"))
    if not WINDOWS:
        os.chmod(target, 0o755)


def _user_path():
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0,
                        winreg.KEY_READ | winreg.KEY_SET_VALUE) as key:
        try:
            value, kind = winreg.QueryValueEx(key, "Path")
        except FileNotFoundError:
            value, kind = "", winreg.REG_EXPAND_SZ
    return value, kind


def _set_user_path(entry: str, backup: Path) -> None:
    import winreg
    value, kind = _user_path()
    backup.mkdir(parents=True, exist_ok=True)
    (backup / "user-path.txt").write_text(value, encoding="utf-8")
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, "Path", 0, kind, with_path_entry(value, entry))


def plan_launcher(backup: Path) -> list[dict]:
    target = launcher_path()
    current = target.read_bytes().decode("utf-8", "replace") if target.is_file() else None
    executable = WINDOWS or (target.is_file() and os.access(target, os.X_OK))
    fallback = launcher_fallback(current or "")
    wanted = launcher_text(fallback)
    if current == wanted and executable:
        other = f"; outside a repository it runs the `cq` of {fallback}" if fallback else ""
        out = [action("launcher", "ok", f"{target} is current{other}")]
    else:
        what = "create" if current is None else "replace (backed up)"
        out = [action("launcher", "todo", f"{what} {target}", [target], lambda: _write_launcher(wanted))]
    directory = str(target.parent)
    if WINDOWS:
        value, _kind = _user_path()
        if with_path_entry(value, directory) == value:
            out.append(action("launcher-path", "ok", f"{directory} is on the user PATH"))
        else:
            out.append(action("launcher-path", "todo",
                              f"append {directory} to the user PATH (HKCU\\Environment\\Path; the old "
                              f"value is saved to {backup / 'user-path.txt'})",
                              ["HKCU\\Environment\\Path"], lambda: _set_user_path(directory, backup)))
    elif directory in path_entries(os.environ.get("PATH", "")):
        out.append(action("launcher-path", "ok", f"{directory} is on PATH"))
    else:
        out.append(action("launcher-path", "manual", f"{directory} is not on PATH; the bootstrap edits "
                          "no shell profile",
                          snippet=f'export PATH="{directory}:$PATH"   # in your shell profile'))
    return out


# ---- Python for the MCP server ----------------------------------------------------------------

PYTHON_ENV = "QUENCHING_PYTHON"
# The path is printed in UTF-8, which `_run` reads: a Windows pipe would take the ANSI code page.
_PROBE = ("import sys; sys.exit(1) if sys.version_info < (3, 11) else "
          "(sys.stdout.reconfigure(encoding='utf-8'), print(sys.executable))")
_DEFAULT = re.compile(r"^\$\{" + PYTHON_ENV + r":-(.*)\}$")


def _which(name: str) -> str | None:
    """A Python or `uv` of the machine: never one of the repository being set up."""
    return on_path(name, within=str(REPO))


def _tool(name: str) -> str | None:
    """As `_which`, for a command line tool that may be a `.cmd` on Windows and takes only fixed words."""
    return on_path(name, (".exe", ".cmd"), within=str(REPO))


def _run(argv: list[str]) -> str | None:
    """The stripped stdout of `argv`, or None when it does not start or exits non-zero. A program named
    by a bare name or a full path starts apart from the repository: `uv python find` would otherwise run
    the Python of its `.venv`."""
    program = argv[0] if re.search(r"[\\/]", argv[0]) else _which(argv[0])
    if not program:
        return None
    apart = apart_from(str(REPO)) if os.path.isabs(program) else {}
    try:
        done = subprocess.run([program, *argv[1:]], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=15, **apart)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def store_alias(path: str | None) -> bool:
    """`path` is the Microsoft Store alias under WindowsApps, which never runs a real Python."""
    return bool(path) and "windowsapps" in path.replace("\\", "/").lower().split("/")


def python_runs(argv: list[str]) -> str | None:
    """The real interpreter behind `argv` when it runs a Python 3.11 or later; never the alias."""
    found = argv[0] if re.search(r"[\\/]", argv[0]) else _which(argv[0])  # a path, else a name
    if not found or store_alias(found):
        return None
    executable = _run([*argv, "-c", _PROBE])
    return executable if executable and not store_alias(executable) else None


def find_python() -> str | None:
    """The absolute path of a Python that really runs here: what `uv python find` returns, then
    `py -3`, then `python`, then `python3` — never the WindowsApps alias."""
    if _which("uv"):
        found = _run(["uv", "python", "find"])
        real = python_runs([found]) if found else None
        if real:
            return real
    for argv in (["py", "-3"], ["python"], ["python3"]):
        found = python_runs(argv)
        if found:
            return found
    return None


def registered_prefix() -> tuple[list[str], bool]:
    """`(prefix, reads_variable)`: the interpreter argv the repository's `.mcp.json` starts the
    server with, and whether its `command` is `${QUENCHING_PYTHON:-<prefix>}`. A literal command
    (`py -3`, which the deploy never wraps) is `command` plus the `args` before the `cq` path, and
    the variable changes nothing there. No registered entry reads as the deploy's own default."""
    document, _strict, _error = read_document(REPO / ".mcp.json")
    servers = document.get("mcpServers") if isinstance(document, dict) else None
    entry = servers.get("quenching") if isinstance(servers, dict) else None
    command = entry.get("command") if isinstance(entry, dict) else None
    if not isinstance(command, str) or not command.strip():
        return ["python3"], True
    match = _DEFAULT.match(command)
    if match:
        return [match.group(1)], True
    args = entry.get("args") if isinstance(entry.get("args"), list) else []
    prefix = [command]
    for arg in args:
        if not isinstance(arg, str) or arg.replace("\\", "/").endswith("assets/bin/cq"):
            break
        prefix.append(arg)
    return prefix, False


def _user_variable() -> str | None:
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ) as key:
        try:
            return winreg.QueryValueEx(key, PYTHON_ENV)[0]
        except FileNotFoundError:
            return None


def _set_user_variable(value: str) -> None:
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, PYTHON_ENV, 0, winreg.REG_SZ, value)
    try:  # new processes started from Explorer read the change without a new sign-in
        import ctypes
        ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "Environment", 0x0002, 5000,
                                                 None)
    except (OSError, AttributeError):
        pass


def plan_python() -> list[dict]:
    """`QUENCHING_PYTHON`, the interpreter the `.mcp.json` server starts on this machine: needed
    only where the registered prefix does not run (on Windows, `python3` is often the Store alias
    or uv's extensionless script); `--write` sets it on Windows, elsewhere the line is printed."""
    prefix, reads_variable = registered_prefix()
    shown = " ".join(prefix)
    # The repository writes `.mcp.json`: only a plain Python it names is started.
    named = plain(prefix)
    unchecked = (f"{json.dumps(prefix)} was not checked: it is not a plain Python (`python`, `python3`, "
                 "`python3.<n>` or `py -3`) and the repository names it")
    if not reads_variable:
        if not named:
            return [action("python", "ok", unchecked)]
        ignored = (f"the registered `.mcp.json` names `{shown}` literally and does not read "
                   f"{PYTHON_ENV}, so the bootstrap neither proposes nor sets it")
        if python_runs(prefix):
            return [action("python", "ok", f"`{shown}` runs; {ignored}")]
        return [action("python", "manual", f"`{shown}` does not run here outside the repository and "
                       f"was not checked inside it; {ignored}: declare a one-word `shared.mcp.command` in "
                       f"`{config_name_for(str(REPO))}` and redeploy, or install a Python that "
                       f"`{shown}` reaches")]
    current = _user_variable() if WINDOWS else None
    current = current if current is not None else os.environ.get(PYTHON_ENV)
    if current is not None and current.strip() and python_runs([current]):
        return [action("python", "ok", f"{PYTHON_ENV}={current} runs")]
    if current is None and not named:
        return [action("python", "ok", f"{unchecked}; if the MCP server fails to start, set {PYTHON_ENV}")]
    if current is None and python_runs(prefix):
        return [action("python", "ok", f"`{shown}` runs; {PYTHON_ENV} is not needed")]
    why = (f"{PYTHON_ENV} is set but empty" if current is not None and not current.strip()
           else f"{PYTHON_ENV}={current} does not run a Python 3.11 or later" if current is not None
           else f"`{shown}` does not run here outside the repository and was not checked inside it")
    found = find_python()
    if not found:
        return [action("python", "manual", f"{why}; no Python 3.11 or later was found outside the "
                       "repository (tried `uv python find`, `py -3`, `python`, `python3`), and none inside "
                       f"it was checked: set {PYTHON_ENV} to the absolute path of one (that of a `.venv`, "
                       "for one), or install one, then rerun")]
    if WINDOWS:
        return [action("python", "todo", f"{why}; set {PYTHON_ENV}={found} for this user "
                       f"(HKCU\\Environment\\{PYTHON_ENV}); open a new session to see it",
                       [f"HKCU\\Environment\\{PYTHON_ENV}"], lambda: _set_user_variable(found))]
    return [action("python", "manual", f"{why}; {found} runs: the bootstrap edits no shell profile",
                   snippet=f'export {PYTHON_ENV}="{found}"   # in your shell profile')]


# ---- OpenCode -------------------------------------------------------------------------------

def opencode_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or home() / ".config") / "opencode"


def opencode_files() -> list[Path]:
    """The user's OpenCode config files that exist, as OpenCode reads them; one reached by two paths
    counts once."""
    paths = [Path(os.environ["OPENCODE_CONFIG"])] if os.environ.get("OPENCODE_CONFIG") else []
    paths += [opencode_home() / name for name in OPENCODE_NAMES]
    found = {}
    for path in paths:
        if path.is_file():
            found.setdefault(path.resolve(), path)
    return list(found.values())


def _edit_json(path: Path, mutate) -> None:
    document = editable(path)
    mutate(document)
    _write_new(path, document)


def edit_refusal(path: Path, mutate) -> str | None:
    """Why `_edit_json` would refuse this change, found without writing: the file is then left alone."""
    try:
        document = editable(path)
        mutate(document)
        document_text(path, document)
    except ValueError as exc:
        return f"{path} is not rewritten ({exc})"
    return None


def plan_opencode_depth() -> list[dict]:
    def mutate(document: dict) -> None:
        document["experimental"]["subagent_depth"] = DEPTH

    out = []
    for path in opencode_files():
        document, _strict, error = read_document(path)
        if error or not isinstance(document, dict):
            out.append(action("opencode-depth", "manual", f"{path} could not be read ({error})"))
            continue
        block = document.get("experimental")
        if not isinstance(block, dict) or not block:
            continue  # no global block to hide: the deploy writes the depth into the project file
        if isinstance(block.get("subagent_depth"), int) and block["subagent_depth"] >= DEPTH:
            out.append(action("opencode-depth", "ok", f"{path} sets experimental.subagent_depth"))
        elif why := edit_refusal(path, mutate):
            out.append(action("opencode-depth", "manual", why, file=path,
                              snippet=f'add to its "experimental" block:  "subagent_depth": {DEPTH}'))
        else:
            out.append(action("opencode-depth", "todo",
                              f"set experimental.subagent_depth to {DEPTH} in {path} (a project "
                              "`experimental` block replaces this one, so the depth lives here)",
                              [path], lambda p=path: _edit_json(p, mutate)))
    return out or [action("opencode-depth", "ok", "no global `experimental` block; the project file "
                          "carries the depth")]


def retired_opencode_entries(document: dict) -> list[str]:
    """The `plugins` entries of an OpenCode config that name a retired plugin, by path suffix."""
    plugins = document.get("plugins")
    if not isinstance(plugins, list):
        return []
    return [entry for entry in plugins if isinstance(entry, str)
            and entry.replace("\\", "/").rstrip("/").endswith(RETIRED_FOR_OPENCODE)]


def plan_opencode_cleanup() -> list[dict]:
    def mutate(document: dict) -> None:
        gone = retired_opencode_entries(document)
        document["plugins"] = [entry for entry in document["plugins"] if entry not in gone]

    out = []
    for path in opencode_files():
        document, _strict, error = read_document(path)
        if error or not isinstance(document, dict):
            out.append(action("opencode-cleanup", "manual", f"{path} could not be read ({error})"))
            continue
        retired = retired_opencode_entries(document)
        if not retired:
            continue
        if why := edit_refusal(path, mutate):
            out.append(action("opencode-cleanup", "manual", why, file=path,
                              snippet="remove from its \"plugins\" array:  " + ", ".join(f'"{e}"' for e in retired)))
            continue
        out.append(action("opencode-cleanup", "todo", f"unlist {', '.join(retired)} from {path}", [path],
                          lambda p=path: _edit_json(p, mutate)))
    return out


# ---- the OpenCode plugins --------------------------------------------------------------------
# Each is copied to a folder of the person's, beside a state file of what was added or left out, so
# it outlives this repository. Running it is the person's opt-in: the deploy turns none on.

PLUGIN_KEYS = ("plugins", "plugin")
MARKER = ".quenching-plugin.json"
GUARD_NAMES = ("quenching-guard", "opencode-guard")


def data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or home() / ".local" / "share") / "quenching"


def plugin_home() -> Path:
    return data_home() / "plugins"


def plugin_state() -> Path:
    return plugin_home() / "state.json"


def plugin_choices() -> tuple[dict, str | None]:
    """`({plugin: "added" | "removed"}, error)`."""
    if not plugin_state().is_file():
        return {}, None
    document, _strict, error = read_document(plugin_state())
    if error is None and not isinstance(document, dict):
        error = "the root must be an object"
    return (document, None) if error is None else ({}, error)


def _remember(name: str, choice: str) -> None:
    _write_new(plugin_state(), {**plugin_choices()[0], name: choice})


def entry_target(entry) -> str | None:
    """The path or package a `plugins` entry names: a text, `{"package": …, "options": …}` or the
    older `[path, options]`."""
    if isinstance(entry, dict):
        entry = entry.get("package")
    elif isinstance(entry, list):
        entry = entry[0] if entry else None
    return entry if isinstance(entry, str) else None


def entry_path(target: str, config: Path) -> Path | None:
    """The path an entry of `config` names, or None for a package name."""
    if target.startswith("file:"):
        target = unquote(target[5:].removeprefix("//"))
        target = target.lstrip("/") if WINDOWS else target
    elif not (os.path.isabs(target) or re.match(r"(\.{1,2}|~)([\\/]|$)", target)):
        return None
    return config.parent / os.path.expanduser(target)


def package_named(target: str, config: Path) -> tuple[str, bool]:
    """`(name, exists)` of the package an entry names: read from its `package.json`, else the last
    part of its path."""
    path = entry_path(target, config)
    if path is None:
        return target[:1] + target[1:].partition("@")[0], True
    last = re.split(r"[\\/]", target.rstrip("\\/"))[-1]
    if not path.exists():
        return last, False
    folder = path if path.is_dir() else path.parent
    for candidate in (folder, *folder.parents):
        if (candidate / "package.json").is_file():
            document = read_document(candidate / "package.json")[0]
            return str(document.get("name")) if isinstance(document, dict) else last, True
    return last, True


def plugin_entries(documents: list[tuple[Path, dict]]) -> list[dict]:
    """Every plugin the global configuration loads: `file`, `target`, `path`, the package `name`,
    `exists`, and `off` for an entry whose leading `-` turns a plugin off."""
    found = []
    for config, document in documents:
        for key in PLUGIN_KEYS:
            entries = document.get(key)
            for target in map(entry_target, entries if isinstance(entries, list) else []):
                if not target:
                    continue
                off = target.startswith("-")
                name, exists = package_named(target[off:], config)
                found.append({"file": config, "target": target, "off": off, "name": name,
                              "exists": exists, "path": entry_path(target[off:], config)})
    # OpenCode also loads each package folder it finds here, with no entry.
    folder = opencode_home() / "plugins"
    for path in sorted(folder.iterdir()) if folder.is_dir() else []:
        if (path / "package.json").is_file():
            found.append({"file": folder, "target": path.name, "off": False, "exists": True,
                          "name": package_named(str(path), folder)[0], "path": path})
    return found


def _version(text) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", str(text)))


def copy_state(name: str) -> str:
    """The per-user copy: `absent`, `foreign` (not written by the bootstrap), `broken` (a file is
    gone), `older` than this repository's, or `current`."""
    folder = plugin_home() / name
    if not os.path.lexists(folder):
        return "absent"
    marker = read_document(folder / MARKER)[0]
    if folder.is_symlink() or not isinstance(marker, dict) or not isinstance(marker.get("files"), list):
        return "foreign"
    if not all((folder / str(rel)).is_file() for rel in marker["files"]):
        return "broken"
    return "older" if _version(marker.get("version")) < _version(CONFIG.get("version")) else "current"


def plugin_source(name: str) -> Path:
    return REPO / ".agents" / "quenching" / "assets" / PLUGINS[name]["source"]


def _install_copy(name: str) -> None:
    """The payload's plugin as the per-user copy, built beside it and swapped in whole."""
    folder = plugin_home() / name
    new, old = folder.with_name(f".{name}.new"), folder.with_name(f".{name}.old")
    for leftover in (new, old):
        if leftover.exists():
            shutil.rmtree(leftover)
    shutil.copytree(plugin_source(name), new)
    files = sorted(path.relative_to(new).as_posix() for path in new.rglob("*") if path.is_file())
    (new / MARKER).write_text(dump({"version": CONFIG.get("version"), "files": files}), encoding="utf-8")
    if folder.exists():
        folder.rename(old)
    new.rename(folder)
    if old.exists():
        shutil.rmtree(old)


def _list_plugin(document: dict, target: str) -> None:
    document.setdefault("plugins", []).append(target)


def _repoint(document: dict, dead: str, target: str) -> None:
    """Every entry that names `dead` names `target`, its options kept."""
    def moved(entry):
        if entry_target(entry) != dead:
            return entry
        if isinstance(entry, dict):
            return {**entry, "package": target}
        return [target, *entry[1:]] if isinstance(entry, list) else target

    for key in PLUGIN_KEYS:
        if isinstance(document.get(key), list):
            document[key] = [moved(entry) for entry in document[key]]


def plan_opencode_plugins(without=(), again=()) -> list[dict]:
    """One line for each of `PLUGINS`. A plugin the person lists some other way is left as it is,
    and one the person removed or left out is not added again."""
    documents, unread = [], []
    for path in opencode_files():
        document, _strict, error = read_document(path)
        if error or not isinstance(document, dict):
            unread.append(f"{path} could not be read ({error or 'the root must be an object'})")
        else:
            documents.append((path, document))
    entries = plugin_entries(documents)
    return [_plan_plugin(name, documents, unread, entries, name in without, name in again)
            for name in PLUGINS] + plan_opencode_guard(entries)


def plan_opencode_guard(entries: list[dict]) -> list[dict]:
    """The global entries of the guard that load nothing or load it a second time. The project's copy
    travels with the repository and stays; a global entry is the person's to remove."""
    project = REPO / ".opencode" / "plugins" / "quenching-guard"
    out = []
    for entry in entries:
        if entry["name"] not in GUARD_NAMES or entry["off"]:
            continue
        if not entry["exists"]:
            why = "names a folder that does not exist"
        elif (project / "package.json").is_file():
            why = f"loads quenching-guard a second time here, beside {project}"
        else:
            continue
        out.append(action("opencode-guard", "manual", f"`{entry['target']}` in {entry['file']} {why}: "
                          "remove it from there"))
    return out


def _plan_plugin(name: str, documents: list, unread: list[str], entries: list[dict],
                 leave_out: bool, again: bool) -> dict:
    folder, state = plugin_home() / name, copy_state(name)
    names = (name, PLUGINS[name]["source"], PLUGINS[name]["package"])

    def line(kind: str, said: str, writes=(), apply=None, snippet=None, file=None) -> dict:
        return action("opencode-plugins", kind, f"{name} — {said}. It {PLUGINS[name]['does']}; "
                      "it runs no program but `cq`, and removing its `plugins` entry turns it off",
                      writes, apply, snippet, file)

    mine = [entry for entry in entries if entry["name"] in names or entry["path"] == folder]
    on = [entry for entry in mine if not entry["off"]]
    listed = [entry for entry in on if entry["exists"] or entry["path"] == folder]
    dead = [entry for entry in on if entry not in listed]
    choices, error = plugin_choices()
    if error:
        return line("manual", f"{plugin_state()} could not be read ({error}): repair it, or delete "
                    "it to forget which plugins you turned off")
    if leave_out:
        if on:
            return line("manual", f"to leave it out, remove `{on[0]['target']}` from "
                        f"{on[0]['file']}, then run this again")
        if choices.get(name) == "removed":
            return line("n/a", "left out")
        return line("todo", f"leave it out from now on, remembered in {plugin_state()}",
                    [plugin_state()], lambda: _remember(name, "removed"))

    stale = state in ("absent", "broken", "older")
    carried = (plugin_source(name) / "package.json").is_file()
    missing = f"{plugin_source(name)} is not there: run `cq deploy --write` in {REPO}, then this again"
    if len(listed) > 1:
        every = ", ".join(f"`{entry['target']}` in {entry['file']}" for entry in listed)
        return line("manual", f"listed {len(listed)} times: {every}; keep one and remove the rest")
    if listed:
        where = f"listed in {listed[0]['file']} as `{listed[0]['target']}`"
        if dead:
            return line("manual", f"{where}; `{dead[0]['target']}` in {dead[0]['file']} names a "
                        "folder that does not exist: remove it from there")
        if not stale or not any(entry["path"] == folder for entry in listed):
            return line("ok", where)
        what = "update" if state == "older" else "repair"
        if not carried:
            return line("manual", f"{what} its copy: {missing}")
        return line("todo", f"{what} its copy in {folder}", [folder], lambda: _install_copy(name))
    off = [entry for entry in mine if entry["off"]]
    if off:
        return line("n/a", f"turned off by `{off[0]['target']}` in {off[0]['file']}")
    if choices.get(name) and not again and not dead:
        return line("n/a", ("left out" if choices[name] == "removed" else "you removed its entry")
                    + f"; `{shell_line(['cq', 'bootstrap', '--write', '--with-plugin', name])}` turns it on again")
    if state == "foreign":
        return line("manual", f"{folder} was not written by the bootstrap, so it is not replaced: "
                    "move it away")
    if stale and not carried:
        return line("manual", missing)

    quoted = json.dumps(str(folder), ensure_ascii=False)
    if dead:
        config, gone = dead[0]["file"], dead[0]["target"]
        what = f"`{gone}` in {config} names a folder that does not exist: point it to {folder}"
        snippet = f'in its "plugins" list, replace {json.dumps(gone, ensure_ascii=False)} with {quoted}'
    else:
        config = next((path for path, document in documents if isinstance(document.get("plugins"), list)),
                      documents[0][0] if documents else opencode_home() / "opencode.json")
        what = f"install it in {folder} and list it in {config}"
        snippet = f'add to its "plugins" list:  {quoted}'

    def mutate(document: dict) -> None:
        if dead:
            _repoint(document, gone, str(folder))
        else:
            _list_plugin(document, str(folder))

    held = dict(documents).get(config, {})
    why = ("; ".join(unread) if unread
           else f"{config} has a `plugins` that is not a list"
           if not isinstance(held.get("plugins", []), list) else edit_refusal(config, mutate))
    copy = [folder] if stale else []
    if why:
        # The copy goes in all the same, so the line to paste names a folder that exists.
        file = config if documents else opencode_files()[0]
        return line("todo" if copy else "manual", (f"copy it to {folder}; " if copy else "") + why, copy,
                    (lambda: _install_copy(name)) if copy else None, snippet, file)

    def apply() -> None:
        if stale:
            _install_copy(name)
        _edit_json(config, mutate)
        _remember(name, "added")
    return line("todo", what, [*copy, config, plugin_state()], apply)


# ---- access to the slots and the sibling stores ---------------------------------------------
# The family names this machine's checkout, so its grants live in this user's files and never in
# a versioned one.

def _no_family(item: str) -> list[dict]:
    return [action(item, "n/a", f"{REPO} is not a git checkout: no slot or store to grant")]


def _write_new(path: Path, document) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    write_document(path, document)


def plan_claude_access() -> list[dict]:
    """The family's `permissions.allow` rules in the user's Claude Code settings."""
    primary, _why = access.primary(str(REPO))
    if primary is None:
        return _no_family("claude-access")
    wanted = access.family_rules(primary, str(home()))
    target = claude_dir() / "settings.json"
    document, strict, error = read_document(target) if target.is_file() else ({}, True, None)
    snippet = 'add to its "permissions"."allow" list:  ' + ", ".join(json.dumps(r) for r in wanted)
    if error or not isinstance(document, dict):
        return [action("claude-access", "manual", f"{target} could not be read ({error})",
                       snippet=snippet)]
    permissions = document.get("permissions", {})
    allow = permissions.get("allow", []) if isinstance(permissions, dict) else None
    if not isinstance(allow, list):
        return [action("claude-access", "manual", f"{target} has a `permissions.allow` that is not "
                       "a list, so it is not rewritten", snippet=snippet)]
    missing = [rule for rule in wanted if rule not in allow]
    if not missing:
        return [action("claude-access", "ok", f"{target} allows the slots and the stores")]
    if not strict:
        return [action("claude-access", "manual", f"{target} carries comments, so it is not rewritten",
                       snippet=snippet)]

    def apply() -> None:
        doc = editable(target)
        rules = doc.setdefault("permissions", {}).setdefault("allow", [])
        rules.extend(rule for rule in wanted if rule not in rules)
        _write_new(target, doc)
    return [action("claude-access", "todo", f"allow the slots and the stores in {target}: "
                   + ", ".join(missing), [target], apply)]


def plan_opencode_access() -> list[dict]:
    """The family's `external_directory` allows in the user's global OpenCode config. Nothing is
    written while one of its files cannot be read: that file may hold a refusal."""
    primary, _why = access.primary(str(REPO))
    if primary is None:
        return _no_family("opencode-access")
    wanted = access.patterns(primary, str(home()))
    existing = opencode_files()
    target = existing[0] if existing else opencode_home() / "opencode.json"
    documents, unread = [], []
    mine = {}
    for path in existing:
        document, _strict, error = read_document(path)
        if error or not isinstance(document, dict):
            unread.append(f"{path} could not be read ({error or 'the root must be an object'})")
            continue
        documents.append((path == target, document))
        if path == target:
            mine = document
    missing, lost = external_access(documents, mine, wanted, str(home()))
    note = ""
    if lost:
        winners = dict.fromkeys(rule for rules in lost.values() for rule in rules)
        note = (f"; without effect, your rule(s) {', '.join(winners)} prevail for paths of: "
                + ", ".join(lost))
    if unread and not missing:
        note += f"; {'; '.join(unread)}: a refusal in it may prevail"
    if not missing:
        detail = (f"{target} allows the slots and the stores" if not lost
                  else f"nothing to add to {target}")
        return [action("opencode-access", "ok", detail + note)]
    snippet = 'add at the start of its "permissions" list:  ' + ", ".join(json.dumps(
        {"action": "external_directory", "resource": p, "effect": "allow"}) for p in missing)
    if unread:
        return [action("opencode-access", "manual", f"{'; '.join(unread)}; a refusal in it may "
                       f"prevail, so nothing is written: repair it first{note}", snippet=snippet,
                       file=target)]
    if not extendable(mine):
        return [action("opencode-access", "manual", f"{target} holds a permission shape the bootstrap "
                       f"does not extend, so it is not rewritten{note}", snippet=snippet,
                       file=target)]

    def mutate(document: dict) -> None:
        allow_directories(document, [p for p in missing if p not in external_allowed(document)])

    if why := edit_refusal(target, mutate):
        return [action("opencode-access", "manual", why + note, snippet=snippet, file=target)]
    return [action("opencode-access", "todo", f"allow the slots and the stores in {target}: "
                   + ", ".join(missing) + note, [target], lambda: _edit_json(target, mutate))]


# ---- Claude Code ----------------------------------------------------------------------------

def claude_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or home() / ".claude")


def claude_installed() -> tuple[set[str], set[str]]:
    """`(installed plugin ids, known marketplace names)`, read from Claude Code's own files."""
    plugins, markets = set(), set()
    document = read_document(claude_dir() / "plugins" / "installed_plugins.json")[0]
    if isinstance(document, dict) and isinstance(document.get("plugins"), dict):
        plugins = set(document["plugins"])
    document = read_document(claude_dir() / "plugins" / "known_marketplaces.json")[0]
    if isinstance(document, dict):
        markets = set(document)
    return plugins, markets


def run_all(program: str, commands: list[list[str]]) -> None:
    """Each command of `commands`, its first word started as `program`."""
    for command in commands:
        done = subprocess.run([program, *command[1:]], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", **apart_from(str(REPO)))
        if done.returncode != 0:
            raise RuntimeError(f"`{' '.join(command)}` exited {done.returncode}: "
                               f"{(done.stderr or done.stdout).strip()[-300:]}")


def retired_claude_plugins() -> list[str]:
    plugins, _markets = claude_installed()
    return [f"{name}@{MARKETPLACE}" for name in RETIRED_FOR_CLAUDE if f"{name}@{MARKETPLACE}" in plugins]


def plan_claude_cleanup() -> list[dict]:
    commands = [["claude", "plugin", "uninstall", plugin_id, "--scope", "user"]
                for plugin_id in retired_claude_plugins()]
    if not commands:
        return []
    text = "; ".join(" ".join(c) for c in commands)
    claude = _tool("claude")
    if claude is None:
        return [action("claude-cleanup", "manual", "`claude` is not on PATH; run: " + text)]
    root = claude_dir()
    writes = [root / "plugins" / "installed_plugins.json", root / "settings.json"]
    return [action("claude-cleanup", "todo", "run: " + text, writes, lambda: run_all(claude, commands))]


# ---- VS Code --------------------------------------------------------------------------------

def vscode_settings() -> Path:
    if WINDOWS:
        return Path(os.environ.get("APPDATA") or home() / "AppData" / "Roaming") / "Code" / "User" / "settings.json"
    if sys.platform == "darwin":
        return home() / "Library" / "Application Support" / "Code" / "User" / "settings.json"
    return Path(os.environ.get("XDG_CONFIG_HOME") or home() / ".config") / "Code" / "User" / "settings.json"


def vscode_builtin(code: str) -> set[str]:
    """The `publisher.name` ids VS Code ships inside its install, which `--list-extensions` omits.

    `code` sits in `<install>/bin/` (Windows, Linux) or `Resources/app/bin/` (macOS); the newer
    Windows installer nests the app under a commit-named folder. No version is read or pinned."""
    install = Path(code).resolve().parent.parent
    found = set()
    for pattern in ("resources/app/extensions/*/package.json", "*/resources/app/extensions/*/package.json",
                    "extensions/*/package.json"):
        for manifest in install.glob(pattern):
            try:
                data = json.loads(manifest.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(data, dict) and data.get("publisher") and data.get("name"):
                found.add(f"{data['publisher']}.{data['name']}".lower())
    return found


# this run's refused installs, by lowercased id: "built-in" when VS Code already ships the
# extension (the message may be localized, so this is the fallback to `vscode_builtin`), else the
# reason; the re-plan after `--write` reads it so an optional extension never fails the bootstrap
VSCODE_REFUSED: dict[str, str] = {}


def install_extensions(code: str, names: list[str]) -> None:
    for name in names:
        done = subprocess.run([code, "--install-extension", name], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", **apart_from(str(REPO)))
        if done.returncode != 0:
            text = f"{done.stdout}\n{done.stderr}"
            VSCODE_REFUSED[name.lower()] = ("built-in" if "built-in extension" in text
                                            else f"exited {done.returncode}: {text.strip()[-300:]}")


def plan_vscode() -> list[dict]:
    out = []
    target = vscode_settings()
    if target.is_file():
        document, strict, error = read_document(target)
    else:
        document, strict, error = {}, True, None
    value = document.get("chat.agent.maxRequests") if isinstance(document, dict) else None
    snippet = f'"chat.agent.maxRequests": {MAX_REQUESTS}'
    if error or not isinstance(document, dict):
        out.append(action("vscode-settings", "manual", f"{target} could not be read ({error})", snippet=snippet))
    elif isinstance(value, int) and value >= MAX_REQUESTS:
        out.append(action("vscode-settings", "ok", f"{target} sets chat.agent.maxRequests"))
    elif not strict:
        out.append(action("vscode-settings", "manual", f"{target} carries comments, so it is not rewritten",
                          snippet=snippet))
    else:
        def apply() -> None:
            doc = editable(target)
            doc["chat.agent.maxRequests"] = MAX_REQUESTS
            target.parent.mkdir(parents=True, exist_ok=True)
            write_document(target, doc)
        out.append(action("vscode-settings", "todo", f"set chat.agent.maxRequests to {MAX_REQUESTS} in {target}",
                          [target], apply))
    code = _tool("code")
    if code is None:
        out.append(action("vscode-extensions", "manual", "`code` is not on PATH; install: "
                          + ", ".join(VSCODE_EXTENSIONS)))
        return out
    done = subprocess.run([code, "--list-extensions"], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", **apart_from(str(REPO)))
    have = {line.strip().lower() for line in done.stdout.splitlines()} | vscode_builtin(code)
    have |= {name for name, why in VSCODE_REFUSED.items() if why == "built-in"}
    missing = [name for name in VSCODE_EXTENSIONS if name.lower() not in have]
    failed = [name for name in missing if name.lower() in VSCODE_REFUSED]
    run = "; ".join(f"code --install-extension {n}" for n in missing)
    if done.returncode != 0:
        out.append(action("vscode-extensions", "manual", "`code --list-extensions` failed"))
    elif not missing:
        out.append(action("vscode-extensions", "ok", "the extensions are installed"))
    elif failed:
        reasons = "; ".join(f"{n} {VSCODE_REFUSED[n.lower()]}" for n in failed)
        out.append(action("vscode-extensions", "manual", f"the install failed ({reasons}); run: {run}"))
    else:
        out.append(action("vscode-extensions", "todo", "run: " + run, [],
                          lambda: install_extensions(code, missing)))
    return out


# ---- driver ---------------------------------------------------------------------------------

def retired_plugins_found() -> bool:
    """Whether a retired plugin is still registered, for the hint a run without the flag prints."""
    harnesses = CONFIG.get("harnesses", [])
    if "claude" in harnesses and retired_claude_plugins():
        return True
    if "opencode" in harnesses:
        documents = [read_document(path)[0] for path in opencode_files()]
        return any(retired_opencode_entries(d) for d in documents if isinstance(d, dict))
    return False


def build_plan(backup: Path, cleanup: bool = False, without=(), again=()) -> list[dict]:
    harnesses = CONFIG.get("harnesses", [])
    out = plan_launcher(backup)
    if "claude" in harnesses:
        out += plan_python() + plan_claude_access()
    if "opencode" in harnesses:
        out += (plan_opencode_depth() + plan_opencode_access()
                + plan_opencode_plugins(without, again))
        if cleanup:
            out += plan_opencode_cleanup()
    if "claude" in harnesses and cleanup:
        out += plan_claude_cleanup()
    if CONFIG.get("vscode"):
        out += plan_vscode()
    return out


def lock_path() -> Path:
    """One file for the person, whatever the repository or the XDG variables of the terminal."""
    return home() / ".local" / "share" / "quenching" / "bootstrap.lock"


def _try_lock(handle: int) -> bool:
    try:
        if WINDOWS:
            import msvcrt
            msvcrt.locking(handle, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        if exc.errno in (errno.EAGAIN, errno.EACCES, errno.EDEADLK):
            return False
        raise
    return True


def take_lock() -> int:
    """The open lock file: closing it, or the end of the process however it ends, releases the lock.
    The file itself stays, since removing it would let two runs hold two different ones."""
    path = lock_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        deadline, said = time.monotonic() + LOCK_WAIT, False
        while not _try_lock(handle):
            if not said:
                said = True
                print(f"bootstrap: another bootstrap run is writing; waiting up to {LOCK_WAIT} s",
                      file=sys.stderr, flush=True)
            if time.monotonic() >= deadline:
                raise TimeoutError(f"another bootstrap run still holds {path} after {LOCK_WAIT} s; "
                                   "run this again when it ends")
            time.sleep(0.1)
    except BaseException:
        os.close(handle)
        raise
    return handle


def free_backup() -> Path:
    """A backup folder no run has used: two runs in one second, or a clock set back, never share one."""
    folder = data_home() / "backups"
    stamp = time.strftime("%Y%m%dT%H%M%S")
    name, number = stamp, 1
    while os.path.lexists(folder / name):
        number += 1
        name = f"{stamp}-{number}"
    return folder / name


def back_up(path: str, backup: Path) -> str:
    source = Path(path)
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", str(source).lstrip("/\\"))
    while os.path.lexists(backup / name):  # two paths may read the same once their signs are replaced
        name += "_"
    (shutil.copytree if source.is_dir() else shutil.copy2)(source, backup / name)
    return str(backup / name)


def report(actions: list[dict]) -> None:
    files = [item["file"] for item in actions if item["snippet"] and item["file"]]
    for item in actions:
        print(f"  {item['state']:<6} {item['item']}: {item['detail']}")
        if item["snippet"] and files.count(item["file"]) < 2:
            print(f"         paste: {item['snippet']}")
    for path in dict.fromkeys(path for path in files if files.count(path) > 1):
        print(f"  all that is pending in {path}:")
        for item in actions:
            if item["snippet"] and item["file"] == path:
                print(f"         paste: {item['snippet']}")


def carrying() -> Path | None:
    """The repository whose deployed payload is the one running, None for any other copy."""
    payload = Path(__file__).resolve().parents[4]
    return payload.parents[1] if payload.parts[-2:] == (".agents", "quenching") else None


def declared(root: Path) -> dict:
    """What the repository says now: its version, its harnesses and whether it declares VS Code."""
    from quenching.deploy import cli

    harnesses, vscode = cli.per_user_config(root)
    version = VERSION if root == carrying() else (cli.read_manifest(str(root)) or {}).get("version")
    return {"version": version or VERSION, "harnesses": harnesses, "vscode": vscode}


def main(argv: list[str]) -> int:
    global REPO, CONFIG
    parser = CQArgumentParser(prog="cq bootstrap", description=__doc__,
                              formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", help="the repository to set this user up for (default: the one that "
                        "carries this cq, else the current directory)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="read-only report (default)")
    mode.add_argument("--write", action="store_true", help="list, back up and apply")
    parser.add_argument("--cleanup-plugins", action="store_true",
                        help="also unregister the retired quenching plugins (opt-in)")
    parser.add_argument("--without-plugin", action="append", default=[], choices=sorted(PLUGINS),
                        help="leave this OpenCode plugin out; with --write, remembered")
    parser.add_argument("--with-plugin", action="append", default=[], choices=sorted(PLUGINS),
                        help="turn on again a plugin that was left out or removed")
    args = parser.parse_args(argv)
    if set(args.without_plugin) & set(args.with_plugin):
        parser.error("the same plugin is named in --without-plugin and --with-plugin")
    REPO = Path(args.root).resolve() if args.root else carrying() or Path.cwd()
    if not (REPO / ".agents/quenching/bin" / launcher_path().name).is_file():
        print(f"bootstrap: {REPO} carries no deployed cq, so there is nothing to set up from it: run "
              "this in a repository with the quenching deploy, or name it with --root", file=sys.stderr)
        return 2
    CONFIG = declared(REPO)
    if not args.write:
        return run(args)
    # The plan is made under the lock too: one made before another run's writes would repeat them.
    try:
        held = take_lock()
    except OSError as exc:
        print(f"bootstrap: nothing was written: {exc}", file=sys.stderr)
        return 2
    try:
        return run(args)
    finally:
        os.close(held)


def run(args: argparse.Namespace) -> int:
    backup = free_backup()
    try:
        chosen = (backup, args.cleanup_plugins, args.without_plugin, args.with_plugin)
        actions = build_plan(*chosen)
    except OSError as exc:
        print(f"bootstrap: {exc}", file=sys.stderr)
        return 2
    print(f"quenching bootstrap {CONFIG.get('version', '')} — {REPO}")
    report(actions)
    if not args.cleanup_plugins and retired_plugins_found():
        print("  optional: unregister the retired quenching plugins; rerun with --cleanup-plugins")
    todo = [a for a in actions if a["state"] == "todo"]
    if not args.write:
        return 1 if any(a["state"] in ("todo", "manual") for a in actions) else 0
    if not todo:
        print("nothing to write")
        return 1 if any(a["state"] == "manual" for a in actions) else 0
    print("\nabout to write outside the repository:")
    for item in todo:
        for path in item["writes"] or ["(runs a command; no file of its own)"]:
            print(f"  {item['item']}: {path}")
    print(f"backups go to {backup}\n")
    # every path is backed up once, before any apply: a second item on the same file would
    # otherwise copy the already-edited file over the original
    paths = dict.fromkeys(str(Path(path)) for item in todo for path in item["writes"])
    existing = [path for path in paths if os.path.exists(path)]
    try:
        if existing:
            backup.mkdir(parents=True, mode=0o700)  # refused when the folder exists, so nothing in it is overwritten
        for path in existing:
            print(f"  backed up {path} -> {back_up(path, backup)}")
    except (OSError, shutil.Error) as exc:
        print(f"bootstrap: the backup failed, so nothing was changed: {exc}", file=sys.stderr)
        return 2
    failed = False
    for item in todo:
        try:
            item["apply"]()
            print(f"  done   {item['item']}")
        except (OSError, RuntimeError, ValueError) as exc:
            failed = True
            print(f"  failed {item['item']}: {exc}", file=sys.stderr)
    if failed:
        return 2
    remaining = [a for a in build_plan(*chosen) if a["state"] in ("todo", "manual")]
    return 1 if remaining else 0
