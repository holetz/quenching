"""The spec store, and the one factory that opens it: the `quenching` branch, or the Postgres database
the repository declares.

`open_backend` and its cache live in the package `__init__` because they are the package's
whole public surface: every caller wants `from quenching.specs.backends import open_backend`.

This is therefore the one directory under `quenching/` that is a regular package rather than a
PEP 420 namespace one — an `__init__.py` that carries the factory, never an empty file added
for its own sake."""
from __future__ import annotations

import contextlib
import sys
import time

from quenching.common import store_mark
from quenching.common.config import (CONFIG_FILE, OWN_STORES, TRACKER_STORES, alias_remedy, config_name,
                                     enclosing_repository, find_repo_root, load_config, lost_config, posix_path,
                                     repository_document, store_declaration)
from quenching.common.git import deadline, unattended
from quenching.common.io import loads_noting_duplicates
from quenching.common.output import say as print, shell_line, stderr
from quenching.specs.backends.base import BackendRefusal, SpecBackend, unread_notice
from quenching.specs.backends.git import (DEFAULT_REMOTE, STORE_BRANCH, GitBackend, has_store_branch, lent_store,
                                          open_git_backend, opened_store)
from quenching.specs.backends.tree import TreeBackend


_BACKEND_CACHE: dict[str, SpecBackend] = {}
#: The refusal of a store that did not open for the guarded command now running, by root.
_SHUT: dict[str, dict] = {}


def backend_root(root: str, cfg: dict) -> str | None:
    """External backends keep their canonical documents outside the local filesystem."""
    return None


def reset_listing_cache() -> None:
    """Drop the full listing every cached backend holds, keeping the backends themselves — except
    one whose repository may still have its specs in a tracker, or that was met closed by a move:
    the next command asks the repository's file again.

    A one-shot CLI process lists once per command; a long-lived server dispatches many commands
    in one process, and what another process wrote (the CLI, another worktree) would never
    show. The server calls this before each verb, so the listing lives within one command."""
    for root, backend in list(_BACKEND_CACHE.items()):
        if getattr(backend, "undecided", None):
            backend.undecided = None
            del _BACKEND_CACHE[root]
        elif getattr(backend, "met_closed", False):     # every verb of it refuses from now on
            del _BACKEND_CACHE[root]
        invalidate = getattr(backend, "_invalidate", None)
        if callable(invalidate):
            invalidate()
    if postgres := sys.modules.get("quenching.specs.backends.postgres"):
        postgres.forget_failures()


def forget_backend(root: str) -> None:
    """Open the store of `root` again at the next question: its login changed."""
    _BACKEND_CACHE.pop(root, None)


def named_backend(document: dict | None) -> str | None:
    """The backend a repository file names, or None."""
    name = (document or {}).get("backend")
    return name.strip() or None if isinstance(name, str) else None


def held_store(root: str) -> str | None:
    """The name of the store of `root` this process holds open, or None: its verbs go on writing
    there whatever the file says now."""
    backend = _BACKEND_CACHE.get(root)
    return backend.name if isinstance(backend, TreeBackend) else None


def kept_store(root: str) -> TreeBackend | None:
    """The store of `root` this process holds open while its file is gone or cannot be read: its writes
    go on there, so its configuration and its role policy are still the ones in effect. None with a
    file to read, which decides, and in a request that was lent a store, which answers first."""
    backend = _BACKEND_CACHE.get(root)
    if not isinstance(backend, TreeBackend) or lent_store(root) is not None:
        return None
    document, _, unknown_provider = repository_document(root)
    return backend if document is None and not unknown_provider else None


def lost_store(root: str, present: bool) -> dict | None:
    """Why no store is taken for `root`, whose file is not in the working tree (`present`) while
    `HEAD` tracks one that names another store than git: a missing file is not a choice. Or the file does
    not say `git` in a clone that used Postgres (`store_mark`)."""
    return lost_in_head(root, present) or store_mark.refusal(root)


def lost_in_head(root: str, present: bool) -> dict | None:
    """The part of `lost_store` that asks `HEAD`."""
    if present or not (held := lost_config(root)):
        return None
    name, document, restore = held
    if store_declaration(document) in ("git", "undeclared"):
        return None
    return {"code": "sp-store-config-lost", "exit": 2, "config": name, "remedy": restore,
            "message": f"{name} is gone from the working tree and its version in HEAD names "
                       f"`{named_backend(document)}` as the spec store; no spec was read or written — "
                       f"run `{restore}`, or {store_mark.way_out(find_repo_root(root))}"}


@contextlib.contextmanager
def opened_once(root: str, guarded: bool, first=None):
    """For the length of one command. A guarded write opens its store here, before the role check,
    and gets the configuration to judge: the one read that opened the store. A store that did not
    open stays shut until the command ends, so a file that comes back after the check opens none.
    Yields None, the check reading the configuration itself, when the store was already open.
    `first()` runs once the store can be opened and before anything of it is read."""
    first = first or (lambda: None)
    if not guarded or root in _BACKEND_CACHE:
        first()
        yield None
        return
    from quenching.specs.config import load_config as load_policy   # config imports this package
    envelope, cfg = load_config(root), None
    try:
        _, refusal = open_backend(root, envelope)
        if not refusal:
            first()
        cfg = load_policy(root, envelope=envelope)
    except BackendRefusal as refused:
        refusal = refused.err
    if refusal:
        _SHUT[root] = refusal
    try:
        yield cfg
    finally:
        _SHUT.pop(root, None)


def config_refusal(root: str, cfg: dict) -> dict | None:
    """Why no store can be named from the configuration `cfg` (the envelope) of `root`, or None."""
    nested = enclosing_repository(root)
    if nested:
        repository, enclosing = map(posix_path, nested)
        return {
            "code": "sp-store-nested-repository", "exit": 2,
            "repository": repository, "enclosing": enclosing,
            "message": f"{repository} declares no {posix_path(CONFIG_FILE)} and sits inside another "
                       f"repository, {enclosing}, whose store is not its own — no spec was read or "
                       "written",
            "remedy": f"declare {posix_path(CONFIG_FILE)} in {repository}, or pass "
                      f"{shell_line(['--root', enclosing])} to act on the enclosing repository",
        }
    if cfg.get("providerRefusal"):
        # An unknown configuration provider leaves the envelope empty: what it names is never read.
        return cfg["providerRefusal"]
    declared = cfg.get("unknownBackend")
    raw_backend = cfg.get("data", {}).get("backend")
    if not declared and isinstance(raw_backend, str) and raw_backend.strip() \
            and raw_backend.strip() not in (*TRACKER_STORES, *OWN_STORES):
        declared = raw_backend.strip()
    if declared:
        if declared == "files":
            return {
                "code": "sp-backend-removed", "exit": 2, "backend": declared,
                "message": "backend 'files' was removed: the only spec store is `git` — no local store "
                           "was created",
            }
        return {
            "code": "sp-config-unknown-backend", "exit": 2, "backend": declared,
            "message": f"backend '{declared}' is not supported: the spec stores are `git` and `postgres`",
        }
    return None


def provider_refusal(root: str, cfg: dict) -> dict:
    """The refusal of a move from a tracker in a repository whose host is none of the known ones."""
    provider = cfg.get("unknownProvider") or "no recognized repository provider"
    remedy = alias_remedy(root) if cfg.get("unknownProvider") else ""
    return {
        "code": "sp-provider-unknown", "exit": 2, "provider": provider,
        "message": f"repository provider '{provider}' is not recognized; supported "
                   "providers are GitHub and Azure DevOps — no spec was read or written"
                   + (f"; {remedy}" if remedy else ""),
        **({"remedy": remedy} if remedy else {}),
    }


MOVE = shell_line(["cq", "specs", "migrate", "--to", "git"])


def retired_refusal(tracker: str, name: str, left: int | None = None) -> dict:
    """The refusal of a repository whose specs are in `tracker`: its file `name` names it, or names
    no store and `left` specs were found there."""
    why = f"{name} names `{tracker}` as the spec store" if left is None else \
        f"{name} names no spec store, there is no `{STORE_BRANCH}` branch, and `{tracker}` holds " \
        f"{left} spec(s)"
    return {"code": "sp-store-tracker-retired", "exit": 2, "backend": tracker,
            "message": f"{why}; quenching keeps specs only on the `{STORE_BRANCH}` branch of the "
                       f"repository, so no spec was read or written; move them with `{MOVE}`",
            "remedy": f"preview the move with `{MOVE}`, then run it with `--write`; if another clone "
                      f'already moved the specs, setting `"backend": "git"` in {name} is enough'}


#: How long the tracker of an undeclared store may take to answer, and how long the answer is kept.
TRACKER_ASK_S, TRACKER_ANSWER_S = 20.0, 60.0
#: Root -> `(when, refusal)` of the last answer; the refusal is {} when the tracker holds no spec.
_ANSWERS: dict[str, tuple[float, dict]] = {}


def _ask_tracker(root: str, envelope: dict, store: GitBackend) -> dict:
    """What a repository that names no store may still have in the tracker of its host: {} when
    nothing, `sp-store-tracker-retired` when specs are there, `sp-store-tracker-unknown` when nobody
    could say. A clone that holds the store branch asks nobody."""
    if envelope.get("provider") not in TRACKER_STORES or store.has_local_ref():
        return {}
    asked, refusal = _ANSWERS.get(root, (None, {}))
    if asked is not None and time.monotonic() - asked < TRACKER_ANSWER_S:
        return refusal
    from quenching.specs.legacy.probe import undeclared_count   # it imports this module, and seldom runs
    provider, name = envelope["provider"], posix_path(config_name(envelope.get("path")))
    try:
        with deadline(TRACKER_ASK_S), unattended():
            left = undeclared_count(root, provider)
        refusal = retired_refusal(provider, name, left) if left else {}
    except BackendRefusal as refused:
        refusal = {"code": "sp-store-tracker-unknown", "exit": 2, "backend": provider,
                   "message": f"{name} names no spec store and `{provider}` did not say whether it "
                              f"still holds specs ({refused.err['message']}), so nothing was written",
                   "remedy": f"repair that access and run it again, or, when no spec was ever kept "
                             f'there, declare `"backend": "git"` in {name}'}
    _ANSWERS[root] = time.monotonic(), refusal
    return refusal


def unmarked_branch(root: str) -> bool:
    """Whether the repository still has a store branch that nothing marks as moved."""
    if not has_store_branch(root):
        return False
    store, err = open_git_backend(root)
    if err:
        return False
    try:
        store.list_specs()
    except BackendRefusal:              # marked, or a branch nobody can read
        return False
    return True


def open_backend(root: str, envelope: dict | None = None) -> tuple[SpecBackend | None, dict]:
    """Open the spec store of the repository, its `quenching` branch, or return a refusal.

    Memoised per root because resolving it reads the config from disk, and a single command
    asks for it more than once. The cache holds the backend, and a backend may hold a full
    listing: `reset_listing_cache` drops it between the commands of a long-lived process.
    `envelope` is the configuration already read (`opened_once`)."""
    if (held := lent_store(root)) is not None:
        return held, {}
    if root in _BACKEND_CACHE:
        return _BACKEND_CACHE[root], {}
    if root in _SHUT:
        return None, _SHUT[root]
    cfg = load_config(root) if envelope is None else envelope
    refusal = config_refusal(root, cfg)
    if refusal:
        return None, refusal
    document = cfg.get("document")
    declared = store_declaration(document)
    if declared == "tracker":
        return None, retired_refusal(named_backend(document), posix_path(config_name(cfg.get("path"))))
    if declared != "postgres" and (refusal := lost_store(root, bool(cfg.get("present")))):
        return None, refusal
    store, err = _postgres(root) if declared == "postgres" else open_git_backend(root)
    if err:
        return None, err
    if declared != "postgres":         # a Postgres store says itself why it takes no write
        store.undecided = None
    store.met_closed = False
    if declared == "undeclared" and (refusal := _ask_tracker(root, cfg, store)):
        if refusal["code"] == "sp-store-tracker-retired":
            return None, refusal
        store.undecided = refusal           # reads go on; `write_blocker` and every write refuse
        print(f"warning: {refusal['message']}; {refusal['remedy']}", file=stderr())
    from quenching.specs.config import remember_opening_file   # config imports this package
    remember_opening_file(root, cfg)
    _BACKEND_CACHE[root] = store
    return store, {}


def _postgres(root: str) -> tuple[TreeBackend | None, dict]:
    from quenching.specs.backends.postgres import open_postgres_backend   # a git repository never loads it
    return open_postgres_backend(root)


def unread_store(root: str) -> dict | None:
    """Why a store that is not the branch was not read, for a command whose answer is its content:
    it did not open, or its configuration could not be read. A repository on git is asked nothing."""
    document, info, _ = repository_document(root)
    kept = kept_store(root)
    if store_declaration(document) != "postgres" and (kept is None or kept.name == "git") \
            and not lost_store(root, info["present"]):
        return None
    store, refusal = open_backend(root)
    if refusal:
        return refusal
    try:
        store.read_config()
    except BackendRefusal as refused:
        return refused.err
    return None


# -- what the configuration loaders read of the store ------------------------------- #
def declared_store(root: str) -> tuple[TreeBackend | None, dict]:
    """The store the repository keeps its configuration in, or a refusal, for whoever asked
    `keeps_own_store` of the repository's file first, or the one `kept_store` answers. Unlike
    `open_backend` it never asks a tracker whether specs were left there: that question loads the
    configuration, which would come back here without end."""
    if (kept := kept_store(root)) is not None:
        return kept, {}
    document, info, _ = repository_document(root)
    if store_declaration(document) == "postgres":
        return _postgres(root)
    if refusal := lost_store(root, info["present"]):
        return None, refusal
    return open_git_backend(root)


def branch_config(root: str) -> dict:
    """The branch's specs-axis configuration for the config loader; {} when unreadable, and a
    refused read is kept for `refused_read`."""
    backend, err = declared_store(root)
    if err or backend is None:
        return {}
    try:
        return backend.read_config()
    except BackendRefusal as refused:
        backend.read_refusal = refused.err
        return {}


def held_config(root: str) -> tuple[dict, dict | None]:
    """`(specs namespace, refusal)` for a caller `branch_config` answered {}: the refusal stands
    for a configuration that could not be read, which a write must not take for an empty one. Its
    message names no absolute path of this machine."""
    backend, err = declared_store(root)
    if backend is None:
        if err.get("code") != "sp-git-no-remote":
            return {}, err          # its own code and way out: the store did not open, whatever was asked
        why = f"the git store needs a '{DEFAULT_REMOTE}' remote, and this repository has none"
        again = "add the remote and run it again"
    else:
        try:
            return backend.held_config(), None
        except BackendRefusal as refused:
            if refused.err.get("code") == "sp-store-moved":     # its code and way out: no new run helps
                return {}, refused.err
            why = backend.shown_refusal(refused.err["message"])
            again = "run it again"
    return {}, {"code": "sp-role-policy-unread", "exit": 2,
                "message": "the role policy could not be read from the store branch, so nothing "
                           f"was written; {again}: {why}"}


def branch_elements(root: str, kind: str) -> tuple[list[dict], list[str]]:
    """`(elements, unreadable ids)` for the config loader; empty when unreadable, and a refused
    read is kept for `refused_read`."""
    backend, err = declared_store(root)
    if err or backend is None:
        return [], []
    return backend.read_elements(kind)


def store_duplicates(root: str) -> list[str]:
    """The repeated keys of the `quenching.json` this process last read from the store branch."""
    backend = declared_store(root)[0]
    text = backend.config_read if backend else None
    try:
        return loads_noting_duplicates(text)[1] if text else []
    except ValueError:
        return []


def refused_read(root: str) -> dict | None:
    """The `read_notice` of the repository's store, when this process opened one and a read of it
    stands refused until the remote answers after it (`_lift_refusal`); None otherwise. The store asked
    is the one the file names: on Postgres, `doctor` also opens the branch, for a question of its own."""
    if (kept := kept_store(root)) is not None:
        return kept.read_notice()
    document, info, _ = repository_document(root)
    postgres = sys.modules.get("quenching.specs.backends.postgres")     # a git repository never loads it
    branch = None if store_declaration(document) == "postgres" else opened_store(root)
    if (postgres or branch is None) and (refusal := lost_store(root, info["present"])):
        return unread_notice(refusal)
    if branch is not None:
        return branch.read_notice()
    return postgres.opened_notice(root) if postgres else None
