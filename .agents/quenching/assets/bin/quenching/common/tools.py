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

from quenching.common.checkouts import _common_dir, _read_path, worktree_gitdir

AZ_MODULE = "azure.cli"


def _repository_top(folder: str) -> str | None:
    """The nearest folder from `folder` up that holds `.git`, read from the disk: no process is started."""
    while not os.path.lexists(os.path.join(folder, ".git")):
        up = os.path.dirname(folder)
        if up == folder:
            return None
        folder = up
    return folder


def _core(common: str) -> dict[str, str]:
    """The `[core]` values of the config of a git folder, as git writes them."""
    values, section = {}, ""
    for line in (_read_path(os.path.join(common, "config")) or "").split("\n"):
        line = line.strip()
        if line.startswith("["):
            section = line.lower()
        elif section == "[core]":
            key, _, value = line.partition("=")
            values[key.strip().lower()] = value.strip().strip('"')
    return values


def _clone_checkouts(top: str) -> list[str]:
    """The main checkout and the linked worktrees of the clone `top` is a checkout of, read from git's own
    files: no process is started. What cannot be read adds no folder."""
    common = _common_dir(top)
    if common is None or not os.path.isdir(common):
        return []
    core, found = _core(common), []
    if core.get("worktree"):                # the main checkout of a submodule is written only there
        found.append(os.path.join(common, core["worktree"]))
    if os.path.basename(common) == ".git" and core.get("bare") != "true":
        found.append(os.path.dirname(common))
    entries = os.path.join(common, "worktrees")
    try:
        names = os.listdir(entries)
    except OSError:
        names = []
    for name in names:
        entry = os.path.join(entries, name)
        pointer = _read_path(os.path.join(entry, "gitdir"))
        if not pointer:
            continue
        checkout = os.path.dirname(os.path.join(entry, pointer))
        # A folder that was deleted and is now something else is no checkout of this clone.
        back = worktree_gitdir(os.path.join(checkout, ".git"))
        if back and os.path.normcase(back) == os.path.normcase(os.path.realpath(entry)):
            found.append(checkout)
    return found


def _inside(path: str, tops: list[str]) -> bool:
    real = os.path.normcase(os.path.realpath(path))
    return any(real == top or real.startswith(os.path.join(top, "")) for top in tops)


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
    stands = (_repository_top(os.getcwd()), within and (_repository_top(within) or within))
    tops = list({os.path.normcase(os.path.realpath(folder))
                 for top in stands if top for folder in (top, *_clone_checkouts(top))})
    for folder in os.environ.get("PATH", os.defpath).split(os.pathsep):
        if not os.path.isabs(folder) or _inside(folder, tops):
            continue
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
