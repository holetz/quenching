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

AZ_MODULE = "azure.cli"
#: A file of git larger than this is not read.
GIT_FILE_MOST = 1 << 20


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
    return [folder for folder in os.environ.get("PATH", os.defpath).split(os.pathsep)
            if os.path.isabs(folder) and not _inside(folder, tops)]


def apart_from(within: str) -> dict:
    """`cwd` and `env` for a program of the machine started on behalf of the repository `within`: in the
    person's home, where a version manager reads no pin of the repository, with no folder of it in PATH
    and no virtual environment of it."""
    tops = _outside_of(within)
    env = {name: value for name, value in os.environ.items()
           if not (name in ("VIRTUAL_ENV", "CONDA_PREFIX") and _inside(value, tops))}
    env["PATH"] = os.pathsep.join(_path_folders(tops))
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
