"""The one way for the check of an upgrade action to answer no.

A no takes the action off a list that every clone shares, so it is given only on a proof that holds
for all of them: one of the four of `prove_no`. Whatever proves nothing is unknown (exit 2), and the
action stays pending. Never add a reason to doubt here: a shape nobody listed is already unknown.
A yes needs no proof."""
from __future__ import annotations

from collections.abc import Callable

from quenching.common.config import (config_name, find_repo_root, hidden_config, load_config, origin_remote,
                                     posix_path)
from quenching.common.git import _git_run
from quenching.common.remote import is_network, names_its_forge
from quenching.specs.backends import _ask_tracker, named_backend
from quenching.specs.backends.base import BackendRefusal, SpecBackend
from quenching.specs.backends.git import open_git_backend

GIT_KEY = 'when no spec is left in a tracker, declare `"backend": "git"`'
CARD_KEY = "declare `specs.card.provider` (`github` keeps the cards, `none` stops them)"


def names_git(document: dict) -> bool:
    return named_backend(document) == "git"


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


def prove_no(root: str, remedy: str, owes_nothing: Callable[[SpecBackend], bool], *,
             declares: Callable[[dict], bool] = lambda document: False,
             tracker_empty: Callable[[], bool] | None = None) -> None:
    """Return when a no holds for every clone of the repository; refuse otherwise.

    1. file: the tracked configuration file declares the answer (`declares`);
    2. store: `origin` is the one remote, on the network, its store branch was fetched now, this clone
       holds no write that it did not send, and the store `owes_nothing`;
    3. empty host: the same, with no store branch, and the tracked file names the git store or the
       tracker of a known forge is empty (`tracker_empty`: asked here unless the caller did);
    4. alone: git read the repository and lists no remote."""
    document = shared_document(root)
    if document and declares(document):
        return
    code, out, _ = _git_run(find_repo_root(root), "remote")
    if code == 0 and not out.split():
        return
    if code == 0 and out.split() == ["origin"] and is_network(origin_remote(root)):
        store, refusal = open_git_backend(root)
        if refusal:
            raise BackendRefusal(refusal)
        store.fetched_view()
        if store._pending() is None:
            if store.tracked_tip() is not None:
                proven = owes_nothing(store)
            else:
                proven = names_git(document or {}) or on_known_forge(root) and (
                    tracker_empty() if tracker_empty else not _ask_tracker(root, load_config(root), store))
            if proven:
                return
    name = posix_path(config_name(load_config(root)["path"]))
    raise BackendRefusal({
        "code": "sp-clone-unsure", "exit": 2,
        "message": "nothing seen from this clone proves a no that holds for every clone",
        "remedy": f"{remedy} in {name}, a file git tracks; or ask in a clone whose one remote is `origin`, "
                  "on a host known by name, with every store write sent (`cq specs push`)"})
