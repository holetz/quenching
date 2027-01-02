"""The one way for the check of an upgrade action to answer no.

A no takes the action off a list that every clone shares, so it is given only on a proof that holds
for all of them: one of the four of `prove_no`. Whatever proves nothing is unknown (exit 2), and the
action stays pending. Never add a reason to doubt here: a shape nobody listed is already unknown.
A yes needs no proof."""
from __future__ import annotations

import contextlib
import os
import re
from collections.abc import Callable

from quenching.common.config import (OWN_STORES, UNREADABLE, config_name, find_repo_root, hidden_config, load_config,
                                     origin_remote, posix_path, store_declaration)
from quenching.common.git import GIT_LOCATION_ENV, _git_run
from quenching.common.remote import is_network, names_its_forge
from quenching.specs.backends import _ask_tracker, named_backend, open_backend
from quenching.specs.backends.base import BackendRefusal, SpecBackend
from quenching.specs.backends.git import open_git_backend

# What `prove_no` accepts, for a person. It says what the proofs are and never what this clone lacks or
# which step ends the refusal: nobody listed every reason a proof fails.
PROOFS = (
    "a no needs one of these proofs: git tracks {name} and it declares the answer (`specs.card.provider` for "
    '`card-choice`, `"backend": "git"` (or `"postgres"`) for `tracker-store`, right only when no spec is left in a tracker); '
    "`origin` is the one remote, with one address to fetch and to push (`git remote get-url --all origin`, and "
    "with `--push`, print the same line; git's `insteadOf` and `pushInsteadOf` change them), and its store, with "
    "every write of this clone sent, owes nothing; that `origin` has no store, and the tracked {name} says "
    '`"backend": "git"` or the host is a known forge with no spec in its tracker; or the repository names '
    "no remote")

# The settings, beside the remotes, whose value is the name of a remote, or an address.
_NAMES_A_REMOTE = re.compile(r"remotes\..+|remote\.pushdefault|branch\..+\.(?:push)?remote", re.DOTALL)


def refuse_unreadable(root: str) -> None:
    """Refuse when the configuration file is there and gives no document. Each check asks it before anything
    else: a file nobody read may declare the answer, so neither a yes nor a proof is looked for."""
    envelope, hidden = load_config(root), hidden_config(find_repo_root(root))
    why = envelope["unparseable"] or hidden and UNREADABLE
    if why:
        name = posix_path(config_name(hidden or envelope["path"]))
        raise BackendRefusal({
            "code": "sp-config-unparseable", "exit": 2, "config": name,
            "message": f"{name} could not be read ({why}), so nobody can say what it declares"})


def names_own_store(document: dict) -> bool:
    """Whether the file names a store of quenching: its specs are in no tracker."""
    return named_backend(document) in OWN_STORES


def shared_document(root: str) -> dict | None:
    """What the configuration file says to every clone: the document where git lists it as an ordinary
    file, {} where there is none and git ignores none, else None."""
    envelope, repo = load_config(root), find_repo_root(root)
    name = posix_path(config_name(envelope["path"]))
    if envelope["present"]:
        # `H` is a tracked file with no `skip-worktree` or `assume-unchanged`, and `100` is no link.
        code, out, _ = _git_run(repo, "ls-files", "-v", "-s", "--", name)
        return envelope["document"] if code == 0 and out.startswith("H 100") else None
    absent = not hidden_config(repo) and _git_run(repo, "check-ignore", "--quiet", "--", name)[0] == 1
    return {} if absent else None


def on_known_forge(root: str) -> bool:
    """Whether the host of `origin` is a forge by its own name, and where its tracker would hold the
    specs is something every clone reads."""
    return names_its_forge(origin_remote(root)) and shared_document(root) is not None


def _remotes(repo: str) -> set[str] | None:
    """Every remote or address the repository names: the remotes git lists, each setting whose value is
    one, and the files of the form git no longer writes. None when git did not say, when `origin` has a
    `pushurl`, or when the environment sets a remote."""
    listed, out, _ = _git_run(repo, "remote")
    asked, held, _ = _git_run(repo, "config", "-z", "--show-scope", "--get-regexp", r"^(remotes?|branch)\.", raw=True)
    placed, common, _ = _git_run(repo, "rev-parse", "--git-common-dir")
    if listed or asked not in (0, 1) or placed:
        return None
    names, fields = set(out.split()), held.split("\0")
    for scope, entry in zip(fields[::2], fields[1::2]):
        key, _, value = entry.partition("\n")
        if key == "remote.origin.pushurl" or scope == "command" and key.startswith("remote."):
            return None
        if _NAMES_A_REMOTE.fullmatch(key):
            names.update(value.split())
    for folder in ("remotes", "branches"):
        with contextlib.suppress(FileNotFoundError):
            names.update(os.listdir(os.path.join(repo, common.strip(), folder)))
    return names - {"."}


def _one_address(repo: str) -> bool:
    """Whether git fetches `origin` from one network address and pushes it to the same one, after
    `insteadOf` and `pushInsteadOf`."""
    fetched, pushed = (_git_run(repo, "remote", "get-url", *push, "--all", "origin") for push in ((), ("--push",)))
    url = fetched[1].strip()
    return fetched[0] == pushed[0] == 0 and url == pushed[1].strip() and "\n" not in url and is_network(url)


def _proven(root: str, owes_nothing, declares, tracker_empty) -> bool:
    document, repo = shared_document(root), find_repo_root(root)
    if document and declares(document):
        return True
    if document and store_declaration(document) == "postgres":     # every clone reads one database
        store, refusal = open_backend(root)
        if refusal:
            raise BackendRefusal(refusal)
        return owes_nothing(store)
    remotes = _remotes(repo)
    if remotes is not None and not remotes:
        return True
    if remotes != {"origin"} or not _one_address(repo):
        return False
    store, refusal = open_git_backend(root)
    if refusal:
        raise BackendRefusal(refusal)
    store.fetched_view()
    if store._pending() is not None:
        return False
    if store.tracked_tip() is not None:
        return owes_nothing(store)
    return named_backend(document) == "git" or on_known_forge(root) and (
        tracker_empty() if tracker_empty else not _ask_tracker(root, load_config(root), store))


def prove_no(root: str, owes_nothing: Callable[[SpecBackend], bool], *,
             declares: Callable[[dict], bool] = lambda document: False,
             tracker_empty: Callable[[], bool] | None = None) -> None:
    """Return when a no holds for every clone of the repository; refuse otherwise. No proof holds while
    a variable of `GIT_LOCATION_ENV` points git to another repository.

    1. file: the tracked configuration file declares the answer (`declares`);
    1b. database: that file names the Postgres store, and it `owes_nothing`;
    2. store: `origin` is the one remote, with one network address to fetch and to push, its store branch
       was fetched now, this clone holds no write that it did not send, and the store `owes_nothing`;
    3. empty host: the same, with no store branch, and the tracked file names the git store or the
       tracker of a known forge is empty (`tracker_empty`: asked here unless the caller did);
    4. alone: git read the repository, and nothing in it names a remote."""
    moved = [name for name in GIT_LOCATION_ENV if name in os.environ]
    if not moved and _proven(root, owes_nothing, declares, tracker_empty):
        return
    name = posix_path(config_name(load_config(root)["path"]))
    raise BackendRefusal({
        "code": "sp-clone-unsure", "exit": 2,
        "message": "nothing seen from this clone proves a no that holds for every clone",
        "remedy": f"unset {', '.join(moved)}, which may point git to another repository" if moved else
                  PROOFS.format(name=name)})
