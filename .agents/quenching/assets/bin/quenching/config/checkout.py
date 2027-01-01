"""The quenching checkout of this machine, for a report about quenching made in another repository.

Only the person's own files name it: the local layer of this checkout, the primary checkout's, and the user layer.
The versioned file and the store branch are never read, and a layer file git does not ignore is passed over: a
cloned repository may not choose what runs. Only `git` runs in the candidate, never code of it."""
from __future__ import annotations

import os
import pathlib
import subprocess

from quenching.common.checkouts import _checkout_root, primary_twin
from quenching.common.config import (_load_local_layer, _load_user_layer, find_repo_root, posix_path)
from quenching.common.git import without_git_location
from quenching.common.home import REPOSITORY
from quenching.common.leak import _committable, _unignored
from quenching.common.output import shell_line
from quenching.common.remote import github_slug, without_credentials

KEY = "shared.quenchingCheckout"
DECLARE = f"cq config set {KEY} <path of your quenching checkout> --layer local"
#: What a checkout holds that a flow uses.
PARTS = (os.path.join("quenching", "assets", "bin", "cq"), os.path.join("quenching", "skills"))


def _refused(code: str, message: str, remedy: str = DECLARE) -> dict:
    return {"ok": False, "code": code, "key": KEY, "message": message, "remedy": remedy}


def _links(path: str):
    """Each symlink followed to open `path`, named inside its resolved folder."""
    first, *rest = pathlib.Path(os.path.abspath(path)).parts
    done, followed = first, 0
    while rest and followed < 40:                      # a loop of links opens nothing
        part = rest.pop(0)
        step = os.path.dirname(done) if part == ".." else os.path.join(done, part)
        if not os.path.islink(step):
            done = step
            continue
        yield step
        followed += 1
        target = pathlib.Path(os.readlink(step))
        parts = list(target.parts)
        if target.anchor:
            done = parts.pop(0)
        rest = parts + rest


def _may_be_cloned(repo: str, path: str) -> bool:
    """Whether a clone could have brought the file or a link that leads to it."""
    return _committable(repo, path) or any(_unignored(repo, link) for link in _links(path))


def _declared(root: str) -> tuple[dict | None, list[str]]:
    """`({layer, path, value}, notes)` of the strongest own layer that declares the key."""
    space, name = KEY.split(".")
    repo = find_repo_root(root)
    twin = primary_twin(repo)
    notes = []
    layers = [("local", _load_local_layer(repo)), *([("local", _load_local_layer(twin))] if twin else []),
              ("user", _load_user_layer())]
    for layer, read in layers:
        if read["unparseable"]:
            notes.append(f"{read['path']} cannot be read")
        block = read["namespaces"].get(space) or {}
        if name not in block:
            continue
        if _may_be_cloned(repo, read["path"]):
            notes.append(f"{read['path']} is passed over: git does not ignore it, so it may have come with a clone "
                         "(if you wrote it, add it to .git/info/exclude)")
            continue
        return {"layer": layer, "path": read["path"], "value": block[name]}, notes
    return None, notes


def _git(path: str, *args: str) -> str:
    done = subprocess.run(["git", "-C", path, *args], env=without_git_location(), capture_output=True,
                          text=True, encoding="utf-8",
                          errors="replace")
    return done.stdout.strip() if done.returncode == 0 else ""


def _fault(root: str, value) -> tuple[str, dict | None]:
    """`(real path, refusal or None)` of one declared value."""
    path = os.path.expanduser(value) if isinstance(value, str) else ""
    if not os.path.isabs(path):
        return path, _refused("cq-config-checkout-relative", f"{KEY} must be an absolute path or start with `~`")
    real = os.path.realpath(path)
    if not os.path.isdir(real):
        return real, _refused("cq-config-checkout-missing", f"{value} is not a folder on this machine")
    repo = find_repo_root(root)
    git_top = _checkout_root(repo)      # above `repo` where the configuration sits in a folder
    for top in filter(None, (repo, primary_twin(repo), git_top, git_top and primary_twin(git_top))):
        top = os.path.normcase(os.path.realpath(top))
        if os.path.normcase(real) == top or os.path.normcase(real).startswith(top + os.sep):
            return real, _refused("cq-config-checkout-inside",
                                  f"{value} is inside this repository, which could then choose what runs")
    absent = [part for part in PARTS if not os.path.exists(os.path.join(real, part))]
    if _checkout_root(real) != real or absent:
        return real, _refused("cq-config-checkout-incomplete",
                              f"{value} is not the top of a quenching checkout")
    if _git(real, "rev-parse", "--is-shallow-repository") != "false" or _git(
            real, "config", "--get-regexp", r"^(extensions\.partialclone|remote\..*\.promisor)$"):
        return real, _refused("cq-config-checkout-partial",
                              f"{value} is a shallow or partial clone, not a complete checkout",
                              f"run `{shell_line(['git', '-C', real, 'fetch', '--unshallow'])}`, or declare a full "
                              f"clone: {DECLARE}")
    origin = _git(real, "remote", "get-url", "origin")
    if github_slug(origin).casefold() != REPOSITORY.casefold():
        return real, _refused("cq-config-checkout-remote",
                              f"the origin of {value} is {without_credentials(origin) or 'absent'}, "
                              f"not github.com/{REPOSITORY}")
    return real, None


def resolve(root: str) -> dict:
    """The checked checkout, `{ok, path, cq, layer}`, or the refusal with the command that fixes it."""
    found, notes = _declared(root)
    if found is None:
        said = "".join(f"; {note}" for note in notes)
        return _refused("cq-config-checkout-undeclared",
                        f"no quenching checkout is declared in your own layers{said}",
                        f"{DECLARE} (--layer user declares it for every repository of yours)")
    real, refusal = _fault(root, found["value"])
    if refusal:
        return {**refusal, "layer": found["layer"], "config": posix_path(found["path"])}
    return {"ok": True, "path": posix_path(real), "cq": posix_path(os.path.join(real, PARTS[0])),
            "layer": found["layer"]}
