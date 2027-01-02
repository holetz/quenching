"""Spawn de ferramentas externas sem shell, com os desvios que cada plataforma exige.

No Windows o `az` é `az.cmd`; passar um `.cmd` a um `subprocess` com lista faz o Python pôr o
`cmd.exe` no meio, e um título com `&`, `%` ou aspas é reinterpretado pelo shell. O CLI do Azure
traz o próprio Python: resolvemos o `python.exe` ao lado do `az.cmd` e chamamos
`python.exe -IBm azure.cli`, que recebe o argv intacto. Fora do Windows, e quando o lançador não
existe, o argv volta como veio — `FileNotFoundError`/`AZ_MISSING` segue sendo do chamador.
"""

from __future__ import annotations

import ntpath
import os
import shutil
import stat
import sys

AZ_MODULE = "azure.cli"
#: A file of git larger than this is not read.
GIT_FILE_MOST = 1 << 20
#: Windows looks for a bare program name in the current folder before PATH; with this set it does not.
CURRENT_FOLDER = "NoDefaultCurrentDirectoryInExePath"
#: The value that says quenching set it, so a declared command gets the environment without it.
OURS = "quenching"
#: The variables whose empty and relative entries name the folder of the process that reads them;
#: the last one is the loader of Linux's.
SEARCHED = ("PATH", "PYTHONPATH") + (("LD_LIBRARY_PATH",) if sys.platform.startswith("linux") else ())
#: The bytes one `NAME=value` may take: Windows takes 32,767 characters and Linux 128 KiB, of which a
#: margin is left for what git puts before `PATH` for its hooks.
MOST = 32767 if os.name == "nt" else 128 * 1024 - 4096
#: The entries made absolute, `{variable: [as given, as written]}` in JSON, for `declared_env`.
ANCHORED = "QUENCHING_ANCHORED"
_which = shutil.which


def _suffixes(name: str) -> list[str]:
    """What Windows may add to `name` to get the file: nothing when it ends in one of PATHEXT."""
    extensions = [e for e in (os.environ.get("PATHEXT") or ".COM;.EXE;.BAT;.CMD").split(os.pathsep) if e]
    return [""] if any(name.lower().endswith(e.lower()) for e in extensions) else extensions


def _which_of_path(cmd, mode=os.F_OK | os.X_OK, path=None):
    """`shutil.which` of Python 3.11 on Windows, without the current folder: it prepends that folder
    whatever `CURRENT_FOLDER` says. A relative or empty entry of PATH names it too."""
    if not isinstance(cmd, str) or os.path.dirname(cmd):
        return _which(cmd, mode, path)
    for folder in _absolute_folders() if path is None else path.split(os.pathsep):
        if not os.path.isabs(folder):
            continue
        for extension in _suffixes(cmd):
            found = os.path.join(folder, cmd + extension)
            if os.path.isfile(found) and os.access(found, mode):
                return found
    return None


def skip_current_folder() -> None:
    """On Windows, this process starts and finds no program of the current folder by a bare name.

    `CreateProcess` obeys the variable, and `shutil.which` does from Python 3.12 on."""
    if os.name != "nt":
        return
    os.environ.setdefault(CURRENT_FOLDER, OURS)
    if sys.version_info < (3, 12):
        shutil.which = _which_of_path


def _anchored(text: str | None) -> dict[str, tuple[str, str | None]]:
    """What `ANCHORED` records, `{variable: (as given, as written)}`; {} when it says nothing readable."""
    if not text:
        return {}
    import json
    try:
        record = {name: (given, written) for name, (given, written) in json.loads(text).items()}
    except (ValueError, TypeError, AttributeError):
        return {}
    return {name: pair for name, pair in record.items()
            if isinstance(pair[0], str) and (pair[1] is None or isinstance(pair[1], str))}


def _given(pair: tuple[str, str | None] | None, value: str | None) -> str | None:
    """`value` of a variable as the person gave it. What something put in front of it stays in front:
    git does so to `PATH` for its hooks. A value changed otherwise is returned as it is."""
    if pair is None:
        return value
    given, written = pair
    if value == written:
        return given
    if written and value and value.endswith(os.pathsep + written):
        return value[:-len(written)] + given
    return value


def _added(name: str) -> set[str]:
    """The entries of `name` that `anchor_loose_entries` made from an empty or a relative one."""
    pair = _anchored(os.environ.get(ANCHORED)).get(name)
    if pair is None or pair[1] is None:
        return set()
    return set(pair[1].split(os.pathsep)) - set(pair[0].split(os.pathsep))


def as_given(name: str) -> str | None:
    """The variable `name` of this process as the person gave it."""
    return _given(_anchored(os.environ.get(ANCHORED)).get(name), os.environ.get(name))


def _absolute_folders() -> list[str]:
    """The folders the person wrote in full in `PATH`, in their order: never one made from an empty or
    a relative entry."""
    value, added = as_given("PATH"), _added("PATH")
    return [folder for folder in (os.defpath if value is None else value).split(os.pathsep)
            if os.path.isabs(folder) and folder not in added]


def _entries(name: str, value: str) -> list[str]:
    if name == "LD_LIBRARY_PATH":       # the loader takes `;` as well
        value = value.replace(";", os.pathsep)
    return value.split(os.pathsep)


def _from_origin(entry: str) -> bool:
    """Whether the loader reads `entry` from the folder of the program: it begins with the token `ORIGIN`,
    whose name, unbraced, ends before the first character that is no ASCII letter, digit or `_`. `LIB` and
    `PLATFORM` expand to names with no slash, so an entry that begins with them is a relative one."""
    after = entry[len("$ORIGIN"):][:1]
    return entry.startswith("${ORIGIN}") or (
        entry.startswith("$ORIGIN") and not (after == "_" or (after.isascii() and after.isalnum())))


def _stays(name: str, entry: str) -> bool:
    """Whether `entry` of `name` is written as it is."""
    return (os.path.isabs(entry) or (name == "LD_LIBRARY_PATH" and _from_origin(entry))
            or (os.name == "nt" and '"' in entry))


def _joined(entries: list[str]) -> str | None:
    """`entries` as one value, each folder written once, where it comes first; None for no entry."""
    once: dict[tuple[str, ...], str] = {}
    for entry in entries:
        parts = os.path.normcase(entry).split(os.sep)
        once.setdefault(tuple(part for part in parts if part not in ("", ".")), entry)
    return os.pathsep.join(once.values()) if once else None


def _fits(name: str, value: str | None) -> bool:
    return value is None or len(os.fsencode(f"{name}={value}")) < MOST


def _put(name: str, value: str | None) -> None:
    if value is None:
        os.environ.pop(name, None)
    else:
        os.environ[name] = value


def anchor_loose_entries() -> None:
    """Make each empty or relative entry of `SEARCHED` absolute from the current folder, which is the one
    this process was started in, so that a program started in another folder reads none of it there.
    A variable with no such entry is not written. One that is written names each folder once.

    The loose entries are dropped instead where they cannot be written so (no current folder, one that
    holds a separator, or a `$` for the loader) or where the variable would pass `MOST`. A variable left
    with no entry is unset: an empty `PATH` names the current folder. Where `ANCHORED` cannot hold a
    value as given, the loose entries of that variable are dropped too, and nothing gives it back. On
    Windows an empty entry of `PATH` is dropped, since Windows does not search it, and an entry with
    quotes stays."""
    try:
        here = os.getcwd()
    except OSError:
        here = ""
    record = _anchored(os.environ.get(ANCHORED))
    changed = False
    for name in SEARCHED:
        value = os.environ.get(name)
        if value is None or not (value or name == "PATH"):     # an empty value of the others is ignored
            continue
        entries = _entries(name, value)
        if all(_stays(name, entry) for entry in entries):
            continue
        unusable = (os.pathsep, ";", "$") if name == "LD_LIBRARY_PATH" else (os.pathsep,)
        folder = "" if any(mark in here for mark in unusable) else here
        made = []
        for entry in entries:
            if _stays(name, entry):
                made.append(entry)
            elif folder and (entry or os.name != "nt" or name != "PATH"):
                made.append(os.path.join(folder, entry) if entry else folder)
        added = _added(name)
        written_in_full = _joined([entry for entry in entries if _stays(name, entry) and entry not in added])
        written = _joined(made)
        if not _fits(name, written):
            written = written_in_full
        kept = {**record, name: (_given(record.get(name), value), written)}
        import json
        if _fits(ANCHORED, json.dumps(kept)):
            record = kept
        else:
            record.pop(name, None)
            written = written_in_full
        _put(name, written)
        changed = True
    if changed:
        import json
        _put(ANCHORED, json.dumps(record) if record else None)


def declared_env(env: dict[str, str] | None = None) -> dict[str, str] | None:
    """The `env=` of a command the repository declares: `env`, or the inherited one when None, with
    `SEARCHED` as the person gave them and without the variable `skip_current_folder` set. One that was
    there before stays."""
    source = os.environ if env is None else env
    if os.name != "nt" and ANCHORED not in source:
        return env
    out = {key: value for key, value in source.items()
           if os.name != "nt" or key.upper() != CURRENT_FOLDER.upper() or value != OURS}
    for name, pair in _anchored(out.pop(ANCHORED, None)).items():
        value = _given(pair, out.get(name))
        if value is None:
            out.pop(name, None)
        else:
            out[name] = value
    return out


def program_from_root(argv: list[str], root: str) -> list[str]:
    """The argv of a declared command with a first word that has a folder made absolute against
    `root`, where the command runs: with `CURRENT_FOLDER` set, Windows finds a relative one only when
    it begins with `./` or `../` or is written with a backslash. Elsewhere, and for a bare name, `argv`."""
    if os.name != "nt" or not argv or not os.path.dirname(argv[0]):
        return argv
    return [os.path.abspath(os.path.join(root, argv[0])), *argv[1:]]


def top_program_hint(name: str, root: str) -> str:
    """The end of a refusal of the bare `name`, which Windows no longer looks for in `root`, where a
    file of that name is; "" when there is none, and elsewhere."""
    if os.name != "nt" or os.path.dirname(name):
        return ""
    for extension in _suffixes(name):
        file = name + extension.lower()
        if os.path.isfile(os.path.join(root, file)):
            return (f"; `{file}` is at the top of the repository, and Windows no longer looks there "
                    f"for a bare name: write `./{file}`")
    return ""


def _repository_top(folder: str) -> str | None:
    """The nearest folder from `folder` up that holds `.git`, read from the disk: no process is started."""
    while not os.path.lexists(os.path.join(folder, ".git")):
        up = os.path.dirname(folder)
        if up == folder:
            return None
        folder = up
    return folder


def _git_file(path: str) -> str | None:
    """The text of a file of git; None when it is not a small regular file that can be read. Opening a
    FIFO, even through a link, would wait for a writer for ever."""
    try:
        opened = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(opened, "rb") as stream:
            if not stat.S_ISREG(os.fstat(opened).st_mode):
                return None
            read = stream.read(GIT_FILE_MOST + 1)
    except (OSError, ValueError):
        return None
    if len(read) > GIT_FILE_MOST or b"\0" in read:
        return None
    return os.fsdecode(read).rstrip("\r\n")


def _git_dir(dot_git: str) -> str | None:
    """The git folder a `.git` is, or the one its `gitdir:` line names."""
    if os.path.isdir(dot_git):
        return os.path.realpath(dot_git)
    named = next((line[len("gitdir:"):].strip() for line in (_git_file(dot_git) or "").split("\n")
                  if line.startswith("gitdir:")), "")
    return os.path.realpath(os.path.join(os.path.dirname(dot_git), named)) if named else None


def _config(common: str) -> dict[str, str]:
    """The `section.key` values of a git folder's `config`, then of its `config.worktree` where
    `extensions.worktreeConfig` has git read it, as git writes them."""
    values: dict[str, str] = {}
    for name in ("config", "config.worktree"):
        if name == "config.worktree" and values.get("extensions.worktreeconfig") != "true":
            break
        section = ""
        for line in (_git_file(os.path.join(common, name)) or "").split("\n"):
            line = line.strip()
            if line.startswith("["):
                section = line.strip("[]").lower()
            else:
                key, _, value = line.partition("=")
                values[f"{section}.{key.strip().lower()}"] = value.strip().strip('"')
    return values


def _clone_checkouts(top: str) -> list[str]:
    """The main checkout and the linked worktrees of the clone `top` is a checkout of, read from git's own
    files: no process is started. What cannot be read adds no folder."""
    common = _git_dir(os.path.join(top, ".git"))
    if common is not None and os.path.lexists(named := os.path.join(common, "commondir")):
        common = os.path.realpath(os.path.join(common, _git_file(named) or ""))
    if common is None or not os.path.isdir(common):
        return []
    config, found = _config(common), []
    if config.get("core.worktree"):         # the main checkout of a submodule is written only there
        found.append(os.path.join(common, config["core.worktree"]))
    if os.path.basename(common) == ".git" and config.get("core.bare") != "true":
        found.append(os.path.dirname(common))
    entries = os.path.join(common, "worktrees")
    try:
        names = os.listdir(entries)
    except OSError:
        names = []
    for name in names:
        entry = os.path.join(entries, name)
        pointer = _git_file(os.path.join(entry, "gitdir"))
        if not pointer:
            continue
        checkout = os.path.dirname(os.path.join(entry, pointer))
        # A folder that was deleted and is now something else is no checkout of this clone.
        dot_git = os.path.join(checkout, ".git")
        back = None if os.path.isdir(dot_git) else _git_dir(dot_git)
        if back and os.path.normcase(back) == os.path.normcase(os.path.realpath(entry)):
            found.append(checkout)
    return found


def _inside(path: str, tops: list[str]) -> bool:
    real = os.path.normcase(os.path.realpath(path))
    return any(real == top or real.startswith(os.path.join(top, "")) for top in tops)


def _outside_of(within: str | None) -> list[str]:
    """The real folders of the repository where `cq` runs and of that of `within`, every checkout of
    either clone included: nothing under them is a program of the machine."""
    stands = (_repository_top(os.getcwd()), within and (_repository_top(within) or within))
    return list({os.path.normcase(os.path.realpath(folder))
                 for top in stands if top for folder in (top, *_clone_checkouts(top))})


def _path_folders(tops: list[str]) -> list[str]:
    return [folder for folder in _absolute_folders() if not _inside(folder, tops)]


def apart_from(within: str) -> dict:
    """`cwd` and `env` for a program of the machine started on behalf of the repository `within`: in the
    person's home, where a version manager reads no pin of the repository, with no folder of it in PATH
    and no virtual environment of it."""
    tops = _outside_of(within)
    env = {name: value for name, value in os.environ.items()
           if not (name in ("VIRTUAL_ENV", "CONDA_PREFIX") and _inside(value, tops))}
    env["PATH"] = os.pathsep.join(_path_folders(tops))
    for name in SEARCHED[1:]:       # read from the home below, never from where `cq` started
        given = as_given(name)
        if given is not None:
            env[name] = given
    home = os.path.expanduser("~")
    return {"cwd": home if os.path.isdir(home) else os.path.abspath(os.sep), "env": env}


def on_path(name: str, extensions: tuple[str, ...] = (".exe",), within: str | None = None) -> str | None:
    """A program that is handed a secret, from the absolute entries of PATH alone; None when there is none.
    One whose real path is in the repository of the folder where `cq` runs, or in that of `within`, or in
    another checkout of either clone, is passed over: a clone does not supply it, however PATH names the
    folder.

    A relative or empty entry is the current folder, which may be a clone that holds a program of that name,
    and Windows looks there before PATH. On Windows `name` takes each of `extensions`: a `.cmd` runs through
    `cmd.exe`, which reads the arguments again, so a caller allows it only for arguments it has checked.
    """
    files = [name + extension for extension in extensions] if os.name == "nt" else [name]
    tops = _outside_of(within)
    for folder in _path_folders(tops):
        for file in files:
            found = os.path.join(folder, file)
            if os.path.isfile(found) and os.access(found, os.X_OK) and not _inside(found, tops):
                return found
    return None


def _windows_az(argv: list[str]) -> list[str]:
    """Resolve o `az.cmd` até o `python.exe` que o lançador usaria, ou devolve o argv intacto."""
    launcher = shutil.which("az")
    if not launcher:
        return list(argv)
    root = ntpath.dirname(ntpath.dirname(launcher))
    python = ntpath.join(root, "python.exe")
    if not os.path.isfile(python):
        return list(argv)
    return [python, "-IBm", AZ_MODULE, *argv[1:]]


def spawn_argv(argv: list[str]) -> list[str]:
    """Devolve o argv que roda a ferramenta sem passar pelo `cmd.exe` no Windows.

    Args:
        argv: O comando e seus argumentos, com o nome da ferramenta em ``argv[0]``.

    Returns:
        No Windows, o argv do `az` trocado pelo Python do próprio CLI do Azure quando ele
        existe; em qualquer outra plataforma, ou quando o lançador falta, uma cópia do argv.
    """
    if os.name != "nt" or not argv or argv[0] != "az":
        return list(argv)
    return _windows_az(argv)
